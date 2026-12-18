"""Console lines and JSONL for ``StreamingResultResponse`` objects.

One response can carry several result rows (emotion, speaking rate, a
deepfake score, …). Each row with a ``finalLabel`` or a numeric score is one
console line:

    ``{track} {mode} {st}–{et} {task} {finalLabel or score}``

Rows with neither (the features row, which only carries an embedding) are
left off the console. The JSONL writer stores the whole response.
"""

from __future__ import annotations

import json
import sys
import threading
from pathlib import Path
from typing import Any, TextIO

# One lock for the process console. `--mode both` and multi-track adapters
# call print_response from more than one worker thread.
_PRINT_LOCK = threading.Lock()


def format_result_lines(track: str, mode: str, response: Any) -> list[str]:
    """Return one display line per labeled or scored row. Rows without either are skipped."""
    lines: list[str] = []
    for item in _result_items(response):
        shown = _label_or_score(item)
        if not shown:
            continue
        task = _field(item, "task") or "?"
        st = _format_seconds(_field(item, "st"))
        et = _format_seconds(_field(item, "et"))
        lines.append(f"{track} {mode} {st}–{et} {task} {shown}")
    return lines


def print_response(
    track: str,
    mode: str,
    response: Any,
    *,
    file: TextIO | None = None,
) -> None:
    """Print ``format_result_lines`` to ``file`` (stdout by default).

    The lines of one response are written under a lock so concurrent tracks
    or modes cannot interleave them.
    """
    out = sys.stdout if file is None else file
    lines = format_result_lines(track, mode, response)
    if not lines:
        return
    with _PRINT_LOCK:
        for line in lines:
            print(line, file=out)


class JsonlWriter:
    """Append one JSON object per streaming response.

    Each line is ``{"track", "mode", ...response fields}``. ``close`` is
    idempotent. Use it as a context manager.
    """

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._fh = self.path.open("w", encoding="utf-8")
        self._lock = threading.Lock()

    def write(self, track: str, mode: str, response: Any) -> None:
        record = {"track": track, "mode": mode, **response_to_dict(response)}
        line = json.dumps(record, ensure_ascii=False) + "\n"
        with self._lock:
            self._fh.write(line)
            self._fh.flush()

    def close(self) -> None:
        with self._lock:
            if not self._fh.closed:
                self._fh.close()

    def __enter__(self) -> JsonlWriter:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()


def response_to_dict(response: Any) -> dict[str, Any]:
    """JSON-ready mapping for an SDK response or a plain dict."""
    if hasattr(response, "model_dump"):
        dumped = response.model_dump()
        if isinstance(dumped, dict):
            return dumped
    if isinstance(response, dict):
        return dict(response)
    raise TypeError(
        f"cannot serialize streaming response of type {type(response).__name__}"
    )


def _result_items(response: Any) -> list[Any]:
    if isinstance(response, dict):
        items = response.get("results") or []
    else:
        items = getattr(response, "results", None) or []
    if not isinstance(items, list):
        raise TypeError("streaming response results must be a list")
    return items


def _label_or_score(item: Any) -> str | None:
    label = _field(item, "finalLabel")
    if label:
        return str(label).strip() or None
    prediction = _field(item, "prediction") or []
    if not prediction:
        return None
    top = prediction[0]
    score = _field(top, "score")
    if score is not None and str(score).strip() != "":
        return str(score).strip()
    top_label = _field(top, "label")
    if top_label:
        return str(top_label).strip() or None
    return None


def _field(obj: Any, name: str) -> Any:
    if isinstance(obj, dict):
        return obj.get(name)
    return getattr(obj, name, None)


def _format_seconds(value: Any) -> str:
    if value is None or value == "":
        return "?"
    try:
        return f"{float(value):.3f}"
    except (TypeError, ValueError):
        return str(value)
