"""Scheduled tasks inside the program (APScheduler, no cron / launchd / Task Scheduler).

Times come from config/schedule.yaml, in its timezone. Tasks: `collect` (collect + enrich +
H-1B + score, time in config/schedule.yaml) and `email` (read Gmail, classify, update applications, label job mail,
09:00 and 15:00).
The daily summary (phase 7) is added to TASK_TIMES when it exists.

- `settings.paused = true` skips every task (the skip is written to `runs`).
- A task never runs twice at the same time (a second trigger while one runs is skipped).
- catch_up_on_start: at start, a task whose latest scheduled time has no successful run
  since then runs once now (the computer was off or asleep at that time).
- Runs left unfinished by a crash or shutdown are marked failed at start.
"""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
from datetime import datetime, timedelta
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Callable
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from agent.config import AppConfig
from agent.paths import DATA_DIR, DB_PATH
from agent.runs import finish_run, start_run
from db.database import connect

log = logging.getLogger("agent")

# task name -> the schedule.yaml field with its times
TASK_TIMES: dict[str, str] = {"collect": "collect", "email": "email_check"}
STALE_AFTER = timedelta(hours=3)        # an unfinished run older than this was interrupted


def setup_logging(log_dir: Path = DATA_DIR / "logs") -> None:
    log_dir.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    fh = RotatingFileHandler(log_dir / "agent.log", maxBytes=2_000_000, backupCount=5, encoding="utf-8")
    sh = logging.StreamHandler()
    for h in (fh, sh):
        h.setFormatter(fmt)
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.handlers[:] = [fh, sh]
    logging.getLogger("httpx").setLevel(logging.WARNING)     # one line per request is too much


def times_for(cfg: AppConfig, task: str) -> list[str]:
    return list(getattr(cfg.schedule, TASK_TIMES[task]))


def last_slot(times: list[str], now: datetime) -> datetime:
    """The latest scheduled time at or before `now` (today's or yesterday's)."""
    slots = []
    for day in (now.date(), now.date() - timedelta(days=1)):
        for t in times:
            h, m = map(int, t.split(":"))
            slots.append(datetime(day.year, day.month, day.day, h, m, tzinfo=now.tzinfo))
    return max(s for s in slots if s <= now)


def slot_done(conn: sqlite3.Connection, task: str, slot: datetime) -> bool:
    """A successful run of `task` started at or after `slot`. For collect it must be a full run
    (a manual `collect --sources lists` does not replace the daily one) or a skip while paused."""
    for started, summary in conn.execute(
            "SELECT started_at, summary FROM runs WHERE task = ? AND ok = 1 ORDER BY id DESC LIMIT 50", (task,)):
        if datetime.fromisoformat(started) < slot:
            continue
        s = json.loads(summary or "{}")
        if task != "collect" or s.get("full") or s.get("skipped"):
            return True
    return False


def mark_interrupted(conn: sqlite3.Connection, now: datetime) -> int:
    rows = conn.execute("SELECT id, started_at FROM runs WHERE finished_at IS NULL").fetchall()
    stale = [r["id"] for r in rows if now - datetime.fromisoformat(r["started_at"]) > STALE_AFTER]
    for rid in stale:
        finish_run(conn, rid, now, ok=False, error="interrupted: the agent stopped before this run finished")
    return len(stale)


def is_paused(conn: sqlite3.Connection) -> bool:
    row = conn.execute("SELECT value FROM settings WHERE key = 'paused'").fetchone()
    return bool(row) and row["value"].strip().lower() == "true"


def paused_at(conn: sqlite3.Connection) -> str | None:
    row = conn.execute("SELECT value FROM settings WHERE key = 'paused_at'").fetchone()
    return row["value"] if row and is_paused(conn) else None


def set_paused(conn: sqlite3.Connection, on: bool, now: datetime, actor: str = "user") -> None:
    """全部暂停 / 继续 (§9.3): every scheduled task checks `paused`; the application being filled when
    it is set is finished first. Written to action_log. The caller commits."""
    ts = now.isoformat(timespec="seconds")
    for key, value in (("paused", "true" if on else "false"), ("paused_at", ts)):
        conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                     (key, value))
    conn.execute("INSERT INTO action_log (ts, actor, action, detail) VALUES (?, ?, ?, '{}')",
                 (ts, actor, "pause" if on else "resume"))


