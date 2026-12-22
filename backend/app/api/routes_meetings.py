"""Meetings (phase 6). Organization, access role and consent are decided by the backend from the
session; nothing in a request can widen them."""

from __future__ import annotations

from datetime import date
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import Response, StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, require
from app.core.config import get_settings
from app.core.errors import AppError
from app.db.session import get_db
from app.meetings import analysis, jobs, reports, stt
from app.meetings import chat as meeting_chat
from app.models import Meeting, MeetingItem, MeetingSegment, Membership, User
from app.schemas.common import Message
from app.schemas.meetings import (AccessOut, ActivityOut, AskIn, CaptureIn, CommitmentOut, CompareBlock, CompareOut,
                                  ConsentIn, ConsentOut, DocumentLinkIn, DocumentLinkOut, FileOut, ItemIn, ItemOut,
                                  ItemUpdateIn, JobOut, MeetingDetail, MeetingIn, MeetingOut, MeetingUpdateIn,
                                  PanelOut, ParticipantIn, ParticipantOut, PolicyIn, PolicyOut, RecurringOut,
                                  ReportIn, ReportOut, ReviewIn, SearchHit, SectionOut, SectionsIn, SegmentEditIn,
                                  SegmentOut, ShareIn, SpeakerRenameIn, StatusOut)
from app.services import chat, meetings
from app.services.meetings import ItemInput

router = APIRouter(prefix="/api/meetings", tags=["meetings"])
admin = APIRouter(prefix="/api/admin/meetings", tags=["admin"])

USE = require("meetings:use")


# ---------------------------------------------------------------- output helpers

def _names(db: Session, ids: set[str]) -> dict[str, str]:
    ids = {i for i in ids if i}
    return dict(db.execute(select(User.id, User.full_name).where(User.id.in_(ids))).all()) if ids else {}


def _meeting_out(db: Session, ctx: AuthContext, items: list[Meeting]) -> list[MeetingOut]:
    names = _names(db, {m.owner_id for m in items})
    out = []
    for m in items:
        role = meetings.role_in(db, ctx.actor_ctx(), m) or "viewer"
        out.append(MeetingOut(
            id=m.id, title=meetings.title_of(m), series=m.series, modality=m.modality, platform=m.platform,
            status=m.status, classification=m.classification, language=m.language, scheduled_at=m.scheduled_at,
            started_at=m.started_at, ended_at=m.ended_at, duration_seconds=m.duration_seconds,
            capture_state=m.capture_state, ai_status=m.ai_status, ai_error=m.ai_error, owner_id=m.owner_id,
            owner_name=names.get(m.owner_id), role=role, created_at=m.created_at))
    return out


def _item_out(db: Session, m: Meeting, items: list[MeetingItem]) -> list[ItemOut]:
    ids = {i for it in items for i in it.evidence}
    starts = dict(db.execute(select(MeetingSegment.id, MeetingSegment.start_ms)
                             .where(MeetingSegment.id.in_(ids))).all()) if ids else {}
    today = date.today()
    return [ItemOut(
        id=it.id, kind=it.kind, text=meetings.dec(m, "item", it.text_enc) or "",
        detail=meetings.dec(m, "item-detail", it.detail_enc), decision_state=it.decision_state, origin=it.origin,
        review=it.review, evidence=it.evidence, evidence_quote=meetings.dec(m, "evidence", it.evidence_enc),
        evidence_start_ms=[starts[i] for i in it.evidence if i in starts],
        responsible_user_id=it.responsible_user_id, responsible=meetings.dec(m, "responsible", it.responsible_enc),
        due_date=it.due_date, status=it.status,
        overdue=bool(it.due_date and it.due_date < today and it.status in ("pendiente", "en_curso")),
        created_at=it.created_at) for it in items]


def _commitments_out(db: Session, ctx: AuthContext, rows) -> list[CommitmentOut]:
    out = []
    actor = ctx.actor_ctx()
    for it, m in rows:
        base = _item_out(db, m, [it])[0]
        role = meetings.role_in(db, actor, m)
        out.append(CommitmentOut(**base.model_dump(), meeting_id=m.id, meeting_title=meetings.title_of(m),
                                 meeting_date=meetings.reference_date(m),
                                 can_edit=role in ("owner", "editor") or it.responsible_user_id == ctx.user.id))
    return out


