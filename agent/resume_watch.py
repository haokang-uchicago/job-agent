"""Notice changed resumes and offer the differences to the user (D49).

Every few minutes (and at start) each file in profile/resumes/ gets a content fingerprint (SHA-256)
compared with the one saved in settings.resume_hashes. The very first run only saves them: the
current resumes are the ones the fact sheet was built from. When a file changes (or a new one
appears) its text is compared with the fact sheet by the model (task resume_diff) and the
differences are saved as a review in settings (`resume_review:<file>`) for the dashboard.

Nothing here edits profile/facts.yaml: that only happens when the user accepts an item
(agent/facts_edit.py). If the model fails, the fingerprint is not updated, so the file is tried
again next time.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from agent.facts import Facts
from agent.paths import PROFILE_DIR
from llm.client import LLMError, load_prompt

RESUME_DIR = PROFILE_DIR / "resumes"
HASHES = "resume_hashes"
REVIEW = "resume_review:"


class DiffItem(BaseModel):
    kind: Literal["new", "changed", "missing"]
    text: str = ""
    fact_id: str | None = None
    suggested_item: str | None = None
    suggested_name: str | None = None


class DiffOut(BaseModel):
    items: list[DiffItem]


def fingerprints(folder: Path = RESUME_DIR) -> dict[str, str]:
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(folder.glob("*.pdf"))}


def resume_text(pdf: Path) -> str:
    from pypdf import PdfReader
    return "\n".join((page.extract_text() or "") for page in PdfReader(str(pdf)).pages)


def _get(conn, key: str):
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return json.loads(row["value"]) if row else None


def _set(conn, key: str, value) -> None:
    conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                 (key, json.dumps(value, ensure_ascii=False)))


def compare(llm, facts: Facts, text: str) -> list[dict]:
    """Differences between one resume's text and the fact sheet, checked against the real fact ids."""
    from docs_gen.cover_letter import facts_for_model
    data = f"=== FACTS ===\n{facts_for_model(facts)}\n=== RESUME ===\n{text[:12000]}\n"
    out = llm.ask("resume_diff", load_prompt("resume_diff"), data, DiffOut, max_tokens=12000)
    index = facts.index()
    items_ids = {i.id for i in facts.items()}
    seen, items = set(), []
    for d in out.items:
        if d.kind in ("changed", "missing") and d.fact_id not in index:
            continue                                  # the model named a fact that does not exist
        if d.kind != "missing" and not d.text.strip():
            continue
        key = (d.kind, d.fact_id, d.text.strip().lower())
        if key in seen:
            continue
        seen.add(key)
        items.append({"n": len(items), "kind": d.kind, "text": d.text.strip(), "fact_id": d.fact_id,
                      "old_text": index.get(d.fact_id) if d.fact_id else None,
                      "suggested_item": d.suggested_item if d.suggested_item in items_ids else None,
                      "suggested_name": d.suggested_name, "status": "open"})
    return items


def check_resumes(conn: sqlite3.Connection, facts: Facts, llm, now: datetime, folder: Path = RESUME_DIR) -> list[str]:
    """Returns the files that got a new review."""
    saved = _get(conn, HASHES)
    current = fingerprints(folder)
    if saved is None:                                 # first run: these are the resumes the facts came from
        _set(conn, HASHES, current)
        conn.commit()
        return []
    reviewed = []
    for name, h in current.items():
        if saved.get(name) == h:
            continue
        try:
            items = compare(llm, facts, resume_text(folder / name))
        except (LLMError, OSError, ValueError):
            continue                                  # try again next time
        if items:
            _set(conn, REVIEW + name, {"file": name, "hash": h, "found_at": now.isoformat(timespec="seconds"), "items": items})
            reviewed.append(name)
        saved[name] = h
    for name in list(saved):
        if name not in current:
            del saved[name]
    _set(conn, HASHES, saved)
    conn.commit()
    return reviewed


def reviews(conn: sqlite3.Connection) -> list[dict]:
    """Open reviews, newest first."""
    out = [json.loads(r["value"]) for r in conn.execute("SELECT value FROM settings WHERE key LIKE ?", (REVIEW + "%",))]
    return sorted(out, key=lambda r: r["found_at"], reverse=True)


def save_review(conn: sqlite3.Connection, review: dict) -> None:
    if all(i["status"] != "open" for i in review["items"]):
        conn.execute("DELETE FROM settings WHERE key = ?", (REVIEW + review["file"],))
    else:
        _set(conn, REVIEW + review["file"], review)
    conn.commit()
