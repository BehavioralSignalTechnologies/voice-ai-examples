# Twilio Media Streams bridge

Twilio Media Streams sends call audio over a WebSocket to this bridge. The bridge decodes each frame and forwards 16-bit PCM to Behavioral Signals over gRPC on `streaming.behavioralsignals.com:443`. Behavioral Signals streaming does not accept the Twilio WebSocket.

Lesson: [B3a · Twilio Media Streams](https://behavioralsignals.com/audio-university/b3a-twilio-media-streams/).

## Two hops

| Hop | From → to | Transport |
| --- | --- | --- |
| 1 | Twilio call → this bridge | Media Streams WebSocket on `/twilio` |
| 2 | This bridge → Behavioral Signals | gRPC via `TrackStream` in `streaming/core/` |

Each `media` message carries base64 8 kHz μ-law. `decode_mulaw_b64` turns one frame into 16-bit PCM at the same 8000 Hz. `ChunkBuffer` regroups frames into 250 ms chunks. `inbound` and `outbound` each get their own buffer and `TrackStream`.

## Start the Stream

`<Start><Stream>` forks the call audio to the bridge WebSocket. Set `track="both_tracks"` to receive both sides of the call. The example is in [`stream.twiml`](stream.twiml):

```xml
<?xml version="1.0" encoding="UTF-8"?>
<Response>
  <Start>
    <Stream url="wss://bridge.example.com/twilio" track="both_tracks" />
  </Start>
  <!-- the rest of your call flow, for example <Dial> -->
</Response>
```

`<Start><Stream>` is unidirectional: the bridge receives audio and does not send audio back. A bidirectional `<Connect><Stream>` only receives the `inbound` track. Use `<Start><Stream track="both_tracks">` when you need both sides.

Point the Stream `url` at a public `wss://` address that reaches this process. Replace `bridge.example.com` with that host.

## Events

| Event | What the bridge does |
| --- | --- |
| `connected` | Nothing for audio |
| `start` | Read `start.tracks` and `start.streamSid`. `mediaFormat` is `audio/x-mulaw`, 8000 Hz, 1 channel |
| `media` | Decode `media.payload` and route it by `media.track` (`inbound` or `outbound`) |
| `stop` | Flush each track, send `END_OF_TURN`, then `stop()` and `join()` |

If the socket closes without `stop`, the bridge finishes the tracks the same way.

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
python streaming/twilio/b3a_twilio_sim.py
```

The script reads `speech-g711-mulaw-8k.wav`, cuts it into 20 ms frames, base64-encodes each frame the way Twilio sends `media.payload`, then decodes and regroups them. On the repository clip it prints `media_frames=176`, `chunk_bytes=4000`, `full_chunks=14`, `tail_bytes=320`, and `duration_s=3.520`.

## Run the bridge

Dry-run (no API key, no gRPC). Decoded PCM is recorded in memory and summarized when the Stream ends:

```bash
python streaming/twilio/bridge.py --dry-run --host 0.0.0.0 --port 8000
```

Live run:

```bash
python streaming/twilio/bridge.py --host 0.0.0.0 --port 8000
```

`--mode behavioral|deepfakes|both` and `--level segment|utterance|all` match `stream_file.py`. The default level is `all`.

## Tests

```bash
pytest streaming/twilio/tests
```

The tests feed synthetic `connected` / `start` / `media` / `stop` JSON and real base64 8 kHz μ-law bytes from the repository clip. They do not call Twilio or Behavioral Signals.
