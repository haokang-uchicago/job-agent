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

import json
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime

CATEGORIES = ("fixed", "standard", "company")
SENSITIVE = re.compile(
    r"sponsor|sponor|visa|h-?1b|immigra|authori[sz]|eligib\w* to work|legally|citizen|permanent resident|green card|"
    r"clearance|salary|compensation|pay (?:expect|range|requirement)|desired pay|wage|background check|criminal|"
    r"convict|felony|drug (?:test|screen)|gender|\bsex\b|sexual orientation|\brace\b|ethnic|hispanic|latino|veteran|"
    r"disabilit|pronoun|date of birth|birth ?date|\bage\b|social security|\bssn\b|consent|privacy|terms|"
    r"acknowledg|\bsms\b|text messag|whatsapp|accommodat|military|armed forces|lgbt|transgender|sexual|"
    r"\bopt\b|\bcpt\b|\bf-?1\b|hourly rate|pay rate|rate expectation|export control|\bitar\b|\bear\b|protected individual", re.I)


def normalize(question: str) -> str:
    """Lower case, no punctuation or extra spaces, no trailing '(required)' / '*'."""
    q = question.lower()
    q = re.sub(r"\((?:required|optional)\)|\*", " ", q)
    q = re.sub(r"[^\w\s/+-]", " ", q)
    return re.sub(r"\s+", " ", q).strip()


def looks_sensitive(question: str) -> bool:
    return bool(SENSITIVE.search(question))


def same_question(q1: str, d1: str | None, q2: str, d2: str | None, s1: str | None = None, s2: str | None = None) -> bool:
    """The same question: the same wording, explanation and part of the form. Two forms may both say
    only "Privacy", one asking you to accept the privacy notice and one asking to send you ads; one form
    may ask "Start date month" under Education and again under Employment."""
    return (normalize(q1) == normalize(q2) and normalize(d1 or "") == normalize(d2 or "")
            and normalize(s1 or "") == normalize(s2 or ""))


# parts of a form whose questions have generic wording ("Start date month", "School", "Title"):
# an answer to one is saved with the part's name, so it is not used for another part's question
GENERIC_SECTIONS = re.compile(r"^(education|employment|work experience|experience)$", re.I)


def kb_wording(question: str, section: str | None) -> str:
    """How an answered question is saved in the knowledge base: "Start date month (Education)"."""
    return f"{question} ({section.strip()})" if section and GENERIC_SECTIONS.match(section.strip()) else question


@dataclass
class Entry:
    id: int
    category: str
    company: str | None
    question: str
    answer: str
    sensitive: bool
    use_count: int
    description: str | None = None          # the form's explanation of the question, when it had one


def _entry(r: sqlite3.Row) -> Entry:
    return Entry(r["id"], r["category"], r["company"], r["question"], r["answer"], bool(r["sensitive"]), r["use_count"],
                 r["description"] or None)


