"""Background processing for meetings (MeetingTranscriptionService).

- Transcription is CPU-bound: one worker, so a long recording does not starve the server and
  live-capture chunks are transcribed in order.
- AI analysis waits on the network: its own small pool.
- Jobs are rows (``MeetingJob``): the panel shows what is pending, and a restart marks unfinished
  jobs as interrupted (a file transcription can be retried; volatile live audio cannot).
- Errors are stored as codes; nothing from the audio or the transcript is logged.
"""

from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from sqlalchemy import delete, func, select, update

from app.core.errors import AppError
from app.core.security import utcnow
from app.db.session import get_sessionmaker
from app.meetings import stt
from app.models import Meeting, MeetingFile, MeetingJob, MeetingSegment
from app.services import audit
from app.services.audit import Actor

log = logging.getLogger("corpus.meetings")

_inline = False
_lock = threading.Lock()
_stt_pool: ThreadPoolExecutor | None = None
_ai_pool: ThreadPoolExecutor | None = None
_volatile: dict[str, np.ndarray] = {}   # live audio that the policy says must not be stored


def set_inline(inline: bool) -> None:
    global _inline
    _inline = inline


def hold_audio(job_id: str, pcm: np.ndarray) -> None:
    """Keeps a live chunk in memory only until it is transcribed (organizations that do not keep audio)."""
    with _lock:
        _volatile[job_id] = pcm
    submit(job_id)


def submit(job_id: str, kind: str | None = None) -> None:
    global _stt_pool, _ai_pool
    if _inline:
        run(job_id)
        return
    with _lock:
        if kind == "analizar":
            _ai_pool = _ai_pool or ThreadPoolExecutor(max_workers=2, thread_name_prefix="meeting-ai")
            pool = _ai_pool
        else:
            _stt_pool = _stt_pool or ThreadPoolExecutor(max_workers=1, thread_name_prefix="meeting-stt")
            pool = _stt_pool
    pool.submit(run, job_id)


def recover_interrupted() -> int:
    db = get_sessionmaker()()
    try:
        res = db.execute(update(MeetingJob).where(MeetingJob.status.in_(("queued", "running")))
                         .values(status="interrupted", error_code="interrupted", finished_at=utcnow()))
        db.execute(update(Meeting).where(Meeting.capture_state == "capturing").values(capture_state="paused"))
        db.execute(update(Meeting).where(Meeting.ai_status.in_(("queued", "running")))
                   .values(ai_status="failed", ai_error="interrupted"))
        db.commit()
        for m in db.scalars(select(Meeting).where(Meeting.status == "procesando")):
            _settle_status(db, m)
        db.commit()
        return res.rowcount or 0
    finally:
        db.close()


def _settle_status(db, m: Meeting) -> None:
    """After a job ends: 'lista' when nothing else is pending and there is something to read."""
    db.flush()   # the finished job's own status must count (the session does not autoflush)
    pending = db.scalar(select(func.count()).where(MeetingJob.meeting_id == m.id,
                                                   MeetingJob.status.in_(("queued", "running")),
                                                   MeetingJob.kind != "analizar")) or 0
    if pending or m.capture_state in ("capturing", "paused"):
        return
    failed = db.scalar(select(func.count()).where(MeetingJob.meeting_id == m.id, MeetingJob.kind != "analizar",
                                                  MeetingJob.status.in_(("failed", "interrupted")))) or 0
    from app.services.meetings import segments  # noqa: PLC0415
    m.status = "lista" if segments(db, m) or not failed else "error"


def run(job_id: str) -> None:
    db = get_sessionmaker()()
    try:
        claimed = db.execute(update(MeetingJob).where(MeetingJob.id == job_id, MeetingJob.status == "queued")
                             .values(status="running", started_at=utcnow())).rowcount
        db.commit()
        if not claimed:
            return
        job = db.get(MeetingJob, job_id)
        m = db.get(Meeting, job.meeting_id)
        error: str | None = None
        try:
            if job.kind == "analizar":
                from app.meetings import analysis  # noqa: PLC0415
                analysis.run(db, job, m)
            else:
                _transcribe(db, job, m)
            job.status, job.progress = "done", 100
        except AppError as exc:     # expected: missing model, unreadable file, provider not configured...
            error = exc.code
        except Exception as exc:  # noqa: BLE001 - recorded as a code; the type only goes to the server log
            log.error("meeting job failed job=%s kind=%s type=%s", job_id, job.kind, type(exc).__name__)
            error = "internal_error"
        if error is not None:
            db.rollback()
            job, m = db.get(MeetingJob, job_id), db.get(Meeting, job.meeting_id)
            job.status, job.error_code = "failed", error
            if job.kind == "analizar" and m is not None:
                m.ai_status, m.ai_error = "failed", error
            if job.kind == "transcribir_archivo":
                # A partial transcript is not presented as the meeting's transcript; a retry starts clean.
                db.execute(delete(MeetingSegment).where(MeetingSegment.meeting_id == job.meeting_id,
                                                        MeetingSegment.source == "stt"))
        job.finished_at = utcnow()
        if m is not None and job.kind != "analizar":
            _settle_status(db, m)
        db.commit()
        audit.record("meetings.job", "success" if job.status == "done" else "failure",
                     Actor(actor_type="system", org_id=job.organization_id), resource_type="meeting",
                     resource_id=job.meeting_id, details={"kind": job.kind, "status": job.status,
                                                          "error": job.error_code})
    finally:
        with _lock:
            _volatile.pop(job_id, None)
        db.close()


def _transcribe(db, job: MeetingJob, m: Meeting) -> None:
    from app.services import meetings  # noqa: PLC0415 - services import this module

    f = db.get(MeetingFile, job.payload["file_id"])
    policy = meetings.policy_for(db, m.organization_id)
    max_seconds = policy.max_duration_minutes * 60
    if job.kind == "transcribir_fragmento":
        with _lock:
            pcm = _volatile.get(job.id)
        if pcm is None:
            if not job.payload.get("kept"):
                raise stt.SttError(410, "audio_not_kept", "El audio no se conservó y no puede procesarse de nuevo.")
            from app.core.crypto import decrypt_bytes  # noqa: PLC0415
            seq = job.payload["seq"]
            data = decrypt_bytes(meetings._storage_path(f.organization_id, f.storage_key, seq).read_bytes(),
                                 meetings._file_aad(f, seq))
            pcm = stt.pcm_from_wav(data, max_seconds=60)
        offset, source = int(job.payload["offset_ms"]), "captura"
    else:
        pcm = stt.decode_media(meetings.read_file(f), max_seconds)
        f.duration_ms = stt.duration_ms(pcm)
        m.duration_seconds = f.duration_ms // 1000
        offset, source = 0, "stt"
        db.commit()

    batch: list[stt.Piece] = []

    def on_piece(piece: stt.Piece, progress: int) -> None:
        batch.append(piece)
        if len(batch) >= 5:   # make progress visible while a long file is processed
            meetings.add_segments(db, m, batch, offset, source)
            batch.clear()
            job.progress = progress
            db.commit()

    stt.transcribe(pcm, m.language, on_piece)
    if batch:
        meetings.add_segments(db, m, batch, offset, source)
    if job.kind == "transcribir_archivo" and not policy.keep_recordings:
        meetings._erase_file(f, "politica_sin_conservacion")
    db.commit()
