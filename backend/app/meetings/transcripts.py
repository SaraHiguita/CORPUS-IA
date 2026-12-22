"""Imported transcripts: the files Teams, Zoom and Meet let people export (WebVTT, SRT, TXT, DOCX).

Parsing is text-only: no markup is interpreted beyond the WebVTT voice tag (<v Nombre>), and
nothing in a transcript is executed or treated as an instruction. Speaker names come from the
platform's export; when a file has none, segments get "Hablante no identificado".
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from app.core.errors import AppError
from app.meetings.stt import UNKNOWN_SPEAKER
from app.services import documents

MAX_SEGMENTS = 20_000
MAX_TEXT = 4_000
MERGE_CHARS = 600
MERGE_GAP_MS = 1_500

_TIME = r"(?:(\d{1,2}):)?(\d{1,2}):(\d{2})(?:[.,](\d{1,3}))?"
_CUE = re.compile(rf"^\s*{_TIME}\s*-->\s*{_TIME}")
_VOICE = re.compile(r"<v(?:\.[^ >]*)?\s+([^>]{1,80})>")
_TAG = re.compile(r"</?[a-zA-Z][^>]{0,80}>")
_SPEAKER_PREFIX = re.compile(r"^([^:\n]{1,60}?):\s+(.+)$")
# "[00:01:02] Nombre: texto" or "00:01:02 Nombre: texto"
_TXT_LINE = re.compile(rf"^\s*\[?{_TIME}\]?\s+(.+)$")
# Teams DOCX/TXT export: a line "Nombre<tab or 2+ spaces>0:03" followed by the text. The wide
# separator keeps ordinary sentences that end in a time ("nos vemos a las 10:30") from matching.
_TEAMS_HEAD = re.compile(rf"^\s*([^:\t\n]{{1,60}}?)(?:\t|\s{{2,}}){_TIME}\s*$")


class TranscriptRejected(AppError):
    def __init__(self, code: str, message: str):
        super().__init__(400, code, message)


@dataclass
class Cue:
    start_ms: int
    end_ms: int
    speaker: str
    text: str


def _ms(h: str | None, m: str, s: str, frac: str | None) -> int:
    return ((int(h or 0) * 60 + int(m)) * 60 + int(s)) * 1000 + int((frac or "0").ljust(3, "0")[:3])


def _clean(text: str) -> str:
    text = _TAG.sub("", text)
    text = "".join(ch for ch in text if unicodedata.category(ch)[0] != "C" or ch == " ")
    return " ".join(text.split())[:MAX_TEXT]


def _clean_speaker(name: str) -> str:
    name = _clean(name).strip(" -–—:")
    return name[:80] or UNKNOWN_SPEAKER


def _split_speaker(text: str) -> tuple[str | None, str]:
    m = _SPEAKER_PREFIX.match(text)
    if m and not m.group(1).strip().isdigit():
        return _clean_speaker(m.group(1)), m.group(2)
    return None, text


def parse_cues(raw: str) -> list[Cue]:
    """WebVTT and SRT: timed cues, optionally with a voice tag or a "Nombre: " prefix."""
    cues: list[Cue] = []
    blocks = re.split(r"\n\s*\n", raw.replace("\r\n", "\n").replace("\r", "\n"))
    for block in blocks:
        lines = [ln for ln in block.split("\n") if ln.strip()]
        for i, line in enumerate(lines):
            m = _CUE.match(line)
            if not m:
                continue
            start = _ms(*m.group(1, 2, 3, 4))
            end = _ms(*m.group(5, 6, 7, 8))
            body = " ".join(lines[i + 1:])
            v = _VOICE.search(body)
            speaker = _clean_speaker(v.group(1)) if v else None
            text = _clean(body)
            if speaker is None:
                speaker, text = _split_speaker(text)
            if text:
                cues.append(Cue(start, max(end, start), speaker or UNKNOWN_SPEAKER, _clean(text)))
            break
    return cues


def parse_plain(raw: str) -> list[Cue]:
    """TXT/DOCX exports. Recognizes "[hh:mm:ss] Nombre: texto", Teams' "Nombre  0:00:03" heading
    followed by text, and plain "Nombre: texto" lines (no times: they keep their order)."""
    cues: list[Cue] = []
    pending: tuple[str, int] | None = None   # Teams heading waiting for its text
    for line in raw.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if not line.strip():
            continue
        head = _TEAMS_HEAD.match(line)
        if head and not _TXT_LINE.match(line):
            pending = (_clean_speaker(head.group(1)), _ms(*head.group(2, 3, 4, 5)))
            continue
        timed = _TXT_LINE.match(line)
        if timed:
            start = _ms(*timed.group(1, 2, 3, 4))
            speaker, text = _split_speaker(_clean(timed.group(5)))
            if text:
                cues.append(Cue(start, start, speaker or UNKNOWN_SPEAKER, text))
            pending = None
            continue
        text = _clean(line)
        if not text:
            continue
        if pending is not None:
            cues.append(Cue(pending[1], pending[1], pending[0], text))
            pending = None
            continue
        speaker, text = _split_speaker(text)
        start = cues[-1].start_ms if cues else 0
        if speaker is None and cues:
            cues[-1].text = (cues[-1].text + " " + text)[:MAX_TEXT]   # continuation line
        elif text:
            cues.append(Cue(start, start, speaker or UNKNOWN_SPEAKER, text))
    # Without explicit end times, each cue lasts until the next one starts.
    for a, b in zip(cues, cues[1:], strict=False):
        if a.end_ms <= a.start_ms:
            a.end_ms = max(a.start_ms, b.start_ms)
    return cues


def merge(cues: list[Cue]) -> list[Cue]:
    """Platforms export many short cues; consecutive ones from the same speaker become one segment."""
    out: list[Cue] = []
    for c in cues:
        last = out[-1] if out else None
        if last and last.speaker == c.speaker and c.start_ms - last.end_ms <= MERGE_GAP_MS \
                and len(last.text) + len(c.text) < MERGE_CHARS:
            last.text = f"{last.text} {c.text}"
            last.end_ms = max(last.end_ms, c.end_ms)
        else:
            out.append(Cue(c.start_ms, c.end_ms, c.speaker, c.text))
    return out


def parse(filename: str, data: bytes) -> tuple[str, list[Cue]]:
    """Returns (file type, segments). Raises TranscriptRejected for anything unusable."""
    ext = Path(filename).suffix.lower().lstrip(".")
    if ext == "docx":
        if not data.startswith(b"PK\x03\x04"):
            raise TranscriptRejected("type_mismatch", "La extensión del archivo no coincide con su contenido.")
        raw = "\n".join(text for _, text in documents.extract("docx", data).pages)
    elif ext in ("vtt", "srt", "txt"):
        if b"\x00" in data:
            raise TranscriptRejected("invalid_text", "El archivo de texto contiene datos binarios.")
        try:
            raw = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise TranscriptRejected("invalid_text", "La transcripción debe estar en UTF-8.") from None
    else:
        raise TranscriptRejected("unsupported_type", "Formato no admitido. Use VTT, SRT, TXT o DOCX.")
    if ext == "vtt" and not raw.lstrip().startswith("WEBVTT"):
        raise TranscriptRejected("invalid_vtt", "El archivo VTT no comienza con «WEBVTT».")
    cues = parse_cues(raw) if ext in ("vtt", "srt") else parse_plain(raw)
    cues = merge(cues)
    if not cues:
        raise TranscriptRejected("empty_transcript", "No se encontró texto de transcripción en el archivo.")
    if len(cues) > MAX_SEGMENTS:
        raise TranscriptRejected("too_many_segments", "La transcripción es demasiado larga.")
    return ext, cues
