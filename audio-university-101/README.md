# Audio Programming 101 helpers

Reference scripts for Audio Programming 101. They use the repository sample WAVs under `brutal-truth-audio-processing/part-5-python-spectrogram/audio/`. None of these commands needs an API key.

| File | Lesson | What it does |
| --- | --- | --- |
| `lesson_01_inspect_wav.py` | 1.1 Inspect a WAV | Walk the RIFF chunks, then read linear PCM with the stdlib `wave` module |
| `lesson_b1_frames.py` | B1 Chunking and silence | Read 20 ms frames, gather 100 ms chunks, and mark quiet chunks |
| `capstone_score.py` | Capstone | Score one vendor CSV against an answer key |
| `labels.csv` | Capstone | Sample `file,truth,pred,status,condition` rows |

`lesson_01_inspect_wav.py` defaults to `speech-16k.wav` in the current directory. Pass a path when you run it from the repository root. The stdlib `wave` module reads linear PCM only; a G.711 μ-law file still prints the RIFF header, then reports the `wave` error and exits 0.

`lesson_b1_frames.py` adds the repository root to `sys.path` so `streaming.core.audio` imports from this folder or from `streaming/`. Pass the WAV path as the first argument.

## Run

From the repository root, with `streaming/requirements.txt` installed (`lesson_b1_frames.py` imports `streaming.core`):

```bash
python audio-university-101/lesson_01_inspect_wav.py \
  brutal-truth-audio-processing/part-5-python-spectrogram/audio/speech-16k.wav

python audio-university-101/lesson_01_inspect_wav.py \
  brutal-truth-audio-processing/part-5-python-spectrogram/audio/speech-g711-mulaw-8k.wav

python audio-university-101/lesson_b1_frames.py \
  brutal-truth-audio-processing/part-5-python-spectrogram/audio/speech-16k.wav

python audio-university-101/capstone_score.py audio-university-101/labels.csv
```

## Tests

```bash
pytest audio-university-101/tests
```
