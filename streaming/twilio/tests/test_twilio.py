"""Offline tests for the Twilio Media Streams bridge. No API keys."""

from __future__ import annotations

import base64
import json
import os
import socket
import struct
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
import uvicorn
from websockets.sync.client import connect

from streaming.core.audio import decode_mulaw
from streaming.twilio.b3a_twilio_sim import simulate
from streaming.twilio.bridge import (
    FINISHED_SESSION_HISTORY,
    SAMPLE_RATE,
    RecordingStream,
    TwilioSession,
    create_app,
    main,
    prune_sessions,
)

REPO = Path(__file__).resolve().parents[3]
AUDIO = REPO / "brutal-truth-audio-processing" / "part-5-python-spectrogram" / "audio"
MULAW_WAV = AUDIO / "speech-g711-mulaw-8k.wav"
BRIDGE = REPO / "streaming" / "twilio" / "bridge.py"
SIM = REPO / "streaming" / "twilio" / "b3a_twilio_sim.py"
TWIML = REPO / "streaming" / "twilio" / "stream.twiml"
STREAM_SID = "MZXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX"


def _env_without_credentials() -> dict[str, str]:
    env = os.environ.copy()
    env.pop("BEHAVIORALSIGNALS_API_KEY", None)
    env.pop("BEHAVIORALSIGNALS_CID", None)
    return env


def _mulaw_payload(path: Path) -> bytes:
    blob = path.read_bytes()
    offset = 12
    while offset + 8 <= len(blob):
        chunk_id, chunk_size = struct.unpack_from("<4sI", blob, offset)
        offset += 8
        payload = blob[offset : offset + chunk_size]
        if chunk_id == b"data":
            return payload
        offset += chunk_size + (chunk_size & 1)
    raise AssertionError(f"no data chunk in {path}")


def _frames(mulaw: bytes, frame_bytes: int = 160) -> list[bytes]:
    return [mulaw[i : i + frame_bytes] for i in range(0, len(mulaw), frame_bytes)]


def _connected() -> dict:
    return {"event": "connected", "protocol": "Call", "version": "1.0.0"}


def _start(tracks: list[str]) -> dict:
    return {
        "event": "start",
        "sequenceNumber": "1",
        "start": {
            "streamSid": STREAM_SID,
            "callSid": "CAXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX",
            "tracks": tracks,
            "mediaFormat": {
                "encoding": "audio/x-mulaw",
                "sampleRate": 8000,
                "channels": 1,
            },
        },
        "streamSid": STREAM_SID,
    }


def _media(track: str, payload: str, chunk: int) -> dict:
    return {
        "event": "media",
        "sequenceNumber": str(chunk + 2),
        "media": {
            "track": track,
            "chunk": str(chunk),
            "timestamp": str(chunk * 20),
            "payload": payload,
        },
        "streamSid": STREAM_SID,
    }


def _stop() -> dict:
    return {
        "event": "stop",
        "sequenceNumber": "999",
        "streamSid": STREAM_SID,
        "stop": {"accountSid": "ACXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX", "callSid": "CAXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX"},
    }


@contextmanager
def _serve(app) -> Iterator[int]:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 5
    while not server.started:
        if time.monotonic() > deadline:
            raise RuntimeError("Twilio bridge did not start")
        time.sleep(0.01)
    try:
        yield port
    finally:
        server.should_exit = True
        thread.join(timeout=5)


