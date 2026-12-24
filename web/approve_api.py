"""Batch approval page (D69).

GET  /api/approve        filled applications waiting for approval (what the agent changed or wrote in
                         each), and what happened to recent approvals (queued, submitting, submitted,
                         stopped, dry run)
POST /api/approve        {"ids": [...]}: the user's approval click -> approvals rows (apply/submit.py
                         check 1); the agent submits them one by one, best score first
POST /api/answer         {"id", "answer", "save_kb"}: the user changes one filled answer of one application
                         (D73). The saved answers are what gets sent, so an approval given before becomes void.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from agent.env import load_env
from apply import submit as sub
from apply.folders import APPS_DIR, find_folder
from db.database import connect

RECENT = timedelta(days=3)


class ApproveIn(BaseModel):
    ids: list[str]


class AnswerIn(BaseModel):
    id: int
    answer: str | list[str]
    save_kb: bool = False


class EditError(ValueError):
    def __init__(self, status: int, msg: str):
        super().__init__(msg)
        self.status = status


def _options(raw) -> list[str]:
    try:
        v = json.loads(raw) if raw else []
    except ValueError:
        return []
    return [str(o) for o in v] if isinstance(v, list) else []


def _shown(kind: str, answer):
    """A saved answer as the page shows it: multi-choice answers are JSON lists."""
    if answer is None or kind != "multi_choice":
        return answer
    try:
        v = json.loads(answer)
    except ValueError:
        return [answer]
    return v if isinstance(v, list) else [str(v)]


def edit_answer(conn: sqlite3.Connection, row_id: int, answer, save_kb: bool, now: datetime) -> dict:
    """The user's change to one saved answer (D73). Only for a filled application that is not being
    submitted or handed over right now. With save_kb the answer also goes into the knowledge base for
    every later application. The caller commits."""
    from apply import handoff as ho
    from kb.store import upsert
    r = conn.execute("""SELECT f.id, f.application_id, f.question_text, f.field_type, f.options, f.answer, f.sensitive,
                               a.status FROM form_answers f JOIN applications a ON a.id = f.application_id
                        WHERE f.id = ?""", (row_id,)).fetchone()
    if r is None:
        raise EditError(404, "no such answer")
    app_id, kind = r["application_id"], r["field_type"]
    if r["status"] != "ready":
        raise EditError(409, "this application is not waiting for approval")
    if app_id in sub.RUNNING or (ho.state_of(app_id) or {}).get("state") in ho.ACTIVE:
        raise EditError(409, "this application is being submitted right now")
    if kind == "file":
        raise EditError(400, "files are changed in the application itself")
    opts = _options(r["options"])
    if kind == "multi_choice":
        vals = [answer] if isinstance(answer, str) else list(answer)
        vals = [v for v in (str(x).strip() for x in vals) if v]
        if not vals:
            raise EditError(400, "pick at least one")
        if opts and any(v not in opts for v in vals):
            raise EditError(400, "not one of the form's options")
        stored, text = json.dumps(vals, ensure_ascii=False), ", ".join(vals)
    else:
        if not isinstance(answer, str):
            raise EditError(400, "one answer expected")
        stored = text = answer.strip()
        if not stored:
            raise EditError(400, "empty answer")
        if kind in ("choice", "checkbox") and opts and stored not in opts:
            raise EditError(400, "not one of the form's options")
    kb_id = None
    if save_kb:
        kb_id = upsert(conn, "standard", r["question_text"], text, now, sensitive=bool(r["sensitive"]))
    before = sub.approval_state(conn, app_id)
    conn.execute("UPDATE form_answers SET answer = ?, source = 'user', kb_id = COALESCE(?, kb_id), confidence = NULL "
                 "WHERE id = ?", (stored, kb_id, row_id))
    after = sub.approval_state(conn, app_id)
    sub._log(conn, now, "answer_edited", app_id, {"question": r["question_text"], "old": r["answer"], "new": stored,
                                                  "kb_id": kb_id, "approval": f"{before} -> {after}"}, actor="user")
    return {"id": row_id, "answer": _shown(kind, stored), "kb_id": kb_id, "approval": after,
            "voided": before == "approved" and after == "void"}


class HandoffIn(BaseModel):
    id: str
    again: bool = False


def _tailor(job_id: str, apps_root: Path) -> list[str]:
    folder = find_folder(job_id, apps_root)
    if not folder or not (folder / "tailor.json").exists():
        return []
    try:
        t = json.loads((folder / "tailor.json").read_text(encoding="utf-8"))
    except ValueError:
        return []
    return list(t.get("changes") or []) if t.get("tailored") else []


def _item(conn: sqlite3.Connection, r: sqlite3.Row, apps_root: Path) -> dict:
    app_id = r["id"]
    rows = conn.execute("SELECT id, question_text, field_type, options, answer, source, kb_id, sensitive FROM form_answers "
                        "WHERE application_id = ? ORDER BY id", (app_id,)).fetchall()
    answers = [{"id": x["id"], "question": x["question_text"], "kind": x["field_type"], "options": _options(x["options"]),
                "answer": _shown(x["field_type"], x["answer"]), "source": x["source"], "sensitive": bool(x["sensitive"]),
                "editable": x["field_type"] != "file"} for x in rows]
    written = [{"question": x["question_text"], "answer": x["answer"]} for x in rows
               if x["answer"] is not None and x["source"] == "generated"]
    sensitive = [{"question": x["question_text"], "answer": x["answer"], "kb_id": x["kb_id"]} for x in rows
                 if x["answer"] is not None and x["sensitive"] and x["source"] != "generated"]
    blank = sum(x["answer"] is None for x in rows)
    rest = sum(x["answer"] is not None and x["source"] != "generated" and not x["sensitive"] and x["source"] != "file"
               for x in rows)
    docs = {d["kind"]: d["n"] for d in conn.execute(
        "SELECT kind, COUNT(*) AS n FROM documents WHERE application_id = ? GROUP BY kind", (app_id,))}
    return {"application_id": app_id, "job_id": r["job_id"], "company": r["company"], "title": r["title"],
            "job_type": r["job_type"], "score": r["score"], "prepared_at": r["prepared_at"],
            "tailored": _tailor(r["job_id"], apps_root), "letter": bool(docs.get("cover_letter")),
            "written": written, "sensitive": sensitive, "blank": blank, "rest": rest, "answers": answers,
            "screenshots": docs.get("screenshot", 0), "approval": sub.approval_state(conn, app_id)}


def _outcome(conn: sqlite3.Connection, app_id: str, since: str) -> dict:
    row = conn.execute("SELECT ts, action, detail FROM action_log WHERE application_id = ? AND ts >= ? AND action IN "
                       "('submitted', 'submit_dry_run', 'submit_needs_takeover', 'submit_refused') ORDER BY id DESC LIMIT 1",
                       (app_id, since)).fetchone()
    if row is None:
        return {}
    try:
        d = json.loads(row["detail"] or "{}")
    except ValueError:
        d = {}
    return {"at": row["ts"], "action": row["action"], "reason": d.get("reason")}


def make_router(db_path: Path, now: Callable[[], datetime], agent=None, apps_root: Path = APPS_DIR) -> APIRouter:
    r = APIRouter()

    @r.get("/api/approve")
    def listing():
        conn = connect(db_path)
        try:
            ready = conn.execute("""SELECT a.id, a.job_id, a.prepared_at, j.company, j.title, j.job_type, j.score
                                    FROM applications a JOIN jobs j ON j.id = a.job_id
                                    WHERE a.status = 'ready' AND j.is_open = 1 ORDER BY j.score DESC, a.id""").fetchall()
            items = [_item(conn, x, apps_root) for x in ready]
            from agent.config import load_config
            from apply import handoff as ho
            only = sub.auto_ats(load_config())
            queued = sub.queue(conn, only)
            by_hand = sub.by_hand(conn, only)                    # approved, but you click submit (D71, D72)
            hand_ids = list(by_hand) + [a for a, v in list(ho.STATE.items()) if a not in by_hand and v["state"] != "closed"]
            hands = []
            for aid in hand_ids:
                x = conn.execute("""SELECT a.id, a.job_id, a.status, a.submitted_at, j.company, j.title, j.ats, j.score
                                    FROM applications a JOIN jobs j ON j.id = a.job_id WHERE a.id = ?""", (aid,)).fetchone()
                if x is None:
                    continue
                st = ho.state_of(aid) or {}
                if x["status"] == "submitted" and st.get("state") != "submitted":
                    continue
                hands.append({"application_id": aid, "job_id": x["job_id"], "company": x["company"], "title": x["title"],
                              "ats": x["ats"], "score": x["score"], "submitted_at": x["submitted_at"],
                              "blocked_before": sub._not_sent_before(conn, aid),
                              "handoff": st.get("state"), "position": st.get("position"), "reason": st.get("reason")})
            since = (now() - RECENT).isoformat(timespec="seconds")
            recent = []
            for x in conn.execute("""SELECT p.application_id, MAX(p.approved_at) AS approved_at, a.status, a.takeover_reason,
                                            a.submitted_at, j.company, j.title, j.id AS job_id
                                     FROM approvals p JOIN applications a ON a.id = p.application_id JOIN jobs j ON j.id = a.job_id
                                     WHERE p.approved_at >= ? GROUP BY p.application_id ORDER BY approved_at DESC""", (since,)):
                aid = x["application_id"]
                if aid in hand_ids:
                    continue                                       # shown in "you click submit"
                if aid in sub.RUNNING:
                    state = "submitting"
                elif aid in queued:
                    state = "queued"
                elif aid in by_hand:
                    state = "by_hand"
                else:
                    o = _outcome(conn, aid, x["approved_at"])
                    state = {"submitted": "submitted", "submit_dry_run": "dry_run", "submit_needs_takeover": "stopped",
                             "submit_refused": "refused"}.get(o.get("action"), "void" if x["status"] == "ready" else x["status"])
                recent.append({"application_id": aid, "job_id": x["job_id"], "company": x["company"], "title": x["title"],
                               "state": state, "position": queued.index(aid) + 1 if aid in queued else None,
                               "submitted_at": x["submitted_at"],
                               "reason": x["takeover_reason"] if state == "stopped" else None})
        finally:
            conn.close()
        return {"dry_run": load_env().dry_run, "items": items, "recent": recent, "by_hand": hands}

    @r.post("/api/approve")
    def approve(body: ApproveIn):
        if not body.ids:
            raise HTTPException(400, "nothing selected")
        conn = connect(db_path)
        try:
            out = sub.approve(conn, body.ids, now(), channel="dashboard")
            conn.commit()
        finally:
            conn.close()
        if out["approved"] and agent is not None:
            agent.kick_prepare()                  # the submit queue runs in the same check, before preparing
        return out

    @r.post("/api/answer")
    def answer_edit(body: AnswerIn):
        conn = connect(db_path)
        try:
            try:
                out = edit_answer(conn, body.id, body.answer, body.save_kb, now())
            except EditError as e:
                raise HTTPException(e.status, str(e))
            conn.commit()
        finally:
            conn.close()
        return out

    @r.post("/api/handoff")
    def handoff_open(body: HandoffIn):
        from apply import handoff as ho
        conn = connect(db_path)
        try:
            if body.id not in sub.queue(conn):
                raise HTTPException(409, "not approved, or already submitted")
        finally:
            conn.close()
        if body.again:
            ho.cancel(body.id)
            import time
            for _ in range(30):                   # let the old window close first
                if (ho.state_of(body.id) or {}).get("state") not in ho.ACTIVE:
                    break
                time.sleep(0.5)
        conn = connect(db_path)
        try:                                      # a user action that opens a browser: on the record (D81)
            sub._log(conn, now(), "handoff_requested", body.id, {"again": bool(body.again)}, actor="user")
            conn.commit()
        finally:
            conn.close()
        return ho.request(body.id, now, db_path) or {}

    @r.post("/api/handoff/cancel")
    def handoff_cancel(body: HandoffIn):
        from apply import handoff as ho
        ho.cancel(body.id)
        return ho.state_of(body.id) or {}

    return r