def upsert(conn: sqlite3.Connection, category: str, question: str, answer: str, now: datetime,
           company: str | None = None, sensitive: bool = False, description: str | None = None) -> int:
    """Add an entry, or update the one with the same wording and explanation (and company). Returns its id."""
    if category not in CATEGORIES:
        raise ValueError(f"category must be one of {CATEGORIES}")
    if (category == "company") != bool(company):
        raise ValueError("company entries need a company, and only they may have one")
    if not answer.strip():
        raise ValueError(f"empty answer for {question!r}")
    description = (description or "").strip() or None
    sensitive = sensitive or looks_sensitive(question) or looks_sensitive((description or "")[:200])
    ts = now.isoformat(timespec="seconds")
    same = find_same(conn, category, question, company, description)
    if same is not None:
        conn.execute("UPDATE kb_entries SET question = ?, answer = ?, sensitive = ?, updated_at = ? WHERE id = ?",
                     (question, answer, int(sensitive), ts, same))
        return same
    cur = conn.execute("INSERT INTO kb_entries (category, company, question, description, answer, sensitive, created_at, updated_at) "
                       "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (category, company, question, description, answer, int(sensitive), ts, ts))
    return cur.lastrowid


def find_same(conn: sqlite3.Connection, category: str, question: str, company: str | None = None,
              description: str | None = None) -> int | None:
    """Id of the entry with this wording and explanation in this category (and company), if any."""
    for r in conn.execute("SELECT id, question, description FROM kb_entries WHERE category = ? AND COALESCE(company, '') = ?",
                          (category, company or "")):
        if same_question(r["question"], r["description"], question, description):
            return r["id"]
    return None


def add_pending(conn: sqlite3.Connection, question: str, now: datetime, application_id: str | None = None,
                field_type: str | None = None, options: str | None = None, description: str | None = None,
                section: str | None = None) -> int:
    """An open question for the user, with the form's explanation of it and the part of the form it is
    in. Without an application it can be answered early; the same open question is not added twice."""
    description = (description or "").strip() or None
    section = (section or "").strip() or None
    for r in conn.execute("SELECT id, question_text, description, section, application_id FROM kb_pending WHERE answered_at IS NULL"):
        if (same_question(r["question_text"], r["description"], question, description, r["section"], section)
                and r["application_id"] == application_id):
            return r["id"]
    cur = conn.execute("INSERT INTO kb_pending (application_id, question_text, description, section, field_type, options, asked_at) "
                       "VALUES (?, ?, ?, ?, ?, ?, ?)",
                       (application_id, question, description, section, field_type, options, now.isoformat(timespec="seconds")))
    return cur.lastrowid


def find_exact(conn: sqlite3.Connection, question: str, company: str | None = None,
               description: str | None = None) -> Entry | None:
    """The entry whose wording matches after normalising; this company's own answer first. An entry
    saved with the form's explanation matches only a question with the same explanation (the same
    wording may mean something else on another form); one saved without it matches the wording alone."""
    key = normalize(question)
    rows = [r for r in conn.execute("SELECT * FROM kb_entries") if normalize(r["question"]) == key
            and (not r["description"] or normalize(r["description"]) == normalize(description or ""))]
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


# ---------------------------------------------------------------- other wordings (D65)

@dataclass
class Alias:
    id: int
    kb_id: int
    company: str | None
    question: str
    answer: str


def add_alias(conn: sqlite3.Connection, basis: list[int], question: str, answer: str, now: datetime,
              company: str | None = None, description: str | None = None, section: str | None = None) -> int:
    """Remember the user's confirmed answer to another wording of a question the `basis` entries answer
    (the first one is the main entry). The same wording (and company) is replaced, not added twice."""
    if not basis:
        raise ValueError("an alias needs the entries it came from")
    rows = {r["id"]: r["answer"] for r in conn.execute(
        f"SELECT id, answer FROM kb_entries WHERE id IN ({','.join('?' * len(basis))})", basis)}
    missing = [i for i in basis if i not in rows]
    if missing:
        raise ValueError(f"no such knowledge-base entries: {missing}")
    if not answer.strip():
        raise ValueError(f"empty answer for {question!r}")
    description = (description or "").strip() or None
    section = (section or "").strip() or None
    snap = json.dumps({str(i): rows[i] for i in basis}, ensure_ascii=False)
    for r in conn.execute("SELECT id, question, description, section FROM kb_aliases WHERE COALESCE(company, '') = ?",
                          (company or "",)):
        if same_question(r["question"], r["description"], question, description, r["section"], section):
            conn.execute("UPDATE kb_aliases SET kb_id = ?, answer = ?, basis = ?, created_at = ? WHERE id = ?",
                         (basis[0], answer.strip(), snap, now.isoformat(timespec="seconds"), r["id"]))
            return r["id"]
    cur = conn.execute("INSERT INTO kb_aliases (kb_id, company, question, description, section, answer, basis, created_at) "
                       "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (basis[0], company, question, description, section, answer.strip(),
                                                          snap, now.isoformat(timespec="seconds")))
    return cur.lastrowid


def find_alias(conn: sqlite3.Connection, question: str, company: str | None = None, description: str | None = None,
               section: str | None = None) -> Alias | None:
    """The user's confirmed answer to this wording, while every entry it came from still says the same;
    this company's own first. An alias whose entries were edited or deleted is not used."""
    from mail.match import same_company
    current = {str(r["id"]): r["answer"] for r in conn.execute("SELECT id, answer FROM kb_entries")}
    hits = []
    for r in conn.execute("SELECT * FROM kb_aliases"):
        if not same_question(r["question"], r["description"], question, description, r["section"], section):
            continue
        if r["company"] and not (company and same_company(company, r["company"])):
            continue
        basis = json.loads(r["basis"] or "{}")
        if not basis or any(current.get(k) != v for k, v in basis.items()):
            continue
        hits.append(r)
    if not hits:
        return None
    r = sorted(hits, key=lambda r: (r["company"] is None, -r["id"]))[0]
    return Alias(r["id"], r["kb_id"], r["company"], r["question"], r["answer"])
