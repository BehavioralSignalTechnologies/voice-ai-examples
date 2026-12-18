"""Tests for the streaming core, result formatting, and stream_file CLI."""

from __future__ import annotations

import audioop
import base64
import json
import struct
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path

import grpc
import pytest
from behavioralsignals import END_OF_TURN, EndOfTurn
from behavioralsignals.models import StreamingResultResponse

from streaming.core.audio import (
    SAMPLE_WIDTH,
    AudioFormatError,
    ChunkBuffer,
    decode_mulaw,
    decode_mulaw_b64,
    frames_per_chunk,
    iter_wav_chunks,
    pcm_duration_seconds,
)
from streaming.core.bs_stream import TrackStream
from streaming.core.results import JsonlWriter, format_result_lines, print_response
from streaming.stream_file import _push_chunks, main

REPO = Path(__file__).resolve().parents[2]
AUDIO = REPO / "brutal-truth-audio-processing" / "part-5-python-spectrogram" / "audio"
PCM_WAV = AUDIO / "speech-16k.wav"
MULAW_WAV = AUDIO / "speech-g711-mulaw-8k.wav"
STREAM_FILE = REPO / "streaming" / "stream_file.py"


def _run_cli(args: list[str], env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(STREAM_FILE), *args],
        cwd=REPO,
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


def _env_without_credentials() -> dict[str, str]:
    import os

    env = os.environ.copy()
    env.pop("BEHAVIORALSIGNALS_API_KEY", None)
    env.pop("BEHAVIORALSIGNALS_CID", None)
    return env


def _pcm_bytes(path: Path) -> bytes:
    with wave.open(str(path), "rb") as wf:
        return wf.readframes(wf.getnframes())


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


def _write_pcm(path: Path, *, channels: int, width: int, rate: int, frames: bytes) -> None:
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(width)
        wf.setframerate(rate)
        wf.writeframes(frames)