def _report_out(db: Session, rows) -> list[ReportOut]:
    names = _names(db, {r.created_by for r, _ in rows})
    return [ReportOut(id=r.id, template=r.template, template_title=reports.TEMPLATES[r.template][0],
                      created_by_name=names.get(r.created_by), created_at=r.created_at, meeting_id=r.meeting_id,
                      meeting_title=meetings.title_of(m) if m is not None else None) for r, m in rows]


def _job_out(j) -> JobOut:
    return JobOut(id=j.id, kind=j.kind, status=j.status, progress=j.progress, error_code=j.error_code,
                  created_at=j.created_at, finished_at=j.finished_at)


def _detail(db: Session, ctx: AuthContext, m: Meeting) -> MeetingDetail:
    actor = ctx.actor_ctx()
    base = _meeting_out(db, ctx, [m])[0]
    cons = meetings.consents(db, m)
    names = _names(db, {c.declared_by for c in cons})
    prev = meetings.previous_in_series(db, actor, m)
    return MeetingDetail(
        **base.model_dump(),
        sections={k: SectionOut(text=v["text"], source=v.get("source", "manual"))
                  for k, v in meetings.sections_of(m).items()},
        participants=[ParticipantOut(id=p.id, name=meetings.dec(m, "participant", p.name_enc) or "",
                                     speaker=meetings.dec(m, "participant", p.speaker_enc), user_id=p.user_id,
                                     source=p.source) for p in meetings.participants(db, m)],
        consents=[ConsentOut(id=c.id, scopes=c.scopes, method=c.method, notice_version=c.notice_version,
                             declared_by_name=names.get(c.declared_by), declared_at=c.declared_at,
                             note=meetings.dec(m, "consent", c.note_enc)) for c in cons],
        consented_scopes=sorted(meetings.consented_scopes(db, m)),
        files=[FileOut(id=f.id, kind=f.kind, name=meetings.dec(m, "file", f.name_enc) or "", file_type=f.file_type,
                       size_bytes=f.size_bytes, duration_ms=f.duration_ms, created_at=f.created_at,
                       purged_at=f.purged_at, purge_reason=f.purge_reason, chunk_count=len(f.chunks or []))
               for f in meetings.files(db, m)],
        jobs=[_job_out(j) for j in meetings.jobs_of(db, m)],
        access=[AccessOut(user_id=a.user_id, full_name=u.full_name, email=u.email, role=a.role)
                for a, u in meetings.list_access(db, m)] if base.role == "owner" else [],
        documents=[DocumentLinkOut(id=d.id, title=d.title)
                   for d in meetings.linked_documents(db, actor, ctx.membership.department_id, m)],
        segment_count=db.scalar(select(func.count()).where(MeetingSegment.meeting_id == m.id)) or 0,
        transcript_purged_at=m.transcript_purged_at,
        keep_recordings=meetings.policy_for(db, m.organization_id).keep_recordings,
        previous_meeting_id=prev.id if prev else None)


def _get(db: Session, ctx: AuthContext, meeting_id: str, need: str = "viewer") -> Meeting:
    return meetings.get_meeting(db, ctx.actor_ctx(), meeting_id, need)[0]


async def _read(upload: UploadFile, limit: int, label: str) -> bytes:
    data = await upload.read(limit + 1)
    if len(data) > limit:
        raise AppError(413, "payload_too_large", f"El archivo supera el tamaño máximo de {label}.")
    return data


def _attachment(name: str) -> str:
    fallback = "".join(ch if ch.isascii() and (ch.isalnum() or ch in "._-") else "_" for ch in name)
    return f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(name)}"


# ---------------------------------------------------------------- module-level

@router.get("/status", response_model=StatusOut)
def status(ctx: AuthContext = Depends(USE), db: Session = Depends(get_db)):
    engine = stt.get_engine()
    policy = meetings.policy_for(db, ctx.org.id)
    ai = chat.ai_settings(db, ctx.org.id)
    db.commit()
    return StatusOut(stt_engine=engine.name, stt_model=engine.model, stt_installed=engine.available(),
                     ai_enabled=ai.enabled, ai_allowed_for_meetings=ai.enabled and policy.allow_ai_analysis,
                     keep_recordings=policy.keep_recordings, max_duration_minutes=policy.max_duration_minutes,
                     notice_version=meetings.NOTICE_VERSION)


