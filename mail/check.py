"""The scheduled mail check (09:00 and 15:00, D3): fetch → classify → update the database →
organise Gmail (labels, archive rejections; never school mail, D45).

A check that cannot finish (authorization expired, network) does not move the read position, so
the next check covers the same time again; emails already stored are skipped. A failed Gmail
change for one email is counted and logged but does not stop the check.
"""
from __future__ import annotations

import logging
import sqlite3
from collections import Counter
from datetime import datetime
from typing import Callable

import httpx

from agent.runs import finish_run, start_run
from mail.actions import apply_email
from mail.classify import classify
from mail.fetch import fetch_new, mark_checked
from mail.gmail import Gmail, GmailAuthError, record_auth_state
from mail.organize import Organizer

log = logging.getLogger("agent")


def _account(conn: sqlite3.Connection, gmail: Gmail) -> str:
    row = conn.execute("SELECT value FROM settings WHERE key = 'gmail_address'").fetchone()
    if row:
        return row["value"]
    addr = gmail.address()
    conn.execute("INSERT INTO settings (key, value) VALUES ('gmail_address', ?) "
                 "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (addr,))
    conn.commit()
    return addr


def check_mail(conn: sqlite3.Connection, gmail: Gmail, llm, tz, now: Callable[[], datetime]) -> dict:
    started = now()
    run_id = start_run(conn, "email", started)
    stats: Counter = Counter()
    organizer = Organizer(gmail)
    try:
        account = _account(conn, gmail)
        msgs = fetch_new(conn, gmail, tz)
        for m in msgs:
            v = classify(m, llm)
            out = apply_email(conn, m, v, now(), account)
            stats[out["category"] or "model_failed"] += 1
            stats["pending"] += out["pending"]
            stats["status_changes"] += bool(out["status_change"])
            try:
                g = organizer.apply(conn, m, v, now(), out["application_id"])
            except httpx.HTTPStatusError as e:
                log.warning("could not change labels on %s: %s", m.gmail_id, e)
                stats["gmail_change_failed"] += 1
                continue
            stats["labelled"] += bool(g["label"])
            stats["archived"] += g["archived"]
            stats["school_untouched"] += g["reason"] == "school mail is never changed"
        mark_checked(conn, started)
        record_auth_state(conn, "ok", started)
    except GmailAuthError as e:
        record_auth_state(conn, "expired", started)
        finish_run(conn, run_id, now(), ok=False, error=str(e)[:500])
        raise
    except Exception as e:
        finish_run(conn, run_id, now(), ok=False, error=repr(e)[:2000])
        raise
    summary = {"emails": len(msgs), **stats}
    finish_run(conn, run_id, now(), ok=True, summary=summary)
    return summary
