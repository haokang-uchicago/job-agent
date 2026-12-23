"""The emailed security code Greenhouse asks for when its captcha check fails (D79).

Greenhouse answers a submission with `captcha-failed` plus `security_code_recipient`, emails an 8-character code
to the address on the form (the user's Gmail since 2026-12-22) and shows eight one-character boxes. Here: find
that email in Gmail (read-only: no labels, no links opened) and pull out the code. The code is never logged.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta
from typing import Callable

log = logging.getLogger("job-agent.email_code")

CODE_LEN = 8
WAIT_S = 180                 # how long to look for the email
POLL_S = 10
TOKEN = re.compile(r"(?<![A-Za-z0-9])([A-Za-z0-9]{%d})(?![A-Za-z0-9])" % CODE_LEN)
CODE_WORDS = re.compile(r"security code|verification code|\bcode\b", re.I)


def asks_for_code(note: str) -> bool:
    """The site's answer to the submission says it emailed a code (Greenhouse)."""
    return "captcha-failed" in (note or "") and "security_code_recipient" in (note or "")


def extract_code(text: str) -> str | None:
    """The 8-character code after the first mention of a code. A plain lowercase word ("security") is not a code."""
    m = CODE_WORDS.search(text or "")
    if not m:
        return None
    for t in TOKEN.findall(text[m.start():]):
        if t.islower() and t.isalpha():
            continue
        if t.isalpha() and t[0].isupper() and t[1:].islower():          # "Security", "Greenhou…" style words
            continue
        return t
    return None


def find_code(gmail, company: str, since: datetime, tz, wait: Callable[[int], None],
              wait_s: int = WAIT_S, poll_s: int = POLL_S) -> str | None:
    """Look in Gmail for Greenhouse's code email that arrived after `since`; prefer one naming the company.
    `wait(ms)` pauses (the open page's own wait, never time.sleep while a page is open)."""
    from mail.fetch import parse_message

    cutoff = since - timedelta(seconds=60)
    waited = 0
    while True:
        try:
            ids = gmail.list_ids("newer_than:1d greenhouse code", max_pages=1)
        except Exception as e:                        # Gmail down or token expired: give up, the caller hands it over
            log.warning("could not search Gmail for the code: %s", e)
            return None
        fresh = []
        for i in ids[:10]:
            try:
                m = parse_message(gmail.get(i), tz)
            except Exception:
                continue
            if datetime.fromisoformat(m.received_at) < cutoff or "greenhouse" not in m.sender_addr:
                continue
            code = extract_code(f"{m.subject}\n{m.body}")
            if code:
                named = company.lower() in f"{m.subject}\n{m.body}".lower()
                fresh.append((named, m.received_at, code))
        if fresh:
            fresh.sort(reverse=True)                  # a named one first, then the newest
            return fresh[0][2]
        if waited >= wait_s:
            return None
        wait(poll_s * 1000)
        waited += poll_s
