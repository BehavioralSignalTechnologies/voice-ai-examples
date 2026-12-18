#!/usr/bin/env python3
"""Stream one WAV file to the Behavioral Signals streaming API.

16-bit PCM WAV is framed with the stdlib ``wave`` module. G.711 μ-law WAV is
decoded to 16-bit PCM. The file's sample rate is passed through to
``StreamingOptions`` with no resampling.

``--dry-run`` reads, chunks, and frames the file and does not open a client
or read the API key. A live run needs ``BEHAVIORALSIGNALS_API_KEY``.

Usage:
  python stream_file.py --dry-run ../brutal-truth-audio-processing/part-5-python-spectrogram/audio/speech-16k.wav
  python stream_file.py --mode both --realtime speech.wav --output results.jsonl
"""

from __future__ import annotations

import argparse
import itertools
import os
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path

# The script lives in streaming/. Put the repo root on the path so
# `python streaming/stream_file.py` and `python stream_file.py` both import
# the streaming package.
_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from dotenv import load_dotenv  # noqa: E402

from streaming.core.audio import (  # noqa: E402
    SAMPLE_WIDTH,
    AudioFormatError,
    iter_wav_chunks,
    pcm_duration_seconds,
)
from streaming.core.bs_stream import TrackStream  # noqa: E402
from streaming.core.results import JsonlWriter, print_response  # noqa: E402

_ENV_PATH = Path(__file__).resolve().parent / ".env"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Stream a mono WAV file to the Behavioral Signals streaming API. "
            "16-bit PCM is sent as-is. G.711 μ-law WAV is decoded to 16-bit PCM. "
            "The file sample rate is not resampled."
        )
    )
    parser.add_argument(
        "wav",
        help="Path to a mono WAV file (16-bit PCM, or 8-bit G.711 μ-law)",
    )
    parser.add_argument(
        "--mode",
        choices=("behavioral", "deepfakes", "both"),
        default="behavioral",
        help="Which streaming API to call (default: behavioral)",
    )
    parser.add_argument(
        "--chunk-ms",
        type=_positive_int,
        default=250,
        help="PCM chunk duration in milliseconds (default: 250)",
    )
    parser.add_argument(
        "--level",
        choices=("segment", "utterance", "all"),
        default="segment",
        help="StreamingOptions.level (default: segment)",
    )
    parser.add_argument(
        "--realtime",
        action="store_true",
        help="Sleep for each chunk's duration so the file is pushed in real time",
    )
    parser.add_argument(
        "--output",
        metavar="PATH.jsonl",
        help="Write each streaming response as one JSON object per line (live runs)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help=(
            "Read, chunk, and frame the WAV without calling the API "
            "and without an API key"
        ),
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        if args.dry_run:
            return dry_run(args.wav, args.chunk_ms)
        return live_run(
            path=args.wav,
            mode=args.mode,
            chunk_ms=args.chunk_ms,
            level=args.level,
            realtime=args.realtime,
            output=args.output,
        )
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return 130
    except FileNotFoundError as exc:
        print(exc, file=sys.stderr)
        return 1
    except (AudioFormatError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 1


def dry_run(path: str, chunk_ms: int) -> int:
    """Frame ``path`` locally and print chunk count, sample rate, and duration."""
    sample_rate, chunks = iter_wav_chunks(path, chunk_ms=chunk_ms)
    pcm = b"".join(chunks)
    count = _chunk_count(pcm, sample_rate, chunk_ms)
    duration = pcm_duration_seconds(len(pcm), sample_rate)
    print(f"sample_rate={sample_rate}")
    print(f"chunk_ms={chunk_ms}")
    print(f"chunks={count}")
    print(f"pcm_bytes={len(pcm)}")
    print(f"duration_s={duration:.3f}")
    return 0


def live_run(
    *,
    path: str,
    mode: str,
    chunk_ms: int,
    level: str,
    realtime: bool,
    output: str | None,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Open a client, push framed PCM, and print results.

    ``sleep`` is injectable so tests can record real-time pacing without waiting.
    """
    load_dotenv(_ENV_PATH, override=False)
    api_key = (os.environ.get("BEHAVIORALSIGNALS_API_KEY") or "").strip()
    if not api_key:
        print(
            "BEHAVIORALSIGNALS_API_KEY is not set. "
            f"Copy {_ENV_PATH.parent / '.env.example'} to {_ENV_PATH} and add your API key.",
            file=sys.stderr,
        )
        return 1

    sample_rate, chunk_iter = iter_wav_chunks(path, chunk_ms=chunk_ms)
    chunks = iter(chunk_iter)
    try:
        first = next(chunks)
    except StopIteration:
        print(f"{path} has no audio frames.", file=sys.stderr)
        return 1
    chunks = itertools.chain((first,), chunks)
    track = Path(path).stem
    modes = ("behavioral", "deepfakes") if mode == "both" else (mode,)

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

    writer: JsonlWriter | None = None
    if output:
        try:
            writer = JsonlWriter(output)
        except OSError as exc:
            print(f"Could not open {output}: {exc}", file=sys.stderr)
            client.close()
            return 1

    failures: list[BaseException] = []

    def on_result(result_track: str, result_mode: str, response: object) -> None:
        print_response(result_track, result_mode, response)
        if writer is not None:
            writer.write(result_track, result_mode, response)

    def on_error(result_track: str, result_mode: str, exc: BaseException) -> None:
        failures.append(exc)
        print(f"{result_track} {result_mode} error: {exc}", file=sys.stderr)

    stream = TrackStream(
        client,
        track=track,
        sample_rate=sample_rate,
        modes=modes,
        level=level,
        on_result=on_result,
        on_error=on_error,
    )
    started = False
    clean = False
    try:
        stream.start()
        started = True
        _push_chunks(stream, chunks, sample_rate, realtime, sleep)
        clean = True
    finally:
        if started and not clean:
            stream.stop(force=True)
        if started:
            stream.join()
        if writer is not None:
            writer.close()
        client.close()
    return 1 if failures or stream.errors else 0


def _push_chunks(
    stream: TrackStream,
    chunks: Iterator[bytes],
    sample_rate: int,
    realtime: bool,
    sleep: Callable[[float], None],
) -> None:
    for chunk in chunks:
        stream.push_pcm(chunk)
        if realtime:
            sleep(pcm_duration_seconds(len(chunk), sample_rate))
    # End of the file is the end of the turn, so utterance results can flush.
    stream.send_end_of_turn()
    stream.stop()


def _chunk_count(pcm: bytes, sample_rate: int, chunk_ms: int) -> int:
    if not pcm:
        return 0
    from streaming.core.audio import frames_per_chunk

    step = frames_per_chunk(sample_rate, chunk_ms) * SAMPLE_WIDTH
    return (len(pcm) + step - 1) // step


def _positive_int(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be an integer") from exc
    if parsed <= 0:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return parsed


if __name__ == "__main__":
    sys.exit(main())
