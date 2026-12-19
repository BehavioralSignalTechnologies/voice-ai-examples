# lesson_01_inspect_wav.py  (Audio Programming 101, Lesson 1.1)
import struct
import sys
import wave

FORMATS = {1: "PCM (linear)", 7: "G.711 mu-law"}
if len(sys.argv) < 2:
    print(
        "Usage: python audio-university-101/lesson_01_inspect_wav.py <wav_path>",
        file=sys.stderr,
    )
    raise SystemExit(2)
path = sys.argv[1]

# 1. Walk the RIFF chunks with struct: header first, then each chunk
blob = open(path, "rb").read()
riff, size, wave_id = struct.unpack_from("<4sI4s", blob, 0)
print("chunk id:", riff.decode(), "| format:", wave_id.decode())
print("file size field:", size, "bytes (file length minus 8)")

offset = 12
while offset + 8 <= len(blob):
    chunk_id, chunk_size = struct.unpack_from("<4sI", blob, offset)
    print("chunk %-4s %7d bytes" % (chunk_id.decode(), chunk_size))
    if chunk_id == b"fmt ":
        fmt, ch, sr, byte_rate, align, bits = struct.unpack_from(
            "<HHIIHH", blob, offset + 8)
        print("  audio format: %d = %s" % (fmt, FORMATS.get(fmt, "other")))
        print("  channels:", ch)
        print("  sample rate:", sr, "Hz")
        print("  byte rate:", byte_rate, "bytes/s")
        print("  bits per sample:", bits)
    offset += 8 + chunk_size + (chunk_size & 1)   # chunks are word-aligned

# 2. Read the samples with the stdlib wave module (linear PCM only)
try:
    with wave.open(path, "rb") as w:
        frames = w.readframes(w.getnframes())
        n, sr, width = w.getnframes(), w.getframerate(), w.getsampwidth()
except wave.Error as exc:
    print("wave module:", exc)
    sys.exit(0)

print("frames:", n)
print("duration: %.3f s" % (n / sr))
samples = struct.unpack("<%dh" % (len(frames) // width), frames)
print("first 8 samples:", list(samples[:8]))
peak = max(abs(s) for s in samples)
print("peak sample: %d (%.1f%% of full scale)" % (peak, 100 * peak / 32768))
