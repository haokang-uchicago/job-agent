"""自动申请 in the dashboard and the pause switch (phase 4 step ⑥): the queue's order and circuit
breaker, each state of the job panel, the API, grouped questions. A made-up candidate, a fake form,
filler and browser (see test_prepare.py); nothing opens a real site."""
import json
import threading
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from apply import prepare as P
from apply import status as ST
from apply.answers import plan_answers
from apply.form import Field, Form
from db.database import connect
from kb.store import add_pending, upsert
from web.app import create_app

from test_prepare import CFG, FACTS, NOW, FakeCtx, conn, fakes, job, run  # noqa: F401  (fixtures)


@pytest.fixture(autouse=True)
def no_progress():
    P.PROGRESS.clear()
    yield
    P.PROGRESS.clear()


def app_of(conn, jid):
    return conn.execute("SELECT id FROM applications WHERE job_id = ?", (jid,)).fetchone()["id"]


def db_path(conn) -> Path:
    return Path(conn.execute("PRAGMA database_list").fetchone()["file"])


# ---------------------------------------------------------------- the queue

def test_start_now_goes_first_in_its_own_kind_of_window(conn, monkeypatch):
    job(conn, "a", 90)
    job(conn, "b", 80)
    b = P.start_application(conn, conn.execute("SELECT * FROM jobs WHERE id = 'b'").fetchone(), NOW)
    P.request_now(conn, b, True, NOW)
    conn.commit()
    windows, seen = [], []

    @contextmanager
    def browser(visible=True):
        windows.append(visible)
        yield FakeCtx()

    def fake_prepare(conn_, app_id, ctx, llm, facts, cfg, now, **kw):
        seen.append(conn_.execute("SELECT job_id FROM applications WHERE id = ?", (app_id,)).fetchone()["job_id"])
        conn_.execute("UPDATE applications SET status = 'ready' WHERE id = ?", (app_id,))
        return {"status": "ready"}
    monkeypatch.setattr(P, "prepare", fake_prepare)
    assert [i for _, i in P.queue_order(conn, CFG, NOW)] == [b, "a"]
    P.run_queue(conn, CFG, lambda: NOW, None, FACTS, visible=False, open_browser=browser)
    assert seen == ["b", "a"] and windows == [True, False]                  # watched as asked, then the default
    assert P.requests(conn) == {}


def test_breaker_keeps_preparing_off_until_turned_back_on(conn, monkeypatch):
    for jid, score in (("a", 90), ("b", 80), ("c", 70), ("d", 60)):
        job(conn, jid, score)
    seen = []

    def fake_prepare(conn_, app_id, ctx, llm, facts, cfg, now, **kw):
        seen.append(conn_.execute("SELECT job_id FROM applications WHERE id = ?", (app_id,)).fetchone()["job_id"])
        conn_.execute("UPDATE applications SET status = 'needs_takeover' WHERE id = ?", (app_id,))
        return {"status": "needs_takeover", "reason": "x"}
    monkeypatch.setattr(P, "prepare", fake_prepare)
    fb = contextmanager(lambda visible=True: iter([FakeCtx()]))
    P.run_queue(conn, CFG, lambda: NOW, None, FACTS, open_browser=fb)
    assert seen == ["a", "b", "c"] and "in a row" in P.stopped(conn)["reason"]
    assert P.run_queue(conn, CFG, lambda: NOW, None, FACTS, open_browser=fb) == []       # still off at the next check
    c = P.start_application(conn, conn.execute("SELECT * FROM jobs WHERE id = 'c'").fetchone(), NOW)
    conn.execute("UPDATE applications SET status = 'preparing' WHERE id = ?", (c,))
    P.request_now(conn, c, None, NOW)                                     # but "try again" from the dashboard still runs
    assert len(P.run_queue(conn, CFG, lambda: NOW, None, FACTS, open_browser=fb)) == 1 and seen[-1] == "c"
    P.clear_stopped(conn)
    P.run_queue(conn, CFG, lambda: NOW, None, FACTS, open_browser=fb)
    assert seen[-1] == "d"


# ---------------------------------------------------------------- the panel's states

