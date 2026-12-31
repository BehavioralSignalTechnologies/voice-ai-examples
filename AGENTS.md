# AGENTS.md

Routing guide for coding agents working in `voice-ai-examples`.

## Directory map

| Path | Role |
| --- | --- |
| `brutal-truth-audio-processing/part-5-python-spectrogram/` | Spectrogram script, three sample WAVs, article figures |
| `streaming/core/` | Shared PCM framing, μ-law decode, `ChunkBuffer`, `TrackStream` |
| `streaming/stream_file.py` | Stream one WAV over gRPC, or `--dry-run` with no key |
| `streaming/twilio/` | Twilio Media Streams WebSocket bridge, TwiML, offline sim |
| `streaming/plivo/` | Plivo Audio Streaming WebSocket bridge, Plivo XML, offline sim |
| `audio-university-101/` | Lesson helper scripts and `labels.csv` |
| `streaming/tests/`, `streaming/twilio/tests/`, `streaming/plivo/tests/`, `audio-university-101/tests/` | Offline unit tests |

The original sample audio lives under `brutal-truth-audio-processing/part-5-python-spectrogram/audio/`:

- `speech-16k.wav` — 16 kHz, 16-bit PCM
- `speech-g711-mulaw-8k.wav` — 8 kHz, G.711 μ-law
- `speech-g711-upsampled-16k.wav` — that G.711 clip upsampled to 16 kHz

Audio University 102 uses `audio-university-101/audio/library-after-vase.wav`. That practice clip is not in the repository; readers make their own cut. See "Get the practice clip" in the README.

## Tests without API keys

From the repository root:

```bash
python -m pip install -r streaming/requirements.txt
pytest streaming/tests streaming/twilio/tests streaming/plivo/tests audio-university-101/tests
```

Also:

```bash
python streaming/stream_file.py --dry-run \
  brutal-truth-audio-processing/part-5-python-spectrogram/audio/speech-16k.wav
python streaming/twilio/b3a_twilio_sim.py
python streaming/plivo/b3b_plivo_sim.py
python streaming/twilio/bridge.py --help
python streaming/plivo/bridge.py --help
python audio-university-101/lesson_03_g711.py \
  brutal-truth-audio-processing/part-5-python-spectrogram/audio/speech-16k.wav \
  brutal-truth-audio-processing/part-5-python-spectrogram/audio/speech-g711-upsampled-16k.wav
```

Unset `BEHAVIORALSIGNALS_API_KEY` for these commands. Live gRPC runs need that key in `streaming/.env`. Do not commit `.env`.

Part 5 spectrogram smoke tests use that example's own `requirements.txt` and `libsndfile`.

## Audio and gRPC invariants

- Streaming to Behavioral Signals is gRPC only, on `streaming.behavioralsignals.com:443`. Twilio and Plivo open a WebSocket to this repository's bridge. The bridge decodes audio and forwards 16-bit PCM over gRPC. Do not describe Behavioral Signals as a WebSocket endpoint.
- PCM sent to the API is signed 16-bit mono. Keep the source sample rate: 8000 stays 8000, 16000 stays 16000. Do not resample in these examples.
- Twilio Media Streams payloads are base64 8 kHz μ-law. Decode with `decode_mulaw_b64` before `ChunkBuffer` / `TrackStream.push_pcm`.
- Plivo default payloads are base64 8 kHz linear PCM (`audio/x-l16`). Base64-decode only. Decode μ-law only when `start.mediaFormat` says `audio/x-mulaw`. Read sample rate from `start.mediaFormat.sampleRate`.
- Keep `inbound` and `outbound` on separate `ChunkBuffer` and `TrackStream` instances.
- Twilio ends a Stream with a `stop` event or a closed socket. Plivo ends a stream by closing the WebSocket. On either end, flush the tail, send `END_OF_TURN`, then `stop()` and `join()`.
- Use `<Start><Stream track="both_tracks">` for Twilio when both tracks are required. Use Plivo `<Stream audioTrack="both" bidirectional="false">` for the same reason.
- Do not invent product metrics, pricing, free-minute offers, or speaker-recognition claims in READMEs, comments, or this file.
