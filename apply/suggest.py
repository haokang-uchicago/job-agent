"""Recommended answers for the questions waiting for the user (D65, mockup v2 confirmed 2026-12-20).

For every open question (the same question asked by several applications once) the model explains in
Chinese what it asks and offers a few answers to pick from, best first, each with its meaning and what
it follows from (task answer_suggest). The program checks every suggestion before it is shown:

- a choice must be one of the form's options, copied exactly; a multi-choice only the form's options;
- cited knowledge-base entries and resume lines must exist;
- a sensitive question may only follow from the user's own entries, never from the resume; an answer
  that turns the user's Yes into No, or that answers "now or in the future" / "for any employer" from a
  plainer entry, is never the best one and carries a warning;
- personal choices (AI notetakers, a one-year program) have no best answer.

Nothing is filled from here: the user picks (web/kb_api.py), and only then is the answer saved.
Suggestions are stored on the waiting questions (kb_pending.suggestion) so the page does not ask the
model again.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, Field as PField

from apply.answers import (PRIVATE, WITHHELD, _yes_no, kb_for, now_entry_for_later, pick_option,
                           plain_entry_for_qualified)
from kb.store import Entry, looks_sensitive, normalize
from llm.client import LLMError, load_prompt

BATCH = 6
MAX_CANDIDATES = 4
VERSION = 1


class Candidate(BaseModel):
    answer: str
    meaning_zh: str = ""
    basis_kb: list[int] = PField(default_factory=list)
    basis_resume: list[str] = PField(default_factory=list)
    basis_zh: str = ""
    warn_zh: str = ""


class Suggested(BaseModel):
    key: str
    explain_zh: str = ""
    personal: bool = False
    unknowable: bool = False
    candidates: list[Candidate] = PField(default_factory=list)


class SuggestOut(BaseModel):
    questions: list[Suggested]


def _options(q: dict) -> list[str]:
    return list(q.get("options") or [])


def check(q: dict, s: Suggested, entries: dict[int, Entry], resume_ids: set[str]) -> dict:
    """The suggestion as stored and shown: only candidates that pass every check, the best one marked."""
    opts, kind, sensitive = _options(q), q.get("field_type") or "text", bool(q.get("sensitive"))
    out: list[dict] = []
    seen: set[str] = set()
    for c in s.candidates:
        ans = c.answer.strip()
        if not ans:
            continue
        if kind == "multi_choice" and opts:
            parts = [p.strip() for p in ans.split(";") if p.strip()]
            picked = [o if o in opts else pick_option(o, opts) for o in parts]
            if not parts or not all(picked):
                continue                                  # an option that is not on the form
            ans = "; ".join(dict.fromkeys(picked))
        elif opts:
            o = ans if ans in opts else pick_option(ans, opts)
            if not o:
                continue
            ans = o
        if normalize(ans) in seen:
            continue
        seen.add(normalize(ans))
        kb = [i for i in c.basis_kb if i in entries]
        lines = [r for r in c.basis_resume if r in resume_ids]
        warn = c.warn_zh.strip()
        ok_best = True
        if sensitive:
            lines = []                                    # never from the resume (hard rule 6)
            if not kb:
                ok_best = False
            for i in kb:
                e = entries[i]
                v, ev = _yes_no(ans), _yes_no(e.answer)
                if v and ev and v != ev:
                    ok_best, warn = False, warn or f"和你知识库第 {i} 条的回答相反"
                if now_entry_for_later(q["question"], e.question, [ans]) or plain_entry_for_qualified(q["question"], e.question):
                    ok_best, warn = False, warn or f"第 {i} 条问的范围更窄或不同，不能直接推出这个回答"
        out.append({"answer": ans, "meaning_zh": c.meaning_zh.strip(), "basis_kb": kb, "basis_resume": lines,
                    "basis_zh": c.basis_zh.strip(), "warn_zh": warn, "ok_best": ok_best})
        if len(out) >= MAX_CANDIDATES:
            break
    best = None
    if not s.personal and out and out[0]["ok_best"]:   # the program's checks decide; the model's notes are shown
        best = 0
    if s.unknowable and not s.personal:
        out, best = [], None
    for c in out:
        c.pop("ok_best")
    return {"v": VERSION, "explain_zh": s.explain_zh.strip(), "personal": s.personal,
            "unknowable": bool(s.unknowable and not s.personal) or not out, "best": best, "candidates": out}


def _resume(conn: sqlite3.Connection, app_ids: list[str]):
    """The resume sent with the first of these applications that has one, else the current AI E resume."""
    from docs_gen.resume_source import read_resume
    from agent.paths import ROOT
    for app_id in app_ids:
        r = conn.execute("SELECT path FROM documents WHERE application_id = ? AND kind = 'resume' ORDER BY id DESC LIMIT 1",
                         (app_id,)).fetchone()
        if r:
            p = Path(r["path"])
            src = read_resume(p if p.is_absolute() else ROOT / p)
            if src:
                return src
    return read_resume(ROOT / "profile" / "resumes" / "AI_E.pdf")


def suggest(conn: sqlite3.Connection, llm, groups: list[dict]) -> dict[int, dict]:
    """Suggestions for these open-question groups (apply.status.open_questions), keyed by the group's first id.
    Groups the model gave nothing for are left out (they stay as they are, asked plainly)."""
    if not groups:
        return {}
    company = groups[0]["apps"][0]["company"] if len(groups) == 1 else None
    entries = {e.id: e for e in kb_for(conn, company)}
    source = _resume(conn, [a["application_id"] for g in groups for a in g["apps"]])
    resume_ids = set(source.index()) if source else set()
    kb = [{"id": e.id, "question": e.question, "answer": WITHHELD if PRIVATE.search(e.question) else e.answer}
          | ({"description": e.description[:300]} if e.description else {}) for e in entries.values()]
    qs = []
    for g in groups:
        q = {"key": str(g["id"]), "label": g["question"], "kind": g["field_type"] or "text",
             "sensitive": bool(g["sensitive"]),
             "asked_by": sorted({f"{a['company']} - {a['title']}" for a in g["apps"]})[:5]}
        if g.get("description"):
            q["description"] = g["description"][:600]
        if g.get("section"):
            q["section"] = g["section"]
        if g.get("options"):
            q["options"] = g["options"][:80]
        qs.append(q)
    data = (f"=== QUESTIONS ===\n{json.dumps(qs, ensure_ascii=False)}\n"
            f"=== KNOWLEDGE_BASE ===\n{json.dumps(kb, ensure_ascii=False)}\n"
            f"=== RESUME ===\n{source.for_model() if source else '(none)'}\n")
    try:
        out = llm.ask("answer_suggest", load_prompt("answer_suggest"), data, SuggestOut, max_tokens=12000)
    except LLMError:
        return {}
    by_key = {s.key: s for s in out.questions}
    res = {}
    for g in groups:
        s = by_key.get(str(g["id"]))
        if s is None:
            continue
        q = {"question": g["question"], "field_type": g["field_type"], "options": g.get("options") or [],
             "sensitive": g["sensitive"] or looks_sensitive(g["question"])}
        res[g["id"]] = check(q, s, entries, resume_ids)
    return res


def save(conn: sqlite3.Connection, group: dict, suggestion: dict, now: datetime) -> None:
    payload = json.dumps({**suggestion, "at": now.isoformat(timespec="seconds")}, ensure_ascii=False)
    conn.executemany("UPDATE kb_pending SET suggestion = ? WHERE id = ? AND answered_at IS NULL",
                     [(payload, i) for i in group["ids"]])


def missing(conn: sqlite3.Connection) -> list[dict]:
    """Open-question groups without a suggestion yet. A copy of a question that already has one (asked again
    by a new application) gets it from its group without asking the model."""
    from apply.status import open_questions
    rows = {r["id"]: r["suggestion"] for r in conn.execute("SELECT id, suggestion FROM kb_pending WHERE answered_at IS NULL")}
    todo = []
    for g in open_questions(conn):
        if g.get("field_type") == "file":            # an upload: a file to give, not words to pick (D75)
            continue
        have = [rows[i] for i in g["ids"] if rows.get(i)]
        if have:
            if len(have) < len(g["ids"]):
                conn.executemany("UPDATE kb_pending SET suggestion = ? WHERE id = ? AND suggestion IS NULL",
                                 [(have[0], i) for i in g["ids"]])
            continue
        todo.append(g)
    return todo


def run(conn: sqlite3.Connection, llm, now: datetime, limit: int | None = None) -> dict:
    """Suggest for the open questions that have none, a few per model call. Returns counts."""
    todo = missing(conn)
    conn.commit()
    if limit is not None:
        todo = todo[:limit]
    done = 0
    for i in range(0, len(todo), BATCH):
        batch = todo[i:i + BATCH]
        got = suggest(conn, llm, batch)               # the model is asked with no write open (WAL readers only)
        for g in batch:
            if g["id"] in got:
                save(conn, g, got[g["id"]], now)
                done += 1
        conn.commit()
    return {"groups": len(todo), "suggested": done}
