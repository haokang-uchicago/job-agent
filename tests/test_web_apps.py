import json
from contextlib import closing
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from agent.config import load_config
from collect.models import Job
from collect.store import upsert_jobs
from db.database import connect, init_db
from mail.actions import apply_email
from mail.classify import EmailVerdict
from mail.fetch import EmailMsg
from mail.organize import Organizer
from web.app import create_app

TZ = ZoneInfo("America/Chicago")
CFG = load_config()
NOW = datetime(2026, 11, 9, 10, 0, tzinfo=TZ)


class FakeGmail:
    def __init__(self):
        self.changes = []

    def labels(self):
        return {}

    def create_label(self, name):
        return "L_" + name

    def change_labels(self, mid, add=(), remove=()):
        self.changes.append((mid, list(add), list(remove)))


def mail(mid, when, sender="Stripe <no-reply@greenhouse.io>"):
    return EmailMsg(gmail_id=mid, thread_id="t" + mid, received_at=when.isoformat(timespec="seconds"), sender=sender,
                    sender_addr=sender.split("<")[-1].rstrip(">"), subject="Subject " + mid, body="b", labels=["INBOX"])


def v(category, company="Stripe", role="Data Science Intern", confidence=0.95, **kw):
    return EmailVerdict(category=category, company=company, role=role, confidence=confidence,
                        summary_en=f"{category} en", summary_zh=f"{category} 中", **kw)


@pytest.fixture
def env(tmp_path):
    db = tmp_path / "agent.db"
    init_db(db)
    gm = FakeGmail()
    with closing(connect(db)) as c:
        upsert_jobs(c, [Job(source="greenhouse", company="Stripe", title="Data Science Intern", job_type="intern", direction="DS",
                            url="https://boards.greenhouse.io/stripe/jobs/1", locations=["Chicago, IL"]),
                        Job(source="greenhouse", company="Acme", title="Data Analyst Intern", job_type="intern", direction="DA",
                            url="https://boards.greenhouse.io/acme/jobs/2", locations=["Remote"])],
                    (NOW - timedelta(days=9)).isoformat(timespec="seconds"))
        c.execute("INSERT INTO settings (key, value) VALUES ('gmail_address', 'me@gmail.com')")
        org = Organizer(gm)
        for m, verdict in [(mail("r1", NOW - timedelta(days=5)), v("received")),
                           (mail("a1", NOW - timedelta(days=1)), v("assessment", deadline=date(2026, 11, 12))),
                           (mail("x1", NOW - timedelta(hours=3)), v("rejection", company="Nobody Inc")),
                           (mail("s1", NOW - timedelta(hours=2), "Bad <hr@scam.example>"), v("suspicious", company=None, role=None))]:
            out = apply_email(c, m, verdict, NOW, "me@gmail.com")
            org.apply(c, m, verdict, NOW, out["application_id"])
    client = TestClient(create_app(CFG, db_path=db, now=lambda: NOW, gmail_factory=lambda: gm))
    return client, db, gm


def app_id(client, company="Stripe"):
    return next(a["id"] for a in client.get("/api/apps").json()["active"] if a["company"] == company)


def test_apps_board_and_detail(env):
    client, _, _ = env
    apps = client.get("/api/apps").json()
    assert [a["company"] for a in apps["active"]] == ["Stripe"] and apps["closed"] == []
    a = apps["active"][0]
    assert (a["status"], a["by_email"], a["deadline"], a["summary"]["zh"]) == ("assessment", True, "2026-11-12", "assessment 中")
    assert a["gmail"] == "https://mail.google.com/mail/u/me@gmail.com/#all/a1"
    d = client.get(f"/api/apps/{a['id']}").json()
    assert [e["category"] for e in d["events"]] == ["assessment", "received"] and d["can_undo"]
    assert d["events"][0]["labels"] == ["笔试"] and d["events"][0]["undo"] and not d["events"][1]["undo"]
    assert client.get("/api/apps/nope").status_code == 404


def test_mail_todo(env):
    client, _, _ = env
    t = client.get("/api/mail-todo").json()
    kinds = [i["kind"] for i in t["items"]]
    assert kinds == ["assessment", "suspicious"]
    assert t["items"][0]["company"] == "Stripe" and t["items"][0]["deadline"] == "2026-11-12"
    assert t["pending"] == {"count": 1, "companies": ["Nobody Inc"]}


