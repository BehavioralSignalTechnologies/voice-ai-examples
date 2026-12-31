# lesson_b1_split_segments.py  (Audio Programming 101, Lesson B1 addition)
# Run from the repository root. This script imports streaming.core, so install
# streaming/requirements.txt first.
import math
import struct
import sys
import wave
from pathlib import Path

if len(sys.argv) < 2:
    print(
        "Usage: python audio-university-101/lesson_b1_split_segments.py <wav_path> [out_dir]",
        file=sys.stderr,
    )
    raise SystemExit(2)

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # repo root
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
out_dir = Path(sys.argv[2]) if len(sys.argv) > 2 else None
FRAME_MS = 20         # level is measured on 20 ms frames
THRESHOLD = -40.0     # dBFS; frames below this count as quiet
MIN_SILENCE_MS = 300  # a quiet stretch this long or longer is a split point
PAD_MS = 100          # keep this much audio before and after each segment
MIN_SPEECH_MS = 200   # drop segments shorter than this (clicks, breaths)

def rms_dbfs(pcm):
    """RMS level of 16-bit PCM, in dB relative to full scale."""
    n = len(pcm) // 2
    samples = struct.unpack("<%dh" % n, pcm)
    rms = math.sqrt(sum(s * s for s in samples) / n) if n else 0.0
    return 20 * math.log10(rms / 32768) if rms > 0 else -120.0

sr, frames = iter_wav_chunks(path, chunk_ms=FRAME_MS)
frames = list(frames)
pcm = b"".join(frames)
quiet = [rms_dbfs(f) < THRESHOLD for f in frames]
n_frames = len(frames)
total_s = len(pcm) / 2 / sr
bytes_per_frame = sr * FRAME_MS // 1000 * 2

# 1. Find runs of quiet frames, as (first quiet frame, first frame after the run).
runs, start = [], None
for i in range(n_frames + 1):
    if i < n_frames and quiet[i]:
        start = i if start is None else start
    elif start is not None:
        runs.append((start, i))
        start = None

# 2. Keep only the quiet runs long enough to split on.
splits = [(a, b) for a, b in runs if (b - a) * FRAME_MS >= MIN_SILENCE_MS]

# 3. Speech is whatever lies between those silences.
segments, pos = [], 0
for a, b in splits:
    if a > pos:
        segments.append([pos, a])
    pos = b
if pos < n_frames:
    segments.append([pos, n_frames])

# 4. Add padding, but never past the middle of the silence between two segments.
pad = PAD_MS // FRAME_MS
original = [tuple(seg) for seg in segments]   # boundaries before padding
for k, seg in enumerate(segments):
    a, b = seg
    if k > 0:                                   # silence before this segment
        prev_end = original[k - 1][1]
        seg[0] = max(a - pad, (prev_end + a) // 2)
    if k + 1 < len(segments):                   # silence after this segment
        next_start = original[k + 1][0]
        seg[1] = min(b + pad, (b + next_start + 1) // 2)

# 5. Drop very short segments.
segments = [(a, b) for a, b in segments if (b - a) * FRAME_MS >= MIN_SPEECH_MS]

print("sample rate: %d Hz, duration: %.2f s, %d frames of %d ms" % (sr, total_s, n_frames, FRAME_MS))
print("quiet runs: %d, long enough to split (>= %d ms): %d" % (len(runs), MIN_SILENCE_MS, len(splits)))
print("speech segments: %d" % len(segments))

if out_dir:
    out_dir.mkdir(parents=True, exist_ok=True)
for k, (a, b) in enumerate(segments, 1):
    start_s = a * FRAME_MS / 1000
    end_s = min(b * FRAME_MS / 1000, total_s)
    line = "segment %d: %.2f-%.2f s (%.2f s)" % (k, start_s, end_s, end_s - start_s)
    if out_dir:
        name = out_dir / ("segment_%02d.wav" % k)
        with wave.open(str(name), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(sr)
            w.writeframes(pcm[a * bytes_per_frame:b * bytes_per_frame])
        line += "  saved " + name.name
    print(line)
