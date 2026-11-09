import base64
import json
import re
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest

import mail.gmail as g
from db.database import connect, init_db
from mail.fetch import (BODY_LIMIT, extract_body, fetch_new, mark_checked, parse_message, search_query,
                        set_start, window_start)
from mail.gmail import SCOPES, Gmail, GmailAuthError

TZ = ZoneInfo("America/Chicago")
T0 = datetime(2026, 11, 9, 8, 0, tzinfo=TZ)


def b64(s):
    return base64.urlsafe_b64encode(s.encode()).decode().rstrip("=")


def msg(mid, subject, when, sender="Acme Recruiting <no-reply@greenhouse.io>", plain=None, html=None):
    parts = []
    if plain is not None:
        parts.append({"mimeType": "text/plain", "body": {"data": b64(plain)}})
    if html is not None:
        parts.append({"mimeType": "text/html", "body": {"data": b64(html)}})
    return {"id": mid, "threadId": "t" + mid, "labelIds": ["INBOX"], "internalDate": str(int(when.timestamp() * 1000)),
            "payload": {"mimeType": "multipart/alternative", "parts": parts,
                        "headers": [{"name": "From", "value": sender}, {"name": "Subject", "value": subject}]}}


def fake_gmail(messages):
    seen = {"queries": [], "paths": []}

    def handler(request):
        seen["paths"].append((request.method, request.url.path))
        if request.url.path.endswith("/messages"):
            seen["queries"].append(request.url.params["q"])
            return httpx.Response(200, json={"messages": [{"id": m["id"]} for m in messages]})
        mid = request.url.path.rsplit("/", 1)[-1]
        return httpx.Response(200, json=next(m for m in messages if m["id"] == mid))

    return Gmail(lambda: "token", http=httpx.Client(transport=httpx.MockTransport(handler))), seen


@pytest.fixture
def conn(tmp_path):
    p = tmp_path / "agent.db"
    init_db(p)
    with closing(connect(p)) as c:
        yield c


# ------------------------------------------------------------ hard rule 4

def test_only_read_and_label_scopes():
    assert SCOPES == ["https://www.googleapis.com/auth/gmail.readonly"]                    # D45: read-only
    with pytest.raises(RuntimeError):
        g._check_scopes(["https://www.googleapis.com/auth/gmail.modify"])                 # never requested again
    g._check_scopes(["https://www.googleapis.com/auth/gmail.readonly", "https://www.googleapis.com/auth/gmail.modify"],
                    allow_legacy=True)                                                    # the 2026-11-08 token still loads
    with pytest.raises(RuntimeError):
        g._check_scopes(["https://www.googleapis.com/auth/gmail.send"])
    with pytest.raises(RuntimeError):
        g._check_scopes(["https://mail.google.com/"])
    src = Path(g.__file__).read_text()
    assert not re.search(r"/(send|trash|modify)\b|\.(post|put|patch|delete)\(|batch", src)   # the client only reads
    assert not hasattr(Gmail, "send") and not hasattr(Gmail, "delete")


def test_missing_token_asks_the_user_to_authorize(tmp_path):
    with pytest.raises(GmailAuthError, match="gmail-auth"):
        g.token_provider(tmp_path / "none.json")


def test_rejected_token_is_an_auth_error():
    gm = Gmail(lambda: "old", http=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(401))))
    with pytest.raises(GmailAuthError):
        gm.list_ids("x")


# ------------------------------------------------------------ query and parsing

def test_search_query_shape():
    q = search_query(T0)
    assert q.startswith(f"after:{int(T0.timestamp())} (") and "from:greenhouse.io" in q and "from:myworkday.com" in q
    assert "subject:(application OR" in q and "from:invitations@linkedin.com subject:accepted" in q
    assert "-from:jobalerts-noreply@linkedin.com" in q and "-in:sent" in q and "-from:instructure.com" in q


def test_body_prefers_plain_and_falls_back_to_html():
    m = msg("1", "s", T0, plain="Thanks for applying.\r\n\r\n\r\nBest", html="<p>ignored</p>")
    assert extract_body(m["payload"]) == "Thanks for applying.\n\nBest"
    h = msg("2", "s", T0, html="<html><head><style>p{}</style></head><body><p>We regret&nbsp;to</p><p>inform you</p>"
                               "<a href='https://evil.example/click'>link</a></body></html>")
    body = extract_body(h["payload"])
    assert "We regret to" in body and "inform you" in body and "<" not in body and "evil.example" not in body
    big = msg("3", "s", T0, plain="x" * 10000)
    assert len(extract_body(big["payload"])) == BODY_LIMIT


def test_parse_message_fields():
    e = parse_message(msg("9", "Your application to Acme", T0, sender='"Acme" <Talent@Acme.com>', plain="hi"), TZ)
    assert (e.gmail_id, e.thread_id, e.sender_addr, e.subject) == ("9", "t9", "talent@acme.com", "Your application to Acme")
    assert e.received_at == "2026-11-09T08:00:00-06:00" and "Subject: Your application to Acme" in e.as_text()


# ------------------------------------------------------------ incremental window (D43)

def test_nothing_is_read_before_authorization(conn):
    gm, seen = fake_gmail([msg("1", "Interview", T0, plain="x")])
    assert fetch_new(conn, gm, TZ) == [] and seen["paths"] == []


def test_window_starts_at_first_authorization_then_follows_checks(conn):
    set_start(conn, T0)
    set_start(conn, T0 + timedelta(days=8))                      # re-authorizing later keeps the first time
    assert window_start(conn) == T0
    mark_checked(conn, T0 + timedelta(hours=6))
    assert window_start(conn) == T0 + timedelta(hours=5)         # one hour overlap
    mark_checked(conn, T0 + timedelta(minutes=10))
    assert window_start(conn) == T0                              # never before the start


def test_fetch_new_skips_processed_and_old_and_is_read_only(conn):
    set_start(conn, T0)
    gm, seen = fake_gmail([msg("new", "Interview invitation", T0 + timedelta(hours=2), plain="x"),
                           msg("done", "Update on your application", T0 + timedelta(hours=1), plain="x"),
                           msg("old", "Application received", T0 - timedelta(days=3), plain="x")])
    conn.execute("INSERT INTO emails (gmail_id, processed_at) VALUES ('done', ?)", (T0.isoformat(),))
    conn.commit()
    got = fetch_new(conn, gm, TZ)
    assert [m.gmail_id for m in got] == ["new"]
    assert seen["queries"][0].startswith(f"after:{int(T0.timestamp())} ")
    assert {m for m, _ in seen["paths"]} == {"GET"}              # reading only
