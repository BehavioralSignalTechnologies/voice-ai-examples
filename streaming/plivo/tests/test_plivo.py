"""Offline tests for the Plivo Audio Streaming bridge. No API keys."""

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
import wave
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
import uvicorn
from websockets.sync.client import connect

from streaming.core.audio import decode_mulaw
from streaming.plivo.b3b_plivo_sim import decoded_g711_8k, simulate_pcm
from streaming.plivo.bridge import (
    FINISHED_SESSION_HISTORY,
    PlivoSession,
    RecordingStream,
    create_app,
    payload_to_pcm,
    prune_sessions,
)

REPO = Path(__file__).resolve().parents[3]
AUDIO = REPO / "brutal-truth-audio-processing" / "part-5-python-spectrogram" / "audio"
MULAW_WAV = AUDIO / "speech-g711-mulaw-8k.wav"
PCM16_WAV = AUDIO / "speech-16k.wav"
BRIDGE = REPO / "streaming" / "plivo" / "bridge.py"
SIM = REPO / "streaming" / "plivo" / "b3b_plivo_sim.py"
XML = REPO / "streaming" / "plivo" / "stream.xml"
STREAM_ID = "87654321-4321-4321-4321-cba987654321"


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


def _pcm16() -> bytes:
    with wave.open(str(PCM16_WAV), "rb") as wf:
        return wf.readframes(wf.getnframes())


def _frames(data: bytes, frame_bytes: int) -> list[bytes]:
    return [data[i : i + frame_bytes] for i in range(0, len(data), frame_bytes)]


def _start(*, encoding: str, sample_rate: int, tracks: list[str]) -> dict:
    return {
        "event": "start",
        "sequenceNumber": 1,
        "start": {
            "callId": "12345678-1234-1234-1234-123456789abc",
            "streamId": STREAM_ID,
            "accountId": "MAXXXXXXXXXXXXXXXXXX",
            "tracks": tracks,
            "mediaFormat": {"encoding": encoding, "sampleRate": sample_rate},
        },
        "extra_headers": "userId=12345;sessionId=abc-xyz",
    }


