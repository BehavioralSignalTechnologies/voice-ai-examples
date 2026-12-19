# Audio Programming 101 helpers

Reference scripts for Audio Programming 101. They use the repository sample WAVs under `brutal-truth-audio-processing/part-5-python-spectrogram/audio/`. None of these commands needs an API key.

| File | Lesson | What it does |
| --- | --- | --- |
| `lesson_01_inspect_wav.py` | 1.1 Inspect a WAV | Walk the RIFF chunks, then read linear PCM with the stdlib `wave` module |
| `lesson_03_g711.py` | 1.3 G.711 vs 16 kHz PCM | Measure band energy, the share above 4 kHz, and the 99% rolloff |
| `lesson_b1_frames.py` | B1 Chunking and silence | Read 20 ms frames, gather 100 ms chunks, and mark quiet chunks |
| `capstone_score.py` | Capstone | Score one vendor CSV against an answer key |
| `labels.csv` | Capstone | Sample `file,truth,pred,status,condition` rows |

Pass the WAV path to `lesson_01_inspect_wav.py`. The stdlib `wave` module reads linear PCM only; a G.711 μ-law file still prints the RIFF header, then reports the `wave` error and exits 0.

`lesson_03_g711.py` needs `numpy` and `soundfile`. It prints the sample rate, the share of energy above 4 kHz, the share below 300 Hz, and the 99% rolloff. Both repository 16 kHz clips report 16000 Hz; the upsampled G.711 clip has almost no energy above 4 kHz.

`lesson_b1_frames.py` adds the repository root to `sys.path` so `streaming.core.audio` imports when you run it from the repository root. Pass the WAV path as the first argument.

## Run

From the repository root. Install `numpy` and `soundfile` for `lesson_03_g711.py`. Install `streaming/requirements.txt` for `lesson_b1_frames.py`, which imports `streaming.core`:

```bash
python audio-university-101/lesson_01_inspect_wav.py \
  brutal-truth-audio-processing/part-5-python-spectrogram/audio/speech-16k.wav

python audio-university-101/lesson_01_inspect_wav.py \
  brutal-truth-audio-processing/part-5-python-spectrogram/audio/speech-g711-mulaw-8k.wav

python audio-university-101/lesson_03_g711.py \
  brutal-truth-audio-processing/part-5-python-spectrogram/audio/speech-16k.wav \
  brutal-truth-audio-processing/part-5-python-spectrogram/audio/speech-g711-upsampled-16k.wav

python audio-university-101/lesson_b1_frames.py \
  brutal-truth-audio-processing/part-5-python-spectrogram/audio/speech-16k.wav

python audio-university-101/capstone_score.py audio-university-101/labels.csv
```

## Tests

```bash
pytest audio-university-101/tests
```