def _wait_finished(session: TwilioSession, timeout: float = 2.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if session.finished:
            return
        time.sleep(0.01)
    raise AssertionError("Twilio session did not finish")


def _session() -> tuple[TwilioSession, dict[str, RecordingStream]]:
    opened: dict[str, RecordingStream] = {}

    def open_stream(track: str, sample_rate: int) -> RecordingStream:
        stream = RecordingStream(track, sample_rate)
        opened[track] = stream
        return stream

    return TwilioSession(open_stream), opened


def test_twiml_starts_unidirectional_both_tracks():
    text = TWIML.read_text()
    assert '<Start>' in text
    assert 'track="both_tracks"' in text
    assert "wss://bridge.example.com/twilio" in text
    assert "<Connect>" not in text


def test_session_decodes_mulaw_and_keeps_tracks_apart():
    mulaw = _mulaw_payload(MULAW_WAV)
    inbound = _frames(mulaw)
    outbound_bytes = bytes(b ^ 0x55 for b in mulaw[: 160 * 20])
    outbound = _frames(outbound_bytes)
    session, opened = _session()

    session.handle(_connected())
    session.handle(_start(["inbound", "outbound"]))
    assert set(opened) == {"inbound", "outbound"}
    assert all(stream.sample_rate == SAMPLE_RATE for stream in opened.values())

    for index, frame in enumerate(inbound, start=1):
        session.handle(_media("inbound", base64.b64encode(frame).decode("ascii"), index))
    for index, frame in enumerate(outbound, start=1):
        session.handle(_media("outbound", base64.b64encode(frame).decode("ascii"), index))
    session.handle({"event": "mark", "mark": {"name": "noop"}})
    session.handle(_stop())

    inbound_pcm = decode_mulaw(mulaw)
    outbound_pcm = decode_mulaw(outbound_bytes)
    assert opened["inbound"].pcm == inbound_pcm
    assert opened["outbound"].pcm == outbound_pcm
    assert opened["inbound"].pcm != opened["outbound"].pcm
    assert opened["inbound"].end_of_turn and opened["inbound"].stopped
    assert opened["outbound"].end_of_turn and opened["outbound"].stopped
    # 3.520 s at 8 kHz, 250 ms chunks: 14 full chunks and a 320-byte tail.
    assert len(opened["inbound"].chunks) == 15
    assert len(opened["inbound"].chunks[-1]) == 320
    assert all(len(chunk) == 4000 for chunk in opened["inbound"].chunks[:-1])


def test_media_before_start_opens_the_named_track():
    session, opened = _session()
    frame = b"\xff" * 160
    session.handle(_media("inbound", base64.b64encode(frame).decode("ascii"), 1))
    session.finish()
    assert list(opened) == ["inbound"]
    assert opened["inbound"].pcm == decode_mulaw(frame)


def test_session_rejects_bad_format_and_payload():
    session, _opened = _session()
    bad_start = _start(["inbound"])
    bad_start["start"]["mediaFormat"]["sampleRate"] = 16000
    with pytest.raises(ValueError, match="sampleRate"):
        session.handle(bad_start)

    session, _opened = _session()
    session.handle(_start(["inbound"]))
    with pytest.raises(ValueError, match="base64"):
        session.handle(_media("inbound", "not-base64!!!", 1))


def test_websocket_replays_synthetic_twilio_events():
    mulaw = _mulaw_payload(MULAW_WAV)[: 160 * 13]  # 260 ms: one 250 ms chunk + tail
    opened: dict[str, RecordingStream] = {}

    def open_stream(track: str, sample_rate: int) -> RecordingStream:
        stream = RecordingStream(track, sample_rate)
        opened[track] = stream
        return stream

    app = create_app(open_stream=open_stream, dry_run=True)
    with _serve(app) as port:
        with connect(f"ws://127.0.0.1:{port}/twilio") as ws:
            ws.send(json.dumps(_connected()))
            ws.send(json.dumps(_start(["inbound"])))
            for index, frame in enumerate(_frames(mulaw), start=1):
                ws.send(
                    json.dumps(_media("inbound", base64.b64encode(frame).decode("ascii"), index))
                )
            ws.send(json.dumps(_stop()))
        session = app.state.sessions[0]
        _wait_finished(session)
    assert opened["inbound"].pcm == decode_mulaw(mulaw)
    assert opened["inbound"].end_of_turn
    assert opened["inbound"].stopped


def test_websocket_skips_malformed_json_and_base64(caplog):
    frame = b"\x7f" * 160
    opened: dict[str, RecordingStream] = {}

    def open_stream(track: str, sample_rate: int) -> RecordingStream:
        stream = RecordingStream(track, sample_rate)
        opened[track] = stream
        return stream

    app = create_app(open_stream=open_stream, dry_run=True)
    with caplog.at_level("WARNING"):
        with _serve(app) as port:
            with connect(f"ws://127.0.0.1:{port}/twilio") as ws:
                ws.send("{not json")
                ws.send(json.dumps(["not", "an", "object"]))
                ws.send(json.dumps(_start(["inbound"])))
                ws.send(json.dumps(_media("inbound", "not-base64!!!", 1)))
                ws.send(
                    json.dumps(_media("inbound", base64.b64encode(frame).decode("ascii"), 2))
                )
                ws.send(json.dumps(_stop()))
            session = app.state.sessions[0]
            _wait_finished(session)
    assert opened["inbound"].pcm == decode_mulaw(frame)
    assert opened["inbound"].end_of_turn
    assert "Twilio message is not JSON" in caplog.text
    assert "Twilio payload rejected" in caplog.text
    assert "Traceback" not in caplog.text


def test_prune_sessions_keeps_active_and_recent_finished():
    class _Session:
        def __init__(self, finished: bool) -> None:
            self.finished = finished

    active = _Session(False)
    finished = [_Session(True) for _ in range(FINISHED_SESSION_HISTORY + 5)]
    sessions = finished[:3] + [active] + finished[3:]
    prune_sessions(sessions)
    assert active in sessions
    kept_finished = [session for session in sessions if session.finished]
    assert len(kept_finished) == FINISHED_SESSION_HISTORY
    assert kept_finished == finished[5:]
    assert len(sessions) == FINISHED_SESSION_HISTORY + 1


def test_finished_sessions_are_capped_on_the_app():
    app = create_app(dry_run=True)
    with _serve(app) as port:
        for _ in range(FINISHED_SESSION_HISTORY + 3):
            with connect(f"ws://127.0.0.1:{port}/twilio") as ws:
                ws.send(json.dumps(_start(["inbound"])))
                ws.send(json.dumps(_stop()))
            _wait_finished(app.state.sessions[-1])
        deadline = time.monotonic() + 2
        while len(app.state.sessions) > FINISHED_SESSION_HISTORY and time.monotonic() < deadline:
            time.sleep(0.01)
    assert len(app.state.sessions) == FINISHED_SESSION_HISTORY
    assert all(session.finished for session in app.state.sessions)


def test_websocket_close_without_stop_still_finishes():
    frame = b"\x7f" * 160
    opened: dict[str, RecordingStream] = {}

    def open_stream(track: str, sample_rate: int) -> RecordingStream:
        stream = RecordingStream(track, sample_rate)
        opened[track] = stream
        return stream

    app = create_app(open_stream=open_stream, dry_run=True)
    with _serve(app) as port:
        with connect(f"ws://127.0.0.1:{port}/twilio") as ws:
            ws.send(json.dumps(_start(["outbound"])))
            ws.send(json.dumps(_media("outbound", base64.b64encode(frame).decode("ascii"), 1)))
        _wait_finished(app.state.sessions[0])
    assert opened["outbound"].pcm == decode_mulaw(frame)
    assert opened["outbound"].end_of_turn
    assert opened["outbound"].stopped


def test_offline_sim_matches_lesson_b3a_counts():
    stats = simulate(MULAW_WAV)
    assert stats["media_frames"] == 176
    assert stats["first_frame_mulaw_bytes"] == 160
    assert stats["first_frame_pcm_bytes"] == 320
    assert stats["decoded_pcm_bytes"] == 56320
    assert stats["chunk_bytes"] == 4000
    assert stats["full_chunks"] == 14
    assert stats["tail_bytes"] == 320
    assert stats["duration_s"] == pytest.approx(3.52)

    proc = subprocess.run(
        [sys.executable, str(SIM)],
        cwd=REPO,
        capture_output=True,
        text=True,
        env=_env_without_credentials(),
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "media_frames=176" in proc.stdout
    assert "first_frame_mulaw_bytes=160" in proc.stdout
    assert "first_frame_pcm_bytes=320" in proc.stdout
    assert "decoded_pcm_bytes=56320" in proc.stdout
    assert "chunk_bytes=4000" in proc.stdout
    assert "full_chunks=14" in proc.stdout
    assert "tail_bytes=320" in proc.stdout
    assert "duration_s=3.520" in proc.stdout
    assert "BEHAVIORALSIGNALS_API_KEY" not in proc.stderr


def test_bridge_help_dry_run_flag_and_live_run_requires_a_key():
    help_proc = subprocess.run(
        [sys.executable, str(BRIDGE), "--help"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    assert help_proc.returncode == 0
    assert "--dry-run" in help_proc.stdout
    assert "--port" in help_proc.stdout

    live = subprocess.run(
        [sys.executable, str(BRIDGE)],
        cwd=REPO,
        capture_output=True,
        text=True,
        env=_env_without_credentials(),
        check=False,
    )
    assert live.returncode == 1
    assert "BEHAVIORALSIGNALS_API_KEY" in live.stderr

    env = _env_without_credentials()
    assert main(["--chunk-ms", "0"]) == 1
    del env