def test_auto_state_through_every_state(conn, tmp_path, fakes):
    job(conn, "a", 90, company="Acme")
    job(conn, "w", 95, url="https://acme.wd5.myworkdayjobs.com/Ext/job/x")
    s = ST.auto_state(conn, CFG, "w", NOW)
    assert s["state"] == "unsupported"
    s = ST.auto_state(conn, CFG, "a", NOW)
    assert s["state"] == "idle" and s["queue"]["position"] == 1 and s["resume"] == "DS"
    app = P.start_application(conn, conn.execute("SELECT * FROM jobs WHERE id = 'a'").fetchone(), NOW)
    assert ST.auto_state(conn, CFG, "a", NOW)["state"] == "queued"
    P.PROGRESS[app] = {"step": "fill", "done": 3, "total": 9}
    s = ST.auto_state(conn, CFG, "a", NOW)
    assert s["state"] == "preparing" and s["progress"]["done"] == 3
    assert ST.auto_tags(conn, CFG, NOW)["a"] == {"state": "preparing"}
    P.PROGRESS.clear()

    run(conn, tmp_path, fakes, app)                                          # one question only the user can answer
    s = ST.auto_state(conn, CFG, "a", NOW, tmp_path / "apps")
    assert s["state"] == "needs_answer" and s["counts"]["ask"] == 1 and s["counts"]["kb_exact"] == 1
    q = s["questions"][0]
    assert q["question"] == "How did you hear about us?" and q["options"] == ["LinkedIn", "Other"]
    assert len(s["screenshots"]) == 1 and s["has_letter"]
    assert ST.auto_tags(conn, CFG, NOW)["a"] == {"state": "needs_answer", "n": 1}

    fakes["heard"] = "kb"
    conn.execute("UPDATE applications SET status = 'preparing' WHERE id = ?", (app,))
    conn.execute("UPDATE kb_pending SET answered_at = 'x'")
    run(conn, tmp_path, fakes, app)
    s = ST.auto_state(conn, CFG, "a", NOW)
    assert s["state"] == "ready" and s["questions"] == [] and s["look"] == []                  # all the user's own words
    assert {x["question"] for x in s["rest"]} == {"First Name", "How did you hear about us?", "Resume/CV"}

    fakes["fail_open"] = True
    run(conn, tmp_path, fakes, app)
    s = ST.auto_state(conn, CFG, "a", NOW)
    assert s["state"] == "needs_takeover" and s["takeover"] == {"code": "form", "detail": "the job is closed"}


def test_look_lists_written_matched_and_page_filled_answers_first(conn, tmp_path, fakes):
    job(conn, "a", 90)
    app = P.start_application(conn, conn.execute("SELECT * FROM jobs WHERE id = 'a'").fetchone(), NOW)
    kb = upsert(conn, "standard", "Highest degree", "Master of Science", NOW)
    for q, ans, src, kid in (("Degree", "Master's Degree", "kb_semantic", kb), ("Why us?", "Because …", "generated", None),
                             ("Cover Letter", "cover_letter", "file", None), ("First Name", "Alex", "kb_exact", 1)):
        conn.execute("INSERT INTO form_answers (application_id, question_text, answer, source, kb_id) VALUES (?, ?, ?, ?, ?)",
                     (app, q, ans, src, kid))
    conn.execute("UPDATE applications SET status = 'ready' WHERE id = ?", (app,))
    P._log(conn, NOW, "prepared", app, {"page_filled": ["Start month: November"]})
    s = ST.auto_state(conn, CFG, "a", NOW)
    assert [(x["question"], x["source"]) for x in s["look"]] == [
        ("Cover Letter", "cover_letter"), ("Start month", "page_filled"), ("Why us?", "generated"), ("Degree", "kb_semantic")]
    assert s["look"][3]["kb_answer"] == "Master of Science"
    assert ST.auto_summary(conn, CFG, NOW)["ready"][0]["look"] == 4


def test_same_question_from_two_applications_is_asked_once(conn):
    for jid, co in (("a", "Acme"), ("b", "Beta")):
        job(conn, jid, 80, company=co)
        P.start_application(conn, conn.execute("SELECT * FROM jobs WHERE id = ?", (jid,)).fetchone(), NOW)
    a, b = app_of(conn, "a"), app_of(conn, "b")
    for app in (a, b):
        add_pending(conn, "What is your desired hourly rate?", NOW, application_id=app)
    add_pending(conn, "Do you know anyone who works at Acme?", NOW, application_id=a, field_type="choice", options='["Yes", "No"]')
    groups = ST.open_questions(conn)
    assert len(groups) == 2
    rate = next(g for g in groups if "hourly" in g["question"])
    assert len(rate["ids"]) == 2 and rate["sensitive"] and rate["one_company"] is None
    knows = next(g for g in groups if "Acme" in g["question"])
    assert knows["company_default"] and knows["options"] == ["Yes", "No"] and knows["one_company"] == "Acme"
    mine = ST.open_questions(conn, b)                                      # one application's view: its own copy
    assert len(mine) == 1 and mine[0]["id"] == rate["ids"][1]


def test_a_saved_multi_choice_answer_picks_every_option(tmp_path):
    from db.database import init_db
    p = tmp_path / "k.db"
    init_db(p)
    with closing(connect(p)) as c:
        upsert(c, "standard", "Languages other than English", "Mandarin; Cantonese", NOW)
        form = Form(ats="greenhouse", url="u", fields=[Field(key="l", label="Languages other than English", kind="multi_choice",
                                                             widget="checkboxes", selector="#l", options=["Cantonese", "French", "Mandarin"])])
        a = plan_answers(form, c, llm=None, job={"company": "Acme"}, facts=FACTS).answers[0]
    assert a.status == "ok" and a.values == ["Mandarin", "Cantonese"] and a.source == "kb_exact"


# ---------------------------------------------------------------- the API

