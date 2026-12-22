"""Meeting Intelligence (phase 6): MeetingManager, privacy, files, live capture, transcript and items.

Rules enforced here (never in the browser):
- Access: owner, or a user the owner added (editor / viewer). Anyone else gets 404, administrators
  included; ``meetings:manage`` only sees metadata and applies retention.
- Consent first: recording or transcribing needs a consent declaration covering it; AI analysis
  needs one that covers "analisis_ia" (and the organization's AI authorization).
- Originals (audio, video, imported transcripts) are stored encrypted and never modified; a
  corrected transcript segment keeps its first version.
- Every read of a recording, export and change is audited without content.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import Select, delete, func, or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.crypto import decrypt_bytes, decrypt_field, encrypt_bytes, encrypt_field
from app.core.errors import AppError, forbidden, not_found
from app.core.security import utcnow
from app.meetings import stt, transcripts
from app.models import (Department, Document, Meeting, MeetingAccess, MeetingConsent, MeetingDocument, MeetingFile,
                        MeetingItem, MeetingJob, MeetingParticipant, MeetingPolicy, MeetingReport, MeetingSegment,
                        Membership, User)
from app.models.meetings import CONSENT_SCOPES
from app.services import audit, documents
from app.services.audit import Actor
from app.services.organizations import ActorCtx

NOTICE_VERSION = "2026-12"
SECTIONS = ("objective", "summary", "development", "conclusions", "next_steps")
ROLE_RANK = {"viewer": 1, "editor": 2, "owner": 3}
DEFAULT_TEMPLATE = {"header": "", "footer": "", "accent": "#d9480f"}
MEDIA_TYPES = {"wav": "audio/wav", "mp3": "audio/mpeg", "m4a": "audio/mp4", "ogg": "audio/ogg", "flac": "audio/flac",
               "webm": "video/webm", "mp4": "video/mp4", "mov": "video/quicktime", "mkv": "video/x-matroska"}
VIDEO = ("mp4", "mov", "webm", "mkv")
ACTIVE_JOBS = ("queued", "running")


class MeetingError(AppError):
    pass


def _conflict(code: str, message: str) -> MeetingError:
    return MeetingError(409, code, message)


# ---------------------------------------------------------------- encryption helpers

def aad(meeting: Meeting | str, org_id: str | None, purpose: str) -> str:
    mid = meeting if isinstance(meeting, str) else meeting.id
    org = org_id if org_id is not None else meeting.organization_id  # type: ignore[union-attr]
    return f"meeting:{org}:{mid}:{purpose}"


def enc(m: Meeting, purpose: str, value: str) -> str:
    return encrypt_field(value, aad(m, None, purpose))


def dec(m: Meeting, purpose: str, stored: str | None) -> str | None:
    return None if stored is None else decrypt_field(stored, aad(m, None, purpose))


def title_of(m: Meeting) -> str:
    return dec(m, "title", m.title_enc) or ""


def sections_of(m: Meeting) -> dict[str, dict[str, str]]:
    raw = dec(m, "sections", m.sections_enc)
    return json.loads(raw) if raw else {}


def set_sections(m: Meeting, sections: dict[str, dict[str, str]]) -> None:
    clean = {k: v for k, v in sections.items() if k in SECTIONS and v.get("text")}
    m.sections_enc = enc(m, "sections", json.dumps(clean, ensure_ascii=False)) if clean else None


def segment_text(m: Meeting, s: MeetingSegment) -> str:
    return dec(m, "segment", s.text_enc) or ""


def segment_speaker(m: Meeting, s: MeetingSegment) -> str:
    return dec(m, "speaker", s.speaker_enc) or stt.UNKNOWN_SPEAKER


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return " ".join(re.sub(r"[^\w\s]", " ", text).split())


# ---------------------------------------------------------------- policy

def policy_for(db: Session, org_id: str) -> MeetingPolicy:
    row = db.get(MeetingPolicy, org_id)
    if row is None:
        row = MeetingPolicy(organization_id=org_id, template=dict(DEFAULT_TEMPLATE))
        db.add(row)
        db.flush()
    return row


POLICY_LIMITS = {"recording_days": (1, 3650), "transcript_days": (1, 3650), "report_days": (1, 3650),
                 "action_item_days": (1, 3650), "derived_days": (1, 3650), "max_duration_minutes": (5, 600)}


def update_policy(db: Session, ctx: ActorCtx, changes: dict[str, Any]) -> MeetingPolicy:
    row = policy_for(db, ctx.org_id)
    applied: dict[str, Any] = {}
    for key, value in changes.items():
        if key in POLICY_LIMITS:
            lo, hi = POLICY_LIMITS[key]
            if not lo <= int(value) <= hi:
                raise MeetingError(400, "invalid_policy", f"Valor fuera de rango para {key}.")
            setattr(row, key, int(value))
        elif key in ("keep_recordings", "allow_ai_analysis"):
            setattr(row, key, bool(value))
        elif key == "template":
            accent = str(value.get("accent") or DEFAULT_TEMPLATE["accent"])
            if not re.fullmatch(r"#[0-9a-fA-F]{6}", accent):
                raise MeetingError(400, "invalid_policy", "El color debe tener el formato #rrggbb.")
            row.template = {"header": str(value.get("header") or "")[:120],
                            "footer": str(value.get("footer") or "")[:200], "accent": accent.lower()}
        else:
            continue
        applied[key] = value if key != "template" else "actualizada"
    row.updated_by = ctx.user_id
    db.commit()
    audit.record("meetings.policy", "success", ctx.actor(), resource_type="organization", resource_id=ctx.org_id,
                 details=applied)
    return row


# ---------------------------------------------------------------- access

def visible_query(ctx: ActorCtx) -> Select:
    shared = select(MeetingAccess.meeting_id).where(MeetingAccess.user_id == ctx.user_id,
                                                    MeetingAccess.organization_id == ctx.org_id)
    return select(Meeting).where(Meeting.organization_id == ctx.org_id,
                                 or_(Meeting.owner_id == ctx.user_id, Meeting.id.in_(shared)))


def role_in(db: Session, ctx: ActorCtx, m: Meeting) -> str | None:
    if m.organization_id != ctx.org_id:
        return None
    if m.owner_id == ctx.user_id:
        return "owner"
    return db.scalar(select(MeetingAccess.role).where(MeetingAccess.meeting_id == m.id,
                                                      MeetingAccess.user_id == ctx.user_id))


def get_meeting(db: Session, ctx: ActorCtx, meeting_id: str, need: str = "viewer") -> tuple[Meeting, str]:
    m = db.scalar(select(Meeting).where(Meeting.id == meeting_id, Meeting.organization_id == ctx.org_id))
    role = role_in(db, ctx, m) if m is not None else None
    if m is None or role is None:
        raise not_found("Reunión")
    if ROLE_RANK[role] < ROLE_RANK[need]:
        audit.record("meetings.access", "denied", ctx.actor(), resource_type="meeting", resource_id=m.id,
                     details={"needed": need, "role": role})
        raise forbidden("Su acceso a esta reunión no permite esta acción.")
    return m, role


def _user_in_org(db: Session, org_id: str, user_id: str) -> User:
    user = db.scalar(select(User).join(Membership, Membership.user_id == User.id)
                     .where(User.id == user_id, Membership.organization_id == org_id,
                            Membership.status == "active", User.is_active.is_(True)))
    if user is None:
        raise MeetingError(400, "invalid_user", "La persona no pertenece a su organización.")
    return user


def list_access(db: Session, m: Meeting) -> list[tuple[MeetingAccess, User]]:
    return list(db.execute(select(MeetingAccess, User).join(User, User.id == MeetingAccess.user_id)
                           .where(MeetingAccess.meeting_id == m.id).order_by(User.full_name)).all())


def share(db: Session, ctx: ActorCtx, meeting_id: str, user_id: str, role: str) -> None:
    m, _ = get_meeting(db, ctx, meeting_id, "owner")
    if user_id == m.owner_id:
        raise MeetingError(400, "invalid_user", "La persona responsable ya tiene acceso completo.")
    _user_in_org(db, ctx.org_id, user_id)
    row = db.scalar(select(MeetingAccess).where(MeetingAccess.meeting_id == m.id, MeetingAccess.user_id == user_id))
    if row is None:
        db.add(MeetingAccess(organization_id=ctx.org_id, meeting_id=m.id, user_id=user_id, role=role,
                             added_by=ctx.user_id))
    else:
        row.role = role
    db.commit()
    audit.record("meetings.share", "success", ctx.actor(), resource_type="meeting", resource_id=m.id,
                 details={"user": user_id, "role": role})


def unshare(db: Session, ctx: ActorCtx, meeting_id: str, user_id: str) -> None:
    m, _ = get_meeting(db, ctx, meeting_id, "owner")
    db.execute(delete(MeetingAccess).where(MeetingAccess.meeting_id == m.id, MeetingAccess.user_id == user_id))
    db.commit()
    audit.record("meetings.unshare", "success", ctx.actor(), resource_type="meeting", resource_id=m.id,
                 details={"user": user_id})


# ---------------------------------------------------------------- meetings

def _validate_common(classification: str | None, platform: str | None, series: str | None):
    if classification is not None and classification not in documents.CLASSIFICATION_ORDER:
        raise MeetingError(400, "invalid_classification", "Clasificación no válida.")
    if platform is not None and platform not in ("teams", "meet", "zoom", "otra"):
        raise MeetingError(400, "invalid_platform", "Plataforma no válida.")
    return (series or "").strip()[:120] or None


def create(db: Session, ctx: ActorCtx, *, title: str, modality: str, platform: str | None, series: str | None,
           classification: str, language: str, scheduled_at: datetime | None) -> Meeting:
    series = _validate_common(classification, platform, series)
    m = Meeting(organization_id=ctx.org_id, owner_id=ctx.user_id, title_enc="", series=series, modality=modality,
                platform=platform if modality == "virtual" or platform else None, status="programada",
                classification=classification, language=language, scheduled_at=scheduled_at)
    db.add(m)
    db.flush()
    m.title_enc = enc(m, "title", title.strip()[:200] or "Reunión")
    db.commit()
    audit.record("meetings.create", "success", ctx.actor(), resource_type="meeting", resource_id=m.id,
                 details={"modality": modality, "classification": classification})
    return m


def update(db: Session, ctx: ActorCtx, meeting_id: str, changes: dict[str, Any]) -> Meeting:
    m, role = get_meeting(db, ctx, meeting_id, "editor")
    if "classification" in changes and role != "owner":
        raise forbidden("Solo la persona responsable puede cambiar la clasificación.")
    m.series = _validate_common(changes.get("classification"), changes.get("platform"),
                                changes.get("series", m.series))
    if changes.get("title"):
        m.title_enc = enc(m, "title", changes["title"].strip()[:200])
    for key in ("classification", "platform", "scheduled_at", "language"):
        if key in changes:
            setattr(m, key, changes[key])
    db.commit()
    audit.record("meetings.update", "success", ctx.actor(), resource_type="meeting", resource_id=m.id,
                 details={"fields": sorted(k for k in changes if k != "title") + (["title"] if "title" in changes else [])})
    return m


def _storage_path(org_id: str, storage_key: str, part: int | None = None) -> Path:
    base = get_settings().storage_dir.resolve()
    name = f"{storage_key}.bin" if part is None else f"{storage_key}.{part}.bin"
    path = (base / org_id / "meetings" / name).resolve()
    if not path.is_relative_to(base):
        raise AppError(500, "internal_error", "Ruta de almacenamiento inválida.")
    return path


def _file_aad(f: MeetingFile, part: int | None = None) -> str:
    suffix = "" if part is None else f":{part}"
    return f"meeting-file:{f.organization_id}:{f.meeting_id}:{f.id}{suffix}"


def _file_paths(f: MeetingFile) -> list[Path]:
    if f.kind == "captura":
        return [_storage_path(f.organization_id, f.storage_key, i) for i in range(len(f.chunks or []))]
    return [_storage_path(f.organization_id, f.storage_key)]


def _erase_file(f: MeetingFile, reason: str) -> None:
    for p in _file_paths(f):
        p.unlink(missing_ok=True)
    f.purged_at, f.purge_reason = utcnow(), reason


def remove(db: Session, ctx: ActorCtx, meeting_id: str) -> None:
    """Controlled deletion: the owner, or an administrator with meetings:manage (who never sees content)."""
    m = db.scalar(select(Meeting).where(Meeting.id == meeting_id, Meeting.organization_id == ctx.org_id))
    role = role_in(db, ctx, m) if m else None
    if m is None or (role != "owner" and "meetings:manage" not in ctx.permissions):
        if m is not None and role is not None:
            audit.record("meetings.delete", "denied", ctx.actor(), resource_type="meeting", resource_id=m.id)
            raise forbidden("Solo la persona responsable puede eliminar la reunión.")
        raise not_found("Reunión")
    files = list(db.scalars(select(MeetingFile).where(MeetingFile.meeting_id == m.id)))
    counts = {"files": len(files),
              "segments": db.scalar(select(func.count()).where(MeetingSegment.meeting_id == m.id)) or 0,
              "items": db.scalar(select(func.count()).where(MeetingItem.meeting_id == m.id)) or 0}
    for f in files:
        _erase_file(f, "eliminacion")
    db.delete(m)
    db.commit()
    audit.record("meetings.delete", "success", ctx.actor(), resource_type="meeting", resource_id=meeting_id,
                 details={**counts, "as": role or "administrador"})


# ---------------------------------------------------------------- consent

def consents(db: Session, m: Meeting) -> list[MeetingConsent]:
    return list(db.scalars(select(MeetingConsent).where(MeetingConsent.meeting_id == m.id)
                           .order_by(MeetingConsent.id)))


def consented_scopes(db: Session, m: Meeting) -> set[str]:
    out: set[str] = set()
    for c in consents(db, m):
        out.update(c.scopes)
    return out


def declare_consent(db: Session, ctx: ActorCtx, meeting_id: str, *, scopes: list[str], method: str,
                    note: str | None) -> MeetingConsent:
    m, _ = get_meeting(db, ctx, meeting_id, "editor")
    scopes = sorted(set(scopes))
    if not scopes or any(s not in CONSENT_SCOPES for s in scopes):
        raise MeetingError(400, "invalid_consent", "Indique qué tratamientos fueron informados y aceptados.")
    row = MeetingConsent(organization_id=ctx.org_id, meeting_id=m.id, declared_by=ctx.user_id, scopes=scopes,
                         method=method, notice_version=NOTICE_VERSION,
                         note_enc=enc(m, "consent", note.strip()[:1000]) if note and note.strip() else None)
    db.add(row)
    db.commit()
    audit.record("meetings.consent", "success", ctx.actor(), resource_type="meeting", resource_id=m.id,
                 details={"scopes": scopes, "method": method, "notice": NOTICE_VERSION})
    return row


def require_consent(db: Session, ctx: ActorCtx, m: Meeting, *needed: str) -> None:
    missing = [s for s in needed if s not in consented_scopes(db, m)]
    if missing:
        audit.record("meetings.consent_missing", "denied", ctx.actor(), resource_type="meeting", resource_id=m.id,
                     details={"missing": missing})
        labels = {"grabacion": "grabación", "transcripcion": "transcripción", "analisis_ia": "análisis con IA"}
        raise MeetingError(409, "consent_required",
                           "Falta registrar el consentimiento de los participantes para: "
                           + ", ".join(labels[s] for s in missing) + ".", {"missing": missing})


# ---------------------------------------------------------------- participants

def participants(db: Session, m: Meeting) -> list[MeetingParticipant]:
    return list(db.scalars(select(MeetingParticipant).where(MeetingParticipant.meeting_id == m.id)
                           .order_by(MeetingParticipant.id)))


def add_participant(db: Session, ctx: ActorCtx, meeting_id: str, *, name: str | None, user_id: str | None,
                    speaker: str | None) -> MeetingParticipant:
    m, _ = get_meeting(db, ctx, meeting_id, "editor")
    if user_id:
        user = _user_in_org(db, ctx.org_id, user_id)
        name = name or user.full_name
    if not name or not name.strip():
        raise MeetingError(400, "invalid_participant", "Indique el nombre del participante.")
    p = MeetingParticipant(organization_id=ctx.org_id, meeting_id=m.id, user_id=user_id or None,
                           name_enc=enc(m, "participant", name.strip()[:120]),
                           speaker_enc=enc(m, "participant", speaker.strip()[:80]) if speaker and speaker.strip()
                           else None, source="manual")
    db.add(p)
    db.commit()
    audit.record("meetings.participant", "success", ctx.actor(), resource_type="meeting", resource_id=m.id,
                 details={"action": "add", "internal": bool(user_id)})
    return p


def update_participant(db: Session, ctx: ActorCtx, meeting_id: str, participant_id: int, *, name: str | None,
                       user_id: str | None, speaker: str | None, set_user: bool) -> MeetingParticipant:
    m, _ = get_meeting(db, ctx, meeting_id, "editor")
    p = db.scalar(select(MeetingParticipant).where(MeetingParticipant.id == participant_id,
                                                   MeetingParticipant.meeting_id == m.id))
    if p is None:
        raise not_found("Participante")
    if set_user:
        if user_id:
            _user_in_org(db, ctx.org_id, user_id)
        p.user_id = user_id or None
    if name and name.strip():
        p.name_enc = enc(m, "participant", name.strip()[:120])
    if speaker is not None:
        p.speaker_enc = enc(m, "participant", speaker.strip()[:80]) if speaker.strip() else None
    db.commit()
    return p


def remove_participant(db: Session, ctx: ActorCtx, meeting_id: str, participant_id: int) -> None:
    m, _ = get_meeting(db, ctx, meeting_id, "editor")
    db.execute(delete(MeetingParticipant).where(MeetingParticipant.id == participant_id,
                                                MeetingParticipant.meeting_id == m.id))
    db.commit()


def _participants_from_speakers(db: Session, m: Meeting, speakers: list[str]) -> None:
    known = {dec(m, "participant", p.speaker_enc) for p in participants(db, m) if p.speaker_enc}
    for sp in dict.fromkeys(speakers):
        if sp == stt.UNKNOWN_SPEAKER or sp in known:
            continue
        db.add(MeetingParticipant(organization_id=m.organization_id, meeting_id=m.id, user_id=None,
                                  name_enc=enc(m, "participant", sp), speaker_enc=enc(m, "participant", sp),
                                  source="transcripcion"))


# ---------------------------------------------------------------- files

def _sniff_media(data: bytes, filename: str) -> str:
    ext = Path(filename).suffix.lower().lstrip(".")
    head = data[:16]
    if head.startswith(b"RIFF") and data[8:12] == b"WAVE":
        found = "wav"
    elif head.startswith(b"ID3") or (len(head) > 1 and head[0] == 0xFF and head[1] & 0xE0 == 0xE0):
        found = "mp3"
    elif data[4:8] == b"ftyp":
        found = "m4a" if ext == "m4a" else ("mov" if ext == "mov" else "mp4")
    elif head.startswith(b"\x1aE\xdf\xa3"):
        found = "mkv" if ext == "mkv" else "webm"
    elif head.startswith(b"OggS"):
        found = "ogg"
    elif head.startswith(b"fLaC"):
        found = "flac"
    else:
        raise MeetingError(400, "unsupported_type", "Formato no admitido. Use WAV, MP3, M4A, OGG, FLAC, MP4, MOV, "
                                                    "WEBM o MKV.")
    compatible = {"wav": {"wav"}, "mp3": {"mp3"}, "m4a": {"m4a", "mp4"}, "mp4": {"mp4", "m4a"}, "mov": {"mov"},
                  "webm": {"webm", "weba"}, "mkv": {"mkv"}, "ogg": {"ogg", "oga", "opus"}, "flac": {"flac"}}
    if ext not in compatible[found]:
        raise MeetingError(400, "type_mismatch", "La extensión del archivo no coincide con su contenido.")
    return found


def _store(m: MeetingFile, data: bytes, part: int | None = None) -> None:
    path = _storage_path(m.organization_id, m.storage_key, part)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(encrypt_bytes(data, _file_aad(m, part)))


def read_file(f: MeetingFile) -> bytes:
    if f.purged_at is not None:
        raise MeetingError(410, "file_purged", "El archivo fue eliminado según la política de conservación.")
    if f.kind == "captura":
        parts = [decrypt_bytes(p.read_bytes(), _file_aad(f, i)) for i, p in enumerate(_file_paths(f))]
        return stt.wav_bytes(parts)
    return decrypt_bytes(_storage_path(f.organization_id, f.storage_key).read_bytes(), _file_aad(f))


def files(db: Session, m: Meeting) -> list[MeetingFile]:
    return list(db.scalars(select(MeetingFile).where(MeetingFile.meeting_id == m.id).order_by(MeetingFile.created_at)))


def _has_segments(db: Session, m: Meeting) -> bool:
    return db.scalar(select(func.count()).where(MeetingSegment.meeting_id == m.id)) > 0


def _active_jobs(db: Session, m: Meeting) -> int:
    return db.scalar(select(func.count()).where(MeetingJob.meeting_id == m.id,
                                                MeetingJob.status.in_(ACTIVE_JOBS))) or 0


def upload_media(db: Session, ctx: ActorCtx, meeting_id: str, filename: str, data: bytes) -> tuple[MeetingFile, MeetingJob]:
    m, _ = get_meeting(db, ctx, meeting_id, "editor")
    require_consent(db, ctx, m, "grabacion", "transcripcion")
    if not data:
        raise MeetingError(400, "empty_file", "El archivo está vacío.")
    if _has_segments(db, m) or _active_jobs(db, m) or m.capture_state in ("capturing", "paused"):
        raise _conflict("transcript_exists", "Esta reunión ya tiene una transcripción o un procesamiento en curso.")
    name = documents.safe_filename(filename)
    kind = _sniff_media(data, name)
    f = MeetingFile(organization_id=ctx.org_id, meeting_id=m.id, kind="video" if kind in VIDEO else "audio",
                    name_enc=enc(m, "file", name), file_type=kind, size_bytes=len(data),
                    sha256=hashlib.sha256(data).hexdigest(), storage_key=secrets.token_hex(32),
                    uploaded_by=ctx.user_id)
    db.add(f)
    db.flush()
    _store(f, data)
    job = MeetingJob(organization_id=ctx.org_id, meeting_id=m.id, kind="transcribir_archivo", status="queued",
                     requested_by=ctx.user_id, payload={"file_id": f.id})
    db.add(job)
    m.status = "procesando"
    db.commit()
    audit.record("meetings.upload", "success", ctx.actor(), resource_type="meeting", resource_id=m.id,
                 details={"kind": f.kind, "type": kind, "size": len(data)})
    return f, job


def retry_transcription(db: Session, ctx: ActorCtx, meeting_id: str) -> MeetingJob:
    """After a failed or interrupted transcription of an uploaded file that is still stored."""
    m, _ = get_meeting(db, ctx, meeting_id, "editor")
    if _has_segments(db, m) or _active_jobs(db, m):
        raise _conflict("transcript_exists", "Esta reunión ya tiene una transcripción o un procesamiento en curso.")
    f = db.scalar(select(MeetingFile).where(MeetingFile.meeting_id == m.id, MeetingFile.kind.in_(("audio", "video")),
                                            MeetingFile.purged_at.is_(None))
                  .order_by(MeetingFile.created_at.desc()).limit(1))
    if f is None:
        raise _conflict("nothing_to_retry", "No hay una grabación disponible para transcribir.")
    job = MeetingJob(organization_id=ctx.org_id, meeting_id=m.id, kind="transcribir_archivo", status="queued",
                     requested_by=ctx.user_id, payload={"file_id": f.id})
    db.add(job)
    m.status = "procesando"
    db.commit()
    audit.record("meetings.transcription_retry", "success", ctx.actor(), resource_type="meeting", resource_id=m.id)
    return job


def jobs_of(db: Session, m: Meeting) -> list[MeetingJob]:
    return list(db.scalars(select(MeetingJob).where(MeetingJob.meeting_id == m.id)
                           .order_by(MeetingJob.created_at.desc()).limit(20)))


def import_transcript(db: Session, ctx: ActorCtx, meeting_id: str, filename: str, data: bytes) -> int:
    m, _ = get_meeting(db, ctx, meeting_id, "editor")
    require_consent(db, ctx, m, "transcripcion")
    if not data:
        raise MeetingError(400, "empty_file", "El archivo está vacío.")
    if _has_segments(db, m) or _active_jobs(db, m) or m.capture_state in ("capturing", "paused"):
        raise _conflict("transcript_exists", "Esta reunión ya tiene una transcripción o un procesamiento en curso.")
    name = documents.safe_filename(filename)
    file_type, cues = transcripts.parse(name, data)
    f = MeetingFile(organization_id=ctx.org_id, meeting_id=m.id, kind="transcripcion",
                    name_enc=enc(m, "file", name), file_type=file_type, size_bytes=len(data),
                    sha256=hashlib.sha256(data).hexdigest(), storage_key=secrets.token_hex(32),
                    uploaded_by=ctx.user_id)
    db.add(f)
    db.flush()
    _store(f, data)
    for i, c in enumerate(cues):
        db.add(MeetingSegment(organization_id=ctx.org_id, meeting_id=m.id, seq=i, start_ms=c.start_ms,
                              end_ms=c.end_ms, speaker_enc=enc(m, "speaker", c.speaker),
                              text_enc=enc(m, "segment", c.text), source="importado"))
    _participants_from_speakers(db, m, [c.speaker for c in cues])
    end = max(c.end_ms for c in cues)
    m.duration_seconds = end // 1000 or m.duration_seconds
    m.status = "lista"
    db.commit()
    audit.record("meetings.import_transcript", "success", ctx.actor(), resource_type="meeting", resource_id=m.id,
                 details={"type": file_type, "segments": len(cues), "size": len(data)})
    return len(cues)


def file_for_playback(db: Session, ctx: ActorCtx, meeting_id: str, file_id: str, purpose: str) -> tuple[MeetingFile, bytes, str]:
    m, _ = get_meeting(db, ctx, meeting_id, "viewer")
    f = db.scalar(select(MeetingFile).where(MeetingFile.id == file_id, MeetingFile.meeting_id == m.id))
    if f is None:
        raise not_found("Archivo")
    data = read_file(f)
    audit.record(f"meetings.file_{purpose}", "success", ctx.actor(), resource_type="meeting", resource_id=m.id,
                 details={"file": f.id, "kind": f.kind})
    return f, data, dec(m, "file", f.name_enc) or "archivo"


# ---------------------------------------------------------------- live capture

def _capture_file(db: Session, m: Meeting) -> MeetingFile | None:
    return db.scalar(select(MeetingFile).where(MeetingFile.meeting_id == m.id, MeetingFile.kind == "captura")
                     .order_by(MeetingFile.created_at.desc()).limit(1))


def capture_start(db: Session, ctx: ActorCtx, meeting_id: str) -> Meeting:
    m, _ = get_meeting(db, ctx, meeting_id, "editor")
    if m.modality != "presencial":
        raise _conflict("invalid_modality", "La captura con micrófono es para reuniones presenciales.")
    require_consent(db, ctx, m, "grabacion", "transcripcion")
    if m.capture_state == "paused":
        m.capture_state = "capturing"
    elif m.capture_state == "none":
        if _has_segments(db, m):
            raise _conflict("transcript_exists", "Esta reunión ya tiene una transcripción.")
        db.add(MeetingFile(organization_id=ctx.org_id, meeting_id=m.id, kind="captura",
                           name_enc=enc(m, "file", "captura.wav"), file_type="wav", storage_key=secrets.token_hex(32),
                           chunks=[], uploaded_by=ctx.user_id))
        m.capture_state, m.status, m.started_at = "capturing", "en_curso", utcnow()
    elif m.capture_state == "stopped":
        raise _conflict("capture_stopped", "La captura de esta reunión ya terminó.")
    db.commit()
    audit.record("meetings.capture", "success", ctx.actor(), resource_type="meeting", resource_id=m.id,
                 details={"action": "start"})
    return m


def capture_chunk(db: Session, ctx: ActorCtx, meeting_id: str, seq: int, data: bytes) -> MeetingJob | None:
    m, _ = get_meeting(db, ctx, meeting_id, "editor")
    if m.capture_state != "capturing":
        raise _conflict("not_capturing", "La captura no está activa.")
    f = _capture_file(db, m)
    if f is None:
        raise _conflict("not_capturing", "La captura no está activa.")
    done = list(f.chunks or [])
    if seq < len(done):
        return None   # a retry of a chunk already received
    if seq != len(done):
        raise _conflict("chunk_out_of_order", "Falta un fragmento anterior de la captura.")
    pcm = stt.pcm_from_wav(data, max_seconds=60)
    ms = stt.duration_ms(pcm)
    policy = policy_for(db, ctx.org_id)
    offset = sum(done)
    if offset + ms > policy.max_duration_minutes * 60_000:
        raise _conflict("too_long", "La reunión alcanzó la duración máxima configurada.")
    keep = policy.keep_recordings
    if keep:
        _store(f, data, seq)
    f.chunks = [*done, ms]
    f.size_bytes += len(data) if keep else 0
    f.duration_ms = offset + ms
    job = MeetingJob(organization_id=ctx.org_id, meeting_id=m.id, kind="transcribir_fragmento", status="queued",
                     requested_by=ctx.user_id, payload={"file_id": f.id, "seq": seq, "offset_ms": offset,
                                                        "kept": keep})
    db.add(job)
    db.commit()
    if not keep:
        from app.meetings import jobs  # noqa: PLC0415 - avoid an import cycle
        jobs.hold_audio(job.id, pcm)
    return job


def capture_control(db: Session, ctx: ActorCtx, meeting_id: str, action: str) -> Meeting:
    m, _ = get_meeting(db, ctx, meeting_id, "editor")
    if action == "pause" and m.capture_state == "capturing":
        m.capture_state = "paused"
    elif action == "stop" and m.capture_state in ("capturing", "paused"):
        m.capture_state, m.ended_at = "stopped", utcnow()
        f = _capture_file(db, m)
        m.duration_seconds = (f.duration_ms or 0) // 1000 if f else None
        if f is not None and not policy_for(db, m.organization_id).keep_recordings:
            f.purged_at, f.purge_reason = utcnow(), "politica_sin_conservacion"
        m.status = "procesando" if _active_jobs(db, m) else "lista"
    else:
        raise _conflict("invalid_capture_state", "La captura no está en un estado que permita esa acción.")
    db.commit()
    audit.record("meetings.capture", "success", ctx.actor(), resource_type="meeting", resource_id=m.id,
                 details={"action": action})
    return m


# ---------------------------------------------------------------- transcript

def segments(db: Session, m: Meeting) -> list[MeetingSegment]:
    return list(db.scalars(select(MeetingSegment).where(MeetingSegment.meeting_id == m.id)
                           .order_by(MeetingSegment.start_ms, MeetingSegment.seq)))


def add_segments(db: Session, m: Meeting, pieces: list[stt.Piece], offset_ms: int, source: str) -> None:
    seq = (db.scalar(select(func.max(MeetingSegment.seq)).where(MeetingSegment.meeting_id == m.id)) or -1) + 1
    for i, p in enumerate(pieces):
        db.add(MeetingSegment(organization_id=m.organization_id, meeting_id=m.id, seq=seq + i,
                              start_ms=offset_ms + p.start_ms, end_ms=offset_ms + p.end_ms,
                              speaker_enc=enc(m, "speaker", stt.UNKNOWN_SPEAKER), text_enc=enc(m, "segment", p.text),
                              source=source))


def edit_segment(db: Session, ctx: ActorCtx, meeting_id: str, segment_id: int, *, text: str | None,
                 speaker: str | None) -> MeetingSegment:
    m, _ = get_meeting(db, ctx, meeting_id, "editor")
    s = db.scalar(select(MeetingSegment).where(MeetingSegment.id == segment_id, MeetingSegment.meeting_id == m.id))
    if s is None:
        raise not_found("Fragmento")
    if text is not None and text.strip():
        if s.original_enc is None:   # the first version is kept
            s.original_enc = enc(m, "segment-original", segment_text(m, s))
        s.text_enc = enc(m, "segment", " ".join(text.split())[:transcripts.MAX_TEXT])
    if speaker is not None and speaker.strip():
        s.speaker_enc = enc(m, "speaker", speaker.strip()[:80])
    s.edited_by, s.edited_at = ctx.user_id, utcnow()
    db.commit()
    audit.record("meetings.segment_edit", "success", ctx.actor(), resource_type="meeting", resource_id=m.id,
                 details={"segment": s.id, "text": text is not None, "speaker": speaker is not None})
    return s


def rename_speaker(db: Session, ctx: ActorCtx, meeting_id: str, old: str, new: str) -> int:
    m, _ = get_meeting(db, ctx, meeting_id, "editor")
    new = new.strip()[:80]
    if not new:
        raise MeetingError(400, "invalid_speaker", "Indique el nuevo nombre.")
    n = 0
    for s in segments(db, m):
        if segment_speaker(m, s) == old:
            s.speaker_enc = enc(m, "speaker", new)
            s.edited_by, s.edited_at = ctx.user_id, utcnow()
            n += 1
    for p in participants(db, m):
        if p.speaker_enc and dec(m, "participant", p.speaker_enc) == old:
            p.speaker_enc = enc(m, "participant", new)
    db.commit()
    audit.record("meetings.speaker_rename", "success", ctx.actor(), resource_type="meeting", resource_id=m.id,
                 details={"segments": n})
    return n


# ---------------------------------------------------------------- items (topics, decisions, commitments...)

def items(db: Session, m: Meeting, kinds: tuple[str, ...] | None = None) -> list[MeetingItem]:
    q = select(MeetingItem).where(MeetingItem.meeting_id == m.id)
    if kinds:
        q = q.where(MeetingItem.kind.in_(kinds))
    return list(db.scalars(q.order_by(MeetingItem.created_at)))


def _valid_evidence(db: Session, m: Meeting, segment_ids: list[int]) -> list[int]:
    ids = sorted(set(int(i) for i in segment_ids))[:20]
    if not ids:
        return []
    found = set(db.scalars(select(MeetingSegment.id).where(MeetingSegment.meeting_id == m.id,
                                                           MeetingSegment.id.in_(ids))))
    if found != set(ids):
        raise MeetingError(400, "invalid_evidence", "La evidencia debe ser fragmentos de esta reunión.")
    return ids


@dataclass
class ItemInput:
    kind: str | None = None
    text: str | None = None
    detail: str | None = None
    decision_state: str | None = None
    evidence: list[int] | None = None
    responsible_user_id: str | None = None
    responsible_name: str | None = None
    due_date: date | None = None
    status: str | None = None
    fields: frozenset[str] = frozenset()


def _apply_item(db: Session, m: Meeting, it: MeetingItem, data: ItemInput) -> None:
    f = data.fields
    if "text" in f and data.text:
        it.text_enc = enc(m, "item", data.text.strip()[:2000])
    if "detail" in f:
        it.detail_enc = enc(m, "item-detail", data.detail.strip()[:4000]) if data.detail and data.detail.strip() else None
    if "evidence" in f:
        it.evidence = _valid_evidence(db, m, data.evidence or [])
    if it.kind == "decision" and "decision_state" in f:
        it.decision_state = data.decision_state or "acordada"
    if it.kind == "compromiso":
        if "responsible_user_id" in f:
            if data.responsible_user_id:
                user = _user_in_org(db, m.organization_id, data.responsible_user_id)
                it.responsible_user_id = user.id
                it.responsible_enc = enc(m, "responsible", user.full_name)
            else:
                it.responsible_user_id = None
        if "responsible_name" in f and not it.responsible_user_id:
            name = (data.responsible_name or "").strip()
            it.responsible_enc = enc(m, "responsible", name[:120]) if name else None
        if "due_date" in f:
            it.due_date = data.due_date
        if "status" in f and data.status:
            it.status = data.status
            it.completed_at = utcnow() if data.status == "completado" else None


def create_item(db: Session, ctx: ActorCtx, meeting_id: str, data: ItemInput) -> MeetingItem:
    m, _ = get_meeting(db, ctx, meeting_id, "editor")
    if not data.text or not data.text.strip() or data.kind is None:
        raise MeetingError(400, "invalid_item", "Escriba el contenido.")
    it = MeetingItem(organization_id=ctx.org_id, meeting_id=m.id, kind=data.kind, text_enc="", origin="manual",
                     review="confirmado", evidence=[], created_by=ctx.user_id, reviewed_by=ctx.user_id,
                     reviewed_at=utcnow(),
                     decision_state=(data.decision_state or "acordada") if data.kind == "decision" else None,
                     status="pendiente" if data.kind == "compromiso" else None)
    _apply_item(db, m, it, ItemInput(**{**data.__dict__, "fields": data.fields | {"text"}}))
    db.add(it)
    db.commit()
    audit.record("meetings.item", "success", ctx.actor(), resource_type="meeting", resource_id=m.id,
                 details={"action": "create", "kind": it.kind, "item": it.id})
    return it


def _item(db: Session, m: Meeting, item_id: str) -> MeetingItem:
    it = db.scalar(select(MeetingItem).where(MeetingItem.id == item_id, MeetingItem.meeting_id == m.id))
    if it is None:
        raise not_found("Elemento")
    return it


def update_item(db: Session, ctx: ActorCtx, meeting_id: str, item_id: str, data: ItemInput) -> MeetingItem:
    """Editors change anything; the internal person responsible for a commitment (with at least read
    access to the meeting) may update its status."""
    m, role = get_meeting(db, ctx, meeting_id, "viewer")
    it = _item(db, m, item_id)
    if ROLE_RANK[role] < ROLE_RANK["editor"]:
        if not (it.kind == "compromiso" and it.responsible_user_id == ctx.user_id and data.fields <= {"status"}):
            raise forbidden("Su acceso a esta reunión no permite esta acción.")
    _apply_item(db, m, it, data)
    db.commit()
    audit.record("meetings.item", "success", ctx.actor(), resource_type="meeting", resource_id=m.id,
                 details={"action": "update", "item": it.id, "fields": sorted(data.fields)})
    return it


def review_item(db: Session, ctx: ActorCtx, meeting_id: str, item_id: str, decision: str) -> MeetingItem:
    m, _ = get_meeting(db, ctx, meeting_id, "editor")
    it = _item(db, m, item_id)
    if it.origin != "ia":
        raise _conflict("not_a_proposal", "Solo las propuestas de la IA se confirman o descartan.")
    it.review = "confirmado" if decision == "confirm" else "descartado"
    it.reviewed_by, it.reviewed_at = ctx.user_id, utcnow()
    db.commit()
    audit.record("meetings.item_review", "success", ctx.actor(), resource_type="meeting", resource_id=m.id,
                 details={"item": it.id, "kind": it.kind, "review": it.review})
    return it


def delete_item(db: Session, ctx: ActorCtx, meeting_id: str, item_id: str) -> None:
    m, _ = get_meeting(db, ctx, meeting_id, "editor")
    it = _item(db, m, item_id)
    kind = it.kind
    db.delete(it)
    db.commit()
    audit.record("meetings.item", "success", ctx.actor(), resource_type="meeting", resource_id=m.id,
                 details={"action": "delete", "kind": kind, "item": item_id})


def update_sections(db: Session, ctx: ActorCtx, meeting_id: str, values: dict[str, str | None]) -> Meeting:
    m, _ = get_meeting(db, ctx, meeting_id, "editor")
    current = sections_of(m)
    for key, text in values.items():
        if key not in SECTIONS:
            continue
        text = (text or "").strip()[:20_000]
        prev = current.get(key)
        if not text:
            current.pop(key, None)
        elif prev is None or prev.get("text") != text:
            source = "ia_revisada" if prev and prev.get("source") in ("ia", "ia_revisada") else "manual"
            current[key] = {"text": text, "source": source}
        elif prev.get("source") == "ia":
            current[key] = {"text": text, "source": "ia_revisada"}   # accepted as is
    set_sections(m, current)
    db.commit()
    audit.record("meetings.sections", "success", ctx.actor(), resource_type="meeting", resource_id=m.id,
                 details={"sections": sorted(values)})
    return m


# ---------------------------------------------------------------- related documents

def linked_documents(db: Session, ctx: ActorCtx, department_id: str | None, m: Meeting) -> list[Document]:
    """Only the linked documents the current user can read: a link never widens document access."""
    ids = select(MeetingDocument.document_id).where(MeetingDocument.meeting_id == m.id)
    return list(db.scalars(documents.visible_documents(ctx, department_id).where(Document.id.in_(ids))))


def link_document(db: Session, ctx: ActorCtx, department_id: str | None, meeting_id: str, document_id: str) -> None:
    m, _ = get_meeting(db, ctx, meeting_id, "editor")
    doc = documents.get_document(db, ctx, department_id, document_id)
    if db.scalar(select(MeetingDocument).where(MeetingDocument.meeting_id == m.id,
                                               MeetingDocument.document_id == doc.id)) is None:
        db.add(MeetingDocument(organization_id=ctx.org_id, meeting_id=m.id, document_id=doc.id, added_by=ctx.user_id))
        db.commit()


def unlink_document(db: Session, ctx: ActorCtx, meeting_id: str, document_id: str) -> None:
    m, _ = get_meeting(db, ctx, meeting_id, "editor")
    db.execute(delete(MeetingDocument).where(MeetingDocument.meeting_id == m.id,
                                             MeetingDocument.document_id == document_id))
    db.commit()


# ---------------------------------------------------------------- follow-up and history

def reference_date(m: Meeting) -> datetime:
    return m.ended_at or m.started_at or m.scheduled_at or m.created_at


def commitments(db: Session, ctx: ActorCtx, *, status: str | None = None, mine: bool = False,
                include_proposals: bool = False) -> list[tuple[MeetingItem, Meeting]]:
    visible = visible_query(ctx).with_only_columns(Meeting.id)
    q = (select(MeetingItem, Meeting).join(Meeting, Meeting.id == MeetingItem.meeting_id)
         .where(MeetingItem.organization_id == ctx.org_id, MeetingItem.kind == "compromiso",
                MeetingItem.meeting_id.in_(visible), MeetingItem.review != "descartado"))
    if not include_proposals:
        q = q.where(MeetingItem.review == "confirmado")
    if status == "vencido":
        q = q.where(MeetingItem.status.in_(("pendiente", "en_curso")), MeetingItem.due_date < date.today())
    elif status == "abierto":
        q = q.where(MeetingItem.status.in_(("pendiente", "en_curso")))
    elif status:
        q = q.where(MeetingItem.status == status)
    if mine:
        q = q.where(MeetingItem.responsible_user_id == ctx.user_id)
    q = q.order_by(MeetingItem.due_date.is_(None), MeetingItem.due_date, MeetingItem.created_at.desc()).limit(500)
    return list(db.execute(q).all())


STOPWORDS = frozenset("""a al ante con contra de del desde el en entre hacia hasta la las le lo los para por que se
sin sobre su sus un una unos unas y o u e ya no si mas muy es son fue ser esta este esto estos estas se
le les nos the of and to""".split())


def tokens(text: str) -> set[str]:
    return {t for t in normalize(text).split() if len(t) > 2 and t not in STOPWORDS}


def similar(a: str, b: str, threshold: float = 0.5) -> bool:
    ta, tb = tokens(a), tokens(b)
    if not ta or not tb:
        return False
    return len(ta & tb) / len(ta | tb) >= threshold


def previous_in_series(db: Session, ctx: ActorCtx, m: Meeting) -> Meeting | None:
    if not m.series:
        return None
    candidates = [x for x in db.scalars(visible_query(ctx).where(Meeting.series == m.series, Meeting.id != m.id))
                  if reference_date(x) < reference_date(m)]
    return max(candidates, key=reference_date, default=None)


def _confirmed(db: Session, m: Meeting, kind: str) -> list[tuple[MeetingItem, str]]:
    return [(it, dec(m, "item", it.text_enc) or "") for it in items(db, m, (kind,)) if it.review == "confirmado"]


def compare(db: Session, ctx: ActorCtx, meeting_id: str, other_id: str | None) -> dict[str, Any]:
    """Deterministic comparison (no AI): what repeats, what is new, what was left open."""
    m, _ = get_meeting(db, ctx, meeting_id)
    other = get_meeting(db, ctx, other_id)[0] if other_id else previous_in_series(db, ctx, m)
    if other is None:
        return {"other": None}
    out: dict[str, Any] = {"other": other}
    for kind in ("tema", "decision", "riesgo"):
        now, before = _confirmed(db, m, kind), _confirmed(db, other, kind)
        out[kind] = {
            "repeated": [t for _, t in now if any(similar(t, b) for _, b in before)],
            "new": [t for _, t in now if not any(similar(t, b) for _, b in before)],
            "not_repeated": [b for _, b in before if not any(similar(b, t) for _, t in now)],
        }
    out["open_commitments"] = [
        {"text": t, "responsible": dec(other, "responsible", it.responsible_enc), "due_date": it.due_date,
         "status": it.status}
        for it, t in _confirmed(db, other, "compromiso") if it.status in ("pendiente", "en_curso")]
    return out


def recurring_commitments(db: Session, ctx: ActorCtx) -> list[dict[str, Any]]:
    """Commitments that appear again in later meetings of the same series (possible non-compliance)."""
    rows = commitments(db, ctx)
    by_series: dict[str, list[tuple[MeetingItem, Meeting, str]]] = {}
    for it, m in rows:
        if m.series:
            by_series.setdefault(m.series, []).append((it, m, dec(m, "item", it.text_enc) or ""))
    groups: list[dict[str, Any]] = []
    for series, entries in by_series.items():
        used: set[str] = set()
        for it, m, text in entries:
            if it.id in used:
                continue
            same = [(i2, m2) for i2, m2, t2 in entries
                    if i2.id != it.id and i2.id not in used and m2.id != m.id and similar(text, t2)]
            if same:
                used.update({it.id, *(i2.id for i2, _ in same)})
                groups.append({"series": series, "text": text, "meetings": len({m.id, *(m2.id for _, m2 in same)}),
                               "open": sum(1 for x, _ in [(it, m), *same] if x.status in ("pendiente", "en_curso"))})
    return groups


def search(db: Session, ctx: ActorCtx, query: str, limit: int = 50) -> list[dict[str, Any]]:
    """Search previous agreements: decrypts in memory, only meetings this user can open."""
    wanted = tokens(query)
    if not wanted:
        return []
    meetings = list(db.scalars(visible_query(ctx).order_by(Meeting.created_at.desc()).limit(300)))
    by_id = {m.id: m for m in meetings}
    hits: list[dict[str, Any]] = []
    for it in db.scalars(select(MeetingItem).where(MeetingItem.meeting_id.in_(list(by_id)),
                                                   MeetingItem.review != "descartado")):
        m = by_id[it.meeting_id]
        text = dec(m, "item", it.text_enc) or ""
        score = len(wanted & tokens(text))
        if score:
            hits.append({"meeting_id": m.id, "meeting_title": title_of(m), "date": reference_date(m),
                         "kind": it.kind, "text": text, "review": it.review, "score": score, "item_id": it.id})
    hits.sort(key=lambda h: (-h["score"], -h["date"].timestamp()))
    return hits[:limit]


# ---------------------------------------------------------------- panel

def panel(db: Session, ctx: ActorCtx) -> dict[str, Any]:
    now = utcnow()
    meetings = list(db.scalars(visible_query(ctx).order_by(Meeting.created_at.desc()).limit(300)))
    upcoming = sorted([m for m in meetings if m.status == "programada" and m.scheduled_at and m.scheduled_at >= now],
                      key=lambda m: m.scheduled_at)[:8]
    recent = sorted([m for m in meetings if m.status in ("lista", "en_curso", "procesando", "error")],
                    key=reference_date, reverse=True)[:8]
    ids = [m.id for m in meetings]
    pending_jobs = list(db.scalars(select(MeetingJob).where(MeetingJob.meeting_id.in_(ids),
                                                            MeetingJob.status.in_(ACTIVE_JOBS)))) if ids else []
    to_confirm = db.scalar(select(func.count()).where(MeetingItem.meeting_id.in_(ids), MeetingItem.origin == "ia",
                                                      MeetingItem.review == "propuesto")) if ids else 0
    soon = [(it, m) for it, m in commitments(db, ctx, status="abierto")
            if it.due_date and it.due_date <= (now + timedelta(days=7)).date()][:10]
    reports = list(db.execute(select(MeetingReport, Meeting).join(Meeting, Meeting.id == MeetingReport.meeting_id)
                              .where(MeetingReport.meeting_id.in_(ids)).order_by(MeetingReport.created_at.desc())
                              .limit(8)).all()) if ids else []
    return {"upcoming": upcoming, "recent": recent, "processing": pending_jobs,
            "processing_meetings": {m.id: m for m in meetings if m.id in {j.meeting_id for j in pending_jobs}},
            "to_confirm": to_confirm or 0, "due_soon": soon, "reports": reports}


# ---------------------------------------------------------------- admin metadata

def org_activity(db: Session, ctx: ActorCtx, limit: int = 100) -> list[tuple[Meeting, str, int, int]]:
    """Metadata only (no titles, no content): who is responsible, when, status and counts."""
    rows = []
    for m in db.scalars(select(Meeting).where(Meeting.organization_id == ctx.org_id)
                        .order_by(Meeting.created_at.desc()).limit(limit)):
        owner = db.scalar(select(User.full_name).where(User.id == m.owner_id)) or ""
        nseg = db.scalar(select(func.count()).where(MeetingSegment.meeting_id == m.id)) or 0
        nfiles = db.scalar(select(func.count()).where(MeetingFile.meeting_id == m.id,
                                                      MeetingFile.purged_at.is_(None))) or 0
        rows.append((m, owner, nseg, nfiles))
    return rows


def department_names(db: Session, user_ids: set[str], org_id: str) -> dict[str, str]:
    if not user_ids:
        return {}
    rows = db.execute(select(Membership.user_id, Department.name)
                      .join(Department, Department.id == Membership.department_id)
                      .where(Membership.organization_id == org_id, Membership.user_id.in_(user_ids))).all()
    return dict(rows)


# ---------------------------------------------------------------- retention

def apply_retention(db: Session, now: datetime | None = None) -> dict[str, int]:
    """Deletes what each organization's policy no longer allows to keep. Run at startup, hourly and
    from the CLI. Every deletion is audited (counts only) as a system action."""
    now = now or utcnow()
    totals = {"files": 0, "transcripts": 0, "reports": 0, "commitments": 0, "derived": 0}
    for policy in db.scalars(select(MeetingPolicy)):
        org = policy.organization_id
        per_meeting: dict[str, dict[str, int]] = {}

        def note(mid: str, key: str, n: int = 1) -> None:
            per_meeting.setdefault(mid, {}).setdefault(key, 0)
            per_meeting[mid][key] += n
            totals[key] += n

        for f in db.scalars(select(MeetingFile).where(MeetingFile.organization_id == org,
                                                      MeetingFile.purged_at.is_(None))):
            days = policy.transcript_days if f.kind == "transcripcion" else policy.recording_days
            if f.created_at <= now - timedelta(days=days):
                _erase_file(f, "retencion")
                note(f.meeting_id, "files")
        for m in db.scalars(select(Meeting).where(Meeting.organization_id == org)):
            ref = reference_date(m)
            if m.transcript_purged_at is None and ref <= now - timedelta(days=policy.transcript_days):
                n = db.execute(delete(MeetingSegment).where(MeetingSegment.meeting_id == m.id)).rowcount or 0
                if n:
                    m.transcript_purged_at = now
                    note(m.id, "transcripts")
            if m.derived_purged_at is None and ref <= now - timedelta(days=policy.derived_days):
                n = db.execute(delete(MeetingItem).where(MeetingItem.meeting_id == m.id,
                                                         MeetingItem.kind != "compromiso")).rowcount or 0
                if n or m.sections_enc:
                    m.sections_enc, m.derived_purged_at = None, now
                    note(m.id, "derived")
        for r in db.scalars(select(MeetingReport).where(MeetingReport.organization_id == org,
                                                        MeetingReport.created_at <= now - timedelta(days=policy.report_days))):
            db.delete(r)
            note(r.meeting_id, "reports")
        for it in db.scalars(select(MeetingItem).where(MeetingItem.organization_id == org,
                                                       MeetingItem.kind == "compromiso",
                                                       MeetingItem.updated_at <= now - timedelta(days=policy.action_item_days))):
            db.delete(it)
            note(it.meeting_id, "commitments")
        db.commit()
        for mid, counts in per_meeting.items():
            audit.record("meetings.retention", "success", Actor(actor_type="system", org_id=org),
                         resource_type="meeting", resource_id=mid, details=counts)
    return totals
