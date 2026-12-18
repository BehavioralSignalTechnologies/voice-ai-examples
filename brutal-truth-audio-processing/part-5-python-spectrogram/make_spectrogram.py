#!/usr/bin/env python3
"""Make speech spectrograms.

Companion script for "How to Make and Read a Speech Spectrogram in Python",
The Brutal Truth of Audio Processing series, Behavioral Signals.
https://behavioralsignals.com/python-speech-spectrogram/

Sample audio: CMU ARCTIC, US English speaker "slt", utterance arctic_a0032.
Copyright © Language Technologies Institute, Carnegie Mellon University.

Install:  python -m pip install numpy scipy matplotlib soundfile

Usage:
  python make_spectrogram.py FILE.wav [WINDOW_MS] [OUT.png]
      One spectrogram of FILE.wav. Default window: 25 ms. Default output: spectrogram.png

  python make_spectrogram.py --windows FILE.wav [OUT.png]
      The same file twice: long window (45 ms, shows harmonics and F0) on top,
      short window (5.5 ms, shows formants F1-F3) below. Default output: long-vs-short-window.png

  python make_spectrogram.py --compare FILE_A.wav FILE_B.wav [OUT.png]
      Two files with the same 25 ms window and one shared color scale, for example
      speech-16k.wav and speech-g711-upsampled-16k.wav. Default output: comparison.png

  python make_spectrogram.py --bands FILE.wav [FILE.wav ...]
      Print the header sample rate and the share of energy above 4 kHz and below 300 Hz.
"""
import sys
import numpy as np
import soundfile as sf
from scipy.signal import spectrogram
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

LONG_MS = 45.0     # long window: sharp frequency, shows harmonics spaced at F0
SHORT_MS = 5.5     # short window: sharp time, shows formants and vocal-fold pulses
GENERAL_MS = 25.0  # general view, for checking bandwidth
RANGE_DB = 75      # color scale runs from -75 dB to 0 dB (the file's peak)


def load(path):
    x, sr = sf.read(path, always_2d=True)
    return x.mean(axis=1), sr          # mix down to mono


def spec_db(x, sr, window_ms, overlap):
    nperseg = int(round(sr * window_ms / 1000))   # window length in samples
    noverlap = int(nperseg * overlap)
    nfft = max(2048, 2 ** int(np.ceil(np.log2(nperseg * 4))))
    f, t, S = spectrogram(x, sr, window="hamming", nperseg=nperseg,
                          noverlap=noverlap, nfft=nfft, mode="psd")
    return f, t, 10 * np.log10(S + 1e-12)


def panel(ax, f, t, D, ref, title, top_khz=None):
    mesh = ax.pcolormesh(t, f / 1000, D - ref, vmin=-RANGE_DB, vmax=0,
                         shading="auto", cmap="magma")
    for hz in (0.3, 3.4):              # edges of the narrowband phone band
        ax.axhline(hz, color="#7fe3ff", linestyle="--", linewidth=1)
    ax.set_ylim(0, top_khz if top_khz else f[-1] / 1000)
    ax.set_ylabel("Frequency (kHz)")
    if title:
        ax.set_title(title, loc="left")
    return mesh


def single(path, window_ms, out):
    x, sr = load(path)
    f, t, D = spec_db(x, sr, window_ms, 0.75)
    fig, ax = plt.subplots(figsize=(12, 5))
    mesh = panel(ax, f, t, D, D.max(), f"{path}: {sr} Hz, {window_ms:g} ms window")
    ax.set_xlabel("Time (s)")
    fig.colorbar(mesh, ax=ax, label="Level (dB, relative to peak)")
    fig.tight_layout()
    fig.savefig(out, dpi=150)
    print("wrote", out)


def two_panels(top, bottom, out):
    """top and bottom are (path, window_ms, overlap, title)."""
    a_path, a_ms, a_ov, a_title = top
    b_path, b_ms, b_ov, b_title = bottom
    xa, sr = load(a_path)
    xb, sr_b = load(b_path)
    a = spec_db(xa, sr, a_ms, a_ov)
    b = spec_db(xb, sr_b, b_ms, b_ov)
    ref = a[2].max() if a_path != b_path else max(a[2].max(), b[2].max())
    top_khz = min(8, sr / 2000, sr_b / 2000)
    fig, axes = plt.subplots(2, 1, figsize=(12, 8), sharex=True)
    panel(axes[0], *a, ref, a_title, top_khz)
    m = panel(axes[1], *b, ref, b_title, top_khz)
    axes[1].set_xlabel("Time (s)")
    fig.colorbar(m, ax=axes, label="Level (dB, relative to peak)")
    fig.savefig(out, dpi=150)
    print("wrote", out)


def bands(paths):
    for path in paths:
        x, sr = load(path)
        n = 1024
        frames = np.lib.stride_tricks.sliding_window_view(x, n)[:: n // 2]
        power = (np.abs(np.fft.rfft(frames * np.hanning(n), axis=1)) ** 2).mean(axis=0)
        freqs = np.fft.rfftfreq(n, 1 / sr)
        total = power.sum()
        above = power[freqs > 4000].sum() / total
        below = power[freqs < 300].sum() / total
        rolloff = freqs[np.searchsorted(np.cumsum(power) / total, 0.99)]
        flag = "likely narrowband / upsampled" if above < 1e-4 else "wideband content present"
        print(path)
        print("  header sample rate:", sr, "Hz")
        print("  share above 4 kHz:", f"{above:.2e}")
        print("  share below 300 Hz:", f"{below:.3f}")
        print("  99% rolloff:", f"{rolloff:.0f}", "Hz")
        print("  flag:", flag)


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return
    if argv[0] == "--windows":
        path = argv[1]
        out = argv[2] if len(argv) > 2 else "long-vs-short-window.png"
        two_panels((path, LONG_MS, 0.875, f"Long window ({LONG_MS:g} ms): harmonics, F0"),
                   (path, SHORT_MS, 0.875, f"Short window ({SHORT_MS:g} ms): formants F1-F3"), out)
    elif argv[0] == "--compare":
        a, b = argv[1], argv[2]
        out = argv[3] if len(argv) > 3 else "comparison.png"
        two_panels((a, GENERAL_MS, 0.875, f"{a}: {GENERAL_MS:g} ms window"),
                   (b, GENERAL_MS, 0.875, f"{b}: {GENERAL_MS:g} ms window"), out)
    elif argv[0] == "--bands":
        bands(argv[1:])
    else:
        path = argv[0]
        window_ms = float(argv[1]) if len(argv) > 1 else GENERAL_MS
        out = argv[2] if len(argv) > 2 else "spectrogram.png"
        single(path, window_ms, out)


if __name__ == "__main__":
    main(sys.argv[1:])
