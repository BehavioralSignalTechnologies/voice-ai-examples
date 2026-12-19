# lesson_03_g711.py  (Audio Programming 101, Lesson 1.3)
import sys
import numpy as np, soundfile as sf

def band_check(path):
    x, sr = sf.read(path, always_2d=True)
    x = x.mean(axis=1)                      # mix down to mono
    n = 1024
    frames = np.lib.stride_tricks.sliding_window_view(x, n)[:: n // 2]
    spec = np.abs(np.fft.rfft(frames * np.hanning(n), axis=1)) ** 2
    power = spec.mean(axis=0)
    freqs = np.fft.rfftfreq(n, 1 / sr)
    total = power.sum()
    print(path)
    print("  sample rate:", sr)
    print("  share above 4 kHz: %.5f" % (power[freqs > 4000].sum() / total))
    print("  share below 300 Hz: %.4f" % (power[freqs < 300].sum() / total))
    roll = freqs[np.searchsorted(np.cumsum(power) / total, 0.99)]
    print("  99%% rolloff (Hz): %.0f" % roll)

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python audio-university-101/lesson_03_g711.py <wav_path> [<wav_path> ...]", file=sys.stderr)
        raise SystemExit(2)
    for p in sys.argv[1:]:
        band_check(p)
