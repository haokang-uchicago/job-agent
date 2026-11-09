"""Find the application (or job) an email is about (DESIGN §7.3).

Only the user's own applications are searched, so the field is small. Company names are
compared after removing legal suffixes and punctuation; the role decides between several
applications at one company. Anything unclear returns None and the email goes to 待确认.
"""
from __future__ import annotations

import hashlib
import re
import sqlite3
from difflib import SequenceMatcher

SUFFIX = re.compile(r"\b(incorporated|inc|llc|l\.l\.c|ltd|limited|corp|corporation|co|company|plc|lp|llp|gmbh|ag|sa|"
                    r"group|holdings?|the)\b\.?", re.I)
ROLE_NOISE = re.compile(r"\b(summer|fall|winter|spring|20\d\d|\d{2}|r-?\d{4,}|req\w*|job id\w*|position|role|"
                        r"the|a|an|of|for|and|to|in|at|-)\b", re.I)
ROLE_MIN = 0.6


def norm_company(s: str | None) -> str:
    s = (s or "").lower().replace("&", " and ")
    s = SUFFIX.sub(" ", s)
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def same_company(a: str | None, b: str | None) -> bool:
    x, y = norm_company(a), norm_company(b)
    if not x or not y:
        return False
    if x == y or x.replace(" ", "") == y.replace(" ", ""):
        return True
    short, long_ = sorted((x, y), key=len)
    if len(short) >= 4 and (long_.startswith(short + " ") or long_.endswith(" " + short)):   # "jpmorgan chase" / "jpmorgan"
        return True
    return SequenceMatcher(None, x, y).ratio() >= 0.9


def _role_tokens(s: str) -> str:
    s = (s or "").lower()
    s = re.sub(r"\binternship\b", "intern", s)
    s = re.sub(r"[()\[\],/|:]+", " ", s)
    s = ROLE_NOISE.sub(" ", s)
    return " ".join(sorted(set(s.split())))


def role_similarity(a: str | None, b: str | None) -> float:
    x, y = _role_tokens(a or ""), _role_tokens(b or "")
    if not x or not y:
        return 0.0
    xs, ys = set(x.split()), set(y.split())
    jaccard = len(xs & ys) / len(xs | ys)
    return max(jaccard, SequenceMatcher(None, x, y).ratio())


def _pick(rows: list[sqlite3.Row], role: str | None) -> sqlite3.Row | None:
    """No role named: only a single application at that company is a match. A named role must match
    (a different role at the same company is a different application)."""
    if not rows:
        return None
    if not role:
        return rows[0] if len(rows) == 1 else None
    scored = sorted(((role_similarity(role, r["title"]), r) for r in rows), key=lambda x: -x[0])
    best, top = scored[0]
    if best < ROLE_MIN or (len(scored) > 1 and scored[1][0] == best):   # no match, or a tie
        return None
    return top


def find_application(conn: sqlite3.Connection, company: str | None, role: str | None) -> str | None:
    """The user's application this email is about, or None (not found or ambiguous)."""
    if not company:
        return None
    rows = [r for r in conn.execute(
        "SELECT a.id, a.status, j.company, j.title FROM applications a JOIN jobs j ON j.id = a.job_id "
        "WHERE a.status != 'dismissed'") if same_company(company, r["company"])]
    r = _pick(rows, role)
    return r["id"] if r else None


def find_job(conn: sqlite3.Connection, company: str | None, role: str | None) -> str | None:
    """A collected job matching company + role (role required: a company has many jobs)."""
    if not company or not role:
        return None
    rows = [r for r in conn.execute("SELECT id, company, title FROM jobs WHERE source != 'manual' ORDER BY is_open DESC, last_seen DESC")
            if same_company(company, r["company"])]
    scored = sorted(((role_similarity(role, r["title"]), r) for r in rows), key=lambda x: -x[0])
    if not scored or scored[0][0] < ROLE_MIN or (len(scored) > 1 and scored[1][0] == scored[0][0]
                                                 and scored[1][1]["title"].lower() != scored[0][1]["title"].lower()):
        return None
    return scored[0][1]["id"]


def manual_job_id(company: str, role: str | None) -> str:
    key = f"manual|{norm_company(company)}|{_role_tokens(role or '')}"
    return hashlib.md5(key.encode()).hexdigest()
