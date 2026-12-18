"""One audio track, one or two Behavioral Signals streaming RPCs.

``client.behavioral.stream_audio`` and ``client.deepfakes.stream_audio`` are
synchronous: they pull PCM from an iterator and block until the server closes
the call. ``TrackStream`` runs each call on its own worker thread and feeds it
from a ``queue.Queue``, so a file reader or a telephony WebSocket can
``push_pcm`` without owning that loop.

Pass a ``behavioralsignals.Client``, or any object with the same
``behavioral`` / ``deepfakes`` ``stream_audio`` methods. Tests inject a fake
client. This class never constructs a ``Client`` and never reads the API key.
``Client()`` authenticates on init, which is the caller's job (see
``stream_file.py``).

The PCM sample rate is forwarded to ``StreamingOptions`` unchanged.
"""

from __future__ import annotations

import queue
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from typing import Any

import grpc
from behavioralsignals import END_OF_TURN, StreamingOptions

MODES = ("behavioral", "deepfakes")
LEVELS = ("segment", "utterance", "all")

OnResult = Callable[[str, str, Any], None]
OnError = Callable[[str, str, BaseException], None]

# Distinct from PCM bytes and from END_OF_TURN. Ends one mode's iterator.
_SENTINEL = object()

# 256 chunks of 250 ms is about 64 seconds of audio waiting to be sent.
DEFAULT_MAX_QUEUE_SIZE = 256
_PUT_TIMEOUT_S = 0.05


