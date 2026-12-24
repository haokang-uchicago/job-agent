"""Local dashboard: FastAPI serving static HTML + a small JSON API.

Pages (web/static/): 今天, 岗位 (with the job detail panel, its 自动申请 view, web/auto_api.py, and its
手动申请 view, web/manual_api.py),
我的申请 (web/applications.py) and 知识库 (web/kb_api.py).
Layout and look follow docs/ui/dashboard-carbon.html. Only the user's own actions change the
database (mark applied, set a status, sort 待确认 mail, undo, edit answers); each is written to action_log.
Nothing here submits an application.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Callable
from zoneinfo import ZoneInfo

from fastapi import Body, FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from agent.config import AppConfig
from agent.env import load_env
from agent.paths import DB_PATH
from collect.score import location_tier
from collect.store import get_baseline
from apply.status import APPLIED_STATES, ATS_NAME, auto_summary, auto_tags, supported
from web.applications import make_router
from web.approve_api import make_router as make_approve_router
from web.polish_api import make_router as make_polish_router
from web.auto_api import agent_info, make_router as make_auto_router
from web.kb_api import make_router as make_kb_router
from web.manual_api import make_router as make_manual_router
from web.resume_api import make_router as make_resume_router
from db.database import connect

STATIC = Path(__file__).parent / "static"
LIST_COLS = """id, company, title, location, direction, job_type, posted_at, first_seen, score,
               sponsorship_flag, h1b_summary, score_reasons, pay_min, pay_max, pay_unit, url, ats"""


def sponsor_label(flag: str | None, h1b: dict | None) -> str:
    """Code for the list column's short label; the page shows it in the chosen language (D41)."""
    if flag in ("offers", "citizenship_required", "explicitly_no"):
        return flag
    if not h1b:
        return "unknown"
    if h1b.get("filings"):
        return "h1b_similar"
    return "h1b_other_roles" if h1b.get("total") else "h1b_none"


def _row(r: sqlite3.Row, baseline: datetime | None, cfg: AppConfig) -> dict:
    h1b = json.loads(r["h1b_summary"]) if r["h1b_summary"] else None
    reasons = json.loads(r["score_reasons"]) if r["score_reasons"] else {}
    first = datetime.fromisoformat(r["first_seen"])
    return {
        "id": r["id"], "company": r["company"], "title": r["title"], "location": r["location"] or "",
        "direction": r["direction"], "job_type": r["job_type"], "score": r["score"],
        "posted": (r["posted_at"] or r["first_seen"])[:10], "first_seen": r["first_seen"][:10],
        "new": bool(baseline and first > baseline),
        "sponsor": sponsor_label(r["sponsorship_flag"], h1b),
        "skip": reasons.get("skip"),
        "loc_tier": location_tier(r["location"], cfg)[0],
        "ats": ATS_NAME.get(r["ats"] or ""), "auto_ok": supported(r["url"]),
    }


def _gmail():
    from mail.gmail import Gmail, token_provider
    return Gmail(token_provider(load_env().gmail_token_file))