class FakeAgent:
    def __init__(self):
        self.kicks = 0

    def kick_prepare(self):
        self.kicks += 1

    def next_runs(self):
        return [("email@15:00", NOW), ("collect@07:00", datetime(2026, 11, 11, 7, 0, tzinfo=NOW.tzinfo))]


@pytest.fixture
def client(conn, monkeypatch, tmp_path):
    ag = FakeAgent()
    quit_called = threading.Event()
    import web.auto_api as AA
    real = AA.make_router
    monkeypatch.setattr("web.app.make_auto_router", lambda *a, **kw: real(*a, quit_fn=quit_called.set, **kw))
    return TestClient(create_app(CFG, db_path=db_path(conn), now=lambda: NOW, agent=ag,
                                 manual_options={"apps_root": tmp_path / "apps"})), ag, quit_called


def test_pause_resume_and_quit(conn, client):
    c, ag, quit_called = client
    st = c.get("/api/status").json()["agent"]
    assert st == {"scheduler": True, "paused": False, "paused_at": None, "next_collect": "2026-11-11T07:00-06:00", "stopped": None}
    assert c.post("/api/agent/pause").json()["paused_at"] == NOW.isoformat(timespec="seconds")
    assert c.get("/api/status").json()["agent"]["paused"] is True
    r = c.post("/api/agent/resume").json()
    assert r["paused"] is False and r["paused_at"] is None and ag.kicks == 1
    acts = [(x["actor"], x["action"]) for x in conn.execute("SELECT actor, action FROM action_log ORDER BY id")]
    assert acts == [("user", "pause"), ("user", "resume")]
    assert c.post("/api/agent/quit").json() == {"quitting": True}
    assert quit_called.wait(3)
    web_only = TestClient(create_app(CFG, db_path=db_path(conn), now=lambda: NOW))
    assert web_only.post("/api/agent/quit").status_code == 409             # nothing to quit but the page itself
    assert web_only.get("/api/status").json()["agent"]["scheduler"] is False


def test_start_answer_and_see_it_from_the_dashboard(conn, tmp_path, fakes, client):
    c, ag, _ = client
    job(conn, "a", 90, company="Acme")
    job(conn, "w", 95, url="https://acme.wd5.myworkdayjobs.com/Ext/job/x")
    assert c.post("/api/jobs/w/auto/start", json={}).status_code == 400   # Workday: phase 6
    assert c.get("/api/jobs/w/auto").json()["state"] == "unsupported"
    tags = {j["id"]: j for j in c.get("/api/jobs").json()["jobs"]}
    assert tags["a"]["auto"] == {"state": "queued", "n": 1} and tags["w"]["auto_ok"] is False

    r = c.post("/api/jobs/a/auto/start", json={"visible": False}).json()
    app = app_of(conn, "a")
    assert r["state"] == "queued" and r["request"]["visible"] is False and ag.kicks == 1
    run(conn, tmp_path, fakes, app)                                          # the agent fills it: one question for the user
    s = c.get("/api/jobs/a/auto").json()
    assert s["state"] == "needs_answer" and s["agent"]["scheduler"]
    assert c.post("/api/jobs/a/auto/start", json={}).status_code == 409     # answer first
    t = c.get("/api/today").json()["auto"]
    assert t["waiting"] == {"apps": 1, "questions": 1, "companies": ["Acme"]}
    assert c.get(s["screenshots"][0]).content == b"png"
    assert c.get(f"/api/applications/{app}/screenshots/5").status_code == 404

    qid = s["questions"][0]["id"]
    r = c.post(f"/api/applications/{app}/answers", json={"answers": [{"id": qid, "answer": "LinkedIn", "scope": "all"}]}).json()
    assert r == {"resumed": [app], "left": 0} and ag.kicks == 2
    assert conn.execute("SELECT status FROM applications WHERE id = ?", (app,)).fetchone()["status"] == "preparing"
    kb = conn.execute("SELECT category, answer FROM kb_entries WHERE question = 'How did you hear about us?'").fetchone()
    assert tuple(kb) == ("standard", "LinkedIn")

    fakes["heard"] = "kb"
    run(conn, tmp_path, fakes, app)
    assert c.get("/api/jobs/a/auto").json()["state"] == "ready"
    r = c.post("/api/jobs/a/auto/start", json={}).json()                    # fill again
    assert r["state"] == "queued" and ag.kicks == 3
    log = [x["action"] for x in conn.execute("SELECT action FROM action_log WHERE actor = 'user' ORDER BY id")]
    assert log == ["prepare_requested", "kb_answer", "prepare_requested"]


def test_turning_preparing_back_on_after_the_breaker(conn, client):
    c, ag, _ = client
    P._put_setting(conn, P.STOPPED_KEY, {"at": "x", "reason": "3 applications in a row could not be prepared"})
    conn.commit()
    assert c.get("/api/today").json()["auto"]["stopped"]["reason"].startswith("3 applications")
    assert c.post("/api/agent/prepare-on").json()["stopped"] is None and ag.kicks == 1
    assert json.loads(conn.execute("SELECT detail FROM action_log WHERE action = 'prepare_resumed_by_user'").fetchone()["detail"])["was"]
