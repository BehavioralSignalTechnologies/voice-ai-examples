# list_quiet_stretches.py  (Audio University 102, lesson 102.2 lab)
# Lists the quiet stretches in a WAV: runs of 20 ms frames whose RMS level is below -40 dBFS.
# Uses the same rms_dbfs calculation and the same 20 ms frames as lesson_b1_split_segments.py.
# Run from the repository root. This script imports streaming.core, so install
# streaming/requirements.txt first.
import math
import struct
import sys
from pathlib import Path

if len(sys.argv) < 2:
    print("Usage: python list_quiet_stretches.py <wav_path> [from_s] [to_s]", file=sys.stderr)
    raise SystemExit(2)

sys.path.insert(0, ".")  # repo root
from streaming.core.audio import iter_wav_chunks

path = sys.argv[1]
if not Path(path).is_file():
    print(
        "Could not find the practice clip: %s\n"
        "This repository does not include that audio. "
        'Make your own 49-second cut as described in "Get the practice clip" in the README.'
        % path,
        file=sys.stderr,
    )
    raise SystemExit(1)
from_s = float(sys.argv[2]) if len(sys.argv) > 2 else 0.0
to_s = float(sys.argv[3]) if len(sys.argv) > 3 else float("inf")
FRAME_MS = 20
THRESHOLD = -40.0

def rms_dbfs(pcm):
    """RMS level of 16-bit PCM, in dB relative to full scale."""
    n = len(pcm) // 2
    samples = struct.unpack("<%dh" % n, pcm)
    rms = math.sqrt(sum(s * s for s in samples) / n) if n else 0.0
    return 20 * math.log10(rms / 32768) if rms > 0 else -120.0

sr, frames = iter_wav_chunks(path, chunk_ms=FRAME_MS)
quiet = [rms_dbfs(f) < THRESHOLD for f in frames]

runs, start = [], None
for i in range(len(quiet) + 1):
    if i < len(quiet) and quiet[i]:
        start = i if start is None else start
    elif start is not None:
        runs.append((start, i))
        start = None

shown = 0
for a, b in runs:
    start_s, end_s = a * FRAME_MS / 1000, b * FRAME_MS / 1000
    if end_s > from_s and start_s < to_s:          # the stretch overlaps the window
        print("quiet %.2f-%.2f s  %d ms" % (start_s, end_s, (b - a) * FRAME_MS))
        shown += 1
print("quiet stretches in %.2f-%.2f s: %d (whole file: %d)" % (from_s, min(to_s, len(quiet) * FRAME_MS / 1000), shown, len(runs)))