def collect_task(cfg: AppConfig, db_path: Path = DB_PATH) -> None:
    from collect.http import make_client
    from collect.pipeline import run_collect

    conn = connect(db_path)
    try:
        with make_client() as client:
            s = run_collect(conn, cfg, client, progress=lambda m: log.info("collect: %s", m.strip()))
        log.info("collect done: %s unique, %s new, %s closed, scored %s",
                 s["total_unique"], s["new"], s["closed"], s.get("score", {}).get("scored"))
    finally:
        conn.close()


def email_task(cfg: AppConfig, db_path: Path = DB_PATH) -> None:
    """Read new mail, update applications, organise Gmail (never school mail, D45). An expired
    authorization (D44) fails the run and is recorded in settings.gmail_auth for the dashboard;
    the read position stays, so nothing is missed."""
    from agent.env import load_env
    from llm.client import from_env
    from mail.check import check_mail
    from mail.gmail import Gmail, GmailAuthError, record_auth_state, token_provider

    tz = ZoneInfo(cfg.schedule.timezone)
    conn = connect(db_path)
    try:
        try:
            gmail = Gmail(token_provider(load_env().gmail_token_file))
        except GmailAuthError:
            record_auth_state(conn, "missing", datetime.now(tz))
            raise
        s = check_mail(conn, gmail, from_env(cfg.models, db_path), tz, lambda: datetime.now(tz))
        log.info("email done: %s", s)
    finally:
        conn.close()


def resume_task(cfg: AppConfig, db_path: Path = DB_PATH) -> None:
    """D49 / D62: notice changed resumes (the experience on each resume is used as it is). Edits nothing."""
    from agent.resume_watch import check_resumes

    conn = connect(db_path)
    try:
        changed = check_resumes(conn, datetime.now(ZoneInfo(cfg.schedule.timezone)))
        if changed:
            log.info("resume changed: %s (the next letters and forms use it as it is)", ", ".join(changed))
    finally:
        conn.close()


class _LazyLLM:
    """Only creates the model client when it is first asked (most queue checks never call it)."""
    def __init__(self, cfg: AppConfig, db_path: Path):
        self.cfg, self.db_path, self._llm = cfg, db_path, None

    def ask(self, *a, **kw):
        if self._llm is None:
            from llm.client import from_env
            self._llm = from_env(self.cfg.models, self.db_path)
        return self._llm.ask(*a, **kw)


RESUME_CHECK = timedelta(minutes=5)
PREPARE_CHECK = timedelta(minutes=10)


SUGGEST_PER_CHECK = 24


PREPARE_TIMEOUT_S = 6 * 60 * 60    # a long queue after a big collection; it stops between applications on pause
_prepare_proc = None               # the running prepare process (D81), so the dashboard can show "filling"


def preparing_now() -> bool:
    """A prepare process is running right now (the dashboard refreshes every few seconds while it is)."""
    p = _prepare_proc
    return p is not None and p.poll() is None