def _write_raw_wav(path: Path, audio_format: int, channels: int, rate: int, bits: int, data: bytes) -> None:
    block_align = channels * max(bits // 8, 1)
    byte_rate = rate * block_align
    fmt = struct.pack("<HHIIHH", audio_format, channels, rate, byte_rate, block_align, bits)
    chunks = b"fmt " + struct.pack("<I", len(fmt)) + fmt
    chunks += b"data" + struct.pack("<I", len(data)) + data
    if len(data) & 1:
        chunks += b"\x00"
    blob = b"RIFF" + struct.pack("<I", 4 + len(chunks)) + b"WAVE" + chunks
    path.write_bytes(blob)


class _Response:
    def __init__(self, label: str = "neutral") -> None:
        self.results = [
            {
                "task": "emotion",
                "finalLabel": label,
                "st": 0.0,
                "et": 0.25,
                "prediction": [{"label": label, "posterior": "0.5"}],
            }
        ]

    def model_dump(self) -> dict:
        return {"results": self.results}


class FakeRpcError(grpc.RpcError):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self._message = message

    def __str__(self) -> str:
        return self._message


class _RecordingResults:
    """Pulls the audio iterator the way StreamingResults pulls stream_audio."""

    def __init__(self, audio_stream) -> None:
        self._audio = audio_stream
        self.received: list = []
        self.cancelled = False
        self.entered = threading.Event()

    def __iter__(self):
        return self

    def __next__(self):
        self.entered.set()
        if self.cancelled:
            raise StopIteration
        item = next(self._audio)
        if self.cancelled:
            raise StopIteration
        self.received.append(item)
        return _Response()

    def cancel(self) -> None:
        self.cancelled = True


class _BoomResults:
    def __init__(self, _audio_stream) -> None:
        self.entered = threading.Event()
        self.cancelled = False

    def __iter__(self):
        return self

    def __next__(self):
        self.entered.set()
        raise FakeRpcError("unavailable")

    def cancel(self) -> None:
        self.cancelled = True


class _CancelRaisesResults:
    def __init__(self, _audio_stream) -> None:
        self.entered = threading.Event()
        self.release = threading.Event()
        self.cancelled = False

    def __iter__(self):
        return self

    def __next__(self):
        self.entered.set()
        self.release.wait(timeout=2)
        if self.cancelled:
            raise FakeRpcError("cancelled")
        raise AssertionError("expected the stream to be cancelled")

    def cancel(self) -> None:
        self.cancelled = True


class _Endpoint:
    def __init__(self, factory=_RecordingResults) -> None:
        self.factory = factory
        self.options = []
        self.results = []
        self._lock = threading.Lock()

    def stream_audio(self, audio_stream, options):
        with self._lock:
            self.options.append(options)
        result = self.factory(audio_stream)
        with self._lock:
            self.results.append(result)
        return result


class _Client:
    def __init__(self, behavioral=None, deepfakes=None) -> None:
        self.behavioral = behavioral if behavioral is not None else _Endpoint()
        self.deepfakes = deepfakes if deepfakes is not None else _Endpoint()


def _wait_result(endpoint, timeout: float = 2):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with endpoint._lock:
            if endpoint.results:
                return endpoint.results[0]
        time.sleep(0.01)
    raise AssertionError("stream_audio was not called")


def _collect(mode_names, client, *, sample_rate=16000, level="segment", pushes=None, force=False):
    seen: list[tuple[str, str]] = []
    errors: list[tuple[str, str, BaseException]] = []
    done = threading.Event()

    def on_result(track, mode, response):
        seen.append((track, mode))

    def on_error(track, mode, exc):
        errors.append((track, mode, exc))
        done.set()

    stream = TrackStream(
        client,
        track="inbound",
        sample_rate=sample_rate,
        modes=mode_names,
        level=level,
        on_result=on_result,
        on_error=on_error,
    )
    stream.start()
    if pushes:
        for item in pushes:
            if item is END_OF_TURN:
                stream.send_end_of_turn()
            else:
                stream.push_pcm(item)
    stream.stop(force=force)
    stream.join(timeout=2)
    alive = [thread.name for thread in stream._threads if thread.is_alive()]
    return stream, seen, errors, alive


# --- WAV chunking -----------------------------------------------------------------


def test_pcm_wav_chunks_match_wave_frames():
    sample_rate, chunks = iter_wav_chunks(PCM_WAV, chunk_ms=250)
    parts = list(chunks)
    pcm = _pcm_bytes(PCM_WAV)
    step = frames_per_chunk(16000, 250) * SAMPLE_WIDTH

    assert sample_rate == 16000
    assert b"".join(parts) == pcm
    assert all(len(part) == step for part in parts[:-1])
    assert 0 < len(parts[-1]) <= step
    assert pcm_duration_seconds(len(pcm), sample_rate) == pytest.approx(3.52)


def test_mulaw_wav_decodes_at_native_8khz():
    sample_rate, chunks = iter_wav_chunks(MULAW_WAV, chunk_ms=250)
    parts = list(chunks)
    mulaw = _mulaw_payload(MULAW_WAV)
    pcm = b"".join(parts)
    step = frames_per_chunk(8000, 250) * SAMPLE_WIDTH

    assert sample_rate == 8000
    assert pcm == audioop.ulaw2lin(mulaw, SAMPLE_WIDTH)
    assert len(mulaw) == 28160
    assert all(len(part) == step for part in parts[:-1])
    assert len(parts[-1]) == (len(mulaw) % (step // SAMPLE_WIDTH)) * SAMPLE_WIDTH
    assert pcm_duration_seconds(len(pcm), sample_rate) == pytest.approx(3.52)
    assert sample_rate != 16000


def test_wav_reader_rejects_missing_stereo_narrow_and_other_codecs(tmp_path: Path):
    missing = tmp_path / "nope.wav"
    with pytest.raises(FileNotFoundError, match="Audio file not found"):
        iter_wav_chunks(missing)

    stereo = tmp_path / "stereo.wav"
    _write_pcm(stereo, channels=2, width=2, rate=16000, frames=b"\x00\x00\x00\x00" * 16)
    with pytest.raises(AudioFormatError, match="only mono"):
        iter_wav_chunks(stereo)

    narrow = tmp_path / "8bit.wav"
    _write_pcm(narrow, channels=1, width=1, rate=8000, frames=b"\x80" * 16)
    with pytest.raises(AudioFormatError, match="16-bit PCM"):
        iter_wav_chunks(narrow)

    alaw = tmp_path / "alaw.wav"
    _write_raw_wav(alaw, audio_format=6, channels=1, rate=8000, bits=8, data=b"\xff" * 8)
    with pytest.raises(AudioFormatError, match="only 16-bit PCM"):
        iter_wav_chunks(alaw)

    junk = tmp_path / "notes.txt"
    junk.write_bytes(b"not a wav")
    with pytest.raises(AudioFormatError, match="not a WAV file"):
        iter_wav_chunks(junk)


def test_decode_mulaw_and_base64_round_trip():
    pcm = struct.pack("<4h", 0, 1000, -1000, 16000)
    encoded = audioop.lin2ulaw(pcm, SAMPLE_WIDTH)
    assert decode_mulaw(b"") == b""
    assert decode_mulaw(encoded) == audioop.ulaw2lin(encoded, SAMPLE_WIDTH)
    assert decode_mulaw(b"\xff") == b"\x00\x00"
    payload = base64.b64encode(encoded).decode("ascii")
    assert decode_mulaw_b64(payload) == decode_mulaw(encoded)
    with pytest.raises(ValueError, match="base64"):
        decode_mulaw_b64("not base64!!!")


def test_chunk_buffer_reassembles_20ms_telephony_frames():
    # 20 ms at 8 kHz is 160 samples / 320 bytes. 250 ms is 4000 bytes.
    buffer = ChunkBuffer(sample_rate=8000, chunk_ms=250)
    assert buffer.chunk_bytes == 4000
    frame = b"\x01\x02" * 160
    ready: list[bytes] = []
    for _ in range(12):
        ready.extend(buffer.push(frame))
    assert ready == []
    ready.extend(buffer.push(frame))
    assert ready == [frame * 12 + frame[: 4000 - 320 * 12]]
    assert len(ready[0]) == 4000
    tail = buffer.flush()
    assert tail is not None
    assert len(tail) == (13 * 320) - 4000
    assert buffer.flush() is None

    exact = ChunkBuffer(sample_rate=8000, chunk_ms=250)
    chunks = exact.push(b"\x00\x01" * 2000)
    assert chunks == [b"\x00\x01" * 2000]
    assert exact.flush() is None

    with pytest.raises(ValueError, match="sample width"):
        exact.push(b"\x00")
    with pytest.raises(TypeError):
        exact.push("pcm")  # type: ignore[arg-type]


# --- TrackStream ------------------------------------------------------------------


def test_track_stream_behavioral_deepfakes_and_both():
    pcm = b"\x00\x01" * 80
    for modes in (("behavioral",), ("deepfakes",), ("behavioral", "deepfakes")):
        client = _Client()
        _stream, seen, errors, alive = _collect(
            modes,
            client,
            sample_rate=8000,
            level="utterance",
            pushes=[pcm, pcm, END_OF_TURN],
        )
        assert errors == []
        assert alive == []
        for mode in modes:
            endpoint = getattr(client, mode)
            assert len(endpoint.results) == 1
            assert endpoint.results[0].received == [pcm, pcm, END_OF_TURN]
            assert all(isinstance(item, (bytes, EndOfTurn)) for item in endpoint.results[0].received)
            assert endpoint.results[0].received[-1] is END_OF_TURN
            options = endpoint.options[0]
            assert options.sample_rate == 8000
            assert options.encoding == "LINEAR_PCM"
            assert options.level == "utterance"
            assert seen.count(("inbound", mode)) == 3


def test_track_stream_stop_cancel_and_rpc_error():
    client = _Client()
    errors: list[BaseException] = []
    stream = TrackStream(
        client,
        track="inbound",
        sample_rate=16000,
        on_result=lambda *args: None,
        on_error=lambda _track, _mode, exc: errors.append(exc),
    )
    stream.start()
    try:
        result = _wait_result(client.behavioral)
        assert result.entered.wait(2)
        stream.stop(force=True)
    finally:
        stream.join(timeout=2)
    assert result.cancelled
    assert errors == []
    assert stream.errors == []
    assert not any(thread.is_alive() for thread in stream._threads)

    errors = []
    boom = _Client(behavioral=_Endpoint(_BoomResults))
    stream = TrackStream(
        boom,
        track="inbound",
        sample_rate=16000,
        on_result=lambda *args: None,
        on_error=lambda _track, _mode, exc: errors.append(exc),
    )
    stream.start()
    try:
        result = _wait_result(boom.behavioral)
        assert result.entered.wait(2)
        stream.stop()
    finally:
        stream.join(timeout=2)
    assert len(errors) == 1
    assert isinstance(errors[0], grpc.RpcError)
    assert "unavailable" in str(errors[0])

    suppressed: list[BaseException] = []
    cancelling = _Client(behavioral=_Endpoint(_CancelRaisesResults))
    stream = TrackStream(
        cancelling,
        track="inbound",
        sample_rate=16000,
        on_result=lambda *args: None,
        on_error=lambda _track, _mode, exc: suppressed.append(exc),
    )
    stream.start()
    try:
        result = _wait_result(cancelling.behavioral)
        assert result.entered.wait(2)
        stream.stop(force=True)
        result.release.set()
    finally:
        result.release.set()
        stream.join(timeout=2)
    assert result.cancelled
    assert suppressed == []
    assert stream.errors == []


def test_track_stream_rejects_bad_lifecycle_and_odd_pcm():
    client = _Client()

    def on_result(*_args):
        return None

    with pytest.raises(ValueError, match="unknown mode"):
        TrackStream(client, track="t", sample_rate=8000, modes=("video",), on_result=on_result)
    stream = TrackStream(client, track="t", sample_rate=8000, on_result=on_result)
    with pytest.raises(RuntimeError, match="start"):
        stream.push_pcm(b"\x00\x00")
    stream.start()
    with pytest.raises(RuntimeError, match="already started"):
        stream.start()
    with pytest.raises(ValueError, match="multiple of 2"):
        stream.push_pcm(b"\x00")
    stream.push_pcm(b"")
    stream.send_end_of_turn()
    stream.stop()
    stream.join(timeout=2)
    # An empty push is ignored. The turn marker is still delivered.
    assert client.behavioral.results[0].received == [END_OF_TURN]
    with pytest.raises(RuntimeError, match="stopped"):
        stream.push_pcm(b"\x00\x00")


# --- results ----------------------------------------------------------------------


def test_format_and_jsonl_round_trip(tmp_path: Path):
    response = StreamingResultResponse.model_validate(
        {
            "pid": 7,
            "messageId": 3,
            "result": [
                {
                    "startTime": "0.209",
                    "endTime": "2.000",
                    "task": "emotion",
                    "finalLabel": "neutral",
                    "level": "segment",
                    "prediction": [{"label": "neutral", "posterior": "0.80"}],
                },
                {
                    "startTime": "0.209",
                    "endTime": "2.000",
                    "task": "features",
                    "embedding": "[0.1, 0.2]",
                },
                {
                    "startTime": "1.000",
                    "endTime": "3.500",
                    "task": "continuous_valence",
                    "prediction": [{"score": "0.25"}],
                },
            ],
        }
    )
    lines = format_result_lines("speech-16k", "behavioral", response)
    assert lines == [
        "speech-16k behavioral 0.209–2.000 emotion neutral",
        "speech-16k behavioral 1.000–3.500 continuous_valence 0.25",
    ]
    import io

    buf = io.StringIO()
    print_response("speech-16k", "deepfakes", response, file=buf)
    assert "deepfakes 0.209–2.000 emotion neutral" in buf.getvalue()

    path = tmp_path / "results.jsonl"
    with JsonlWriter(path) as writer:
        writer.write("speech-16k", "behavioral", response)
        writer.write("speech-16k", "deepfakes", response)
    payload = [json.loads(line) for line in path.read_text().splitlines()]
    assert len(payload) == 2
    assert payload[0]["track"] == "speech-16k"
    assert payload[0]["mode"] == "behavioral"
    assert payload[1]["mode"] == "deepfakes"
    tasks = [row["task"] for row in payload[0]["results"]]
    assert "emotion" in tasks
    assert "features" in tasks
    assert "continuous_valence" in tasks
    assert "neutral" in path.read_text()
    assert "[0.1, 0.2]" in path.read_text()


# --- CLI --------------------------------------------------------------------------


def test_stream_file_help_and_dry_run_on_both_samples():
    help_proc = _run_cli(["--help"])
    assert help_proc.returncode == 0
    for flag in ("--mode", "--chunk-ms", "--level", "--realtime", "--output", "--dry-run"):
        assert flag in help_proc.stdout
    assert "behavioral" in help_proc.stdout
    assert "deepfakes" in help_proc.stdout

    env = _env_without_credentials()
    for path, rate, chunks in ((PCM_WAV, 16000, 15), (MULAW_WAV, 8000, 15)):
        proc = _run_cli(["--dry-run", str(path)], env=env)
        assert proc.returncode == 0, proc.stderr
        assert f"sample_rate={rate}" in proc.stdout
        assert "chunk_ms=250" in proc.stdout
        assert f"chunks={chunks}" in proc.stdout
        assert "duration_s=3.520" in proc.stdout
        assert "BEHAVIORALSIGNALS_API_KEY" not in proc.stderr

    wider = _run_cli(["--dry-run", "--chunk-ms", "500", str(PCM_WAV)], env=env)
    assert wider.returncode == 0
    assert "chunk_ms=500" in wider.stdout
    assert "chunks=8" in wider.stdout
    assert "duration_s=3.520" in wider.stdout


def test_stream_file_dry_run_skips_output_and_live_run_requires_a_key(tmp_path: Path, capsys, monkeypatch):
    output = tmp_path / "should-not-exist.jsonl"
    proc = _run_cli(
        ["--dry-run", "--output", str(output), str(PCM_WAV)],
        env=_env_without_credentials(),
    )
    assert proc.returncode == 0
    assert not output.exists()

    missing = _run_cli(["--dry-run", str(tmp_path / "missing.wav")], env=_env_without_credentials())
    assert missing.returncode == 1
    assert "Audio file not found" in missing.stderr

    bad = _run_cli(["--mode", "video", str(PCM_WAV)])
    assert bad.returncode == 2

    live = _run_cli([str(PCM_WAV)], env=_env_without_credentials())
    assert live.returncode == 1
    assert "BEHAVIORALSIGNALS_API_KEY" in live.stderr

    monkeypatch.delenv("BEHAVIORALSIGNALS_API_KEY", raising=False)
    monkeypatch.delenv("BEHAVIORALSIGNALS_CID", raising=False)
    code = main([str(PCM_WAV)])
    captured = capsys.readouterr()
    assert code == 1
    assert "BEHAVIORALSIGNALS_API_KEY" in captured.err

    paced: list[float] = []
    sink: list = []

    class _Sink:
        def push_pcm(self, chunk: bytes) -> None:
            sink.append(chunk)

        def send_end_of_turn(self) -> None:
            sink.append(END_OF_TURN)

        def stop(self, *, force: bool = False) -> None:
            sink.append(("stop", force))

    chunk = b"\x00\x00" * 800  # 100 ms at 8 kHz
    _push_chunks(_Sink(), iter([chunk, chunk[: SAMPLE_WIDTH]]), 8000, True, paced.append)
    assert sink[0] == chunk
    assert sink[-2] is END_OF_TURN
    assert sink[-1] == ("stop", False)
    assert paced[0] == pytest.approx(0.1)
    assert paced[1] == pytest.approx(1 / 8000)


class _OverlapWriter:
    """Fails the test if two threads are inside write() at the same time."""

    def __init__(self) -> None:
        self.chunks: list[str] = []
        self.overlap = False
        self._active = 0
        self._guard = threading.Lock()

    def write(self, data: str) -> int:
        with self._guard:
            self._active += 1
            if self._active > 1:
                self.overlap = True
        time.sleep(0.001)
        self.chunks.append(data)
        with self._guard:
            self._active -= 1
        return len(data)

    def flush(self) -> None:
        return None


class _HoldResults:
    """Does not read the audio queue until ``release`` is set."""

    def __init__(self, audio_stream) -> None:
        self._audio = audio_stream
        self.entered = threading.Event()
        self.release = threading.Event()
        self.received: list = []
        self.cancelled = False

    def __iter__(self):
        return self

    def __next__(self):
        self.entered.set()
        self.release.wait(timeout=5)
        if self.cancelled:
            raise StopIteration
        item = next(self._audio)
        self.received.append(item)
        return _Response()

    def cancel(self) -> None:
        self.cancelled = True
        self.release.set()


class _SlowResults:
    def __init__(self, _audio_stream) -> None:
        self.entered = threading.Event()

    def __iter__(self):
        return self

    def __next__(self):
        self.entered.set()
        time.sleep(0.45)
        raise StopIteration

    def cancel(self) -> None:
        return None


def test_print_and_jsonl_writes_do_not_interleave(tmp_path: Path):
    response = _Response("neutral")
    writer = _OverlapWriter()

    def emit(mode: str) -> None:
        for _ in range(20):
            print_response("inbound", mode, response, file=writer)

    threads = [
        threading.Thread(target=emit, args=("behavioral",)),
        threading.Thread(target=emit, args=("deepfakes",)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=2)
    assert writer.overlap is False
    text = "".join(writer.chunks)
    lines = [line for line in text.splitlines() if line]
    assert len(lines) == 40
    assert all(line.endswith("emotion neutral") for line in lines)

    path = tmp_path / "concurrent.jsonl"
    jsonl = JsonlWriter(path)

    def write_rows(mode: str) -> None:
        for _ in range(30):
            jsonl.write("inbound", mode, response)

    threads = [
        threading.Thread(target=write_rows, args=("behavioral",)),
        threading.Thread(target=write_rows, args=("deepfakes",)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=2)
    jsonl.close()
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    assert len(rows) == 60
    assert {row["mode"] for row in rows} == {"behavioral", "deepfakes"}


def test_bounded_queue_blocks_until_the_worker_reads():
    client = _Client()
    default = TrackStream(client, track="t", sample_rate=8000, on_result=lambda *args: None)
    assert default.max_queue_size == 256
    assert default._queues["behavioral"].maxsize == 256
    unbounded = TrackStream(
        client,
        track="t",
        sample_rate=8000,
        max_queue_size=0,
        on_result=lambda *args: None,
    )
    assert unbounded._queues["behavioral"].maxsize == 0
    with pytest.raises(ValueError, match="max_queue_size"):
        TrackStream(
            client,
            track="t",
            sample_rate=8000,
            max_queue_size=-1,
            on_result=lambda *args: None,
        )

    held = _Client(behavioral=_Endpoint(_HoldResults))
    stream = TrackStream(
        held,
        track="inbound",
        sample_rate=8000,
        max_queue_size=1,
        on_result=lambda *args: None,
    )
    chunk = b"\x00\x01" * 8
    stream.start()
    finished = threading.Event()
    try:
        result = _wait_result(held.behavioral)
        assert result.entered.wait(2)
        stream.push_pcm(chunk)
        assert stream._queues["behavioral"].full()

        def push_second() -> None:
            stream.push_pcm(chunk)
            finished.set()

        threading.Thread(target=push_second, daemon=True).start()
        assert not finished.wait(0.2)
        result.release.set()
        assert finished.wait(2)
        stream.stop()
    finally:
        result.release.set()
        stream.join(timeout=2)
    assert not any(thread.is_alive() for thread in stream._threads)


def test_force_stop_unblocks_a_push_waiting_on_a_full_queue():
    held = _Client(behavioral=_Endpoint(_HoldResults))
    stream = TrackStream(
        held,
        track="inbound",
        sample_rate=8000,
        max_queue_size=1,
        on_result=lambda *args: None,
    )
    chunk = b"\x00\x01" * 8
    stream.start()
    finished = threading.Event()
    result = None
    try:
        result = _wait_result(held.behavioral)
        assert result.entered.wait(2)
        stream.push_pcm(chunk)

        def push_second() -> None:
            stream.push_pcm(chunk)
            finished.set()

        threading.Thread(target=push_second, daemon=True).start()
        assert not finished.wait(0.2)
        stream.stop(force=True)
        assert finished.wait(2)
    finally:
        if result is not None:
            result.release.set()
        stream.join(timeout=2)
    assert result is not None and result.cancelled
    assert not any(thread.is_alive() for thread in stream._threads)


def test_join_timeout_is_shared_across_modes():
    client = _Client(
        behavioral=_Endpoint(_SlowResults),
        deepfakes=_Endpoint(_SlowResults),
    )
    stream = TrackStream(
        client,
        track="inbound",
        sample_rate=16000,
        modes=("behavioral", "deepfakes"),
        on_result=lambda *args: None,
    )
    stream.start()
    try:
        behavioral = _wait_result(client.behavioral)
        deepfakes = _wait_result(client.deepfakes)
        assert behavioral.entered.wait(2)
        assert deepfakes.entered.wait(2)
        started = time.monotonic()
        stream.join(timeout=0.25)
        elapsed = time.monotonic() - started
        # A per-thread timeout would wait about 0.25s twice.
        assert elapsed < 0.4
        assert any(thread.is_alive() for thread in stream._threads)
    finally:
        stream.join(timeout=2)
    assert not any(thread.is_alive() for thread in stream._threads)


def test_live_run_rejects_a_wav_with_no_audio_frames(tmp_path: Path, monkeypatch, capsys):
    empty = tmp_path / "empty.wav"
    _write_pcm(empty, channels=1, width=2, rate=16000, frames=b"")
    monkeypatch.setenv("BEHAVIORALSIGNALS_API_KEY", "test-key")
    code = main([str(empty)])
    captured = capsys.readouterr()
    assert code == 1
    assert "no audio frames" in captured.err

    env = _env_without_credentials()
    env["BEHAVIORALSIGNALS_API_KEY"] = "test-key"
    proc = _run_cli([str(empty)], env=env)
    assert proc.returncode == 1
    assert "no audio frames" in proc.stderr
