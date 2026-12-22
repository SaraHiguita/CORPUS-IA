"""Speech-to-text (SpeechToTextService) and media decoding.

- Engine: faster-whisper running locally on the server's CPU. Audio is never sent to a third
  party, so transcription does not depend on the AI-provider authorization.
- The model is loaded only from the local models folder (``local_files_only``): the server never
  downloads anything on its own. An administrator installs it once with
  ``python -m app.cli stt-download``. Without it, transcription reports "no instalado".
- Untrusted media files are decoded in an isolated child process (``decoder.py``) with a timeout.
- No speaker biometrics: segments are labelled "Hablante no identificado" unless the transcript
  comes from a platform that names speakers, and people can correct labels by hand.
"""

from __future__ import annotations

import io
import os
# Fixed argv (our interpreter + our decoder file), no shell.
import subprocess  # nosec B404
import sys
import threading
import wave
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import numpy as np

from app.core.config import get_settings
from app.core.errors import AppError

os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

RATE = 16_000
DECODER = Path(__file__).with_name("decoder.py")
UNKNOWN_SPEAKER = "Hablante no identificado"
ENGINE = "faster-whisper (local)"

_DECODE_ERRORS = {
    3: ("no_audio", "El archivo no contiene una pista de audio."),
    4: ("too_long", "La grabación supera la duración máxima permitida."),
    5: ("unreadable_media", "No se pudo leer el archivo de audio o video."),
}


class SttError(AppError):
    pass


@dataclass
class Piece:
    start_ms: int
    end_ms: int
    text: str


class Engine(Protocol):
    name: str
    model: str

    def available(self) -> bool: ...

    def transcribe(self, pcm: np.ndarray, language: str) -> Iterator[Piece]: ...


# ---------------------------------------------------------------- decoding

def pcm_from_wav(data: bytes, max_seconds: int) -> np.ndarray:
    """Live-capture chunks: strict WAV (PCM 16-bit, mono, 16 kHz) parsed with the stdlib only."""
    try:
        with wave.open(io.BytesIO(data)) as w:
            if w.getnchannels() != 1 or w.getsampwidth() != 2 or w.getframerate() != RATE \
                    or w.getcomptype() != "NONE":
                raise SttError(400, "invalid_audio", "El fragmento debe ser WAV PCM de 16 bits, mono, 16 kHz.")
            frames = w.getnframes()
            if frames > max_seconds * RATE:
                raise SttError(400, "chunk_too_long", "El fragmento de audio es demasiado largo.")
            raw = w.readframes(frames)
    except SttError:
        raise
    except Exception:
        raise SttError(400, "invalid_audio", "El fragmento de audio no es un WAV válido.") from None
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def decode_media(data: bytes, max_seconds: int) -> np.ndarray:
    """Any supported container -> float32 mono 16 kHz, decoded in an isolated child process."""
    try:
        # argv is fixed; the file arrives on stdin, never as a path.
        proc = subprocess.run(  # nosec B603
            [sys.executable, "-I", str(DECODER), str(int(max_seconds))], input=data, capture_output=True,
            timeout=get_settings().media_decode_timeout_seconds, check=False)
    except subprocess.TimeoutExpired:
        raise SttError(422, "decode_timeout", "El archivo tardó demasiado en procesarse.") from None
    if proc.returncode != 0:
        code, msg = _DECODE_ERRORS.get(proc.returncode, ("unreadable_media", _DECODE_ERRORS[5][1]))
        raise SttError(422, code, msg)
    pcm = np.frombuffer(proc.stdout[: len(proc.stdout) // 2 * 2], dtype=np.int16).astype(np.float32) / 32768.0
    if pcm.size == 0:
        raise SttError(422, "no_audio", "El archivo no contiene audio.")
    return pcm


def duration_ms(pcm: np.ndarray) -> int:
    return int(pcm.size * 1000 / RATE)


def wav_bytes(pcm_chunks: list[bytes]) -> bytes:
    """Joins captured WAV chunks into one WAV (for playback and download)."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        for c in pcm_chunks:
            with wave.open(io.BytesIO(c)) as r:
                w.writeframes(r.readframes(r.getnframes()))
    return buf.getvalue()


# ---------------------------------------------------------------- engine

class WhisperEngine:
    name = ENGINE

    def __init__(self) -> None:
        s = get_settings()
        self.model = s.stt_model
        self.root = Path(s.stt_models_dir) / s.stt_model
        self._model = None
        self._lock = threading.Lock()

    def available(self) -> bool:
        return any(self.root.glob("**/model.bin"))

    def _load(self):
        with self._lock:
            if self._model is None:
                if not self.available():
                    raise SttError(503, "stt_not_installed",
                                   "El modelo de transcripción no está instalado en el servidor. Un administrador "
                                   "debe instalarlo con «python -m app.cli stt-download».")
                from faster_whisper import WhisperModel  # noqa: PLC0415 - heavy import, only when needed
                self._model = WhisperModel(self.model, device="cpu", compute_type="int8",
                                           download_root=str(self.root), local_files_only=True,
                                           cpu_threads=get_settings().stt_threads)
            return self._model

    def transcribe(self, pcm: np.ndarray, language: str) -> Iterator[Piece]:
        model = self._load()
        segments, _ = model.transcribe(pcm, language=language or None, vad_filter=True, beam_size=5,
                                       condition_on_previous_text=False)
        for s in segments:
            text = " ".join(s.text.split())
            if text:
                yield Piece(int(s.start * 1000), int(s.end * 1000), text)


def download_model() -> Path:
    """Administrator command: fetches the configured Whisper model once into the local folder."""
    from faster_whisper import WhisperModel  # noqa: PLC0415

    s = get_settings()
    root = Path(s.stt_models_dir) / s.stt_model
    root.mkdir(parents=True, exist_ok=True)
    os.environ["HF_HUB_OFFLINE"] = "0"
    try:
        WhisperModel(s.stt_model, device="cpu", compute_type="int8", download_root=str(root))
    finally:
        os.environ["HF_HUB_OFFLINE"] = "1"
    return root


_engine: Engine | None = None
_override: Engine | None = None


def get_engine() -> Engine:
    global _engine
    if _override is not None:
        return _override
    if _engine is None:
        _engine = WhisperEngine()
    return _engine


def set_engine(engine: Engine | None) -> None:
    """Tests install a stand-in engine."""
    global _override
    _override = engine


def transcribe(pcm: np.ndarray, language: str, on_piece: Callable[[Piece, int], None]) -> int:
    """Runs the engine and reports each piece with progress (0-100). Returns the piece count."""
    total = max(duration_ms(pcm), 1)
    n = 0
    for piece in get_engine().transcribe(pcm, language):
        n += 1
        on_piece(piece, min(99, int(piece.end_ms * 100 / total)))
    return n
