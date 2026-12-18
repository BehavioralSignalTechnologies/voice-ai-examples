"""Shared streaming engine for file and telephony adapters.

Telephony packages (``streaming/twilio``, ``streaming/plivo``, ``streaming/vonage``,
and so on) should import from here and leave provider sockets in their own folders.
"""

from .audio import (
    SAMPLE_WIDTH,
    AudioFormatError,
    ChunkBuffer,
    decode_mulaw,
    decode_mulaw_b64,
    iter_wav_chunks,
)
from .bs_stream import TrackStream
from .results import JsonlWriter, format_result_lines, print_response

__all__ = [
    "SAMPLE_WIDTH",
    "AudioFormatError",
    "ChunkBuffer",
    "JsonlWriter",
    "TrackStream",
    "decode_mulaw",
    "decode_mulaw_b64",
    "format_result_lines",
    "iter_wav_chunks",
    "print_response",
]
