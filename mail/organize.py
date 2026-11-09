"""The only changes the agent makes in Gmail (DESIGN §7.3, D45).

- Each job-search category gets a label under `job-agent/`; only rejections are archived
  (INBOX removed: the mail stays in All Mail and under its label). Nothing is deleted, trashed
  or marked read.
- Never touched, whatever the category: mail sent by the school (uchicago.edu and its
  subdomains). Mail that companies send to the user's UChicago address and that is forwarded
  here is organised like any other.
- Only confident verdicts change Gmail; low-confidence and failed ones show on the dashboard
  only. "other" and LinkedIn mail are never changed.
- Every change is written to `action_log` (label id and what was removed) so it can be undone.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime

from mail.classify import EmailVerdict
from mail.fetch import EmailMsg
from mail.gmail import Gmail

PARENT = "job-agent"
LABELS = {
    "received": "job-agent/已投递", "rejection": "job-agent/拒信", "assessment": "job-agent/笔试",
    "interview": "job-agent/面试", "request_info": "job-agent/补材料", "offer": "job-agent/Offer",
    "suspicious": "job-agent/可疑",
}
ARCHIVE = {"rejection"}
SCHOOL_DOMAINS = ("uchicago.edu",)
LABEL_MIN = 0.7          # below this, the dashboard only
ARCHIVE_MIN = 0.85       # a rejection must be this sure to leave the inbox


def from_school(m: EmailMsg) -> bool:
    domain = m.sender_addr.rsplit("@", 1)[-1]
    return any(domain == d or domain.endswith("." + d) for d in SCHOOL_DOMAINS)


def plan(m: EmailMsg, v: EmailVerdict | None) -> tuple[str | None, bool, str]:
    """(label name or None, archive?, reason). Pure: decides, changes nothing."""
    if from_school(m):
        return None, False, "school mail is never changed"
    if v is None:
        return None, False, "no verdict"
    if v.category not in LABELS:
        return None, False, f"{v.category} is not organised"
    if v.confidence < LABEL_MIN:
        return None, False, f"confidence {v.confidence:.2f} below {LABEL_MIN}"
    archive = v.category in ARCHIVE and v.confidence >= ARCHIVE_MIN and "INBOX" in m.labels
    return LABELS[v.category], archive, "ok"


class Organizer:
    def __init__(self, gmail: Gmail):
        self.gmail = gmail
        self._ids: dict[str, str] | None = None

    def label_id(self, name: str) -> str:
        if self._ids is None:
            self._ids = self.gmail.labels()
        for n in (PARENT, name):                         # the parent first, so Gmail shows them nested
            if n not in self._ids:
                self._ids[n] = self.gmail.create_label(n)
        return self._ids[name]

    def apply(self, conn: sqlite3.Connection, m: EmailMsg, v: EmailVerdict | None, now: datetime,
              application_id: str | None = None) -> dict:
        name, archive, reason = plan(m, v)
        if name is None:
            return {"label": None, "archived": False, "reason": reason}
        lid = self.label_id(name)
        remove = ["INBOX"] if archive else []
        self.gmail.change_labels(m.gmail_id, add=[lid], remove=remove)
        ts = now.isoformat(timespec="seconds")
        detail = {"gmail_id": m.gmail_id, "label": name, "label_id": lid, "removed": remove,
                  "category": v.category, "confidence": v.confidence}
        conn.execute("INSERT INTO action_log (ts, actor, action, application_id, detail) VALUES (?, 'agent', ?, ?, ?)",
                     (ts, "archive" if archive else "label", application_id, json.dumps(detail, ensure_ascii=False)))
        conn.commit()
        return {"label": name, "archived": archive, "reason": reason}


def gmail_changes(conn: sqlite3.Connection, gmail_id: str) -> list[sqlite3.Row]:
    """The label / archive changes made on one email that have not been undone."""
    return conn.execute(
        """SELECT id, action, detail FROM action_log a
           WHERE action IN ('label', 'archive') AND json_extract(detail, '$.gmail_id') = ?
             AND NOT EXISTS (SELECT 1 FROM action_log u WHERE u.action = 'gmail_undo'
                             AND json_extract(u.detail, '$.ref') = a.id)
           ORDER BY id""", (gmail_id,)).fetchall()


def undo_gmail(conn: sqlite3.Connection, gmail: Gmail, gmail_id: str, now: datetime, actor: str = "user") -> int:
    """Take off the label and put the email back in the inbox if it was archived. Returns changes undone."""
    n = 0
    for row in gmail_changes(conn, gmail_id):
        d = json.loads(row["detail"])
        gmail.change_labels(gmail_id, add=d.get("removed", []), remove=[d["label_id"]])
        conn.execute("INSERT INTO action_log (ts, actor, action, application_id, detail) VALUES (?, ?, 'gmail_undo', NULL, ?)",
                     (now.isoformat(timespec="seconds"), actor,
                      json.dumps({"ref": row["id"], "gmail_id": gmail_id, "label": d["label"]}, ensure_ascii=False)))
        n += 1
    conn.commit()
    return n
