import json
from contextlib import closing
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import pytest

from collect.models import Job
from collect.store import upsert_jobs
from db.database import connect, init_db
from mail.actions import apply_email, gmail_link, next_status
from mail.check import check_mail
from mail.classify import EmailVerdict
from mail.fetch import EmailMsg, set_start
from mail.gmail import Gmail, GmailAuthError
from mail.match import find_application, role_similarity, same_company

TZ = ZoneInfo("America/Chicago")
NOW = datetime(2026, 11, 9, 9, 0, tzinfo=TZ)


@pytest.fixture
def conn(tmp_path):
    p = tmp_path / "agent.db"
    init_db(p)
    with closing(connect(p)) as c:
        upsert_jobs(c, [Job(source="greenhouse", company="Stripe", title="Data Science Intern, Summer 2027", job_type="intern",
                            direction="DS", url="https://boards.greenhouse.io/stripe/jobs/1", locations=["Chicago, IL"]),
                        Job(source="greenhouse", company="Stripe", title="Data Engineer Intern", job_type="intern",
                            direction="DE", url="https://boards.greenhouse.io/stripe/jobs/2", locations=["Chicago, IL"])],
                    (NOW - timedelta(days=5)).isoformat(timespec="seconds"))
        yield c


def mail(mid, when=NOW):
    return EmailMsg(gmail_id=mid, thread_id="t" + mid, received_at=when.isoformat(timespec="seconds"),
                    sender="Stripe <no-reply@greenhouse.io>", sender_addr="no-reply@greenhouse.io",
                    subject="s", body="b", labels=[])


def verdict(category, company="Stripe", role="Data Science Intern", **kw):
    return EmailVerdict(category=category, company=company, role=role, confidence=0.9,
                        summary_en="en", summary_zh="中", **kw)


def app(conn, app_id):
    return conn.execute("SELECT * FROM applications WHERE id = ?", (app_id,)).fetchone()


# ------------------------------------------------------------ matching

@pytest.mark.parametrize("a,b,same", [
    ("JPMorgan Chase & Co.", "JPMorgan Chase", True), ("Capital One", "Capital One Financial Corporation", True),
    ("Meta", "Meta Platforms, Inc.", True), ("Stripe", "Stripe, Inc.", True), ("Ford", "Oxford Instruments", False),
    ("Apple", "Applied Materials", False), (None, "Stripe", False),
])
def test_same_company(a, b, same):
    assert same_company(a, b) is same


def test_role_similarity():
    assert role_similarity("Data Science Intern", "Data Science Intern, Summer 2027") == 1
    assert role_similarity("Data Science Internship", "Data Science Intern") == 1
    assert role_similarity("Data Science Intern", "Data Engineer Intern") < 0.6


# ------------------------------------------------------------ D42: own applications from confirmation mail

def test_received_creates_an_application_on_the_collected_job(conn):
    out = apply_email(conn, mail("m1"), verdict("received"), NOW, "me@gmail.com")
    a = app(conn, out["application_id"])
    job = conn.execute("SELECT * FROM jobs WHERE id = ?", (a["job_id"],)).fetchone()
    assert job["title"] == "Data Science Intern, Summer 2027" and job["source"] == "greenhouse"
    assert (a["status"], a["last_event_source"], a["submitted_at"]) == ("submitted", "email", mail("m1").received_at)
    assert not out["pending"]
    log = conn.execute("SELECT action, detail FROM action_log").fetchall()
    assert [r["action"] for r in log] == ["application_created"] and json.loads(log[0]["detail"])["gmail_id"] == "m1"
    # a second confirmation for the same job does not make a second application
    again = apply_email(conn, mail("m2"), verdict("received"), NOW, "me@gmail.com")
    assert again["application_id"] == out["application_id"]
    assert conn.execute("SELECT COUNT(*) FROM applications").fetchone()[0] == 1


def test_received_for_an_uncollected_job_makes_a_manual_job(conn):
    out = apply_email(conn, mail("m1"), verdict("received", company="Tiny Startup", role="Analytics Intern"), NOW, "me@gmail.com")
    job = conn.execute("SELECT j.* FROM jobs j JOIN applications a ON a.job_id = j.id WHERE a.id = ?",
                       (out["application_id"],)).fetchone()
    assert (job["source"], job["company"], job["title"], job["job_type"]) == ("manual", "Tiny Startup", "Analytics Intern", "intern")
    assert job["url"] == "https://mail.google.com/mail/u/me@gmail.com/#all/m1"


