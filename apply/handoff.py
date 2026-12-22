"""Hand-off runner (D72): one browser of its own, one application at a time.

The dashboard asks for an approved Ashby / Lever application to be opened; this fills it from the
saved answers (apply/submit.py `handoff_one`) and leaves the window to the user, who clicks submit.
Runs in its own thread with its own browser profile, so a long wait never holds up preparing.
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime
from pathlib import Path

from apply.browser import DATA_DIR
from db.database import DB_PATH, connect

log = logging.getLogger("job-agent.handoff")

PROFILE = DATA_DIR / "browser-profile-handoff"
ACTIVE = ("queued", "filling", "waiting")

_lock = threading.Lock()
STATE: dict[str, dict] = {}          # application id -> {"state", "reason", "at"}
_queue: list[str] = []
_cancel: set[str] = set()
_thread: threading.Thread | None = None


def state_of(app_id: str) -> dict | None:
    with _lock:
        s = STATE.get(app_id)
        if s is None:
            return None
        out = dict(s)
        if out["state"] == "queued":
            out["position"] = _queue.index(app_id) + 1 if app_id in _queue else None
        return out


def _set(app_id: str, state: str, reason: str | None = None) -> None:
    with _lock:
        STATE[app_id] = {"state": state, "reason": reason, "at": datetime.now().isoformat(timespec="seconds")}


def request(app_id: str, now, db_path: Path = DB_PATH, open_browser=None) -> dict:
    """Queue one application for hand-off; starts the runner if it is not running."""
    global _thread
    with _lock:
        if STATE.get(app_id, {}).get("state") in ACTIVE:
            return dict(STATE[app_id])
        _cancel.discard(app_id)
        _queue.append(app_id)
        STATE[app_id] = {"state": "queued", "reason": None, "at": datetime.now().isoformat(timespec="seconds")}
        start = _thread is None or not _thread.is_alive()
        if start:
            _thread = threading.Thread(target=_run, args=(now, db_path, open_browser), name="handoff", daemon=True)
    if start:
        _thread.start()
    return state_of(app_id)


def cancel(app_id: str) -> None:
    """不交了: close its window (or drop it from the line)."""
    with _lock:
        _cancel.add(app_id)
        if app_id in _queue:
            _queue.remove(app_id)
            STATE[app_id] = {"state": "closed", "reason": None, "at": datetime.now().isoformat(timespec="seconds")}


def _run(now, db_path: Path, open_browser) -> None:
    from apply.submit import handoff_one
    if open_browser is None:
        from apply.browser import browser

        def open_browser():
            return browser(visible=True, profile_dir=PROFILE)
    try:
        with open_browser() as ctx:
            while True:
                with _lock:
                    if not _queue:
                        return
                    app_id = _queue.pop(0)
                _set(app_id, "filling")
                conn = connect(db_path)
                try:
                    r = handoff_one(conn, app_id, ctx, now(), cancelled=lambda: app_id in _cancel,
                                    on_state=lambda s: _set(app_id, s))
                except Exception as e:                       # never leave it showing "filling"
                    log.exception("hand-off %s", app_id)
                    r = {"status": "needs_takeover", "reason": f"{type(e).__name__}: {e}"[:300]}
                finally:
                    conn.close()
                _set(app_id, {"submitted": "submitted", "closed": "closed", "refused": "refused"}.get(r["status"], "stopped"),
                     r.get("reason"))
                log.info("hand-off %s: %s %s", app_id[:8], r["status"], r.get("reason") or "")
    except Exception as e:
        log.exception("hand-off browser failed")
        with _lock:
            for a in _queue:
                STATE[a] = {"state": "stopped", "reason": f"the browser did not open: {e}"[:300], "at": None}
            _queue.clear()
