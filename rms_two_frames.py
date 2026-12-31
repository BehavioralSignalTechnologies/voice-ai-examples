# rms_two_frames.py  (Audio University 102, lesson 102.1 lab)
# Prints the plain average, the RMS and the RMS level in dBFS of two 20 ms frames.
# Frames are counted from the start of the file, as the splitter counts them.
import math
import struct
import sys
import wave
from pathlib import Path

if len(sys.argv) < 2:
    print("Usage: python rms_two_frames.py <wav_path>", file=sys.stderr)
    raise SystemExit(2)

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

w = wave.open(path)
sr = w.getframerate()
samples = struct.unpack("<%dh" % w.getnframes(), w.readframes(w.getnframes()))
FRAME = sr * 20 // 1000          # 320 samples at 16 kHz

for start_s in (42.82, 8.12):
    first = round(start_s * sr)
    frame = samples[first:first + FRAME]
    plain = sum(frame) / len(frame)
    rms = math.sqrt(sum(x * x for x in frame) / len(frame))
    dbfs = 20 * math.log10(rms / 32768)
    print("%.2f s: %d samples, plain average %.0f, RMS %.0f, %.1f dBFS"
          % (start_s, len(frame), plain, rms, dbfs))
