#!/usr/bin/env python3
"""Twilio Media Streams bridge to Behavioral Signals gRPC.

Twilio opens a WebSocket to this process and sends JSON events. Each ``media``
payload is base64 G.711 μ-law at 8000 Hz. The bridge decodes that to 16-bit
PCM, regroups 20 ms frames into 250 ms chunks, and pushes one ``TrackStream``
per track (``inbound`` and ``outbound`` stay separate).

The second hop is gRPC on ``streaming.behavioralsignals.com:443``. Behavioral
Signals streaming does not accept the Twilio WebSocket.

``--dry-run`` records decoded PCM and does not open a client or read an API key.
A live run needs ``BEHAVIORALSIGNALS_API_KEY``.

Usage:
  python streaming/twilio/bridge.py --dry-run
  python streaming/twilio/bridge.py --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from dotenv import load_dotenv  # noqa: E402

from fastapi import FastAPI, WebSocket, WebSocketDisconnect  # noqa: E402

from streaming.core.audio import ChunkBuffer, decode_mulaw_b64  # noqa: E402
from streaming.core.bs_stream import TrackStream  # noqa: E402
from streaming.core.results import print_response  # noqa: E402

SAMPLE_RATE = 8000
"""Twilio Media Streams audio is always 8 kHz μ-law."""

CHUNK_MS = 250
WS_PATH = "/twilio"
FINISHED_SESSION_HISTORY = 100
_ENV_PATH = Path(__file__).resolve().parents[1] / ".env"
logger = logging.getLogger(__name__)

StreamFactory = Callable[[str, int], Any]


class RecordingStream:
    """In-memory stand-in for ``TrackStream``. Used by ``--dry-run`` and tests."""

    def __init__(self, track: str, sample_rate: int) -> None:
        self.track = track
        self.sample_rate = sample_rate
        self.chunks: list[bytes] = []
        self.end_of_turn = False
        self.started = False
        self.stopped = False

    def start(self) -> None:
        self.started = True

    def push_pcm(self, chunk: bytes) -> None:
        if not self.started or self.stopped:
            raise RuntimeError("RecordingStream is not open")
        self.chunks.append(chunk)

    def send_end_of_turn(self) -> None:
        self.end_of_turn = True

    def stop(self, *, force: bool = False) -> None:
        self.stopped = True

    def join(self, timeout: float | None = None) -> None:
        return None

    @property
    def pcm(self) -> bytes:
        return b"".join(self.chunks)


class TwilioSession:
    """Decode one Twilio Media Stream and fan tracks out to stream objects.

    ``open_stream(track, sample_rate)`` returns a started-or-startable object
    with ``start``, ``push_pcm``, ``send_end_of_turn``, ``stop``, and ``join``.
    Tests inject ``RecordingStream``. A live server injects ``TrackStream``.
    """

    def __init__(
        self,
        open_stream: StreamFactory,
        *,
        chunk_ms: int = CHUNK_MS,
    ) -> None:
        self._open_stream = open_stream
        self.chunk_ms = chunk_ms
        self.streams: dict[str, Any] = {}
        self.buffers: dict[str, ChunkBuffer] = {}
        self.stream_sid: str | None = None
        self.tracks: list[str] = []
        self.finished = False

    def handle(self, message: dict[str, Any]) -> None:
        """Apply one Twilio JSON event. ``stop`` finishes every open track."""
        if self.finished:
            return
        event = message.get("event")
        if event == "connected":
            return
        if event == "start":
            self._on_start(message)
            return
        if event == "media":
            self._on_media(message)
            return
        if event == "stop":
            self.finish()
            return
        # dtmf and mark carry no call audio for this bridge.

    def finish(self) -> None:
        """Flush each track, send END_OF_TURN, then stop and join."""
        if self.finished:
            return
        self.finished = True
        for track, stream in list(self.streams.items()):
            tail = self.buffers[track].flush()
            if tail:
                stream.push_pcm(tail)
            stream.send_end_of_turn()
            stream.stop()
            stream.join()

    def _on_start(self, message: dict[str, Any]) -> None:
        start = message.get("start") or {}
        self.stream_sid = start.get("streamSid") or message.get("streamSid")
        media_format = start.get("mediaFormat") or {}
        encoding = media_format.get("encoding")
        sample_rate = media_format.get("sampleRate")
        channels = media_format.get("channels")
        if encoding not in (None, "audio/x-mulaw"):
            raise ValueError(
                f"Twilio mediaFormat.encoding must be audio/x-mulaw, got {encoding!r}"
            )
        if sample_rate not in (None, SAMPLE_RATE, str(SAMPLE_RATE)):
            raise ValueError(
                f"Twilio mediaFormat.sampleRate must be {SAMPLE_RATE}, got {sample_rate!r}"
            )
        if channels not in (None, 1, "1"):
            raise ValueError(
                f"Twilio mediaFormat.channels must be 1, got {channels!r}"
            )
        tracks = list(start.get("tracks") or [])
        self.tracks = tracks
        for track in tracks:
            self._ensure_track(track)

    def _on_media(self, message: dict[str, Any]) -> None:
        media = message.get("media") or {}
        track = media.get("track")
        payload = media.get("payload")
        if not track:
            raise ValueError("Twilio media event is missing media.track")
        if payload is None:
            raise ValueError("Twilio media event is missing media.payload")
        self._ensure_track(track)
        pcm = decode_mulaw_b64(payload)
        for chunk in self.buffers[track].push(pcm):
            self.streams[track].push_pcm(chunk)

    def _ensure_track(self, track: str) -> None:
        if track in self.streams:
            return
        stream = self._open_stream(track, SAMPLE_RATE)
        stream.start()
        self.streams[track] = stream
        self.buffers[track] = ChunkBuffer(sample_rate=SAMPLE_RATE, chunk_ms=self.chunk_ms)


def prune_sessions(sessions: list[Any], *, keep: int = FINISHED_SESSION_HISTORY) -> None:
    """Keep every active session and at most ``keep`` finished sessions."""
    finished = [session for session in sessions if getattr(session, "finished", False)]
    extra = len(finished) - keep
    if extra <= 0:
        return
    drop_ids = {id(session) for session in finished[:extra]}
    sessions[:] = [session for session in sessions if id(session) not in drop_ids]


def recording_factory(track: str, sample_rate: int) -> RecordingStream:
    return RecordingStream(track, sample_rate)


def live_factory(
    client: Any,
    *,
    modes: tuple[str, ...] = ("behavioral",),
    level: str = "all",
    on_result: Callable[[str, str, Any], None] | None = None,
    on_error: Callable[[str, str, BaseException], None] | None = None,
) -> StreamFactory:
    def on_result_default(track: str, mode: str, response: Any) -> None:
        print_response(track, mode, response)

    def open_stream(track: str, sample_rate: int) -> TrackStream:
        return TrackStream(
            client,
            track=track,
            sample_rate=sample_rate,
            modes=modes,
            level=level,
            on_result=on_result or on_result_default,
            on_error=on_error,
        )

    return open_stream


def create_app(
    *,
    open_stream: StreamFactory | None = None,
    chunk_ms: int = CHUNK_MS,
    dry_run: bool = False,
):
    """Build the FastAPI app. ``open_stream`` defaults to a recording sink when dry-run."""
    if open_stream is None:
        if not dry_run:
            raise ValueError("open_stream is required unless dry_run is true")
        open_stream = recording_factory

    app = FastAPI()
    app.state.sessions = []

    @app.websocket(WS_PATH)
    async def twilio(ws: WebSocket) -> None:
        await ws.accept()
        session = TwilioSession(open_stream, chunk_ms=chunk_ms)
        app.state.sessions.append(session)
        try:
            while True:
                raw = await ws.receive_text()
                try:
                    message = json.loads(raw)
                except json.JSONDecodeError as exc:
                    logger.warning("Twilio message is not JSON: %s", exc)
                    continue
                if not isinstance(message, dict):
                    logger.warning("Twilio message is not a JSON object")
                    continue
                try:
                    await asyncio.to_thread(session.handle, message)
                except (ValueError, TypeError, KeyError) as exc:
                    logger.warning("Twilio payload rejected: %s", exc)
                    continue
                if session.finished:
                    break
        except WebSocketDisconnect:
            pass
        finally:
            await asyncio.to_thread(session.finish)
            prune_sessions(app.state.sessions)
            if dry_run:
                _print_dry_run(session)

    return app


def _print_dry_run(session: TwilioSession) -> None:
    print(f"stream_sid={session.stream_sid or ''}")
    print(f"sample_rate={SAMPLE_RATE}")
    print(f"tracks={','.join(session.streams)}")
    for track, stream in session.streams.items():
        pcm = getattr(stream, "pcm", b"")
        print(f"{track}_pcm_bytes={len(pcm)}")
        print(f"{track}_chunks={len(getattr(stream, 'chunks', []))}")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Bridge Twilio Media Streams from a local WebSocket to Behavioral "
            "Signals over gRPC. Twilio audio is 8 kHz μ-law. --dry-run needs no key."
        )
    )
    parser.add_argument("--host", default="0.0.0.0", help="Bind address (default: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=8000, help="Bind port (default: 8000)")
    parser.add_argument(
        "--mode",
        choices=("behavioral", "deepfakes", "both"),
        default="behavioral",
        help="Which streaming API to call (default: behavioral)",
    )
    parser.add_argument(
        "--level",
        choices=("segment", "utterance", "all"),
        default="all",
        help="StreamingOptions.level (default: all)",
    )
    parser.add_argument(
        "--chunk-ms",
        type=int,
        default=CHUNK_MS,
        help="PCM chunk duration in milliseconds (default: 250)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Decode and frame Twilio audio without calling the API and without an API key",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.chunk_ms <= 0:
        print("--chunk-ms must be a positive integer", file=sys.stderr)
        return 1

    open_stream: StreamFactory
    client = None
    if args.dry_run:
        open_stream = recording_factory
    else:
        load_dotenv(_ENV_PATH, override=False)
        api_key = (os.environ.get("BEHAVIORALSIGNALS_API_KEY") or "").strip()
        if not api_key:
            print(
                "BEHAVIORALSIGNALS_API_KEY is not set. "
                f"Copy {_ENV_PATH.parent / '.env.example'} to {_ENV_PATH} and add your API key.",
                file=sys.stderr,
            )
            return 1
        import requests
        from behavioralsignals import Client
        from behavioralsignals.base import BehavioralSignalsError

        try:
            client = Client()
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        except BehavioralSignalsError as exc:
            print(f"Behavioral Signals API rejected the credentials: {exc}", file=sys.stderr)
            return 1
        except requests.RequestException as exc:
            print(f"Could not reach the Behavioral Signals API: {exc}", file=sys.stderr)
            return 1
        modes = ("behavioral", "deepfakes") if args.mode == "both" else (args.mode,)
        open_stream = live_factory(client, modes=modes, level=args.level)

    import uvicorn

    app = create_app(open_stream=open_stream, chunk_ms=args.chunk_ms, dry_run=args.dry_run)
    try:
        uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    finally:
        if client is not None:
            client.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