@router.get("/panel", response_model=PanelOut)
def panel(ctx: AuthContext = Depends(USE), db: Session = Depends(get_db)):
    p = meetings.panel(db, ctx.actor_ctx())
    processing = []
    for j in p["processing"]:
        m = p["processing_meetings"].get(j.meeting_id)
        processing.append({"job": _job_out(j).model_dump(mode="json"), "meeting_id": j.meeting_id,
                           "meeting_title": meetings.title_of(m) if m else ""})
    return PanelOut(upcoming=_meeting_out(db, ctx, p["upcoming"]), recent=_meeting_out(db, ctx, p["recent"]),
                    processing=processing, to_confirm=p["to_confirm"],
                    due_soon=_commitments_out(db, ctx, p["due_soon"]), reports=_report_out(db, p["reports"]))


@router.get("", response_model=list[MeetingOut])
def list_meetings(ctx: AuthContext = Depends(USE), db: Session = Depends(get_db)):
    rows = db.scalars(meetings.visible_query(ctx.actor_ctx()).order_by(Meeting.created_at.desc()).limit(500))
    return _meeting_out(db, ctx, list(rows))


@router.post("", response_model=MeetingOut, status_code=201)
def create(body: MeetingIn, ctx: AuthContext = Depends(USE), db: Session = Depends(get_db)):
    m = meetings.create(db, ctx.actor_ctx(), title=body.title, modality=body.modality, platform=body.platform,
                        series=body.series, classification=body.classification, language=body.language,
                        scheduled_at=body.scheduled_at.replace(tzinfo=None) if body.scheduled_at else None)
    return _meeting_out(db, ctx, [m])[0]


@router.get("/people")
def people(ctx: AuthContext = Depends(USE), db: Session = Depends(get_db)):
    """Names of active colleagues, to share a meeting or name someone responsible. No other data."""
    rows = db.execute(select(User.id, User.full_name).join(Membership, Membership.user_id == User.id)
                      .where(Membership.organization_id == ctx.org.id, Membership.status == "active",
                             User.is_active.is_(True)).order_by(User.full_name)).all()
    return [{"id": i, "full_name": n} for i, n in rows]


@router.get("/commitments", response_model=list[CommitmentOut])
def commitments(status: str | None = Query(default=None, pattern="^(abierto|vencido|pendiente|en_curso|completado|cancelado)$"),
                mine: bool = False, proposals: bool = False, ctx: AuthContext = Depends(USE),
                db: Session = Depends(get_db)):
    rows = meetings.commitments(db, ctx.actor_ctx(), status=status, mine=mine, include_proposals=proposals)
    return _commitments_out(db, ctx, rows)


@router.get("/recurring", response_model=list[RecurringOut])
def recurring(ctx: AuthContext = Depends(USE), db: Session = Depends(get_db)):
    return [RecurringOut(**g) for g in meetings.recurring_commitments(db, ctx.actor_ctx())]


@router.get("/search", response_model=list[SearchHit])
def search(q: str = Query(min_length=2, max_length=200), ctx: AuthContext = Depends(USE),
           db: Session = Depends(get_db)):
    return [SearchHit(**h) for h in meetings.search(db, ctx.actor_ctx(), q)]


@router.get("/reports", response_model=list[ReportOut])
def all_reports(ctx: AuthContext = Depends(USE), db: Session = Depends(get_db)):
    from app.models import MeetingReport  # noqa: PLC0415
    ids = meetings.visible_query(ctx.actor_ctx()).with_only_columns(Meeting.id)
    rows = db.execute(select(MeetingReport, Meeting).join(Meeting, Meeting.id == MeetingReport.meeting_id)
                      .where(MeetingReport.meeting_id.in_(ids)).order_by(MeetingReport.created_at.desc())
                      .limit(300)).all()
    return _report_out(db, rows)


# ---------------------------------------------------------------- one meeting

@router.get("/{meeting_id}", response_model=MeetingDetail)
def detail(meeting_id: str, ctx: AuthContext = Depends(USE), db: Session = Depends(get_db)):
    return _detail(db, ctx, _get(db, ctx, meeting_id))


