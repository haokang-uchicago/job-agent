"""Live progress of the collect that is running now, for the Today page (D92).

Kept in memory only (the dashboard runs in the same process as the scheduled collect), never written to the
database, and cleared when the collect ends. Every call is cheap and thread-safe: Workday sites are searched by
several threads at once.
"""

from __future__ import annotations

import threading
from collections import deque
from datetime import datetime

STEPS = ("lists", "boards", "workday", "enrich", "h1b", "score")
FEED = 5                                  # the last few things finished, newest first

_lock = threading.Lock()
_state: dict = {}


def _now(tz) -> str:
    return datetime.now(tz).isoformat(timespec="seconds")


def begin(tz) -> None:
    with _lock:
        _state.clear()
        _state.update({"tz": tz, "started_at": _now(tz), "step": None, "steps": {}, "current": {},
                       "feed": deque(maxlen=FEED)})


def step(key: str, total: int | None = None) -> None:
    """Start one of STEPS; the one before it is done."""
    with _lock:
        if not _state:
            return
        ts = _now(_state["tz"])
        prev = _state["step"]
        if prev and prev in _state["steps"]:
            _state["steps"][prev]["finished"] = ts
        _state["steps"][key] = {"started": ts, "done": 0, "total": total}
        _state["step"] = key
        _state["current"] = {}
        _state["feed"].clear()


def working(slot: str, name: str) -> None:
    """One thread started on `name` (a Workday site goes by its server, so threads don't overwrite each other)."""
    with _lock:
        if _state:
            _state["current"][slot] = name


def done(n: int, total: int, slot: str | None = None, note: dict | None = None) -> None:
    """`n` of `total` finished in this step; `note` (e.g. {"name", "rows"} or {"name", "blocked": True}) goes on top
    of the feed."""
    with _lock:
        if not _state or not _state["step"]:
            return
        s = _state["steps"][_state["step"]]
        s["done"], s["total"] = n, total
        if slot is not None:
            _state["current"].pop(slot, None)
        if note:
            _state["feed"].appendleft({"at": _now(_state["tz"]), **note})


def end() -> None:
    with _lock:
        _state.clear()


def snapshot() -> dict | None:
    """What the Today page shows, or None when no collect is running in this process."""
    with _lock:
        if not _state:
            return None
        return {"started_at": _state["started_at"], "step": _state["step"],
                "steps": [{"key": k, **_state["steps"][k]} if k in _state["steps"] else {"key": k} for k in STEPS],
                "current": sorted(_state["current"].values()), "feed": list(_state["feed"])}
