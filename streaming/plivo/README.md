# Plivo Audio Streaming bridge

Plivo Audio Streaming sends call audio over a WebSocket to this bridge. The bridge turns each frame into 16-bit PCM and forwards it to Behavioral Signals over gRPC on `streaming.behavioralsignals.com:443`. Behavioral Signals streaming does not accept the Plivo WebSocket.

Lesson: [B3b · Plivo Audio Streaming](https://behavioralsignals.com/audio-university/b3b-plivo-audio-streaming/).

## Two hops

| Hop | From → to | Transport |
| --- | --- | --- |
| 1 | Plivo call → this bridge | Audio Streaming WebSocket on `/plivo` |
| 2 | This bridge → Behavioral Signals | gRPC via `TrackStream` in `streaming/core/` |

By default each `media` message carries base64 8 kHz linear PCM, so the bridge only base64-decodes it. `ChunkBuffer` regroups frames into 250 ms chunks. `inbound` and `outbound` each get their own buffer and `TrackStream`.

## Start the stream

The example is in [`stream.xml`](stream.xml):

```xml
<?xml version="1.0" encoding="UTF-8"?>
<Response>
  <Stream audioTrack="both" bidirectional="false">
    wss://bridge.example.com/plivo
  </Stream>
  <!-- the rest of your call flow -->
</Response>
```

Set `audioTrack="both"` to receive both sides of the call. Leave `bidirectional` at `false` when the bridge only needs to receive audio. With `bidirectional="true"`, Plivo does not allow `audioTrack` to be `outbound` or `both`.

| `contentType` | Audio | Bridge step |
| --- | --- | --- |
| `audio/x-l16;rate=8000` (default) | 16-bit linear PCM, 8 kHz | Base64-decode only |
| `audio/x-l16;rate=16000` | 16-bit linear PCM, 16 kHz | Base64-decode only |
| `audio/x-mulaw;rate=8000` | G.711 μ-law, 8 kHz | Base64-decode, then `decode_mulaw` |

Read the actual format from `start.mediaFormat`. Do not assume the default.

Point the Stream URL at a public `wss://` address that reaches this process. Replace `bridge.example.com` with that host.

## Events

| Event | What the bridge does |
| --- | --- |
| `start` | Read `start.mediaFormat.encoding`, `start.mediaFormat.sampleRate`, `start.tracks`, and `start.streamId` |
| `media` | Base64-decode `media.payload`, decode μ-law if needed, and route it by `media.track` |
| WebSocket closes | Flush each track, send `END_OF_TURN`, then `stop()` and `join()` |

Plivo's protocol reference lists no `stop` message from Plivo to the server. The bridge treats the WebSocket closing as the end of the stream. Plivo can also post `stopped` to a `statusCallbackUrl`.

## Setup

From the repository root:

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r streaming/requirements.txt
```

A live run needs `BEHAVIORALSIGNALS_API_KEY`. Copy `streaming/.env.example` to `streaming/.env` and set the key. Offline checks need no key.

## Offline framing check

```bash
python streaming/plivo/b3b_plivo_sim.py
```

The script replays an 8 kHz PCM clip (`g711-decoded-8k.wav`, the repository μ-law sample decoded to 16-bit PCM) and `speech-16k.wav` as 20 ms base64 frames. Both 3.520 s clips print `media_frames=176` and `full_chunks=14`. At 8 kHz a frame is 320 bytes and a chunk is 4000 bytes. At 16 kHz those sizes are 640 and 8000 bytes.

## Run the bridge

Dry-run (no API key, no gRPC):

```bash
python streaming/plivo/bridge.py --dry-run --host 0.0.0.0 --port 8000
```

Live run:

```bash
python streaming/plivo/bridge.py --host 0.0.0.0 --port 8000
```

`--mode behavioral|deepfakes|both` and `--level segment|utterance|all` match `stream_file.py`. The default level is `all`. The sample rate sent to Behavioral Signals is the rate in `start.mediaFormat.sampleRate`.

## Tests

```bash
pytest streaming/plivo/tests
```

The tests feed synthetic `start` / `media` JSON, PCM and μ-law payloads, and a WebSocket close. They do not call Plivo or Behavioral Signals.