@router.patch("/{meeting_id}", response_model=MeetingDetail)
def update(meeting_id: str, body: MeetingUpdateIn, ctx: AuthContext = Depends(USE), db: Session = Depends(get_db)):
    changes = body.model_dump(exclude_unset=True)
    if changes.get("scheduled_at"):
        changes["scheduled_at"] = changes["scheduled_at"].replace(tzinfo=None)
    return _detail(db, ctx, meetings.update(db, ctx.actor_ctx(), meeting_id, changes))


@router.delete("/{meeting_id}", response_model=Message)
def remove(meeting_id: str, ctx: AuthContext = Depends(USE), db: Session = Depends(get_db)):
    meetings.remove(db, ctx.actor_ctx(), meeting_id)
    return Message()


@router.post("/{meeting_id}/consents", response_model=MeetingDetail)
def consent(meeting_id: str, body: ConsentIn, ctx: AuthContext = Depends(USE), db: Session = Depends(get_db)):
    meetings.declare_consent(db, ctx.actor_ctx(), meeting_id, scopes=list(body.scopes), method=body.method,
                             note=body.note)
    return _detail(db, ctx, _get(db, ctx, meeting_id))


@router.post("/{meeting_id}/participants", response_model=MeetingDetail)
def add_participant(meeting_id: str, body: ParticipantIn, ctx: AuthContext = Depends(USE),
                    db: Session = Depends(get_db)):
    meetings.add_participant(db, ctx.actor_ctx(), meeting_id, name=body.name, user_id=body.user_id,
                             speaker=body.speaker)
    return _detail(db, ctx, _get(db, ctx, meeting_id))


@router.patch("/{meeting_id}/participants/{participant_id}", response_model=MeetingDetail)
def update_participant(meeting_id: str, participant_id: int, body: ParticipantIn, ctx: AuthContext = Depends(USE),
                       db: Session = Depends(get_db)):
    meetings.update_participant(db, ctx.actor_ctx(), meeting_id, participant_id, name=body.name,
                                user_id=body.user_id, speaker=body.speaker,
                                set_user="user_id" in body.model_fields_set)
    return _detail(db, ctx, _get(db, ctx, meeting_id))


@router.delete("/{meeting_id}/participants/{participant_id}", response_model=MeetingDetail)
def remove_participant(meeting_id: str, participant_id: int, ctx: AuthContext = Depends(USE),
                       db: Session = Depends(get_db)):
    meetings.remove_participant(db, ctx.actor_ctx(), meeting_id, participant_id)
    return _detail(db, ctx, _get(db, ctx, meeting_id))


@router.post("/{meeting_id}/access", response_model=MeetingDetail)
def share(meeting_id: str, body: ShareIn, ctx: AuthContext = Depends(USE), db: Session = Depends(get_db)):
    meetings.share(db, ctx.actor_ctx(), meeting_id, body.user_id, body.role)
    return _detail(db, ctx, _get(db, ctx, meeting_id))


@router.delete("/{meeting_id}/access/{user_id}", response_model=MeetingDetail)
def unshare(meeting_id: str, user_id: str, ctx: AuthContext = Depends(USE), db: Session = Depends(get_db)):
    meetings.unshare(db, ctx.actor_ctx(), meeting_id, user_id)
    return _detail(db, ctx, _get(db, ctx, meeting_id))


@router.post("/{meeting_id}/documents", response_model=MeetingDetail)
def link_document(meeting_id: str, body: DocumentLinkIn, ctx: AuthContext = Depends(USE),
                  db: Session = Depends(get_db)):
    meetings.link_document(db, ctx.actor_ctx(), ctx.membership.department_id, meeting_id, body.document_id)
    return _detail(db, ctx, _get(db, ctx, meeting_id))


@router.delete("/{meeting_id}/documents/{document_id}", response_model=MeetingDetail)
def unlink_document(meeting_id: str, document_id: str, ctx: AuthContext = Depends(USE),
                    db: Session = Depends(get_db)):
    meetings.unlink_document(db, ctx.actor_ctx(), meeting_id, document_id)
    return _detail(db, ctx, _get(db, ctx, meeting_id))


# ---------------------------------------------------------------- files and capture

@router.post("/{meeting_id}/files", response_model=MeetingDetail, status_code=201)
async def upload(meeting_id: str, file: UploadFile = File(...), ctx: AuthContext = Depends(USE),
                 db: Session = Depends(get_db)):
    data = await _read(file, get_settings().max_media_bytes, "250 MB")
    _, job = meetings.upload_media(db, ctx.actor_ctx(), meeting_id, file.filename or "grabacion", data)
    jobs.submit(job.id)
    db.commit()       # new snapshot: the job may already have run in another session (inline mode)
    db.expire_all()
    return _detail(db, ctx, _get(db, ctx, meeting_id))