# ------------------------------------------------------------ status changes

def test_rejection_and_interview_update_the_matched_application(conn):
    a_id = apply_email(conn, mail("m1", NOW - timedelta(days=3)), verdict("received"), NOW)["application_id"]
    out = apply_email(conn, mail("m2", NOW - timedelta(days=1)), verdict("interview", role=None), NOW)   # one app at Stripe
    assert out["status_change"] == ("submitted", "interview") and app(conn, a_id)["status"] == "interview"
    out = apply_email(conn, mail("m3"), verdict("rejection", company="Stripe, Inc."), NOW)
    assert out["status_change"] == ("interview", "rejected")
    a = app(conn, a_id)
    assert (a["status"], a["last_event"], a["last_event_source"]) == ("rejected", "rejection", "email")
    changes = [json.loads(r["detail"]) for r in conn.execute("SELECT detail FROM action_log WHERE action = 'status_change'")]
    assert [(c["from"], c["to"], c["gmail_id"]) for c in changes] == [("submitted", "interview", "m2"), ("interview", "rejected", "m3")]
    row = conn.execute("SELECT category, application_id, summary, classified_by FROM emails WHERE gmail_id = 'm3'").fetchone()
    assert (row["category"], row["application_id"], json.loads(row["summary"]), row["classified_by"]) == \
        ("rejection", a_id, {"zh": "中", "en": "en"}, "model")


@pytest.mark.parametrize("current,category,new", [
    ("submitted", "assessment", "assessment"), ("interview", "assessment", None),     # never backwards
    ("interview", "received", None), ("assessment", "rejection", "rejected"),
    ("rejected", "interview", None), ("offer", "rejection", None), ("dismissed", "interview", None),
    ("ready", "received", "submitted"), ("submitted", "request_info", None),
])
def test_next_status(current, category, new):
    assert next_status(current, category) == new


def test_unmatched_and_failed_emails_wait_for_the_user(conn):
    out = apply_email(conn, mail("m1"), verdict("rejection", company="Nobody Corp"), NOW)
    assert out["pending"] and out["application_id"] is None
    apply_email(conn, mail("m2"), verdict("received"), NOW)
    apply_email(conn, mail("m3"), verdict("received", role="Data Engineer Intern"), NOW)       # a second role: new app
    assert conn.execute("SELECT COUNT(*) FROM applications").fetchone()[0] == 2
    assert apply_email(conn, mail("m4"), verdict("rejection", role=None), NOW)["pending"]       # which one? ask
    assert apply_email(conn, mail("m6"), verdict("rejection", role="Product Manager Intern"), NOW)["pending"]  # neither
    failed = apply_email(conn, mail("m5"), None, NOW)
    assert failed["pending"] and conn.execute("SELECT category FROM emails WHERE gmail_id = 'm5'").fetchone()[0] is None
    assert conn.execute("SELECT COUNT(*) FROM applications WHERE status = 'rejected'").fetchone()[0] == 0


def test_other_kinds_are_stored_only(conn):
    for i, cat in enumerate(["suspicious", "other", "linkedin_accept"]):
        out = apply_email(conn, mail(f"x{i}"), verdict(cat, company=None, role=None), NOW)
        assert not out["pending"] and out["application_id"] is None
    assert conn.execute("SELECT COUNT(*) FROM emails").fetchone()[0] == 3
    assert conn.execute("SELECT COUNT(*) FROM action_log").fetchone()[0] == 0


def test_deadline_is_stored(conn):
    apply_email(conn, mail("m1"), verdict("received"), NOW)
    apply_email(conn, mail("m2"), verdict("assessment", deadline=date(2026, 11, 20)), NOW)
    assert conn.execute("SELECT deadline FROM emails WHERE gmail_id = 'm2'").fetchone()[0] == "2026-11-20"


def test_gmail_link():
    assert gmail_link("18f2a", "me@gmail.com") == "https://mail.google.com/mail/u/me@gmail.com/#all/18f2a"


# ------------------------------------------------------------ the whole check (read-only Gmail)

