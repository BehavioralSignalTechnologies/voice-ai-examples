#!/usr/bin/env python3
"""Offline Twilio Media Streams framing check for Lesson B3a.

Reads the repository 8 kHz μ-law clip, cuts it into 20 ms frames, base64-encodes
each frame the way Twilio sends ``media.payload``, then decodes and regroups
them. No API key and no call.

Usage:
  python b3a_twilio_sim.py
  python streaming/twilio/b3a_twilio_sim.py [speech-g711-mulaw-8k.wav]
"""

from __future__ import annotations

import base64
import struct
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from streaming.core.audio import (  # noqa: E402
    ChunkBuffer,
    decode_mulaw_b64,
    pcm_duration_seconds,
)

SAMPLE_RATE = 8000
FRAME_MS = 20
CHUNK_MS = 250
FRAME_MULAW_BYTES = SAMPLE_RATE * FRAME_MS // 1000  # 160
_DEFAULT_WAV = (
    _REPO_ROOT
    / "brutal-truth-audio-processing"
    / "part-5-python-spectrogram"
    / "audio"
    / "speech-g711-mulaw-8k.wav"
)


def mulaw_payload(path: Path) -> bytes:
    blob = path.read_bytes()
    if len(blob) < 12 or blob[:4] != b"RIFF" or blob[8:12] != b"WAVE":
        raise ValueError(f"{path} is not a WAV file")
    offset = 12
    while offset + 8 <= len(blob):
        chunk_id, chunk_size = struct.unpack_from("<4sI", blob, offset)
        offset += 8
        payload = blob[offset : offset + chunk_size]
        if chunk_id == b"data":
            return payload
        offset += chunk_size + (chunk_size & 1)
    raise ValueError(f"{path} has no data chunk")


def resolve_wav(argv: list[str]) -> Path:
    if argv:
        return Path(argv[0])
    cwd_candidate = Path("speech-g711-mulaw-8k.wav")
    if cwd_candidate.is_file():
        return cwd_candidate
    return _DEFAULT_WAV


def simulate(path: Path) -> dict[str, float | int]:
    mulaw = mulaw_payload(path)
    frames = [
        mulaw[offset : offset + FRAME_MULAW_BYTES]
        for offset in range(0, len(mulaw), FRAME_MULAW_BYTES)
    ]
    if not frames:
        raise ValueError(f"{path} has no audio frames")
    payloads = [base64.b64encode(frame).decode("ascii") for frame in frames]
    pcm_frames = [decode_mulaw_b64(payload) for payload in payloads]
    buffer = ChunkBuffer(sample_rate=SAMPLE_RATE, chunk_ms=CHUNK_MS)
    full_chunks = 0
    decoded = 0
    for pcm in pcm_frames:
        decoded += len(pcm)
        full_chunks += len(buffer.push(pcm))
    tail = buffer.flush()
    return {
        "media_frames": len(frames),
        "first_frame_mulaw_bytes": len(frames[0]),
        "first_frame_pcm_bytes": len(pcm_frames[0]),
        "decoded_pcm_bytes": decoded,
        "chunk_bytes": buffer.chunk_bytes,
        "full_chunks": full_chunks,
        "tail_bytes": 0 if tail is None else len(tail),
        "duration_s": pcm_duration_seconds(decoded, SAMPLE_RATE),
    }


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    path = resolve_wav(args)
    if not path.is_file():
        print(f"Audio file not found: {path}", file=sys.stderr)
        return 1
    try:
        stats = simulate(path)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    print(f"media_frames={stats['media_frames']}")
    print(f"first_frame_mulaw_bytes={stats['first_frame_mulaw_bytes']}")
    print(f"first_frame_pcm_bytes={stats['first_frame_pcm_bytes']}")
    print(f"decoded_pcm_bytes={stats['decoded_pcm_bytes']}")
    print(f"chunk_bytes={stats['chunk_bytes']}")
    print(f"full_chunks={stats['full_chunks']}")
    print(f"tail_bytes={stats['tail_bytes']}")
    print(f"duration_s={stats['duration_s']:.3f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