@router.post("/{meeting_id}/transcript", response_model=MeetingDetail, status_code=201)
async def import_transcript(meeting_id: str, file: UploadFile = File(...), ctx: AuthContext = Depends(USE),
                            db: Session = Depends(get_db)):
    data = await _read(file, get_settings().max_transcript_bytes, "5 MB")
    meetings.import_transcript(db, ctx.actor_ctx(), meeting_id, file.filename or "transcripcion.txt", data)
    return _detail(db, ctx, _get(db, ctx, meeting_id))


@router.post("/{meeting_id}/retry", response_model=MeetingDetail)
def retry(meeting_id: str, ctx: AuthContext = Depends(USE), db: Session = Depends(get_db)):
    job = meetings.retry_transcription(db, ctx.actor_ctx(), meeting_id)
    jobs.submit(job.id)
    db.commit()       # new snapshot: the job may already have run in another session (inline mode)
    db.expire_all()
    return _detail(db, ctx, _get(db, ctx, meeting_id))


@router.get("/{meeting_id}/files/{file_id}")
def get_file(meeting_id: str, file_id: str, download: bool = False, ctx: AuthContext = Depends(USE),
             db: Session = Depends(get_db)):
    f, data, name = meetings.file_for_playback(db, ctx.actor_ctx(), meeting_id, file_id,
                                               "download" if download else "play")
    media = "text/plain; charset=utf-8" if f.kind == "transcripcion" and f.file_type != "docx" else \
        meetings.MEDIA_TYPES.get(f.file_type, "application/octet-stream")
    if f.kind == "transcripcion" and f.file_type == "docx":
        media = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    headers = {"Cache-Control": "no-store"}
    if download or f.kind == "transcripcion":
        headers["Content-Disposition"] = _attachment(name)
    return Response(content=data, media_type=media, headers=headers)


@router.post("/{meeting_id}/capture", response_model=MeetingDetail)
def capture(meeting_id: str, body: CaptureIn, ctx: AuthContext = Depends(USE), db: Session = Depends(get_db)):
    if body.action == "start":
        meetings.capture_start(db, ctx.actor_ctx(), meeting_id)
    else:
        meetings.capture_control(db, ctx.actor_ctx(), meeting_id, body.action)
    return _detail(db, ctx, _get(db, ctx, meeting_id))


@router.post("/{meeting_id}/capture/chunks", response_model=Message, status_code=202)
async def capture_chunk(meeting_id: str, seq: int = Form(ge=0, le=100_000), file: UploadFile = File(...),
                        ctx: AuthContext = Depends(USE), db: Session = Depends(get_db)):
    data = await _read(file, get_settings().max_capture_chunk_bytes, "2 MB")
    job = meetings.capture_chunk(db, ctx.actor_ctx(), meeting_id, seq, data)
    if job is not None and job.payload.get("kept"):
        jobs.submit(job.id)
    return Message(message="recibido" if job else "duplicado")


# ---------------------------------------------------------------- transcript

@router.get("/{meeting_id}/segments", response_model=list[SegmentOut])
def segments(meeting_id: str, ctx: AuthContext = Depends(USE), db: Session = Depends(get_db)):
    m = _get(db, ctx, meeting_id)
    return [SegmentOut(id=s.id, seq=s.seq, start_ms=s.start_ms, end_ms=s.end_ms, speaker=meetings.segment_speaker(m, s),
                       text=meetings.segment_text(m, s), original=meetings.dec(m, "segment-original", s.original_enc),
                       source=s.source, edited=s.edited_at is not None) for s in meetings.segments(db, m)]


@router.patch("/{meeting_id}/segments/{segment_id}", response_model=Message)
def edit_segment(meeting_id: str, segment_id: int, body: SegmentEditIn, ctx: AuthContext = Depends(USE),
                 db: Session = Depends(get_db)):
    meetings.edit_segment(db, ctx.actor_ctx(), meeting_id, segment_id, text=body.text, speaker=body.speaker)
    return Message()


