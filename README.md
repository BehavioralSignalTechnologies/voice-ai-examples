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

Example code and sample audio for [The Brutal Truth of Audio Processing](https://behavioralsignals.com/brutal-truth-of-audio-processing/) from Behavioral Signals.

## Examples

- [Part 5: speech spectrograms in Python](brutal-truth-audio-processing/part-5-python-spectrogram/) — companion script for [How to Make and Read a Speech Spectrogram in Python](https://behavioralsignals.com/python-speech-spectrogram/). It plots a 16 kHz wideband clip, the same clip as G.711 μ-law at 8 kHz, and that G.711 clip upsampled back to 16 kHz.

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
