#!/usr/bin/env python3
"""Offline Plivo Audio Streaming framing check for Lesson B3b.

Replays an 8 kHz PCM clip and a 16 kHz PCM clip as 20 ms base64 media frames,
the way Plivo sends ``audio/x-l16``, then base64-decodes and regroups them
with ``ChunkBuffer``. No API key and no call.

``g711-decoded-8k.wav`` is the repository μ-law sample decoded to 8 kHz 16-bit
PCM. The 16 kHz clip is ``speech-16k.wav``.

Usage:
  python b3b_plivo_sim.py
  python streaming/plivo/b3b_plivo_sim.py
"""

from __future__ import annotations

import base64
import sys
import wave
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from streaming.core.audio import (  # noqa: E402
    ChunkBuffer,
    decode_mulaw,
    pcm_duration_seconds,
)

FRAME_MS = 20
CHUNK_MS = 250
_AUDIO = (
    _REPO_ROOT
    / "brutal-truth-audio-processing"
    / "part-5-python-spectrogram"
    / "audio"
)
_MULAW_WAV = _AUDIO / "speech-g711-mulaw-8k.wav"
_PCM16_WAV = _AUDIO / "speech-16k.wav"


def _wav_pcm(path: Path) -> tuple[int, bytes]:
    with wave.open(str(path), "rb") as wf:
        if wf.getnchannels() != 1 or wf.getsampwidth() != 2:
            raise ValueError(f"{path} is not mono 16-bit PCM")
        return wf.getframerate(), wf.readframes(wf.getnframes())


def _mulaw_data(path: Path) -> bytes:
    blob = path.read_bytes()
    offset = 12
    while offset + 8 <= len(blob):
        chunk_id = blob[offset : offset + 4]
        chunk_size = int.from_bytes(blob[offset + 4 : offset + 8], "little")
        offset += 8
        payload = blob[offset : offset + chunk_size]
        if chunk_id == b"data":
            return payload
        offset += chunk_size + (chunk_size & 1)
    raise ValueError(f"{path} has no data chunk")


def decoded_g711_8k() -> tuple[int, bytes]:
    """Return 8 kHz 16-bit PCM decoded from the repository μ-law clip."""
    return 8000, decode_mulaw(_mulaw_data(_MULAW_WAV))


def simulate_pcm(sample_rate: int, pcm: bytes) -> dict[str, float | int]:
    frame_bytes = sample_rate * FRAME_MS // 1000 * 2
    frames = [pcm[offset : offset + frame_bytes] for offset in range(0, len(pcm), frame_bytes)]
    if not frames:
        raise ValueError("clip has no audio frames")
    payloads = [base64.b64encode(frame).decode("ascii") for frame in frames]
    decoded_frames = [base64.b64decode(payload) for payload in payloads]
    buffer = ChunkBuffer(sample_rate=sample_rate, chunk_ms=CHUNK_MS)
    full_chunks = 0
    decoded = 0
    for frame in decoded_frames:
        decoded += len(frame)
        full_chunks += len(buffer.push(frame))
    tail = buffer.flush()
    return {
        "sample_rate": sample_rate,
        "media_frames": len(frames),
        "first_frame_pcm_bytes": len(decoded_frames[0]),
        "pcm_bytes": decoded,
        "chunk_bytes": buffer.chunk_bytes,
        "full_chunks": full_chunks,
        "tail_bytes": 0 if tail is None else len(tail),
        "duration_s": pcm_duration_seconds(decoded, sample_rate),
    }


def _print_clip(name: str, stats: dict[str, float | int]) -> None:
    print(name)
    print(f"sample_rate={stats['sample_rate']}")
    print(f"media_frames={stats['media_frames']}")
    print(f"first_frame_pcm_bytes={stats['first_frame_pcm_bytes']}")
    print(f"pcm_bytes={stats['pcm_bytes']}")
    print(f"chunk_bytes={stats['chunk_bytes']}")
    print(f"full_chunks={stats['full_chunks']}")
    print(f"tail_bytes={stats['tail_bytes']}")
    print(f"duration_s={stats['duration_s']:.3f}")


def main(argv: list[str] | None = None) -> int:
    del argv
    if not _MULAW_WAV.is_file():
        print(f"Audio file not found: {_MULAW_WAV}", file=sys.stderr)
        return 1
    if not _PCM16_WAV.is_file():
        print(f"Audio file not found: {_PCM16_WAV}", file=sys.stderr)
        return 1
    try:
        rate8, pcm8 = decoded_g711_8k()
        rate16, pcm16 = _wav_pcm(_PCM16_WAV)
        stats8 = simulate_pcm(rate8, pcm8)
        stats16 = simulate_pcm(rate16, pcm16)
    except (ValueError, wave.Error) as exc:
        print(exc, file=sys.stderr)
        return 1
    _print_clip("g711-decoded-8k.wav", stats8)
    print()
    _print_clip("speech-16k.wav", stats16)
    return 0


if __name__ == "__main__":
    sys.exit(main())
