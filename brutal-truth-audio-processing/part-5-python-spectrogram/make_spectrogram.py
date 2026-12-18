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

  python make_spectrogram.py -h
      Print this help and exit 0. Bad arguments print this help to stderr and exit 1.
"""
import os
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
    if nperseg < 2:
        raise ValueError(f"window of {window_ms:g} ms is too short ({nperseg} samples)")
    if nperseg > len(x):
        raise ValueError(
            f"window of {window_ms:g} ms is {nperseg} samples, "
            f"but the signal is only {len(x)} samples"
        )
    noverlap = int(nperseg * overlap)
    nfft = max(2048, 2 ** int(np.ceil(np.log2(nperseg * 4))))
    f, t, S = spectrogram(x, sr, window="hamming", nperseg=nperseg,
                          noverlap=noverlap, nfft=nfft, mode="psd")
    return f, t, 10 * np.log10(S + 1e-12)


def shared_ref(a_db, b_db):
    """Peak dB across both spectrograms, so the louder file sets the color scale."""
    ref = max(a_db.max(), b_db.max())
    if not np.isfinite(ref) or ref == 0:
        return 0.0
    return ref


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
    name = os.path.basename(path)
    mesh = panel(ax, f, t, D, D.max(), f"{name}: {sr} Hz, {window_ms:g} ms window")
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
    ref = shared_ref(a[2], b[2])
    top_khz = min(8, sr / 2000, sr_b / 2000)
    fig, axes = plt.subplots(2, 1, figsize=(12, 8), sharex=True)
    panel(axes[0], *a, ref, a_title, top_khz)
    m = panel(axes[1], *b, ref, b_title, top_khz)
    axes[1].set_xlabel("Time (s)")
    fig.colorbar(m, ax=axes, label="Level (dB, relative to peak)")
    fig.savefig(out, dpi=150)
    print("wrote", out)


def bands(paths):
    status = 0
    for path in paths:
        x, sr = load(path)
        if len(x) < 2:
            unit = "sample" if len(x) == 1 else "samples"
            print(f"error: {path}: signal is {len(x)} {unit}; need at least 2",
                  file=sys.stderr)
            status = 1
            continue
        n = 1024 if len(x) >= 1024 else len(x)   # short clips: clamp to the signal
        frames = np.lib.stride_tricks.sliding_window_view(x, n)[:: n // 2]
        power = (np.abs(np.fft.rfft(frames * np.hanning(n), axis=1)) ** 2).mean(axis=0)
        freqs = np.fft.rfftfreq(n, 1 / sr)
        total = float(power.sum())
        print(path)
        print("  header sample rate:", sr, "Hz")
        if not np.isfinite(total) or total <= 0:
            print("  share above 4 kHz: n/a")
            print("  share below 300 Hz: n/a")
            print("  99% rolloff: n/a")
            print("  flag: silence (no energy)")
            continue
        above = power[freqs > 4000].sum() / total
        below = power[freqs < 300].sum() / total
        rolloff = freqs[np.searchsorted(np.cumsum(power) / total, 0.99)]
        flag = "likely narrowband / upsampled" if above < 1e-4 else "wideband content present"
        print("  share above 4 kHz:", f"{above:.2e}")
        print("  share below 300 Hz:", f"{below:.3f}")
        print("  99% rolloff:", f"{rolloff:.0f}", "Hz")
        print("  flag:", flag)
    return status


def fail(msg):
    print(f"error: {msg}", file=sys.stderr)
    print(__doc__, file=sys.stderr)
    return 1


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if argv[0].startswith("-") and argv[0] not in ("--windows", "--compare", "--bands"):
        return fail(f"unknown option {argv[0]}")
    try:
        if argv[0] == "--windows":
            if len(argv) not in (2, 3):
                return fail("--windows expects FILE.wav and an optional OUT.png")
            path = argv[1]
            out = argv[2] if len(argv) == 3 else "long-vs-short-window.png"
            two_panels((path, LONG_MS, 0.875, f"Long window ({LONG_MS:g} ms): harmonics, F0"),
                       (path, SHORT_MS, 0.875, f"Short window ({SHORT_MS:g} ms): formants F1-F3"), out)
        elif argv[0] == "--compare":
            if len(argv) not in (3, 4):
                return fail("--compare expects FILE_A.wav FILE_B.wav and an optional OUT.png")
            a, b = argv[1], argv[2]
            out = argv[3] if len(argv) == 4 else "comparison.png"
            two_panels((a, GENERAL_MS, 0.875, f"{os.path.basename(a)}: {GENERAL_MS:g} ms window"),
                       (b, GENERAL_MS, 0.875, f"{os.path.basename(b)}: {GENERAL_MS:g} ms window"), out)
        elif argv[0] == "--bands":
            if len(argv) < 2:
                return fail("--bands expects one or more FILE.wav paths")
            return bands(argv[1:])
        else:
            if len(argv) > 3:
                return fail("expected FILE.wav [WINDOW_MS] [OUT.png]")
            path = argv[0]
            if len(argv) > 1:
                try:
                    window_ms = float(argv[1])
                except ValueError:
                    return fail(f"WINDOW_MS must be a number, got {argv[1]!r}")
                if not np.isfinite(window_ms) or window_ms <= 0:
                    return fail("WINDOW_MS must be a positive number of milliseconds")
            else:
                window_ms = GENERAL_MS
            out = argv[2] if len(argv) > 2 else "spectrogram.png"
            single(path, window_ms, out)
    except (sf.SoundFileError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
