"""自动申请 in the job detail panel, and the agent's pause / resume / quit switch (phase 4 step ⑥,
mockup confirmed 2026-11-09).

  GET  /api/jobs/{id}/auto                          where the auto application stands (apply/status.py)
  POST /api/jobs/{id}/auto/start   {visible}        start now / try again / fill again: to the front of the queue
  POST /api/applications/{id}/answers  {answers: [{id, answer, scope}]}   answer this application's questions
  GET  /api/applications/{id}/screenshots/{n}       a screenshot of the filled (or stopped) page
  POST /api/agent/pause | /api/agent/resume         全部暂停 / 继续 (settings.paused, §9.3)
  POST /api/agent/prepare-on                        turn auto-preparing back on after the circuit breaker
  POST /api/agent/quit                              stop the background program (only under `agent run`)
Every write is the user's and goes to action_log. Nothing here submits: preparing stops before submit.
"""
from __future__ import annotations

import json
import os
import signal
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Callable, Literal

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from agent.config import AppConfig
from agent.paths import ROOT
from apply.folders import APPS_DIR, find_folder
from agent.scheduler import is_paused, paused_at, set_paused
from apply import prepare as prep
from apply.status import auto_state, supported
from db.database import connect
from web.kb_api import answer_question
from web.manual_api import cover_letter_state


class Given(BaseModel):
    id: int
    answer: str
    scope: Literal["all", "company"] = "all"


def _log(conn, now: datetime, action: str, detail: dict, app_id: str | None = None) -> None:
    conn.execute("INSERT INTO action_log (ts, actor, action, application_id, detail) VALUES (?, 'user', ?, ?, ?)",
                 (now.isoformat(timespec="seconds"), action, app_id, json.dumps(detail, ensure_ascii=False)))


def agent_info(conn: sqlite3.Connection, agent) -> dict:
    nxt = None
    if agent is not None:
        for job_id, when in agent.next_runs():
            if job_id.startswith("collect@"):
                nxt = when.isoformat(timespec="minutes")
                break
    from agent.scheduler import preparing_now
    return {"scheduler": agent is not None, "paused": is_paused(conn), "paused_at": paused_at(conn),
            "next_collect": nxt, "stopped": prep.stopped(conn), "filling": agent is not None and preparing_now()}


def make_router(cfg: AppConfig, db_path: Path, now: Callable[[], datetime], agent=None,
                quit_fn: Callable[[], None] | None = None, apps_root: Path = APPS_DIR) -> APIRouter:
    r = APIRouter()

    def db() -> sqlite3.Connection:
        return connect(db_path)

    def kick() -> None:
        if agent is not None:
            agent.kick_prepare()

    @r.get("/api/jobs/{job_id}/auto")
    def auto(job_id: str) -> dict:
        conn = db()
        try:
            st = auto_state(conn, cfg, job_id, now(), apps_root)
            if st is None:
                raise HTTPException(404, "no such job")
            st["agent"] = agent_info(conn, agent)
            st["fill_visible"] = cfg.preferences.application.fill_visible
            try:
                st["letter"] = cover_letter_state(find_folder(job_id, apps_root)) if st["has_letter"] else None
            except Exception:                         # a letter file that cannot be read: still there, just no details
                st["letter"] = {"problems": [], "pages": None, "words": None}
            return st
        finally:
            conn.close()

    @r.post("/api/jobs/{job_id}/auto/start")
    def start(job_id: str, visible: bool | None = Body(None, embed=True)) -> dict:
        n = now()
        conn = db()
        try:
            job = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if job is None:
                raise HTTPException(404, "no such job")
            if not supported(job["url"]):
                raise HTTPException(400, "this hiring system cannot be filled automatically yet")
            app = conn.execute("SELECT id, status FROM applications WHERE job_id = ?", (job_id,)).fetchone()
            if app is None:
                app_id = prep.start_application(conn, job, n)
            elif app["status"] in ("preparing", "needs_takeover", "ready"):
                app_id = app["id"]
                if app["status"] != "preparing":      # try again / fill again: the page is opened and filled anew
                    prep._set_status(conn, app_id, n, "preparing")
            elif app["status"] == "needs_answer":
                raise HTTPException(409, "questions are waiting for your answer first")
            else:
                raise HTTPException(409, "this application is already past preparing")
            prep.request_now(conn, app_id, visible, n)
            _log(conn, n, "prepare_requested", {"job_id": job_id, "visible": visible,
                                                "was": app["status"] if app else None}, app_id)
            conn.commit()
        finally:
            conn.close()
        kick()
        return auto(job_id)

    @r.post("/api/applications/{app_id}/answers")
    def answers(app_id: str, answers: list[Given] = Body(..., embed=True)) -> dict:
        n = now()
        conn = db()
        resumed: set[str] = set()
        try:
            mine = {row["id"] for row in conn.execute(
                "SELECT id FROM kb_pending WHERE application_id = ? AND answered_at IS NULL", (app_id,))}
            for g in answers:
                if not g.answer.strip():
                    continue
                if g.id not in mine:                  # answered meanwhile (the same question elsewhere)
                    continue
                out = answer_question(conn, g.id, g.answer, g.scope, n)
                resumed.update(out["resumed"])
                mine = {row["id"] for row in conn.execute(
                    "SELECT id FROM kb_pending WHERE application_id = ? AND answered_at IS NULL", (app_id,))}
            conn.commit()
            left = len(mine)
        finally:
            conn.close()
        if resumed:
            kick()
        return {"resumed": sorted(resumed), "left": left}

    @r.get("/api/applications/{app_id}/screenshots/{n}")
    def screenshot(app_id: str, n: int):
        conn = db()
        try:
            rows = conn.execute("SELECT path FROM documents WHERE application_id = ? AND kind = 'screenshot' ORDER BY id",
                                (app_id,)).fetchall()
        finally:
            conn.close()
        if not 0 <= n < len(rows):
            raise HTTPException(404, "no such screenshot")
        p = Path(rows[n]["path"])
        p = p if p.is_absolute() else ROOT / p
        if not p.resolve().is_relative_to(apps_root.resolve()) or not p.exists():     # only files of applications
            raise HTTPException(404, "no such screenshot")
        return FileResponse(p)

    @r.post("/api/agent/pause")
    def pause() -> dict:
        conn = db()
        try:
            set_paused(conn, True, now())
            conn.commit()
            return agent_info(conn, agent)
        finally:
            conn.close()

    @r.post("/api/agent/resume")
    def resume() -> dict:
        conn = db()
        try:
            set_paused(conn, False, now())
            conn.commit()
            info = agent_info(conn, agent)
        finally:
            conn.close()
        kick()
        return info

    @r.post("/api/agent/prepare-on")
    def prepare_on() -> dict:
        n = now()
        conn = db()
        try:
            was = prep.stopped(conn)
            prep.clear_stopped(conn)
            _log(conn, n, "prepare_resumed_by_user", {"was": was})
            conn.commit()
            info = agent_info(conn, agent)
        finally:
            conn.close()
        kick()
        return info

    @r.post("/api/agent/quit")
    def quit_agent() -> dict:
        if agent is None:
            raise HTTPException(409, "only the dashboard runs here (no scheduled tasks); close it in its terminal")
        conn = db()
        try:
            _log(conn, now(), "agent_quit", {})
            conn.commit()
        finally:
            conn.close()
        # answer first, then stop the same way Ctrl+C does (the scheduler shuts down; an application
        # being filled is prepared again at the next start)
        threading.Timer(0.5, quit_fn or (lambda: os.kill(os.getpid(), signal.SIGINT))).start()
        return {"quitting": True}

    return r
