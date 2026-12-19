# lesson_b1_frames.py  (Audio Programming 101, Lesson B1)
# Run from the repository root. This script imports streaming.core, so install
# streaming/requirements.txt first.
import math
import struct
import sys
from pathlib import Path

if len(sys.argv) < 2:
    print(
        "Usage: python audio-university-101/lesson_b1_frames.py <wav_path>",
        file=sys.stderr,
    )
    raise SystemExit(2)

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # repo root
from streaming.core.audio import ChunkBuffer, frames_per_chunk, iter_wav_chunks

path = sys.argv[1]
FRAME_MS = 20      # what a telephony socket usually delivers
CHUNK_MS = 100     # what we gather before looking at the level
THRESHOLD = -40.0  # dBFS; tune it on your own audio

# Read the file as 20 ms frames. iter_wav_chunks also decodes G.711 mu-law WAV.
sr, frames = iter_wav_chunks(path, chunk_ms=FRAME_MS)
print("sample rate:", sr, "Hz")
for ms in (FRAME_MS, CHUNK_MS):
    n = frames_per_chunk(sr, ms)
    print("%d ms: %d samples, %d bytes" % (ms, n, n * 2))

def rms_dbfs(pcm):
    """RMS level of 16-bit PCM, in dB relative to full scale."""
    n = len(pcm) // 2
    samples = struct.unpack("<%dh" % n, pcm)
    rms = math.sqrt(sum(s * s for s in samples) / n) if n else 0.0
    return 20 * math.log10(rms / 32768) if rms > 0 else -120.0

buf = ChunkBuffer(sr, chunk_ms=CHUNK_MS)   # gathers 20 ms frames into 100 ms chunks
levels = []
for frame in frames:
    for chunk in buf.push(frame):         # zero or more complete 100 ms chunks
        levels.append(rms_dbfs(chunk))
tail = buf.flush()                        # leftover shorter than one chunk
if tail:
    levels.append(rms_dbfs(tail))

quiet = [db < THRESHOLD for db in levels]
print("chunks of %d ms: %d" % (CHUNK_MS, len(levels)))
print("level range: %.1f to %.1f dBFS" % (min(levels), max(levels)))
print("quiet chunks (below %.0f dBFS): %d" % (THRESHOLD, sum(quiet)))
print("first 12 levels:", " ".join("%.0f" % db for db in levels[:12]))

runs, start = [], None                    # group neighbouring quiet chunks
for i in range(len(levels) + 1):
    if i < len(levels) and quiet[i]:
        start = i if start is None else start
    elif start is not None:
        runs.append((start * CHUNK_MS / 1000, i * CHUNK_MS / 1000))
        start = None
print("quiet stretches (s):", ", ".join("%.1f-%.1f" % r for r in runs))