@router.post("/{meeting_id}/speakers", response_model=Message)
def rename_speaker(meeting_id: str, body: SpeakerRenameIn, ctx: AuthContext = Depends(USE),
                   db: Session = Depends(get_db)):
    n = meetings.rename_speaker(db, ctx.actor_ctx(), meeting_id, body.old, body.new)
    return Message(message=f"{n} fragmento(s) actualizados")


# ---------------------------------------------------------------- items and sections

@router.get("/{meeting_id}/items", response_model=list[ItemOut])
def items(meeting_id: str, ctx: AuthContext = Depends(USE), db: Session = Depends(get_db)):
    m = _get(db, ctx, meeting_id)
    return _item_out(db, m, meetings.items(db, m))


@router.post("/{meeting_id}/items", response_model=ItemOut, status_code=201)
def create_item(meeting_id: str, body: ItemIn, ctx: AuthContext = Depends(USE), db: Session = Depends(get_db)):
    fields = frozenset(body.model_fields_set)
    it = meetings.create_item(db, ctx.actor_ctx(), meeting_id, ItemInput(**body.model_dump(), fields=fields))
    return _item_out(db, _get(db, ctx, meeting_id), [it])[0]


@router.patch("/{meeting_id}/items/{item_id}", response_model=ItemOut)
def update_item(meeting_id: str, item_id: str, body: ItemUpdateIn, ctx: AuthContext = Depends(USE),
                db: Session = Depends(get_db)):
    data = ItemInput(**body.model_dump(), fields=frozenset(body.model_fields_set))
    it = meetings.update_item(db, ctx.actor_ctx(), meeting_id, item_id, data)
    return _item_out(db, _get(db, ctx, meeting_id), [it])[0]


@router.post("/{meeting_id}/items/{item_id}/review", response_model=ItemOut)
def review_item(meeting_id: str, item_id: str, body: ReviewIn, ctx: AuthContext = Depends(USE),
                db: Session = Depends(get_db)):
    it = meetings.review_item(db, ctx.actor_ctx(), meeting_id, item_id, body.decision)
    return _item_out(db, _get(db, ctx, meeting_id), [it])[0]


@router.delete("/{meeting_id}/items/{item_id}", response_model=Message)
def delete_item(meeting_id: str, item_id: str, ctx: AuthContext = Depends(USE), db: Session = Depends(get_db)):
    meetings.delete_item(db, ctx.actor_ctx(), meeting_id, item_id)
    return Message()


@router.put("/{meeting_id}/sections", response_model=MeetingDetail)
def sections(meeting_id: str, body: SectionsIn, ctx: AuthContext = Depends(USE), db: Session = Depends(get_db)):
    meetings.update_sections(db, ctx.actor_ctx(), meeting_id, body.model_dump(exclude_unset=True))
    return _detail(db, ctx, _get(db, ctx, meeting_id))


@router.post("/{meeting_id}/analysis", response_model=MeetingDetail, status_code=202)
def analyze(meeting_id: str, ctx: AuthContext = Depends(USE), db: Session = Depends(get_db)):
    analysis.request(db, ctx.actor_ctx(), meeting_id)
    db.commit()       # new snapshot: the analysis may already have run in another session (inline mode)
    db.expire_all()
    return _detail(db, ctx, _get(db, ctx, meeting_id))


@router.get("/{meeting_id}/compare", response_model=CompareOut)
def compare(meeting_id: str, other: str | None = Query(default=None, max_length=36), ctx: AuthContext = Depends(USE),
            db: Session = Depends(get_db)):
    c = meetings.compare(db, ctx.actor_ctx(), meeting_id, other)
    o = c["other"]
    if o is None:
        return CompareOut(other_id=None, other_title=None, other_date=None)
    return CompareOut(other_id=o.id, other_title=meetings.title_of(o), other_date=meetings.reference_date(o),
                      topics=CompareBlock(**c["tema"]), decisions=CompareBlock(**c["decision"]),
                      risks=CompareBlock(**c["riesgo"]),
                      open_commitments=[{**x, "due_date": x["due_date"].isoformat() if x["due_date"] else None}
                                        for x in c["open_commitments"]])


# ---------------------------------------------------------------- reports

@router.get("/{meeting_id}/reports", response_model=list[ReportOut])
def meeting_reports(meeting_id: str, ctx: AuthContext = Depends(USE), db: Session = Depends(get_db)):
    m = _get(db, ctx, meeting_id)
    return _report_out(db, [(r, m) for r in reports.reports_of(db, m)])