def fake_gmail(messages, fail=False):
    calls = []

    def handler(request):
        path = request.url.path
        calls.append((request.method, path.rsplit("/users/me", 1)[-1], json.loads(request.content) if request.content else None))
        if fail:
            return httpx.Response(401)
        if path.endswith("/profile"):
            return httpx.Response(200, json={"emailAddress": "me@gmail.com"})
        if path.endswith("/labels") and request.method == "GET":
            return httpx.Response(200, json={"labels": [{"id": "INBOX", "name": "INBOX"}]})
        if path.endswith("/labels"):
            name = json.loads(request.content)["name"]
            return httpx.Response(200, json={"id": "L_" + name, "name": name})
        if path.endswith("/modify"):
            return httpx.Response(200, json={})
        if path.endswith("/messages"):
            return httpx.Response(200, json={"messages": [{"id": m["id"]} for m in messages]})
        return httpx.Response(200, json=next(m for m in messages if m["id"] == path.rsplit("/", 1)[-1]))

    return Gmail(lambda: "t", http=httpx.Client(transport=httpx.MockTransport(handler))), calls


def raw(mid, subject, when, sender="Stripe <no-reply@greenhouse.io>"):
    return {"id": mid, "threadId": "t" + mid, "internalDate": str(int(when.timestamp() * 1000)), "labelIds": ["INBOX"],
            "payload": {"mimeType": "text/plain", "body": {"data": "aGk"},
                        "headers": [{"name": "From", "value": sender}, {"name": "Subject", "value": subject}]}}


class ByCategory:
    def ask(self, task, instructions, data, schema, max_tokens=4000):
        cat = "received" if "Thank you" in data else "rejection"
        return schema.model_validate({"category": cat, "company": "Stripe", "role": "Data Science Intern", "confidence": 0.9})


def test_check_mail_end_to_end(conn):
    set_start(conn, NOW - timedelta(hours=10))
    gm, calls = fake_gmail([raw("a", "Thank you for applying", NOW - timedelta(hours=5)),
                            raw("b", "Update on your application", NOW - timedelta(hours=1)),
                            raw("c", "Update on your application", NOW - timedelta(hours=1),
                                sender="Career Advancement <careers@uchicago.edu>")])
    s = check_mail(conn, gm, ByCategory(), TZ, lambda: NOW)
    assert s["emails"] == 3 and s["received"] == 1 and s["rejection"] == 2 and s["status_changes"] == 1
    assert (s["labelled"], s["archived"], s["school_untouched"]) == (2, 1, 1)
    assert conn.execute("SELECT status FROM applications").fetchone()[0] == "rejected"
    modify = {p.split("/")[2]: body for m, p, body in calls if p.endswith("/modify")}
    assert modify == {"a": {"addLabelIds": ["L_job-agent/已投递"], "removeLabelIds": []},
                      "b": {"addLabelIds": ["L_job-agent/拒信"], "removeLabelIds": ["INBOX"]}}      # "c" is school mail
    created = [body["name"] for m, p, body in calls if m == "POST" and p == "/labels"]
    assert created == ["job-agent", "job-agent/已投递", "job-agent/拒信"]
    logged = [(r["action"], json.loads(r["detail"]).get("gmail_id")) for r in
              conn.execute("SELECT action, detail FROM action_log WHERE action IN ('label', 'archive') ORDER BY id")]
    assert logged == [("label", "a"), ("archive", "b")]
    assert conn.execute("SELECT value FROM settings WHERE key = 'gmail_checked_at'").fetchone()[0] == NOW.isoformat()
    run = conn.execute("SELECT task, ok FROM runs ORDER BY id DESC").fetchone()
    assert tuple(run) == ("email", 1)
    # the next check sees nothing new
    assert check_mail(conn, gm, ByCategory(), TZ, lambda: NOW + timedelta(hours=6))["emails"] == 0


def test_expired_authorization_is_recorded_and_keeps_the_position(conn):
    set_start(conn, NOW - timedelta(hours=10))
    gm, _ = fake_gmail([], fail=True)
    with pytest.raises(GmailAuthError):
        check_mail(conn, gm, ByCategory(), TZ, lambda: NOW)
    state = json.loads(conn.execute("SELECT value FROM settings WHERE key = 'gmail_auth'").fetchone()[0])
    assert state["state"] == "expired"
    assert conn.execute("SELECT value FROM settings WHERE key = 'gmail_checked_at'").fetchone() is None
    assert tuple(conn.execute("SELECT task, ok FROM runs").fetchone()) == ("email", 0)
