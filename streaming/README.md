# Streaming

Real-time audio streaming against the Behavioral Signals Python SDK (`behavioralsignals>=1.8.0`).

`streaming/core/` is the shared engine. `stream_file.py` is a sample-file runner on top of it. `twilio/` and `plivo/` are WebSocket-to-gRPC bridges. Each adapter owns its provider socket and calls into `core/`. Behavioral Signals streaming is gRPC only, on `streaming.behavioralsignals.com:443`.

## What's here

| Path | Role |
| --- | --- |
| `core/audio.py` | Read mono WAV into fixed PCM chunks, decode G.711 μ-law, reassemble short telephony frames |
| `core/bs_stream.py` | `TrackStream`: background `client.behavioral.stream_audio` and/or `client.deepfakes.stream_audio` fed by a queue |
| `core/results.py` | Print one line per result row, and optionally write JSONL |
| `stream_file.py` | CLI that frames a WAV and pushes it through `TrackStream` |
| `twilio/` | Twilio Media Streams bridge. See `twilio/README.md` |
| `plivo/` | Plivo Audio Streaming bridge. See `plivo/README.md` |

PCM is signed 16-bit mono. The sample rate on the file (8000 or 16000) is the sample rate sent to the API. This package does not resample.

`core/audio.py` reads 16-bit PCM WAV with the stdlib `wave` module. G.711 μ-law WAV (format 7) is decoded with `audioop` (`audioop-lts` on Python 3.13+, already installed by `behavioralsignals`). Other encodings, and any non-mono file, raise `AudioFormatError`. A missing path raises `FileNotFoundError`.

A telephony adapter typically:

1. Decodes a provider payload with `decode_mulaw` or `decode_mulaw_b64`.
2. Feeds those bytes to `ChunkBuffer` until it returns a full chunk (default 250 ms).
3. Calls `TrackStream.push_pcm` with that chunk.
4. Calls `TrackStream.send_end_of_turn` when the turn has ended.
5. Handles `on_result(track, mode, response)` and `on_error(track, mode, exc)`.

`TrackStream` does not create a client. The caller passes a `behavioralsignals.Client` or a fake with the same `stream_audio` methods.

## Prerequisites

- Python 3.10 or newer
- `BEHAVIORALSIGNALS_API_KEY` from the Behavioral Signals portal: <https://portal.behavioralsignals.com> (API Keys)
- `BEHAVIORALSIGNALS_CID` is optional. When it is unset, the SDK takes the client id from the API key.

A live run needs a key. `--dry-run` does not.

## Quick start

From this directory:

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

Edit `.env` and set `BEHAVIORALSIGNALS_API_KEY`. Leave `BEHAVIORALSIGNALS_CID` commented out unless you want to pin a client id.

Offline framing check (no API call, no key):

```bash
python stream_file.py --dry-run \
  ../brutal-truth-audio-processing/part-5-python-spectrogram/audio/speech-16k.wav
python stream_file.py --dry-run \
  ../brutal-truth-audio-processing/part-5-python-spectrogram/audio/speech-g711-mulaw-8k.wav
```

Live run of the same two clips. The 16 kHz file is linear PCM. The G.711 file is μ-law at 8 kHz; it is decoded to PCM and sent at 8000 Hz.

```bash
python stream_file.py \
  ../brutal-truth-audio-processing/part-5-python-spectrogram/audio/speech-16k.wav
python stream_file.py \
  ../brutal-truth-audio-processing/part-5-python-spectrogram/audio/speech-g711-mulaw-8k.wav
```

The runner sends `END_OF_TURN` after the last chunk so an utterance-level result is not left waiting on the server.

## Modes and flags

```bash
python stream_file.py --mode behavioral speech.wav
python stream_file.py --mode deepfakes speech.wav
python stream_file.py --mode both speech.wav
```

`--mode` selects the RPC. `behavioral` calls `client.behavioral.stream_audio`. `deepfakes` calls `client.deepfakes.stream_audio`. `both` runs the two calls in parallel on the same PCM. The default is `behavioral`.

`--level segment|utterance|all` is `StreamingOptions.level`. The default is `segment`.

`--chunk-ms` is the PCM chunk duration in milliseconds. The default is 250.

`--realtime` sleeps for each chunk's audio duration before pushing the next one, so a file is offered to the API in wall-clock time. Without it, chunks are pushed as fast as the loop runs.

`--output results.jsonl` writes one JSON object per streaming response (the response fields plus `track` and `mode`). Console lines look like:

```text
speech-16k behavioral 0.000–2.000 emotion neutral
```

The fields are track, mode, start–end time (`st`–`et`), task, and `finalLabel` or, when there is no label, the score. `--output` applies to live runs. `--dry-run` only prints `sample_rate`, `chunk_ms`, `chunks`, `pcm_bytes`, and `duration_s`.

`--dry-run` can be combined with the framing flags (`--chunk-ms`). It does not open a socket.

## Tests

From the repository root, with this virtualenv active:

```bash
pytest streaming/tests streaming/twilio/tests streaming/plivo/tests
```

## Dependencies

`requirements.txt` installs `behavioralsignals`, `python-dotenv`, `pytest`, `fastapi`, `uvicorn`, `numpy`, and `soundfile`. `behavioralsignals` already pulls in `grpcio`, `protobuf`, `pydantic`, `pydub`, `requests`, and `audioop-lts` on Python 3.13+. `numpy` and `soundfile` are for `audio-university-101/lesson_03_g711.py`.