class TrackStream:
    """Background ``stream_audio`` loop for a single named track.

    Args:
        client: SDK client or a fake with ``behavioral`` and/or ``deepfakes``.
        track: Name passed to the callbacks (a filename, ``"inbound"``, …).
        sample_rate: Hz of the PCM you will push. Not resampled.
        modes: ``"behavioral"``, ``"deepfakes"``, or both.
        level: ``StreamingOptions.level``. ``segment``, ``utterance``, or ``all``.
        on_result: ``on_result(track, mode, response)`` for each
            ``StreamingResultResponse``.
        on_error: ``on_error(track, mode, exc)`` for a failed call. gRPC
            cancellations from ``stop(force=True)`` are not reported.
        max_queue_size: Per-mode queue bound. ``push_pcm`` blocks when the
            queue is full, which is the backpressure for a long call.
            Default ``256``. Pass ``0`` for an unbounded queue.
    """

    def __init__(
        self,
        client: Any,
        *,
        track: str,
        sample_rate: int,
        modes: Sequence[str] = ("behavioral",),
        level: str = "segment",
        on_result: OnResult,
        on_error: OnError | None = None,
        max_queue_size: int = DEFAULT_MAX_QUEUE_SIZE,
    ) -> None:
        if isinstance(modes, str):
            raise TypeError("modes must be a sequence of mode names, not a string")
        selected = tuple(dict.fromkeys(modes))
        if not selected:
            raise ValueError("at least one mode is required")
        unknown = [mode for mode in selected if mode not in MODES]
        if unknown:
            raise ValueError(
                f"unknown mode {unknown[0]!r}; expected one of {', '.join(MODES)}"
            )
        if level not in LEVELS:
            raise ValueError(
                f"unknown level {level!r}; expected one of {', '.join(LEVELS)}"
            )
        if sample_rate <= 0:
            raise ValueError(f"sample_rate must be positive, got {sample_rate}")
        if not track:
            raise ValueError("track name must be non-empty")
        if max_queue_size < 0:
            raise ValueError(
                f"max_queue_size must be >= 0 (0 means unbounded), got {max_queue_size}"
            )

        self.client = client
        self.track = track
        self.sample_rate = sample_rate
        self.modes = selected
        self.level = level
        self.on_result = on_result
        self.on_error = on_error
        self.max_queue_size = max_queue_size

        self._queues: dict[str, queue.Queue[Any]] = {
            mode: queue.Queue(maxsize=max_queue_size) for mode in selected
        }
        self._threads: list[threading.Thread] = []
        self._results: dict[str, Any] = {}
        self._results_lock = threading.Lock()
        self._state = threading.Condition()
        self._errors_lock = threading.Lock()
        self._errors: list[BaseException] = []
        self._inflight = 0
        self._started = False
        self._stopped = False
        self._force = threading.Event()

    @property
    def started(self) -> bool:
        return self._started

    @property
    def stopped(self) -> bool:
        return self._stopped

    @property
    def errors(self) -> list[BaseException]:
        """Exceptions reported to ``on_error``, oldest first."""
        with self._errors_lock:
            return list(self._errors)

    def start(self) -> None:
        """Start one worker thread per mode. The RPC opens on the first pull."""
        with self._state:
            if self._started:
                raise RuntimeError("TrackStream is already started")
            self._started = True
            for mode in self.modes:
                thread = threading.Thread(
                    target=self._run_mode,
                    name=f"bs-stream-{self.track}-{mode}",
                    args=(mode,),
                    daemon=False,
                )
                self._threads.append(thread)
        for thread in self._threads:
            thread.start()

    def push_pcm(self, chunk: bytes) -> None:
        """Enqueue one 16-bit mono PCM chunk for every active mode."""
        if isinstance(chunk, bytearray):
            chunk = bytes(chunk)
        elif not isinstance(chunk, bytes):
            raise TypeError(f"PCM chunk must be bytes, got {type(chunk).__name__}")
        if len(chunk) % 2 != 0:
            raise ValueError(
                f"PCM chunk length {len(chunk)} must be a multiple of 2 (16-bit samples)"
            )
        if not chunk:
            self._require_open()
            return
        self._enqueue(chunk)

    def send_end_of_turn(self) -> None:
        """Enqueue ``END_OF_TURN`` so the server can flush utterance results.

        Call once per turn, when the turn has actually ended. The marker is a
        separate gRPC message with no audio; it is not written into the PCM.
        """
        self._enqueue(END_OF_TURN)

    def stop(self, *, force: bool = False) -> None:
        """Stop sending audio.

        The normal path enqueues a sentinel. PCM and ``END_OF_TURN`` markers
        already queued are still sent, then each ``stream_audio`` call returns
        and its worker exits. ``join`` waits for that.

        ``force=True`` is a hard close: the sentinel is queued, queued audio is
        dropped, and ``StreamingResults.cancel()`` is called from this thread.
        A forced cancel is not delivered to ``on_error``.
        """
        with self._state:
            if not self._started:
                raise RuntimeError("TrackStream.start() was not called")
            already = self._stopped
            self._stopped = True
            if force:
                self._force.set()
            # A blocked push_pcm must finish or abort before the sentinel,
            # otherwise the sentinel can land first and the chunk is stranded.
            while self._inflight:
                self._state.wait()
        if not already:
            for mode_queue in self._queues.values():
                self._put_sentinel(mode_queue)
        if force:
            self._cancel_results()

    def join(self, timeout: float | None = None) -> None:
        """Wait for every worker started by ``start``.

        ``timeout`` is one deadline for the whole call. With ``--mode both``
        the second thread only gets whatever time the first thread left.
        """
        if timeout is None:
            for thread in self._threads:
                thread.join()
            return
        deadline = time.monotonic() + timeout
        for thread in self._threads:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            thread.join(remaining)

    def _require_open(self) -> None:
        with self._state:
            if not self._started:
                raise RuntimeError("TrackStream.start() was not called")
            if self._stopped:
                raise RuntimeError("TrackStream is stopped")

    def _enqueue(self, item: Any) -> None:
        with self._state:
            if not self._started:
                raise RuntimeError("TrackStream.start() was not called")
            if self._stopped:
                raise RuntimeError("TrackStream is stopped")
            self._inflight += 1
        try:
            for mode_queue in self._queues.values():
                self._put(mode_queue, item)
        finally:
            with self._state:
                self._inflight -= 1
                self._state.notify_all()

    def _put(self, mode_queue: queue.Queue[Any], item: Any) -> None:
        """Block until the bounded queue has room, or the stream is force-closed."""
        while True:
            if self._force.is_set():
                return
            try:
                mode_queue.put(item, timeout=_PUT_TIMEOUT_S)
                return
            except queue.Full:
                if not self._workers_alive():
                    raise RuntimeError(
                        "TrackStream worker exited while the audio queue was full"
                    ) from None

    def _put_sentinel(self, mode_queue: queue.Queue[Any]) -> None:
        while True:
            try:
                mode_queue.put(_SENTINEL, timeout=_PUT_TIMEOUT_S)
                return
            except queue.Full:
                if self._force.is_set() or not self._workers_alive():
                    # The iterator stops on the force flag, so a sentinel is
                    # only needed to wake a worker blocked on an empty queue.
                    return

    def _workers_alive(self) -> bool:
        return any(thread.is_alive() for thread in self._threads)

    def _audio_iterator(self, mode: str) -> Iterator[Any]:
        mode_queue = self._queues[mode]
        while True:
            item = mode_queue.get()
            if self._force.is_set() or item is _SENTINEL:
                return
            yield item

    def _run_mode(self, mode: str) -> None:
        try:
            api = getattr(self.client, mode)
            options = StreamingOptions(
                sample_rate=self.sample_rate,
                encoding="LINEAR_PCM",
                level=self.level,  # type: ignore[arg-type]
            )
            results = api.stream_audio(
                audio_stream=self._audio_iterator(mode),
                options=options,
            )
            with self._results_lock:
                self._results[mode] = results
            if self._force.is_set():
                _cancel(results)
                return
            for response in results:
                if self._force.is_set():
                    break
                self.on_result(self.track, mode, response)
        except grpc.RpcError as exc:
            if self._force.is_set():
                return
            self._report_error(mode, exc)
        except Exception as exc:
            if self._force.is_set():
                return
            self._report_error(mode, exc)

    def _report_error(self, mode: str, exc: BaseException) -> None:
        with self._errors_lock:
            self._errors.append(exc)
        if self.on_error is not None:
            self.on_error(self.track, mode, exc)

    def _cancel_results(self) -> None:
        with self._results_lock:
            results = list(self._results.values())
        for result in results:
            _cancel(result)


def _cancel(result: Any) -> None:
    cancel = getattr(result, "cancel", None)
    if cancel is None:
        return
    try:
        cancel()
    except Exception:
        # A finished or fake stream should not hide shutdown.
        return
