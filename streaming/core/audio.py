"""PCM framing for file playback and telephony sockets.

WAV reading uses the stdlib ``wave`` module for 16-bit linear PCM. G.711 μ-law
WAV (format 7, the Part 5 ``speech-g711-mulaw-8k.wav`` clip, and the payload
Twilio and Plivo send) is decoded to 16-bit PCM with ``audioop``. The sample
rate on the file or the socket is left as-is: 8000 stays 8000, 16000 stays
16000. Nothing here resamples.

``audioop`` is in the standard library on Python 3.10–3.12. On 3.13 and later
it is provided by ``audioop-lts``, which ``behavioralsignals`` already installs.
"""

from __future__ import annotations

import audioop
import base64
import binascii
import struct
import wave
from collections.abc import Iterator
from pathlib import Path

SAMPLE_WIDTH = 2
"""Bytes per linear PCM sample. Streaming audio is signed 16-bit mono."""

_WAVE_PCM = 0x0001
_WAVE_MULAW = 0x0007
_SUPPORTED = frozenset({_WAVE_PCM, _WAVE_MULAW})


class AudioFormatError(ValueError):
    """The file is not mono 16-bit PCM or mono G.711 μ-law WAV."""


def decode_mulaw(data: bytes) -> bytes:
    """Decode G.711 μ-law bytes to signed 16-bit little-endian PCM."""
    if not data:
        return b""
    return audioop.ulaw2lin(data, SAMPLE_WIDTH)


def decode_mulaw_b64(payload: str) -> bytes:
    """Decode a base64 G.711 μ-law payload (Twilio/Plivo media frames) to PCM.

    Raises:
        ValueError: ``payload`` is not valid base64.
    """
    try:
        data = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("payload is not valid base64 μ-law audio") from exc
    return decode_mulaw(data)


def frames_per_chunk(sample_rate: int, chunk_ms: int) -> int:
    """Whole PCM frames in one chunk. Shorter than one frame is an error."""
    if sample_rate <= 0:
        raise ValueError(f"sample_rate must be positive, got {sample_rate}")
    if chunk_ms <= 0:
        raise ValueError(f"chunk_ms must be positive, got {chunk_ms}")
    frames = sample_rate * chunk_ms // 1000
    if frames <= 0:
        raise ValueError(
            f"chunk_ms={chunk_ms} is shorter than one frame at {sample_rate} Hz"
        )
    return frames


def pcm_duration_seconds(pcm_nbytes: int, sample_rate: int) -> float:
    """Duration of mono 16-bit PCM, in seconds."""
    if sample_rate <= 0:
        raise ValueError(f"sample_rate must be positive, got {sample_rate}")
    if pcm_nbytes < 0:
        raise ValueError(f"pcm byte count must be >= 0, got {pcm_nbytes}")
    return pcm_nbytes / (sample_rate * SAMPLE_WIDTH)


class ChunkBuffer:
    """Collect short PCM frames and emit fixed-duration chunks.

    Telephony sockets often deliver 20 ms packets. ``TrackStream`` sends a
    larger chunk (250 ms by default) on each gRPC write. ``push`` appends one
    frame and returns every chunk that is now complete. ``flush`` returns a
    trailing partial chunk at the end of the call, or ``None`` when nothing
    is buffered.

    Not thread-safe. Feed it from the socket thread, then hand complete chunks
    to ``TrackStream.push_pcm`` (that call is thread-safe).
    """

    def __init__(
        self,
        sample_rate: int,
        chunk_ms: int = 250,
        sample_width: int = SAMPLE_WIDTH,
    ) -> None:
        if sample_width <= 0:
            raise ValueError(f"sample_width must be positive, got {sample_width}")
        self.sample_rate = sample_rate
        self.chunk_ms = chunk_ms
        self.sample_width = sample_width
        self._chunk_bytes = frames_per_chunk(sample_rate, chunk_ms) * sample_width
        self._buf = bytearray()

    @property
    def chunk_bytes(self) -> int:
        """Size of one full chunk, in bytes."""
        return self._chunk_bytes

    def push(self, frame: bytes) -> list[bytes]:
        """Append ``frame`` and return zero or more complete chunks."""
        if not isinstance(frame, (bytes, bytearray)):
            raise TypeError(f"PCM frame must be bytes, got {type(frame).__name__}")
        if len(frame) % self.sample_width != 0:
            raise ValueError(
                f"PCM frame length {len(frame)} is not a multiple of "
                f"sample width {self.sample_width}"
            )
        if not frame:
            return []
        self._buf.extend(frame)
        ready: list[bytes] = []
        while len(self._buf) >= self._chunk_bytes:
            ready.append(bytes(self._buf[: self._chunk_bytes]))
            del self._buf[: self._chunk_bytes]
        return ready

    def flush(self) -> bytes | None:
        """Return leftover samples shorter than one chunk, if any."""
        if not self._buf:
            return None
        tail = bytes(self._buf)
        self._buf.clear()
        return tail


