# Part 5: speech spectrograms in Python

Companion files for [How to Make and Read a Speech Spectrogram in Python](https://behavioralsignals.com/python-speech-spectrogram/), part of [The Brutal Truth of Audio Processing](https://behavioralsignals.com/brutal-truth-of-audio-processing/).

`make_spectrogram.py` reads a WAV, computes a Hamming-window power spectrogram (`scipy.signal.spectrogram`), and writes a PNG. Dashed lines mark 300 Hz and 3.4 kHz, the edges of the narrowband telephone band.

## What the three WAVs compare

All three files are the same utterance (CMU ARCTIC, speaker `slt`, `arctic_a0032`, 3.52 s):

| File | Format | What to look for |
| --- | --- | --- |
| `audio/speech-16k.wav` | 16 kHz, 16-bit PCM | Wideband original. Energy continues above 3.4 kHz (fricatives, upper harmonics) and below 300 Hz. |
| `audio/speech-g711-mulaw-8k.wav` | 8 kHz, G.711 μ-law | The same clip limited to the narrowband phone band. Header sample rate is 8 kHz. |
| `audio/speech-g711-upsampled-16k.wav` | 16 kHz, 16-bit PCM | That G.711 clip upsampled back to 16 kHz. The header says 16 kHz; the upper band is empty and energy stops near 3.4–4 kHz. |

The third file is the one that looks like wideband in the header and narrowband in the spectrogram.

## Setup

Python 3. `soundfile` needs the system `libsndfile` library (`libsndfile1` on Debian/Ubuntu).

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

## Quick start

One spectrogram per clip. Arguments are `FILE.wav [WINDOW_MS] [OUT.png]`. The default window is 25 ms. Pass a distinct output name so the three runs do not overwrite each other. PNGs are written in the current directory. Generated PNGs are gitignored; the files in `figures/` are the article images and stay tracked. Bad arguments print the usage text and exit with status 1.

```bash
python make_spectrogram.py audio/speech-16k.wav 25 spectrogram-speech-16k.png
python make_spectrogram.py audio/speech-g711-mulaw-8k.wav 25 spectrogram-g711-mulaw-8k.png
python make_spectrogram.py audio/speech-g711-upsampled-16k.wav 25 spectrogram-g711-upsampled-16k.png
```

Compare the wideband file with the upsampled G.711 file on one shared color scale (this is the comparison in the first figure below, without the annotations):

```bash
python make_spectrogram.py --compare \
  audio/speech-16k.wav \
  audio/speech-g711-upsampled-16k.wav \
  comparison.png
```

Long window (45 ms: harmonics and F0) over short window (5.5 ms: formants F1–F3), on the wideband clip:

```bash
python make_spectrogram.py --windows audio/speech-16k.wav long-vs-short-window.png
```

Header sample rate, share of energy above 4 kHz, share below 300 Hz, and 99% spectral rolloff:

```bash
python make_spectrogram.py --bands \
  audio/speech-16k.wav \
  audio/speech-g711-mulaw-8k.wav \
  audio/speech-g711-upsampled-16k.wav
```

`python make_spectrogram.py --help` prints the full usage text.

## Figures from the post

These PNGs are the annotated figures from the article. `make_spectrogram.py` writes the spectrogram itself; the callout labels are part of the article artwork.

![Original 16 kHz speech above, and the same clip after G.711 μ-law upsampled to 16 kHz below](figures/spectrogram-fullband-vs-g711.png)

Top: the 16 kHz recording, with energy above 3.4 kHz and below 300 Hz. Bottom: the same clip after G.711 μ-law at 8 kHz, upsampled to 16 kHz. The header says 16 kHz, and the band above about 3.4–4 kHz is empty.

![The same 16 kHz clip with a 45 ms window above and a 5.5 ms window below](figures/spectrogram-narrowband-vs-wideband.png)

Top: a 45 ms window, which resolves harmonics spaced at F0. Bottom: a 5.5 ms window, which resolves formants and vocal-fold pulses. Dashed lines are 300 Hz and 3.4 kHz.

## Audio credit

CMU ARCTIC, US English speaker `slt`, utterance `arctic_a0032`. Copyright Language Technologies Institute, Carnegie Mellon University.
