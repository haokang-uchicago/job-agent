"""Hand-off runner (D72): one browser of its own, one application at a time.

The dashboard asks for an approved Ashby / Lever application to be opened; this fills it from the
saved answers (apply/submit.py `handoff_one`) and leaves the window to the user, who clicks submit.
Runs in its own thread with its own browser profile, so a long wait never holds up preparing; each window is a
process of its own (`python -m agent handoff`, D81).
"""
from __future__ import annotations

import json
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
_proc = None                         # (application id, Popen) of the window open right now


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


def request(app_id: str, now, db_path: Path = DB_PATH, spawn=None) -> dict:
    """Queue one application for hand-off; starts the runner if it is not running."""
    global _thread
    with _lock:
        if STATE.get(app_id, {}).get("state") in ACTIVE:
            return dict(STATE[app_id])
        _cancel.discard(app_id)
        _cancel_file(app_id).unlink(missing_ok=True)
        _queue.append(app_id)
        STATE[app_id] = {"state": "queued", "reason": None, "at": datetime.now().isoformat(timespec="seconds")}
        start = _thread is None or not _thread.is_alive()
        if start:
            _thread = threading.Thread(target=_run, args=(now, db_path, spawn), name="handoff", daemon=True)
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
        elif STATE.get(app_id, {}).get("state") in ACTIVE:   # open now: its process closes the window on this file
            f = _cancel_file(app_id)
            f.parent.mkdir(parents=True, exist_ok=True)
            f.touch()


def _cancel_file(app_id: str) -> Path:
    return DATA_DIR / "handoff-cancel" / app_id


def _spawn(app_id: str, db_path: Path):
    """D81: one hand-off as `python -m agent handoff` in a process of its own (the browser is several times
    slower inside the agent process, D80)."""
    import subprocess, sys
    f = _cancel_file(app_id)
    return subprocess.Popen([sys.executable, "-m", "agent", "handoff", app_id, "--db", str(db_path), "--cancel-file", str(f)],
                            cwd=Path(__file__).resolve().parent.parent, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True)


def _run(now, db_path: Path, spawn=None) -> None:
    global _proc
    spawn = spawn or _spawn
    while True:
        with _lock:
            if not _queue:
                return
            app_id = _queue.pop(0)
        _set(app_id, "filling")
        r = {"status": "needs_takeover", "reason": "the hand-off process ended without a result"}
        try:
            p = spawn(app_id, db_path)
            with _lock:
                _proc = (app_id, p)
            for line in p.stdout:                              # "STATE <s>" while it runs, "RESULT <json>" at the end
                line = line.strip()
                if line.startswith("STATE "):
                    _set(app_id, line[6:].strip())
                elif line.startswith("RESULT "):
                    r = json.loads(line[7:])
            p.wait()
            if p.returncode != 0:
                log.error("hand-off process %s exited with %s: %s", app_id[:8], p.returncode,
                          (p.stderr.read() if p.stderr else "")[-1500:])
        except Exception as e:                               # never leave it showing "filling"
            log.exception("hand-off %s", app_id)
            r = {"status": "needs_takeover", "reason": f"{type(e).__name__}: {e}"[:300]}
        finally:
            with _lock:
                _proc = None
            _cancel_file(app_id).unlink(missing_ok=True)
        _set(app_id, {"submitted": "submitted", "closed": "closed", "refused": "refused"}.get(r.get("status"), "stopped"),
             r.get("reason"))
        log.info("hand-off %s: %s %s", app_id[:8], r.get("status"), r.get("reason") or "")


def stop_all() -> None:
    """When the agent quits: close the hand-off window (nothing is sent; the approval stays)."""
    with _lock:
        _queue.clear()
        cur = _proc
    if cur is not None and cur[1].poll() is None:
        cur[1].terminate()