def _media(track: str, payload: str, chunk: int) -> dict:
    return {
        "event": "media",
        "sequenceNumber": chunk + 1,
        "streamId": STREAM_ID,
        "media": {
            "track": track,
            "timestamp": "1705312200000",
            "chunk": chunk,
            "payload": payload,
        },
        "extra_headers": "userId=12345;sessionId=abc-xyz",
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
            raise RuntimeError("Plivo bridge did not start")
        time.sleep(0.01)
    try:
        yield port
    finally:
        server.should_exit = True
        thread.join(timeout=5)


def _wait_finished(session: PlivoSession, timeout: float = 2.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if session.finished:
            return
        time.sleep(0.01)
    raise AssertionError("Plivo session did not finish after the WebSocket closed")


def _session() -> tuple[PlivoSession, dict[str, RecordingStream]]:
    opened: dict[str, RecordingStream] = {}

    def open_stream(track: str, sample_rate: int) -> RecordingStream:
        stream = RecordingStream(track, sample_rate)
        opened[track] = stream
        return stream

    return PlivoSession(open_stream), opened


def test_plivo_xml_is_unidirectional_both_tracks():
    text = XML.read_text()
    assert 'audioTrack="both"' in text
    assert 'bidirectional="false"' in text
    assert "wss://bridge.example.com/plivo" in text


def test_default_l16_is_base64_pcm_only():
    pcm = struct.pack("<4h", 0, 1000, -1000, 16000)
    payload = base64.b64encode(pcm).decode("ascii")
    assert payload_to_pcm(payload, "audio/x-l16") == pcm
    assert payload_to_pcm(payload, "audio/x-l16;rate=8000") == pcm


def test_mulaw_payload_is_decoded_to_pcm():
    pcm = struct.pack("<4h", 0, 500, -500, 8000)
    mulaw = __import__("audioop").lin2ulaw(pcm, 2)
    payload = base64.b64encode(mulaw).decode("ascii")
    assert payload_to_pcm(payload, "audio/x-mulaw") == decode_mulaw(mulaw)


def test_session_l16_8k_both_tracks_and_close_flush():
    _rate, pcm8 = decoded_g711_8k()
    inbound = _frames(pcm8, 320)
    outbound_pcm = pcm8[: 320 * 20]
    outbound = _frames(outbound_pcm, 320)
    session, opened = _session()
    session.handle(_start(encoding="audio/x-l16", sample_rate=8000, tracks=["inbound", "outbound"]))
    assert opened["inbound"].sample_rate == 8000
    for index, frame in enumerate(inbound, start=1):
        session.handle(_media("inbound", base64.b64encode(frame).decode("ascii"), index))
    for index, frame in enumerate(outbound, start=1):
        session.handle(_media("outbound", base64.b64encode(frame).decode("ascii"), index))
    session.handle({"event": "dtmf", "dtmf": {"digit": "1"}})
    # Plivo has no stop event. The socket close calls finish().
    session.finish()

    assert opened["inbound"].pcm == pcm8
    assert opened["outbound"].pcm == outbound_pcm
    assert opened["inbound"].end_of_turn and opened["inbound"].stopped
    assert len(opened["inbound"].chunks) == 15
    assert len(opened["inbound"].chunks[-1]) == 320
    assert all(len(chunk) == 4000 for chunk in opened["inbound"].chunks[:-1])


def test_session_reads_16k_l16_and_mulaw_from_start():
    pcm16 = _pcm16()
    session, opened = _session()
    session.handle(
        _start(encoding="audio/x-l16", sample_rate=16000, tracks=["inbound"])
    )
    for index, frame in enumerate(_frames(pcm16[: 640 * 13], 640), start=1):
        session.handle(_media("inbound", base64.b64encode(frame).decode("ascii"), index))
    session.finish()
    assert opened["inbound"].sample_rate == 16000
    assert opened["inbound"].pcm == pcm16[: 640 * 13]
    assert all(len(chunk) == 8000 for chunk in opened["inbound"].chunks[:-1])

    mulaw = _mulaw_payload(MULAW_WAV)[: 160 * 13]
    session, opened = _session()
    session.handle(
        _start(encoding="audio/x-mulaw", sample_rate=8000, tracks=["inbound"])
    )
    for index, frame in enumerate(_frames(mulaw, 160), start=1):
        session.handle(_media("inbound", base64.b64encode(frame).decode("ascii"), index))
    session.finish()
    assert opened["inbound"].pcm == decode_mulaw(mulaw)


def test_websocket_close_is_end_of_stream():
    _rate, pcm8 = decoded_g711_8k()
    clip = pcm8[: 320 * 13]
    opened: dict[str, RecordingStream] = {}

    def open_stream(track: str, sample_rate: int) -> RecordingStream:
        stream = RecordingStream(track, sample_rate)
        opened[track] = stream
        return stream

    app = create_app(open_stream=open_stream, dry_run=True)
    with _serve(app) as port:
        with connect(f"ws://127.0.0.1:{port}/plivo") as ws:
            ws.send(
                json.dumps(
                    _start(encoding="audio/x-l16", sample_rate=8000, tracks=["inbound"])
                )
            )
            for index, frame in enumerate(_frames(clip, 320), start=1):
                ws.send(
                    json.dumps(_media("inbound", base64.b64encode(frame).decode("ascii"), index))
                )
            # Close without a stop event.
        session = app.state.sessions[0]
        _wait_finished(session)
    assert opened["inbound"].pcm == clip
    assert opened["inbound"].end_of_turn
    assert opened["inbound"].stopped


def test_websocket_skips_malformed_json_and_base64(caplog):
    pcm = struct.pack("<4h", 0, 1000, -1000, 16000)
    opened: dict[str, RecordingStream] = {}

    def open_stream(track: str, sample_rate: int) -> RecordingStream:
        stream = RecordingStream(track, sample_rate)
        opened[track] = stream
        return stream

    app = create_app(open_stream=open_stream, dry_run=True)
    with caplog.at_level("WARNING"):
        with _serve(app) as port:
            with connect(f"ws://127.0.0.1:{port}/plivo") as ws:
                ws.send("{not json")
                ws.send(json.dumps(["not", "an", "object"]))
                ws.send(
                    json.dumps(
                        _start(encoding="audio/x-l16", sample_rate=8000, tracks=["inbound"])
                    )
                )
                ws.send(json.dumps(_media("inbound", "not-base64!!!", 1)))
                ws.send(
                    json.dumps(_media("inbound", base64.b64encode(pcm).decode("ascii"), 2))
                )
            session = app.state.sessions[0]
            _wait_finished(session)
    assert opened["inbound"].pcm == pcm
    assert opened["inbound"].end_of_turn
    assert "Plivo message is not JSON" in caplog.text
    assert "Plivo payload rejected" in caplog.text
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
            with connect(f"ws://127.0.0.1:{port}/plivo") as ws:
                ws.send(
                    json.dumps(
                        _start(encoding="audio/x-l16", sample_rate=8000, tracks=["inbound"])
                    )
                )
            _wait_finished(app.state.sessions[-1])
        deadline = time.monotonic() + 2
        while len(app.state.sessions) > FINISHED_SESSION_HISTORY and time.monotonic() < deadline:
            time.sleep(0.01)
    assert len(app.state.sessions) == FINISHED_SESSION_HISTORY
    assert all(session.finished for session in app.state.sessions)


def test_offline_sim_matches_lesson_b3b_counts():
    rate8, pcm8 = decoded_g711_8k()
    stats8 = simulate_pcm(rate8, pcm8)
    assert stats8["sample_rate"] == 8000
    assert stats8["media_frames"] == 176
    assert stats8["first_frame_pcm_bytes"] == 320
    assert stats8["pcm_bytes"] == 56320
    assert stats8["chunk_bytes"] == 4000
    assert stats8["full_chunks"] == 14
    assert stats8["tail_bytes"] == 320
    assert stats8["duration_s"] == pytest.approx(3.52)

    stats16 = simulate_pcm(16000, _pcm16())
    assert stats16["sample_rate"] == 16000
    assert stats16["media_frames"] == 176
    assert stats16["first_frame_pcm_bytes"] == 640
    assert stats16["pcm_bytes"] == 112640
    assert stats16["chunk_bytes"] == 8000
    assert stats16["full_chunks"] == 14
    assert stats16["tail_bytes"] == 640
    assert stats16["duration_s"] == pytest.approx(3.52)

    proc = subprocess.run(
        [sys.executable, str(SIM)],
        cwd=REPO,
        capture_output=True,
        text=True,
        env=_env_without_credentials(),
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "g711-decoded-8k.wav" in proc.stdout
    assert "speech-16k.wav" in proc.stdout
    assert "first_frame_pcm_bytes=320" in proc.stdout
    assert "first_frame_pcm_bytes=640" in proc.stdout
    assert "chunk_bytes=4000" in proc.stdout
    assert "chunk_bytes=8000" in proc.stdout
    assert proc.stdout.count("full_chunks=14") == 2
    assert "duration_s=3.520" in proc.stdout
    assert "BEHAVIORALSIGNALS_API_KEY" not in proc.stderr


def test_bridge_help_and_live_run_requires_a_key():
    help_proc = subprocess.run(
        [sys.executable, str(BRIDGE), "--help"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    assert help_proc.returncode == 0
    assert "--dry-run" in help_proc.stdout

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