@router.post("/{meeting_id}/reports", response_model=ReportOut, status_code=201)
def generate_report(meeting_id: str, body: ReportIn, ctx: AuthContext = Depends(USE), db: Session = Depends(get_db)):
    r = reports.generate(db, ctx.actor_ctx(), meeting_id, body.template)
    return _report_out(db, [(r, _get(db, ctx, meeting_id))])[0]


@router.get("/{meeting_id}/reports/{report_id}/export")
def export_report(meeting_id: str, report_id: str, format: str = Query(pattern="^(pdf|docx|xlsx)$"),  # noqa: A002
                  ctx: AuthContext = Depends(USE), db: Session = Depends(get_db)):
    data, media, name = reports.export(db, ctx.actor_ctx(), meeting_id, report_id, format)
    return Response(content=data, media_type=media,
                    headers={"Content-Disposition": _attachment(name), "Cache-Control": "no-store"})


@router.delete("/{meeting_id}/reports/{report_id}", response_model=Message)
def delete_report(meeting_id: str, report_id: str, ctx: AuthContext = Depends(USE), db: Session = Depends(get_db)):
    reports.delete_report(db, ctx.actor_ctx(), meeting_id, report_id)
    return Message()


# ---------------------------------------------------------------- contextual chat

@router.get("/{meeting_id}/chat")
def chat_history(meeting_id: str, ctx: AuthContext = Depends(USE), db: Session = Depends(get_db)):
    return {"messages": meeting_chat.history(db, ctx.actor_ctx(), meeting_id)}


@router.post("/{meeting_id}/chat")
def ask(meeting_id: str, body: AskIn, ctx: AuthContext = Depends(require("meetings:use", "ai:use")),
        db: Session = Depends(get_db)):
    turn = meeting_chat.prepare(db, ctx.actor_ctx(), ctx.membership.department_id, ctx.org.name, meeting_id,
                                body.content)
    return StreamingResponse(chat.run_turn(turn), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@router.delete("/{meeting_id}/chat", response_model=Message)
def clear_chat(meeting_id: str, ctx: AuthContext = Depends(USE), db: Session = Depends(get_db)):
    meeting_chat.clear(db, ctx.actor_ctx(), meeting_id)
    return Message()


# ---------------------------------------------------------------- administration (metadata only)

def _policy_out(p) -> PolicyOut:
    return PolicyOut(keep_recordings=p.keep_recordings, recording_days=p.recording_days,
                     transcript_days=p.transcript_days, report_days=p.report_days,
                     action_item_days=p.action_item_days, derived_days=p.derived_days,
                     allow_ai_analysis=p.allow_ai_analysis, max_duration_minutes=p.max_duration_minutes,
                     template=p.template)


@admin.get("/policy", response_model=PolicyOut)
def get_policy(ctx: AuthContext = Depends(require("meetings:manage")), db: Session = Depends(get_db)):
    p = meetings.policy_for(db, ctx.org.id)
    db.commit()
    return _policy_out(p)


@admin.patch("/policy", response_model=PolicyOut)
def patch_policy(body: PolicyIn, ctx: AuthContext = Depends(require("meetings:manage")),
                 db: Session = Depends(get_db)):
    return _policy_out(meetings.update_policy(db, ctx.actor_ctx(), body.model_dump(exclude_unset=True)))


@admin.get("/activity", response_model=list[ActivityOut])
def activity(ctx: AuthContext = Depends(require("meetings:manage")), db: Session = Depends(get_db)):
    return [ActivityOut(id=m.id, owner_name=owner, modality=m.modality, status=m.status,
                        classification=m.classification, created_at=m.created_at,
                        duration_seconds=m.duration_seconds, segments=nseg, files=nfiles)
            for m, owner, nseg, nfiles in meetings.org_activity(db, ctx.actor_ctx())]


@admin.delete("/{meeting_id}", response_model=Message)
def admin_delete(meeting_id: str, ctx: AuthContext = Depends(require("meetings:manage")),
                 db: Session = Depends(get_db)):
    """Controlled deletion by an administrator (e.g. a retention or legal request), without seeing content."""
    meetings.remove(db, ctx.actor_ctx(), meeting_id)
    return Message()
