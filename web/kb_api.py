"""知识库 page API (phase 3, mockup confirmed 2026-11-09).

Read:  GET /api/kb  -> answers, open questions from applications (grouped, with the form's options),
                      open questions to answer early.
Write (all by the user, logged in action_log with actor = user):
  POST /api/kb/{id}                     {answer}   edit an answer (an edited sensitive answer counts as confirmed)
  POST /api/kb/{id}/delete                         delete an answer
  POST /api/kb/pending/{id}/answer      {answer, scope: all | company}   answer an open question
  POST /api/kb/pending/{id}/later                  "ask me when an application meets it" (early ones only)
Answers are never shown to the model from here; the form filler reads them in phase 4.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Callable, Literal

from fastapi import APIRouter, Body, HTTPException

from db.database import connect
from apply.status import open_questions
from kb.store import add_alias, all_entries, kb_wording, looks_sensitive, normalize, upsert


def _log(conn, now: datetime, action: str, detail: dict, app_id: str | None = None) -> None:
    conn.execute("INSERT INTO action_log (ts, actor, action, application_id, detail) VALUES (?, 'user', ?, ?, ?)",
                 (now.isoformat(timespec="seconds"), action, app_id, json.dumps(detail, ensure_ascii=False)))


def answer_question(conn: sqlite3.Connection, pending_id: int, answer: str, scope: str, n: datetime) -> dict:
    """Save the user's answer to an open question; the same question waiting elsewhere is answered too,
    and applications with nothing left to ask go back to preparing (the prepare queue picks them up).
    The caller commits."""
    if not answer.strip():
        raise HTTPException(400, "the answer is empty")
    p = conn.execute("""SELECT p.*, j.company FROM kb_pending p LEFT JOIN applications a ON a.id = p.application_id
                        LEFT JOIN jobs j ON j.id = a.job_id WHERE p.id = ?""", (pending_id,)).fetchone()
    if not p or p["answered_at"]:
        raise HTTPException(404, "no such open question")
    if scope == "company" and not p["company"]:
        raise HTTPException(400, "this question is not from an application, so it cannot be company-only")
    category, company = ("company", p["company"]) if scope == "company" else ("standard", None)
    basis, alias_id = _suggested_basis(p, answer), None
    if basis:                                         # a recommended answer that follows from the user's entries (D65):
        try:                                          # remember this wording under them, not as a new entry
            alias_id = add_alias(conn, basis, p["question_text"], answer.strip(), n, company=company,
                                 description=p["description"], section=p["section"])
            kb_id = basis[0]
        except ValueError:                            # an entry was deleted meanwhile
            basis = None
    if not basis:
        kb_id = upsert(conn, category, kb_wording(p["question_text"], p["section"]), answer.strip(), n, company=company,
                       description=p["description"])
    conn.execute("UPDATE kb_pending SET answered_at = ?, kb_id = ? WHERE id = ?", (n.isoformat(timespec="seconds"), kb_id, pending_id))
    _log(conn, n, "kb_answer", {"pending_id": pending_id, "kb_id": kb_id, "question": p["question_text"],
                                "scope": scope, "company": company} | ({"alias_id": alias_id, "basis": basis} if alias_id else {}),
         p["application_id"])
    from apply.prepare import answered
    resumed = answered(conn, pending_id, kb_id, n, scope)
    return {"kb_id": kb_id, "application_id": p["application_id"], "resumed": resumed}


def _suggested_basis(p, answer: str) -> list[int] | None:
    """The entries behind the recommended answer the user picked, when it follows from entries alone
    (one that also leans on the resume is saved as an answer of its own: the resume is not tracked)."""
    try:
        sug = json.loads(p["suggestion"]) if p["suggestion"] else None
    except ValueError:
        return None
    for c in (sug or {}).get("candidates", []):
        if normalize(c.get("answer", "")) == normalize(answer) and c.get("basis_kb") and not c.get("basis_resume"):
            return [int(i) for i in c["basis_kb"]]
    return None


def make_router(db_path: Path, now: Callable[[], datetime], after_answer: Callable[[], None] | None = None) -> APIRouter:
    r = APIRouter()

    def db() -> sqlite3.Connection:
        return connect(db_path)

    @r.get("/api/kb")
    def kb() -> dict:
        conn = db()
        try:
            entries = [{"id": e.id, "category": e.category, "company": e.company, "question": e.question,
                        "answer": e.answer, "sensitive": e.sensitive, "use_count": e.use_count, "description": e.description}
                       for e in all_entries(conn)]
            early = [{"id": p["id"], "question": p["question_text"], "asked_at": p["asked_at"],
                      "sensitive": looks_sensitive(p["question_text"])} for p in conn.execute(
                "SELECT id, question_text, asked_at FROM kb_pending WHERE answered_at IS NULL AND application_id IS NULL "
                "ORDER BY asked_at, id")]
            # from applications: the same question asked by several applications once, with the form's options
            return {"entries": entries, "from_applications": open_questions(conn), "early": early}
        finally:
            conn.close()

    @r.post("/api/kb/{entry_id}")
    def edit(entry_id: int, answer: str = Body(..., embed=True)) -> dict:
        if not answer.strip():
            raise HTTPException(400, "the answer is empty")
        n = now()
        conn = db()
        try:
            row = conn.execute("SELECT question, answer, sensitive FROM kb_entries WHERE id = ?", (entry_id,)).fetchone()
            if not row:
                raise HTTPException(404, "no such answer")
            conn.execute("UPDATE kb_entries SET answer = ?, updated_at = ? WHERE id = ?",
                         (answer.strip(), n.isoformat(timespec="seconds"), entry_id))
            _log(conn, n, "kb_edit", {"id": entry_id, "question": row["question"], "from": row["answer"], "to": answer.strip(),
                                      "sensitive": bool(row["sensitive"])})
            conn.commit()
            return {"id": entry_id, "answer": answer.strip()}
        finally:
            conn.close()

    @r.post("/api/kb/{entry_id}/delete")
    def delete(entry_id: int) -> dict:
        n = now()
        conn = db()
        try:
            row = conn.execute("SELECT question, answer FROM kb_entries WHERE id = ?", (entry_id,)).fetchone()
            if not row:
                raise HTTPException(404, "no such answer")
            conn.execute("UPDATE kb_pending SET kb_id = NULL WHERE kb_id = ?", (entry_id,))
            conn.execute("UPDATE form_answers SET kb_id = NULL WHERE kb_id = ?", (entry_id,))
            conn.execute("DELETE FROM kb_entries WHERE id = ?", (entry_id,))
            _log(conn, n, "kb_delete", {"id": entry_id, "question": row["question"], "answer": row["answer"]})
            conn.commit()
            return {"deleted": entry_id}
        finally:
            conn.close()

    @r.post("/api/kb/pending/{pending_id}/answer")
    def answer_pending(pending_id: int, answer: str = Body(...), scope: Literal["all", "company"] = Body("all")) -> dict:
        n = now()
        conn = db()
        try:
            out = answer_question(conn, pending_id, answer, scope, n)
            conn.commit()
        finally:
            conn.close()
        if out["resumed"] and after_answer:
            after_answer()
        return out

    @r.post("/api/kb/pending/accept-best")
    def accept_best(ids: list[int] = Body(..., embed=True)) -> dict:
        """"Use the recommended answer" for several questions at once: only questions that are not sensitive
        and have a best answer (D65; sensitive ones are confirmed one by one)."""
        n = now()
        conn = db()
        done, resumed = [], []
        try:
            want = set(ids)
            for g in open_questions(conn):
                s = g.get("suggestion") or {}
                if g["id"] not in want or g["sensitive"] or s.get("best") is None or s.get("personal"):
                    continue
                c = (s.get("candidates") or [])[s["best"]]
                out = answer_question(conn, g["id"], c["answer"], "company" if g["company_default"] else "all", n)
                done.append(g["id"])
                resumed += out["resumed"]
            conn.commit()
        finally:
            conn.close()
        if resumed and after_answer:
            after_answer()
        return {"answered": done, "resumed": resumed}

    @r.post("/api/kb/pending/{pending_id}/later")
    def later(pending_id: int) -> dict:
        n = now()
        conn = db()
        try:
            p = conn.execute("SELECT question_text, application_id FROM kb_pending WHERE id = ? AND answered_at IS NULL",
                             (pending_id,)).fetchone()
            if not p:
                raise HTTPException(404, "no such open question")
            if p["application_id"]:
                raise HTTPException(409, "an application is waiting on this question")
            conn.execute("DELETE FROM kb_pending WHERE id = ?", (pending_id,))
            _log(conn, n, "kb_later", {"question": p["question_text"]})
            conn.commit()
            return {"removed": pending_id}
        finally:
            conn.close()

    return r