def create_app(cfg: AppConfig, db_path: Path = DB_PATH, now: Callable[[], datetime] | None = None,
               gmail_factory: Callable[[], object] | None = None, manual_options: dict | None = None,
               resume_options: dict | None = None, scheduler: bool = False, agent=None) -> FastAPI:
    tz = ZoneInfo(cfg.schedule.timezone)
    now = now or (lambda: datetime.now(tz))
    app = FastAPI(title="job-agent", docs_url=None, redoc_url=None)
    app.include_router(make_router(db_path, now, gmail_factory or _gmail))
    app.include_router(make_kb_router(db_path, now, after_answer=agent.kick_prepare if agent is not None else None))
    app.include_router(make_auto_router(cfg, db_path, now, agent=agent,
                                        **({"apps_root": manual_options["apps_root"]} if manual_options and "apps_root" in manual_options else {})))
    app.include_router(make_manual_router(cfg, db_path, now, **(manual_options or {})))
    app.include_router(make_resume_router(cfg, db_path, now, **(resume_options or {})))
    app.include_router(make_polish_router(cfg, llm_factory=(manual_options or {}).get("llm_factory")))
    app.include_router(make_approve_router(db_path, now, agent=agent,
                                           **({"apps_root": manual_options["apps_root"]} if manual_options and "apps_root" in manual_options else {})))

    @app.middleware("http")
    async def revalidate(request, call_next):
        # the browser may keep files but must check for a newer version (ETag) before using them,
        # so an updated page never runs with an old stylesheet or script
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-cache"
        return response

    def db() -> sqlite3.Connection:
        return connect(db_path)

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    @app.get("/api/ping")
    def ping() -> dict:
        """For the desktop app (D57): is this job-agent, and are the scheduled tasks running with it?"""
        return {"app": "job-agent", "scheduler": scheduler or agent is not None}

    latest_window = {"id": None}

    @app.post("/api/window")
    def window(body: dict = Body(...)) -> dict:
        """One dashboard window at a time (D82): every start of the desktop app opens a new window, so the newest
        one to load wins and the older ones close themselves when they next check in."""
        wid = str(body.get("id") or "")
        if body.get("loaded"):
            latest_window["id"] = wid
        return {"close": bool(latest_window["id"]) and wid != latest_window["id"]}

    @app.get("/api/status")
    def status() -> dict:
        conn = db()
        try:
            last = conn.execute("SELECT finished_at, ok FROM runs WHERE task = 'collect' AND finished_at IS NOT NULL "
                                "ORDER BY id DESC LIMIT 1").fetchone()
            running = conn.execute("SELECT started_at FROM runs WHERE task = 'collect' AND finished_at IS NULL "
                                   "ORDER BY id DESC LIMIT 1").fetchone()
            ag = agent_info(conn, agent)
        finally:
            conn.close()
        return {"dry_run": load_env().dry_run,
                "last_collect": dict(last) if last else None,
                "collect_running_since": running["started_at"] if running else None, "agent": ag,
                "directions": [{"short": d.short, "label": d.display} for d in cfg.directions.enabled()],
                "preferred_cities": cfg.preferences.location.preferred_cities}

    @app.get("/api/today")
    def today() -> dict:
        n = now()
        conn = db()
        try:
            base = get_baseline(conn)
            rows = conn.execute(f"SELECT {LIST_COLS} FROM jobs WHERE is_open = 1 AND dismissed = 0 AND score IS NOT NULL "
                                "AND substr(first_seen, 1, 10) = ? ORDER BY score DESC", (n.date().isoformat(),)).fetchall()
            new = [j for j in (_row(r, base, cfg) for r in rows) if j["new"]]
            apps = dict(conn.execute("SELECT status, COUNT(*) FROM applications GROUP BY status").fetchall())
            tags = auto_tags(conn, cfg, n)
            auto = auto_summary(conn, cfg, n)
            for j in new:
                j["auto"] = tags.get(j["id"])
        finally:
            conn.close()
        return {"date": n.date().isoformat(), "weekday": n.isoweekday(), "new_count": len(new), "new_top": new[:5], "auto": auto,
                "baseline_today": bool(base and base.date() == n.date()),
                "stats": {"applied": sum(v for k, v in apps.items() if k in APPLIED_STATES),
                          "waiting": apps.get("submitted", 0), "interview": apps.get("interview", 0),
                          "rejected": apps.get("rejected", 0)}}

    @app.get("/api/jobs")
    def jobs() -> dict:
        conn = db()
        try:
            base = get_baseline(conn)
            rows = conn.execute(f"SELECT {LIST_COLS} FROM jobs WHERE is_open = 1 AND dismissed = 0 AND score IS NOT NULL "
                                "ORDER BY score DESC, first_seen DESC").fetchall()
            tags = auto_tags(conn, cfg, now())
        finally:
            conn.close()
        out = [_row(r, base, cfg) for r in rows]
        for j in out:
            j["auto"] = tags.get(j["id"])
        return {"jobs": out}

    @app.get("/api/jobs/{job_id}")
    def job(job_id: str) -> dict:
        conn = db()
        try:
            r = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            base = get_baseline(conn)
        finally:
            conn.close()
        if not r:
            raise HTTPException(404, "no such job")
        out = _row(r, base, cfg)
        d = next((x for x in cfg.directions.directions if x.short == r["direction"]), None)
        out.update({
            "url": r["url"], "ats": r["ats"], "jd_text": r["jd_text"] or "",
            "pay": {"min": r["pay_min"], "max": r["pay_max"], "unit": r["pay_unit"]} if (r["pay_min"] or r["pay_max"]) else None,
            "sponsorship_flag": r["sponsorship_flag"],
            "h1b": json.loads(r["h1b_summary"]) if r["h1b_summary"] else None,
            "reasons": json.loads(r["score_reasons"]) if r["score_reasons"] else {},
            "resume": {"label": d.display, "skills_total": len(d.key_skills)} if d else None,
        })
        conn = db()
        try:
            a = conn.execute("""SELECT id, status, COALESCE(submitted_at, last_event_at) AS applied_at,
                                       last_event_source = 'email' AS by_email FROM applications WHERE job_id = ?""",
                             (job_id,)).fetchone()
        finally:
            conn.close()
        out["application"] = ({**dict(a), "applied": a["status"] in APPLIED_STATES, "by_email": bool(a["by_email"])}
                             if a else None)
        return out

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app
