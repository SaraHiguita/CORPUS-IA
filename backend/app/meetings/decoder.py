"""Media decoder, run in a separate, isolated process (``python -I decoder.py <max_seconds>``).

Reads an audio or video file from stdin and writes its first audio track to stdout as raw
16 kHz mono signed 16-bit PCM. Parsing untrusted containers is the riskiest thing the meeting
module does, so it happens here: no application code, settings, keys or database are loaded in
this process, it gets only the bytes, it is killed on a timeout, and a crash here cannot take the
server down. Exit codes: 0 ok, 2 bad usage, 3 no audio track, 4 too long, 5 unreadable.
"""

import io
import sys

RATE = 16_000
BYTES_PER_SECOND = RATE * 2


def main() -> int:
    if len(sys.argv) != 2 or not sys.argv[1].isdigit():
        return 2
    max_bytes = int(sys.argv[1]) * BYTES_PER_SECOND
    data = sys.stdin.buffer.read()
    try:
        import av  # noqa: PLC0415  (imported here so a usage error never loads native code)

        with av.open(io.BytesIO(data), mode="r") as container:
            if not container.streams.audio:
                return 3
            stream = container.streams.audio[0]
            resampler = av.AudioResampler(format="s16", layout="mono", rate=RATE)
            out = sys.stdout.buffer
            written = 0

            def emit(frames) -> bool:
                nonlocal written
                for f in frames:
                    chunk = f.to_ndarray().tobytes()
                    written += len(chunk)
                    if written > max_bytes:
                        return False
                    out.write(chunk)
                return True

            for frame in container.decode(stream):
                if not emit(resampler.resample(frame)):
                    return 4
            if not emit(resampler.resample(None)):
                return 4
            out.flush()
    except Exception:  # noqa: BLE001 - any parser failure is "unreadable"; details never leave the process
        return 5
    return 0


if __name__ == "__main__":
    sys.exit(main())