def test_mark_applied_from_the_job_panel(env):
    client, db, _ = env
    with closing(connect(db)) as c:
        jid = c.execute("SELECT id FROM jobs WHERE company = 'Acme'").fetchone()[0]
    assert client.get(f"/api/jobs/{jid}").json()["application"] is None
    r = client.post(f"/api/jobs/{jid}/applied").json()
    assert r["created"] and client.post(f"/api/jobs/{jid}/applied").json() == {"application_id": r["application_id"], "created": False}
    assert client.get(f"/api/jobs/{jid}").json()["application"]["status"] == "submitted"
    a = next(x for x in client.get("/api/apps").json()["active"] if x["company"] == "Acme")
    assert not a["by_email"]
    with closing(connect(db)) as c:
        assert c.execute("SELECT actor FROM action_log WHERE action = 'applied'").fetchone()[0] == "user"


def test_set_status(env):
    client, db, _ = env
    aid = app_id(client)
    assert client.post(f"/api/apps/{aid}/status", json={"status": "interview"}).json() == {"status": "interview"}
    assert client.post(f"/api/apps/{aid}/status", json={"status": "hacked"}).status_code == 400
    assert client.get(f"/api/apps/{aid}").json()["events"][0] == {"kind": "user", "at": NOW.isoformat(), "action": "status_set", "to": "interview"}


def test_undo_an_email_change_restores_status_and_gmail(env):
    client, db, gm = env
    aid = app_id(client)
    r = client.post(f"/api/apps/{aid}/undo").json()
    assert r == {"status": "submitted", "gmail_undone": 1, "gmail_error": None}
    assert gm.changes[-1] == ("a1", [], ["L_job-agent/笔试"])                   # label taken off
    card = client.get("/api/apps").json()["active"][0]
    assert card["by_email"] and card["last_event"] == "received"              # the confirmation is the latest event again
    assert client.post(f"/api/apps/{aid}/undo").status_code == 409            # the confirmation is not undoable
    pending = client.get("/api/pending").json()["emails"]
    assert {e["gmail_id"] for e in pending} == {"a1", "x1"}                    # back in 待确认 for re-sorting


def test_pending_assign_to_existing_and_new(env):
    client, db, gm = env
    aid = app_id(client)
    p = client.get("/api/pending").json()["emails"]
    assert p[0]["gmail_id"] == "x1" and p[0]["choices"][0]["id"] == aid
    r = client.post("/api/emails/x1/assign", json={"application_id": aid}).json()
    assert r == {"application_id": aid, "status": "rejected"}
    closed = client.get("/api/apps").json()["closed"]
    assert closed[0]["status"] == "rejected" and closed[0]["undo"]             # a sorted email can be undone too
    assert client.get("/api/pending").json()["emails"] == []
    r = client.post(f"/api/apps/{aid}/undo").json()
    assert r["status"] == "assessment"
    # new application from a 待确认 email: company typed by the user
    new = client.post("/api/emails/x1/assign", json={"company": "Nobody", "role": "Analyst Intern"}).json()
    assert new["status"] == "rejected" and new["application_id"] != aid
    assert client.post("/api/emails/x1/assign", json={}).status_code == 200    # uses the email's company
    assert client.post("/api/emails/zz/assign", json={"company": "X"}).status_code == 404


def test_not_a_job_email_undoes_gmail(env):
    client, db, gm = env
    gm.changes.clear()
    assert client.post("/api/emails/x1/not-job").json() == {"gmail_undone": 1, "gmail_error": None}
    assert gm.changes == [("x1", ["INBOX"], ["L_job-agent/拒信"])]             # back to the inbox, label off
    assert client.get("/api/pending").json()["emails"] == []


def test_gmail_failure_does_not_block_the_undo(env, tmp_path):
    client, db, gm = env

    def boom():
        raise RuntimeError("expired")

    c2 = TestClient(create_app(CFG, db_path=db, now=lambda: NOW, gmail_factory=boom))
    r = c2.post(f"/api/apps/{app_id(c2)}/undo").json()
    assert r["status"] == "submitted" and r["gmail_error"] == "RuntimeError"


def test_filled_cards_carry_fill_date_and_approval(env):
    """The Filled column (D76) shows when a ready application was filled and whether it is approved."""
    client, db, _ = env
    with closing(connect(db)) as c:
        job = c.execute("SELECT id FROM jobs WHERE company = 'Acme'").fetchone()["id"]
        c.execute("INSERT INTO applications (id, job_id, status, prepared_at, content_hash, last_event_at) "
                  "VALUES ('r1', ?, 'ready', '2026-11-08T19:00:00-06:00', 'h', '2026-11-08T19:00:00-06:00')", (job,))
        c.commit()
    apps = {a["id"]: a for a in client.get("/api/apps").json()["active"]}
    assert apps["r1"]["prepared_at"] == "2026-11-08T19:00:00-06:00"
    assert apps["r1"]["approval"] == "none"
    assert apps[app_id(client)]["approval"] is None        # only ready applications get an approval state
