"""The knowledge base: application-form questions and the user's answers (DESIGN §5, §7.2, D7).

Categories: fixed (name, contact, education), standard (the same for every employer: sponsorship,
start date, relocation ...), company (only for one employer). A company answer wins over a general
one for that company.

Sensitive questions (work authorization, sponsorship, citizenship, clearance, salary, background
checks, EEO, consents) are marked `sensitive`: they may only ever be answered from an entry the user
confirmed, never by the model (CLAUDE.md hard rule 6). `looks_sensitive()` marks them even when the
user forgets to.

This module only does exact matching (after normalising the wording). Semantic matching with the
model (`form_match`) comes with the form filler in phase 4.
"""
from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime

CATEGORIES = ("fixed", "standard", "company")
SENSITIVE = re.compile(
    r"sponsor|visa|h-?1b|immigra|authori[sz]|eligib\w* to work|legally|citizen|permanent resident|green card|"
    r"clearance|salary|compensation|pay (?:expect|range|requirement)|desired pay|wage|background check|criminal|"
    r"convict|felony|drug (?:test|screen)|gender|\bsex\b|sexual orientation|\brace\b|ethnic|hispanic|latino|veteran|"
    r"disabilit|pronoun|date of birth|birth ?date|\bage\b|social security|\bssn\b|consent|privacy|terms|"
    r"acknowledg|\bsms\b|text messag|whatsapp|accommodat|military|armed forces|lgbt|transgender|sexual|"
    r"\bopt\b|\bcpt\b|\bf-?1\b|hourly rate|pay rate|rate expectation", re.I)


def normalize(question: str) -> str:
    """Lower case, no punctuation or extra spaces, no trailing '(required)' / '*'."""
    q = question.lower()
    q = re.sub(r"\((?:required|optional)\)|\*", " ", q)
    q = re.sub(r"[^\w\s/+-]", " ", q)
    return re.sub(r"\s+", " ", q).strip()


def looks_sensitive(question: str) -> bool:
    return bool(SENSITIVE.search(question))


@dataclass
class Entry:
    id: int
    category: str
    company: str | None
    question: str
    answer: str
    sensitive: bool
    use_count: int


def _entry(r: sqlite3.Row) -> Entry:
    return Entry(r["id"], r["category"], r["company"], r["question"], r["answer"], bool(r["sensitive"]), r["use_count"])


def upsert(conn: sqlite3.Connection, category: str, question: str, answer: str, now: datetime,
           company: str | None = None, sensitive: bool = False) -> int:
    """Add an entry, or update the one with the same wording (and company). Returns its id."""
    if category not in CATEGORIES:
        raise ValueError(f"category must be one of {CATEGORIES}")
    if (category == "company") != bool(company):
        raise ValueError("company entries need a company, and only they may have one")
    if not answer.strip():
        raise ValueError(f"empty answer for {question!r}")
    sensitive = sensitive or looks_sensitive(question)
    ts = now.isoformat(timespec="seconds")
    same = find_same(conn, category, question, company)
    if same is not None:
        conn.execute("UPDATE kb_entries SET question = ?, answer = ?, sensitive = ?, updated_at = ? WHERE id = ?",
                     (question, answer, int(sensitive), ts, same))
        return same
    cur = conn.execute("INSERT INTO kb_entries (category, company, question, answer, sensitive, created_at, updated_at) "
                       "VALUES (?, ?, ?, ?, ?, ?, ?)", (category, company, question, answer, int(sensitive), ts, ts))
    return cur.lastrowid


def find_same(conn: sqlite3.Connection, category: str, question: str, company: str | None = None) -> int | None:
    """Id of the entry with this wording in this category (and company), if any."""
    key = normalize(question)
    for r in conn.execute("SELECT id, question FROM kb_entries WHERE category = ? AND COALESCE(company, '') = ?",
                          (category, company or "")):
        if normalize(r["question"]) == key:
            return r["id"]
    return None


def add_pending(conn: sqlite3.Connection, question: str, now: datetime, application_id: str | None = None,
                field_type: str | None = None, options: str | None = None) -> int:
    """An open question for the user. Without an application it can be answered early; the same open
    question is not added twice."""
    key = normalize(question)
    for r in conn.execute("SELECT id, question_text, application_id FROM kb_pending WHERE answered_at IS NULL"):
        if normalize(r["question_text"]) == key and r["application_id"] == application_id:
            return r["id"]
    cur = conn.execute("INSERT INTO kb_pending (application_id, question_text, field_type, options, asked_at) "
                       "VALUES (?, ?, ?, ?, ?)", (application_id, question, field_type, options, now.isoformat(timespec="seconds")))
    return cur.lastrowid


def find_exact(conn: sqlite3.Connection, question: str, company: str | None = None) -> Entry | None:
    """The entry whose wording matches after normalising; this company's own answer first."""
    key = normalize(question)
    rows = [r for r in conn.execute("SELECT * FROM kb_entries") if normalize(r["question"]) == key]
    if company:
        from mail.match import same_company
        own = [r for r in rows if r["category"] == "company" and same_company(company, r["company"])]
        if own:
            return _entry(own[0])
    general = [r for r in rows if r["category"] != "company"]
    return _entry(general[0]) if general else None


def all_entries(conn: sqlite3.Connection) -> list[Entry]:
    return [_entry(r) for r in conn.execute("SELECT * FROM kb_entries ORDER BY category, company, id")]


def mark_used(conn: sqlite3.Connection, entry_id: int) -> None:
    conn.execute("UPDATE kb_entries SET use_count = use_count + 1 WHERE id = ?", (entry_id,))
