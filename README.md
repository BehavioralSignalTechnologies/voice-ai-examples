# voice-ai-examples

<p align="center"><img src="https://raw.githubusercontent.com/BehavioralSignalTechnologies/behavioralsignals-python/main/assets/logo.png" alt="Behavioral Signal Technologies"/></p>

<div align="center">

[![Discord](https://badgen.net/discord/members/fxjRrbMH3Q/?color=8978cc&icon=discord)](https://discord.com/invite/fxjRrbMH3Q)
[![X](https://badgen.net/badge/b/behavioralsignals/icon?icon=twitter&label&color=black)](https://x.com/behaviorsignals)
[![readme.io](https://badgen.net/badge/readme.io/Documentation/?color=black)](https://docs.behavioralsignals.com/)
[![CI](https://github.com/BehavioralSignalTechnologies/voice-ai-examples/actions/workflows/ci.yml/badge.svg)](https://github.com/BehavioralSignalTechnologies/voice-ai-examples/actions/workflows/ci.yml)
[![Python](https://badgen.net/badge/python/3.10+/blue)](https://www.python.org/)
[![License](https://badgen.net/badge/license/MIT/blue)](https://github.com/BehavioralSignalTechnologies/voice-ai-examples/blob/main/LICENSE)

</div>

Example code and sample audio for [The Brutal Truth of Audio Processing](https://behavioralsignals.com/brutal-truth-of-audio-processing/) and real-time streaming from Behavioral Signals.

## Examples

- [Part 5: speech spectrograms in Python](brutal-truth-audio-processing/part-5-python-spectrogram/) — companion script for [How to Make and Read a Speech Spectrogram in Python](https://behavioralsignals.com/python-speech-spectrogram/). It plots a 16 kHz wideband clip, the same clip as G.711 μ-law at 8 kHz, and that G.711 clip upsampled back to 16 kHz.
- [Streaming core and sample-file runner](streaming/) — frame a WAV and send 16-bit PCM to Behavioral Signals over gRPC. `--dry-run` needs no API key.
- [Twilio Media Streams bridge](streaming/twilio/) — receive Twilio call audio on a local WebSocket, decode 8 kHz μ-law, and forward each track over gRPC.
- [Plivo Audio Streaming bridge](streaming/plivo/) — receive Plivo call audio on a local WebSocket, keep the declared PCM or μ-law format, and forward each track over gRPC.
- [Audio Programming 101 helpers](audio-university-101/) — inspect a WAV, check G.711 bandwidth, regroup 20 ms frames, and score a capstone CSV. These scripts need no API key.

## Audio University 102: RMS, silence detection and splitting

All three labs use `audio-university-101/audio/library-after-vase.wav`, a 49.00-second excerpt (16 kHz, 16-bit mono) of the library scene after the vase crash. The clip is not in this repository; make your own cut as described below.

### Get the practice clip

The clip is not included because the film is under copyright (© Warner Bros. Entertainment Inc.). Readers make their own 49-second cut from the publicly posted Movieclips video [Gone with the Wind (1/6) Movie CLIP - Scarlett Meets Rhett (1939) HD](https://www.youtube.com/watch?v=lrhNPS4nbmQ). Obtain the audio however you lawfully can.

Exact cut, verified sample-exact against the lesson file: start 1:24.000 (84.000 s), end 2:13.000 (133.000 s), duration 49.000 s, converted to 16 kHz mono 16-bit PCM WAV.

```bash
ffmpeg -i scarlett-meets-rhett.m4a -ss 84 -t 49 -ac 1 -ar 16000 -sample_fmt s16 audio-university-101/audio/library-after-vase.wav
```

The lesson numbers match only for this exact cut. Small differences are expected if your source audio was encoded differently.

Run from the repository root. No API key is needed. Lesson 102.1 uses only the Python standard library. For lessons 102.2 and 102.3, first run `python -m pip install -r streaming/requirements.txt`.

```bash
# Lesson 102.1
python rms_two_frames.py audio-university-101/audio/library-after-vase.wav

# Lesson 102.2
python list_quiet_stretches.py audio-university-101/audio/library-after-vase.wav 6.0 9.5

# Lesson 102.3
python audio-university-101/lesson_b1_split_segments.py audio-university-101/audio/library-after-vase.wav segments
```

To change the minimum silence, edit `MIN_SILENCE_MS` in `audio-university-101/lesson_b1_split_segments.py` (default 300 ms).

## Quick start

From this directory:

```bash
cd brutal-truth-audio-processing/part-5-python-spectrogram
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python make_spectrogram.py audio/speech-16k.wav 25 spectrogram-speech-16k.png
```

That writes `spectrogram-speech-16k.png` in the current directory. The Part 5 README has the commands for the other two clips, plus the window, compare, and bandwidth modes.

Sample audio is CMU ARCTIC, US English speaker `slt`, utterance `arctic_a0032` (Language Technologies Institute, Carnegie Mellon University). Code in this repository is under the MIT license; see [LICENSE](LICENSE).