def iter_wav_chunks(
    path: str | Path,
    chunk_ms: int = 250,
) -> tuple[int, Iterator[bytes]]:
    """Read a mono WAV and yield fixed-duration 16-bit PCM chunks.

    Args:
        path: WAV path. 16-bit linear PCM is read with ``wave``. 8-bit G.711
            μ-law is decoded to 16-bit PCM. Any other encoding, a non-mono
            file, or a missing path raises.
        chunk_ms: Chunk length in milliseconds. The default is 250. The last
            chunk is shorter when the file does not divide evenly.

    Returns:
        ``(sample_rate, chunks)``. ``sample_rate`` is the rate stored on the
        WAV (for example 8000 or 16000), not a resampled rate.

    Raises:
        FileNotFoundError: ``path`` does not exist.
        AudioFormatError: The file is not a supported mono WAV.
        ValueError: ``chunk_ms`` is not a positive duration.
    """
    wav_path = Path(path)
    if not wav_path.exists():
        raise FileNotFoundError(f"Audio file not found: {wav_path}")
    if not wav_path.is_file():
        raise AudioFormatError(f"Audio path is not a file: {wav_path}")

    audio_format, channels, sample_rate, bits, data = _parse_wav(wav_path)
    _require_layout(wav_path, audio_format, channels, sample_rate, bits)
    frame_bytes = frames_per_chunk(sample_rate, chunk_ms) * SAMPLE_WIDTH

    if audio_format == _WAVE_PCM:
        return sample_rate, _iter_pcm_wave(wav_path, frame_bytes)
    return sample_rate, _iter_decoded_mulaw(data, frame_bytes)


def _require_layout(
    path: Path,
    audio_format: int,
    channels: int,
    sample_rate: int,
    bits: int,
) -> None:
    if audio_format not in _SUPPORTED:
        raise AudioFormatError(
            f"{path} uses WAV format {audio_format}; only 16-bit PCM (1) "
            "and G.711 μ-law (7) are supported"
        )
    if channels != 1:
        raise AudioFormatError(
            f"{path} has {channels} channels; only mono WAV is supported"
        )
    if sample_rate <= 0:
        raise AudioFormatError(f"{path} has an invalid sample rate {sample_rate}")
    if audio_format == _WAVE_PCM and bits != 16:
        raise AudioFormatError(
            f"{path} is {bits}-bit PCM; only 16-bit PCM is supported"
        )
    if audio_format == _WAVE_MULAW and bits != 8:
        raise AudioFormatError(
            f"{path} is {bits}-bit μ-law; G.711 μ-law WAV is 8-bit"
        )


def _iter_pcm_wave(path: Path, frame_bytes: int) -> Iterator[bytes]:
    """Yield PCM frames via stdlib ``wave``. Closes the file when exhausted."""
    frames = frame_bytes // SAMPLE_WIDTH
    try:
        wf = wave.open(str(path), "rb")
    except wave.Error as exc:
        raise AudioFormatError(f"Could not read WAV file {path}: {exc}") from exc
    try:
        if wf.getnchannels() != 1 or wf.getsampwidth() != SAMPLE_WIDTH:
            raise AudioFormatError(
                f"{path} is not mono 16-bit PCM "
                f"({wf.getnchannels()} ch, {wf.getsampwidth() * 8}-bit)"
            )
        if wf.getcomptype() != "NONE":
            raise AudioFormatError(
                f"{path} is compressed WAV ({wf.getcomptype()}); expected PCM"
            )
        while True:
            chunk = wf.readframes(frames)
            if not chunk:
                break
            yield chunk
    finally:
        wf.close()


def _iter_decoded_mulaw(mulaw: bytes, frame_bytes: int) -> Iterator[bytes]:
    """Yield PCM chunks decoded from a μ-law data chunk. One μ-law byte per frame."""
    ulaw_frames = frame_bytes // SAMPLE_WIDTH
    for offset in range(0, len(mulaw), ulaw_frames):
        yield decode_mulaw(mulaw[offset : offset + ulaw_frames])


def _parse_wav(path: Path) -> tuple[int, int, int, int, bytes]:
    """Return ``(format, channels, sample_rate, bits, data_bytes)``."""
    try:
        blob = path.read_bytes()
    except OSError as exc:
        raise AudioFormatError(f"Could not read {path}: {exc}") from exc
    if len(blob) < 12:
        raise AudioFormatError(f"{path} is not a WAV file")
    riff, _size, wave_id = struct.unpack_from("<4sI4s", blob, 0)
    if riff != b"RIFF" or wave_id != b"WAVE":
        raise AudioFormatError(f"{path} is not a WAV file")

    offset = 12
    fmt: tuple[int, int, int, int] | None = None
    data: bytes | None = None
    while offset + 8 <= len(blob):
        chunk_id, chunk_size = struct.unpack_from("<4sI", blob, offset)
        offset += 8
        payload = blob[offset : offset + chunk_size]
        if len(payload) < chunk_size:
            raise AudioFormatError(f"{path} is truncated in the {chunk_id!r} chunk")
        if chunk_id == b"fmt ":
            if chunk_size < 16:
                raise AudioFormatError(f"{path} has a truncated fmt chunk")
            audio_format, channels, sample_rate, _byte_rate, _align, bits = struct.unpack_from(
                "<HHIIHH", payload, 0
            )
            fmt = (audio_format, channels, sample_rate, bits)
        elif chunk_id == b"data" and data is None:
            data = payload
        offset += chunk_size + (chunk_size & 1)

    if fmt is None:
        raise AudioFormatError(f"{path} has no fmt chunk")
    if data is None:
        raise AudioFormatError(f"{path} has no data chunk")
    return (*fmt, data)
