"""我的申请, 待确认 and the mail items on 今天 (phase 2, mockup confirmed 2026-11-09).

Reads: /api/apps, /api/apps/{id}, /api/pending, /api/mail-todo.
Writes (all by the user, all written to action_log with actor = user):
  POST /api/jobs/{id}/applied            我已申请: the job becomes a `submitted` application (D42)
  POST /api/apps/{id}/status             set the status from the detail panel
  POST /api/apps/{id}/undo               undo an email-made status change (and its Gmail label / archive)
  POST /api/emails/{gmail_id}/assign     待确认: attach the email to an application, or a new one
  POST /api/emails/{gmail_id}/not-job    待确认: not a job email (its Gmail label / archive is undone)
Nothing here submits an application (CLAUDE.md hard rule 1): "submitted" here only records what
the user did on the employer's site, or what an employer's email says.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from fastapi import APIRouter, Body, HTTPException

from db.database import connect
from mail.actions import APP_EVENTS, application_for_job, create_application, gmail_link, next_status
from mail.organize import gmail_changes, undo_gmail

ACTIVE = ("preparing", "needs_answer", "needs_takeover", "ready", "submitted", "assessment", "interview", "offer")
CLOSED = ("rejected", "dismissed")
USER_STATUSES = ("submitted", "assessment", "interview", "offer", "rejected", "dismissed")
TODO_CATEGORIES = ("assessment", "interview", "request_info", "offer")
TODO_DAYS = 7


def _account(conn) -> str | None:
    row = conn.execute("SELECT value FROM settings WHERE key = 'gmail_address'").fetchone()
    return row["value"] if row else None


def _summary(raw: str | None) -> dict:
    return json.loads(raw) if raw else {"zh": "", "en": ""}


def _log(conn, now: datetime, action: str, app_id: str | None, detail: dict) -> int:
    cur = conn.execute("INSERT INTO action_log (ts, actor, action, application_id, detail) VALUES (?, 'user', ?, ?, ?)",
                       (now.isoformat(timespec="seconds"), action, app_id, json.dumps(detail, ensure_ascii=False)))
    return cur.lastrowid


def _undoable(conn, app_id: str, status: str) -> sqlite3.Row | None:
    """The latest email-made status change that led to the current status and was not undone."""
    return conn.execute(
        """SELECT id, detail FROM action_log a WHERE application_id = ? AND action = 'status_change'
             AND json_extract(detail, '$.source') = 'email' AND json_extract(detail, '$.to') = ?
             AND NOT EXISTS (SELECT 1 FROM action_log u WHERE u.action = 'status_undo' AND json_extract(u.detail, '$.ref') = a.id)
           ORDER BY id DESC LIMIT 1""", (app_id, status)).fetchone()


def _link_folder(conn, job_id: str, app_id: str) -> None:
    """Documents written for this job before it was an application (e.g. its cover letter) now belong to it."""
    from apply.folders import find_folder
    folder = find_folder(job_id)
    if folder is None:
        return
    from agent.paths import ROOT
    rel = str(folder.relative_to(ROOT)) if folder.is_relative_to(ROOT) else str(folder)
    conn.execute("UPDATE documents SET application_id = ? WHERE application_id IS NULL AND path LIKE ?", (app_id, rel + "%"))


def _approval(conn, app_id: str) -> str:
    from apply.submit import approval_state
    return approval_state(conn, app_id)


def pending_rows(conn) -> list[sqlite3.Row]:
    cats = ",".join(f"'{c}'" for c in APP_EVENTS)
    return conn.execute(
        f"""SELECT * FROM emails WHERE application_id IS NULL AND user_override IS NULL
              AND (category IS NULL OR category IN ({cats})) ORDER BY received_at DESC""").fetchall()


def make_router(db_path: Path, now: Callable[[], datetime], gmail_factory: Callable[[], object] | None) -> APIRouter:
    r = APIRouter()

    def db() -> sqlite3.Connection:
        return connect(db_path)

    def load_apps(conn, where: str = "", args: tuple = ()) -> list[dict]:
        account = _account(conn)
        rows = conn.execute(
            f"""SELECT a.*, j.company, j.title, j.location, j.job_type, j.url, j.source FROM applications a
                JOIN jobs j ON j.id = a.job_id {where} ORDER BY COALESCE(a.last_event_at, a.submitted_at) DESC""", args).fetchall()
        out = []
        for a in rows:
            last = conn.execute("SELECT gmail_id, summary, deadline FROM emails WHERE application_id = ? "
                                "ORDER BY received_at DESC LIMIT 1", (a["id"],)).fetchone()
            out.append({
                "id": a["id"], "status": a["status"], "company": a["company"], "title": a["title"],
                "location": a["location"] or "", "job_type": a["job_type"], "url": a["url"], "manual": a["source"] == "manual",
                "submitted_at": a["submitted_at"], "last_event": a["last_event"], "last_event_at": a["last_event_at"],
                "by_email": a["last_event_source"] == "email",
                "summary": _summary(last["summary"]) if last else None, "deadline": last["deadline"] if last else None,
                "gmail": gmail_link(last["gmail_id"], account) if last else None,
                "prepared_at": a["prepared_at"],
                "approval": _approval(conn, a["id"]) if a["status"] == "ready" else None,
            })
        return out

    # ------------------------------------------------------------ reads

    @r.get("/api/apps")
    def apps() -> dict:
        conn = db()
        try:
            return {"active": load_apps(conn, f"WHERE a.status IN {ACTIVE}"),
                    "closed": [dict(x, undo=bool(_undoable(conn, x["id"], x["status"])))
                               for x in load_apps(conn, f"WHERE a.status IN {CLOSED}")]}
        finally:
            conn.close()

    @r.get("/api/apps/{app_id}")
    def app_detail(app_id: str) -> dict:
        conn = db()
        try:
            found = load_apps(conn, "WHERE a.id = ?", (app_id,))
            if not found:
                raise HTTPException(404, "no such application")
            out = found[0]
            account = _account(conn)
            undo = _undoable(conn, app_id, out["status"])
            undo_gid = json.loads(undo["detail"]).get("gmail_id") if undo else None
            events = []
            for e in conn.execute("SELECT * FROM emails WHERE application_id = ? ORDER BY received_at DESC", (app_id,)):
                labels = [json.loads(c["detail"]) for c in gmail_changes(conn, e["gmail_id"])]
                events.append({"kind": "email", "at": e["received_at"], "category": e["category"],
                               "summary": _summary(e["summary"]), "deadline": e["deadline"],
                               "gmail": gmail_link(e["gmail_id"], account),
                               "labels": [x["label"].split("/", 1)[-1] for x in labels],
                               "archived": any(x.get("removed") for x in labels),
                               "undo": e["gmail_id"] == undo_gid})
            for lg in conn.execute("SELECT ts, action, detail FROM action_log WHERE application_id = ? AND actor = 'user' "
                                   "AND action IN ('applied', 'status_set') ORDER BY id DESC", (app_id,)):
                d = json.loads(lg["detail"])
                events.append({"kind": "user", "at": lg["ts"], "action": lg["action"], "to": d.get("to")})
            events.sort(key=lambda x: x["at"], reverse=True)
            out["events"] = events
            out["can_undo"] = bool(undo)
            return out
        finally:
            conn.close()

    @r.get("/api/pending")
    def pending() -> dict:
        conn = db()
        try:
            account = _account(conn)
            active = load_apps(conn, f"WHERE a.status IN {ACTIVE + CLOSED}")
            from mail.match import same_company
            out = []
            for e in pending_rows(conn):
                choices = [{"id": a["id"], "company": a["company"], "title": a["title"]} for a in active]
                same = [c for c in choices if same_company(e["company"], c["company"])]
                out.append({"gmail_id": e["gmail_id"], "at": e["received_at"], "category": e["category"],
                            "company": e["company"], "role": e["role"], "sender": e["sender"], "subject": e["subject"],
                            "summary": _summary(e["summary"]), "gmail": gmail_link(e["gmail_id"], account),
                            "same_company": len(same), "choices": same + [c for c in choices if c not in same]})
            return {"emails": out}
        finally:
            conn.close()

    @r.get("/api/mail-todo")
    def mail_todo() -> dict:
        """Mail items for 今天 → 需要你处理: invitations and requests of the last week (or not yet due),
        suspicious mail of the last week, and how many emails wait in 待确认."""
        n = now()
        since = (n - timedelta(days=TODO_DAYS)).isoformat(timespec="seconds")
        today = n.date().isoformat()
        conn = db()
        try:
            account = _account(conn)
            items = []
            cats = ",".join(f"'{c}'" for c in TODO_CATEGORIES)
            for e in conn.execute(
                    f"""SELECT e.*, j.company AS app_company, j.title AS app_title FROM emails e
                        LEFT JOIN applications a ON a.id = e.application_id LEFT JOIN jobs j ON j.id = a.job_id
                        WHERE e.category IN ({cats}) AND (e.user_override IS NULL OR e.user_override = 'assigned')
                          AND (e.received_at >= ? OR e.deadline >= ?)
                        ORDER BY COALESCE(e.deadline, '9999'), e.received_at DESC""", (since, today)):
                items.append({"kind": e["category"], "company": e["app_company"] or e["company"],
                              "title": e["app_title"] or e["role"], "at": e["received_at"], "deadline": e["deadline"],
                              "summary": _summary(e["summary"]), "gmail": gmail_link(e["gmail_id"], account)})
            for e in conn.execute("SELECT * FROM emails WHERE category = 'suspicious' AND user_override IS NULL "
                                  "AND received_at >= ? ORDER BY received_at DESC", (since,)):
                items.append({"kind": "suspicious", "subject": e["subject"], "at": e["received_at"],
                              "summary": _summary(e["summary"]), "gmail": gmail_link(e["gmail_id"], account)})
            rows = pending_rows(conn)
            auth = conn.execute("SELECT value FROM settings WHERE key = 'gmail_auth'").fetchone()
            last = conn.execute("SELECT finished_at, ok FROM runs WHERE task = 'email' AND finished_at IS NOT NULL "
                                "ORDER BY id DESC LIMIT 1").fetchone()
            return {"items": items,
                    "pending": {"count": len(rows), "companies": [x["company"] for x in rows[:3]]},
                    "gmail_auth": json.loads(auth["value"]) if auth else None,
                    "last_check": dict(last) if last else None}
        finally:
            conn.close()

    # ------------------------------------------------------------ writes (by the user)

    @r.post("/api/jobs/{job_id}/applied")
    def mark_applied(job_id: str) -> dict:
        n = now()
        conn = db()
        try:
            if not conn.execute("SELECT 1 FROM jobs WHERE id = ?", (job_id,)).fetchone():
                raise HTTPException(404, "no such job")
            existed = conn.execute("SELECT id FROM applications WHERE job_id = ?", (job_id,)).fetchone()
            ts = n.isoformat(timespec="seconds")
            app_id = application_for_job(conn, job_id, ts, ts, source="user", actor="user")
            prepared = existed and conn.execute("SELECT status FROM applications WHERE id = ?", (app_id,)).fetchone()["status"] \
                in ("preparing", "needs_answer", "needs_takeover", "ready")
            if prepared:                              # the agent was preparing it; the user submitted it themself
                conn.execute("UPDATE applications SET status = 'submitted', submitted_at = ?, last_event = 'applied', "
                             "last_event_at = ?, last_event_source = 'user' WHERE id = ?", (ts, ts, app_id))
                conn.execute("UPDATE kb_pending SET answered_at = ? WHERE application_id = ? AND answered_at IS NULL", (ts, app_id))
            if not existed or prepared:
                _log(conn, n, "applied", app_id, {"job_id": job_id, **({"was": "prepared by the agent"} if prepared else {})})
                _link_folder(conn, job_id, app_id)
            conn.commit()
            return {"application_id": app_id, "created": not existed}
        finally:
            conn.close()

    @r.post("/api/apps/{app_id}/status")
    def set_status(app_id: str, status: str = Body(..., embed=True)) -> dict:
        if status not in USER_STATUSES:
            raise HTTPException(400, f"status must be one of {USER_STATUSES}")
        n = now()
        conn = db()
        try:
            row = conn.execute("SELECT status FROM applications WHERE id = ?", (app_id,)).fetchone()
            if not row:
                raise HTTPException(404, "no such application")
            if row["status"] != status:
                conn.execute("UPDATE applications SET status = ?, last_event = 'status_set', last_event_at = ?, "
                             "last_event_source = 'user' WHERE id = ?", (status, n.isoformat(timespec="seconds"), app_id))
                _log(conn, n, "status_set", app_id, {"from": row["status"], "to": status})
                conn.commit()
            return {"status": status}
        finally:
            conn.close()

    @r.post("/api/apps/{app_id}/undo")
    def undo(app_id: str) -> dict:
        """Undo the email-made change behind the current status: back to the previous status, and the
        Gmail label / archive of that email are taken back."""
        n = now()
        conn = db()
        try:
            row = conn.execute("SELECT status FROM applications WHERE id = ?", (app_id,)).fetchone()
            if not row:
                raise HTTPException(404, "no such application")
            u = _undoable(conn, app_id, row["status"])
            if not u:
                raise HTTPException(409, "nothing to undo")
            d = json.loads(u["detail"])
            conn.execute("UPDATE applications SET status = ?, last_event = 'undo', last_event_at = ?, last_event_source = 'user' "
                         "WHERE id = ?", (d["from"], n.isoformat(timespec="seconds"), app_id))
            _log(conn, n, "status_undo", app_id, {"ref": u["id"], "from": d["to"], "to": d["from"], "gmail_id": d.get("gmail_id")})
            # the email goes back to 待确认, where the user can attach it elsewhere or mark it as not a job email
            conn.execute("UPDATE emails SET application_id = NULL, user_override = NULL WHERE gmail_id = ?", (d.get("gmail_id"),))
            prev = conn.execute("SELECT category, received_at FROM emails WHERE application_id = ? ORDER BY received_at DESC LIMIT 1",
                                (app_id,)).fetchone()
            if prev:                                 # the latest remaining email is the latest event again
                conn.execute("UPDATE applications SET last_event = ?, last_event_at = ?, last_event_source = 'email' WHERE id = ?",
                             (prev["category"], prev["received_at"], app_id))
            conn.commit()
            gmail_undone, gmail_error = _undo_gmail(conn, d.get("gmail_id"), n)
            return {"status": d["from"], "gmail_undone": gmail_undone, "gmail_error": gmail_error}
        finally:
            conn.close()

    def _undo_gmail(conn, gmail_id: str | None, n: datetime) -> tuple[int, str | None]:
        if not gmail_id or not gmail_changes(conn, gmail_id):
            return 0, None
        try:
            return undo_gmail(conn, gmail_factory(), gmail_id, n), None
        except Exception as e:                       # e.g. authorization expired: the status is undone anyway
            return 0, type(e).__name__

    @r.post("/api/emails/{gmail_id}/assign")
    def assign(gmail_id: str, application_id: str | None = Body(None), company: str | None = Body(None),
               role: str | None = Body(None)) -> dict:
        """Attach a 待确认 email to an application (`application_id`) or to a new one (`company`, `role`)."""
        n = now()
        ts = n.isoformat(timespec="seconds")
        conn = db()
        try:
            e = conn.execute("SELECT * FROM emails WHERE gmail_id = ?", (gmail_id,)).fetchone()
            if not e:
                raise HTTPException(404, "no such email")
            if application_id:
                if not conn.execute("SELECT 1 FROM applications WHERE id = ?", (application_id,)).fetchone():
                    raise HTTPException(404, "no such application")
                app_id = application_id
            else:
                company = (company or e["company"] or "").strip()
                if not company:
                    raise HTTPException(400, "company is required for a new application")
                app_id = create_application(conn, company, (role or e["role"] or "").strip() or None,
                                            e["received_at"], ts, gmail_id=gmail_id, account=_account(conn), actor="user")
            category = e["category"] if e["category"] in APP_EVENTS else "received"
            cur = conn.execute("SELECT status FROM applications WHERE id = ?", (app_id,)).fetchone()["status"]
            new = next_status(cur, category)
            conn.execute("UPDATE emails SET application_id = ?, user_override = 'assigned', category = ? WHERE gmail_id = ?",
                         (app_id, category, gmail_id))
            conn.execute("UPDATE applications SET last_event = ?, last_event_at = ?, last_event_source = 'email' "
                         "WHERE id = ? AND (last_event_at IS NULL OR last_event_at <= ?)",
                         (category, e["received_at"], app_id, e["received_at"]))
            if new and new != cur:
                conn.execute("UPDATE applications SET status = ? WHERE id = ?", (new, app_id))
                # recorded as an email-made change, so it can be undone like one
                conn.execute("INSERT INTO action_log (ts, actor, action, application_id, detail) VALUES (?, 'user', "
                             "'status_change', ?, ?)", (ts, app_id, json.dumps(
                                 {"from": cur, "to": new, "source": "email", "gmail_id": gmail_id, "assigned": True})))
            _log(conn, n, "email_assigned", app_id, {"gmail_id": gmail_id})
            conn.commit()
            return {"application_id": app_id, "status": new or cur}
        finally:
            conn.close()

    @r.post("/api/emails/{gmail_id}/not-job")
    def not_job(gmail_id: str) -> dict:
        n = now()
        conn = db()
        try:
            if not conn.execute("SELECT 1 FROM emails WHERE gmail_id = ?", (gmail_id,)).fetchone():
                raise HTTPException(404, "no such email")
            conn.execute("UPDATE emails SET user_override = 'not_job', classified_by = 'user' WHERE gmail_id = ?", (gmail_id,))
            _log(conn, n, "email_not_job", None, {"gmail_id": gmail_id})
            conn.commit()
            gmail_undone, gmail_error = _undo_gmail(conn, gmail_id, n)
            return {"gmail_undone": gmail_undone, "gmail_error": gmail_error}
        finally:
            conn.close()

    return r
