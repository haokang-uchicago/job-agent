"""Find candidate job-search emails with a Gmail search, incrementally (DESIGN §7.3, D43).

- The Gmail search is the coarse filter: mail from hiring systems and assessment sites, or a
  subject with job-search words, plus LinkedIn "invitation accepted" / "data export ready".
  LinkedIn job alerts are left out (the user reads jobs on the boards, not in alert emails).
  Only these candidates are ever read in full or shown to the model.
- No backlog (D43): the window starts when the user first authorized Gmail
  (settings.gmail_start_at). After that, from the start of the last successful check minus one
  hour; ids already in the `emails` table are skipped. A gap (computer off, authorization
  expired) is simply covered by the next check.
- Bodies are reduced to plain text and cut to BODY_LIMIT characters. Links are never opened.
"""
from __future__ import annotations

import base64
import html
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from email.utils import parseaddr

from mail.gmail import Gmail

BODY_LIMIT = 4000
OVERLAP = timedelta(hours=1)

# hiring systems and assessment / interview tools that send mail to candidates
SENDER_DOMAINS = [
    "greenhouse.io", "greenhouse-mail.io", "lever.co", "hire.lever.co", "ashbyhq.com", "myworkday.com",
    "workday.com", "myworkdayjobs.com", "icims.com", "smartrecruiters.com", "jobvite.com", "taleo.net",
    "successfactors.com", "successfactors.eu", "oraclecloud.com", "eightfold.ai", "avature.net", "workable.com",
    "breezy.hr", "bamboohr.com", "recruitee.com", "jazzhr.com", "paradox.ai", "phenom.com", "gem.com",
    "hackerrank.com", "hackerrankforwork.com", "codesignal.com", "codility.com", "hirevue.com", "karat.io",
    "modernhire.com", "pymetrics.ai", "harver.com", "testgorilla.com", "goodtime.io", "calendly.com",
    "handshake.com", "joinhandshake.com",
]
SUBJECT_TERMS = [
    "application", "applying", "applied", "interview", "assessment", "candidate", "candidacy",
    "\"your interest\"", "\"next steps\"", "offer", "opportunity", "recruiter", "recruiting", "hiring",
    "\"coding challenge\"", "\"online assessment\"", "\"technical screen\"", "position",
]
LINKEDIN = [
    "(from:invitations@linkedin.com subject:accepted)",
    "(from:linkedin.com subject:(data archive OR \"data export\" OR \"download your data\"))",
]
EXCLUDE = [
    "-from:jobalerts-noreply@linkedin.com", "-from:jobs-noreply@linkedin.com", "-from:jobs-listings@linkedin.com",
    "-from:messages-noreply@linkedin.com", "-from:notifications-noreply@linkedin.com",
    "-from:instructure.com",                         # Canvas course notifications ("Assignment Graded: Informational Interview")
    "-in:sent", "-in:drafts", "-in:chats",
]


def search_query(after: datetime) -> str:
    senders = " OR ".join(f"from:{d}" for d in SENDER_DOMAINS)
    subjects = " OR ".join(SUBJECT_TERMS)
    return f"after:{int(after.timestamp())} ({senders} OR subject:({subjects}) OR {' OR '.join(LINKEDIN)}) {' '.join(EXCLUDE)}"


@dataclass
class EmailMsg:
    gmail_id: str
    thread_id: str
    received_at: str            # ISO, in the schedule timezone
    sender: str                 # "Name <addr>" as written
    sender_addr: str
    subject: str
    body: str                   # plain text, at most BODY_LIMIT characters
    labels: list[str]

    def as_text(self) -> str:
        """What the classifier sees."""
        return f"From: {self.sender}\nDate: {self.received_at}\nSubject: {self.subject}\n\n{self.body}"


# ---------------------------------------------------------------- message parsing

def _b64(data: str) -> str:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", errors="replace")


def html_to_text(s: str) -> str:
    s = re.sub(r"(?is)<(script|style|head)\b.*?</\1>", " ", s)
    s = re.sub(r"(?i)<br\s*/?>|</(p|div|tr|li|h\d)>", "\n", s)
    s = re.sub(r"<[^>]+>", " ", s)
    return html.unescape(s)


def _tidy(s: str) -> str:
    s = s.replace("\r", "").replace("‌", "").replace("\xa0", " ")
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n\s*\n\s*", "\n\n", s)
    return s.strip()


def extract_body(payload: dict) -> str:
    """Prefer text/plain; fall back to text/html with the tags stripped."""
    plain, rich = [], []

    def walk(part: dict) -> None:
        mime = part.get("mimeType", "")
        data = (part.get("body") or {}).get("data")
        if data and mime == "text/plain":
            plain.append(_b64(data))
        elif data and mime == "text/html":
            rich.append(_b64(data))
        for p in part.get("parts") or []:
            walk(p)

    walk(payload)
    text = "\n".join(plain) if any(p.strip() for p in plain) else html_to_text("\n".join(rich))
    return _tidy(text)[:BODY_LIMIT]


def parse_message(m: dict, tz) -> EmailMsg:
    headers = {h["name"].lower(): h["value"] for h in (m.get("payload") or {}).get("headers", [])}
    sender = headers.get("from", "")
    received = datetime.fromtimestamp(int(m.get("internalDate", "0")) / 1000, tz)
    return EmailMsg(
        gmail_id=m["id"], thread_id=m.get("threadId", ""), received_at=received.isoformat(timespec="seconds"),
        sender=sender, sender_addr=parseaddr(sender)[1].lower(), subject=headers.get("subject", ""),
        body=extract_body(m.get("payload") or {}), labels=m.get("labelIds", []),
    )


# ---------------------------------------------------------------- incremental window

def _setting(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def _set(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                 (key, value))
    conn.commit()


def set_start(conn: sqlite3.Connection, now: datetime) -> None:
    """D43: mail is read from the first authorization on. Later re-authorizations keep the first time."""
    if not _setting(conn, "gmail_start_at"):
        _set(conn, "gmail_start_at", now.isoformat(timespec="seconds"))


def window_start(conn: sqlite3.Connection) -> datetime | None:
    start = _setting(conn, "gmail_start_at")
    if not start:
        return None
    checked = _setting(conn, "gmail_checked_at")
    s = datetime.fromisoformat(start)
    return max(s, datetime.fromisoformat(checked) - OVERLAP) if checked else s


def mark_checked(conn: sqlite3.Connection, started: datetime) -> None:
    """Call after a check has processed everything it fetched."""
    _set(conn, "gmail_checked_at", started.isoformat(timespec="seconds"))


def fetch_since(gmail: Gmail, after: datetime, tz, skip: set[str] = frozenset()) -> list[EmailMsg]:
    """Candidates received after `after`, oldest first. Read-only."""
    ids = [i for i in gmail.list_ids(search_query(after)) if i not in skip]
    msgs = [parse_message(gmail.get(i), tz) for i in ids]
    keep = [m for m in msgs if datetime.fromisoformat(m.received_at) >= after]   # guard the search's own cutoff
    return sorted(keep, key=lambda m: datetime.fromisoformat(m.received_at))


def fetch_new(conn: sqlite3.Connection, gmail: Gmail, tz) -> list[EmailMsg]:
    """Candidates since the last check that have not been processed yet."""
    after = window_start(conn)
    if after is None:
        return []
    done = {r["gmail_id"] for r in conn.execute("SELECT gmail_id FROM emails")}
    return fetch_since(gmail, after, tz, done)