def prepare_in_subprocess(db_path: Path) -> list[str]:
    """D81: run the prepare queue as `python -m agent prepare` in its own process. Inside the long-running agent
    process the browser was several times slower (D80); the same code in a process of its own is not. It stops
    between applications once the agent is paused or something is approved."""
    import subprocess, sys
    global _prepare_proc
    cmd = [sys.executable, "-m", "agent", "prepare", "--db", str(db_path), "--stop-when-paused"]
    p = subprocess.Popen(cmd, cwd=Path(__file__).resolve().parent.parent, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True)
    _prepare_proc = p
    try:
        out, err = p.communicate(timeout=PREPARE_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        p.kill()
        out, err = p.communicate()
        log.error("prepare process ran over %d s and was stopped", PREPARE_TIMEOUT_S)
    finally:
        _prepare_proc = None
    if p.returncode != 0:
        log.error("prepare process exited with %s: %s", p.returncode, (err or "")[-1500:])
    return [ln.strip() for ln in (out or "").splitlines() if ln.startswith("  ") and ln.strip()]


def stop_prepare_process() -> None:
    """When the agent quits: stop a prepare run (it never submits, so stopping mid-form loses nothing)."""
    p = _prepare_proc
    if p is not None and p.poll() is None:
        p.terminate()


SUBMIT_TIMEOUT_S = 2 * 60 * 60     # a long queue with emailed codes still ends well within this


def submit_in_subprocess(db_path: Path, only: set[str] | None) -> list[str]:
    """D80: submit approved applications in a separate `python -m agent submit` process, through the same
    apply/submit.py run (all five checks). Inside the long-running agent process the browser was several times
    slower: dropdowns and uploads did not go in and a run hung after the click; the same code in its own process
    fills a form in under a minute. Returns the result lines (application id prefix, status, reason)."""
    import subprocess
    import sys
    cmd = [sys.executable, "-m", "agent", "submit", "--db", str(db_path), "--stop-when-paused"]
    if only:
        cmd += ["--only", ",".join(sorted(only))]
    p = subprocess.run(cmd, cwd=Path(__file__).resolve().parent.parent, capture_output=True, text=True,
                       timeout=SUBMIT_TIMEOUT_S)
    if p.returncode != 0:
        log.error("submit process exited with %s: %s", p.returncode, (p.stderr or "")[-1500:])
    return [ln.strip() for ln in (p.stdout or "").splitlines()[1:] if ln.strip()]   # first line: the count


def prepare_task(cfg: AppConfig, db_path: Path = DB_PATH) -> None:
    """D69 then D4 / D56: submit every approved application, then prepare every eligible new job (and
    every application whose questions were answered), best score first. Runs every few minutes, so new jobs from a collection are picked up right after it."""
    from apply.prepare import work_order

    tz = ZoneInfo(cfg.schedule.timezone)
    conn = connect(db_path)

    def paused() -> bool:
        c = connect(db_path)
        try:
            return is_paused(c)
        finally:
            c.close()
    try:
        if paused():
            return
        llm = _LazyLLM(cfg, db_path)
        from apply.submit import auto_ats, queue as submit_queue
        only = auto_ats(cfg)                          # D71: only these systems by itself (captchas elsewhere)

        def approved_waiting() -> bool:
            c = connect(db_path)
            try:
                return bool(submit_queue(c, only))
            finally:
                c.close()
        while True:
            # approved applications first (D69): same thread, one browser at a time; preparing stops after the
            # application it is on as soon as something is approved, so a click is acted on within minutes
            if approved_waiting():
                try:
                    sent = submit_in_subprocess(db_path, only)
                    if sent:
                        log.info("submit done: %s", "; ".join(sent))
                except Exception:
                    log.exception("submitting failed")
            if paused():
                return
            if work_order(conn, cfg, datetime.now(tz)):      # D81: fill in a process of its own, like submitting
                try:
                    done = prepare_in_subprocess(db_path)
                    if done:
                        log.info("prepare done: %s", "; ".join(done))
                except Exception:
                    log.exception("preparing failed")
            if paused() or not approved_waiting():
                break
        if True:                                     # recommended answers for waiting questions (D65), a few per check;
                                                     # also while paused: it only asks the model, nothing outside changes
            from apply.suggest import run as suggest_run
            try:
                s = suggest_run(conn, llm, datetime.now(tz), limit=SUGGEST_PER_CHECK)
                if s["groups"]:
                    log.info("suggested answers for %d of %d waiting question(s)", s["suggested"], s["groups"])
            except Exception:
                log.exception("suggesting answers failed")
    finally:
        conn.close()


class Agent:
    def __init__(self, cfg: AppConfig, tasks: dict[str, Callable[[], None]] | None = None,
                 db_path: Path = DB_PATH, now: Callable[[], datetime] | None = None):
        self.cfg = cfg
        self.tz = ZoneInfo(cfg.schedule.timezone)
        self.db_path = db_path
        self.tasks = tasks if tasks is not None else {"collect": lambda: collect_task(cfg, db_path),
                                                      "email": lambda: email_task(cfg, db_path)}
        self.watch_resumes = tasks is None             # tests pass their own tasks and no watcher
        self.now = now or (lambda: datetime.now(self.tz))
        self._locks = {name: threading.Lock() for name in self.tasks}
        self._prepare_lock = threading.Lock()
        self.scheduler = BackgroundScheduler(timezone=self.tz)

    def run_task(self, name: str) -> str:
        """Run one task now. Returns 'ran', 'paused', 'busy' or 'failed'."""
        lock = self._locks[name]
        if not lock.acquire(blocking=False):
            log.warning("%s is still running; this trigger is skipped", name)
            return "busy"
        try:
            conn = connect(self.db_path)
            try:
                if is_paused(conn):
                    now = self.now()
                    finish_run(conn, start_run(conn, name, now), now, ok=True, summary={"skipped": "paused"})
                    log.info("%s skipped: paused in settings", name)
                    return "paused"
            finally:
                conn.close()
            log.info("%s starting", name)
            try:
                self.tasks[name]()                # the task writes its own runs row
            except Exception:
                log.exception("%s failed", name)
                return "failed"
            return "ran"
        finally:
            lock.release()

    def _watch(self) -> None:
        try:
            resume_task(self.cfg, self.db_path)
        except Exception:
            log.exception("resume check failed")

    def _prepare(self) -> None:
        if not self._prepare_lock.acquire(blocking=False):
            return                                   # still preparing from the last check
        try:
            prepare_task(self.cfg, self.db_path)
        except Exception:
            log.exception("prepare failed")
        finally:
            self._prepare_lock.release()

    def kick_prepare(self) -> None:
        """Look at the prepare queue now (after "start now" or an answer) instead of at the next check.
        A queue already running picks the change up itself: it looks at the order after every application."""
        if self.scheduler.running:
            self.scheduler.add_job(self._prepare, id="prepare-now", replace_existing=True, next_run_time=self.now())

    def due_now(self) -> list[str]:
        """Tasks whose latest scheduled time was missed (catch_up_on_start)."""
        now = self.now()
        conn = connect(self.db_path)
        try:
            n = mark_interrupted(conn, now)
            if n:
                log.warning("marked %d unfinished run(s) as interrupted", n)
            return [t for t in self.tasks if not slot_done(conn, t, last_slot(times_for(self.cfg, t), now))]
        finally:
            conn.close()

    def setup(self) -> list[str]:
        """Add the daily jobs (and missed ones to run right away). Returns the caught-up task names."""
        for name in self.tasks:
            for t in times_for(self.cfg, name):
                h, m = map(int, t.split(":"))
                self.scheduler.add_job(self.run_task, CronTrigger(hour=h, minute=m, timezone=self.tz), args=[name],
                                       id=f"{name}@{t}", max_instances=1, coalesce=True, misfire_grace_time=3600)
        if self.watch_resumes:
            from apscheduler.triggers.interval import IntervalTrigger
            self.scheduler.add_job(self._watch, IntervalTrigger(seconds=int(RESUME_CHECK.total_seconds()), timezone=self.tz),
                                   id="resume-watch", max_instances=1, coalesce=True, next_run_time=self.now())
            self.scheduler.add_job(self._prepare, IntervalTrigger(seconds=int(PREPARE_CHECK.total_seconds()), timezone=self.tz),
                                   id="prepare-queue", max_instances=1, coalesce=True, next_run_time=self.now() + timedelta(minutes=1))
        missed = self.due_now() if self.cfg.schedule.catch_up_on_start else []
        for name in missed:
            log.info("%s missed its last scheduled time: running it now", name)
            self.scheduler.add_job(self.run_task, args=[name], id=f"{name}@catch-up", next_run_time=self.now())
        return missed

    def next_runs(self) -> list[tuple[str, datetime]]:
        now = self.now()
        out = []
        for job in self.scheduler.get_jobs():
            nxt = getattr(job, "next_run_time", None) or job.trigger.get_next_fire_time(None, now)  # unset before start()
            if nxt:
                out.append((job.id, nxt))
        return sorted(out, key=lambda x: x[1])
