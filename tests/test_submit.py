"""apply/submit.py (D69, DESIGN §9.1): approvals, the five checks, filling again from the saved
answers, dry run, a confirmed and an unconfirmed submit. Fake browser, fake adapter, fake filler:
no real site is touched."""
import json
from contextlib import closing
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from apply import submit as SUB
from apply.answers import Plan
from apply.fill import FillReport
from apply.form import Field, Form
from db.database import connect, init_db

TZ = ZoneInfo("America/Chicago")
NOW = datetime(2026, 12, 21, 10, 0, tzinfo=TZ)
URL = "https://job-boards.greenhouse.io/acme/jobs/1"


@pytest.fixture
def conn(tmp_path):
    p = tmp_path / "agent.db"
    init_db(p)
    with closing(connect(p)) as c:
        yield c


def ready_app(conn, tmp_path, app_id="a1", score=80, status="ready", title="AI Engineer Intern", company="Acme Robotics"):
    conn.execute("""INSERT INTO jobs (id, source, ats, company, title, url, direction, job_type, first_seen, last_seen, score, jd_text)
                    VALUES (?, 'greenhouse', 'greenhouse', ?, ?, ?, 'AI_E', 'intern', ?, ?, ?, 'jd')""",
                 ("j" + app_id, company, title, URL, NOW.isoformat(), NOW.isoformat(), score))
    conn.execute("INSERT INTO applications (id, job_id, status) VALUES (?, ?, ?)", (app_id, "j" + app_id, status))
    resume = tmp_path / f"{app_id}_resume.pdf"
    resume.write_bytes(b"%PDF resume " + app_id.encode())
    conn.execute("INSERT INTO documents (application_id, kind, path, created_at) VALUES (?, 'resume', ?, ?)",
                 (app_id, str(resume), NOW.isoformat()))
    for q, kind, ans, src in [("First Name", "text", "Alex", "kb_exact"), ("Resume", "file", "resume", "file"),
                              ("Do you require sponsorship?", "choice", "Yes", "kb_semantic"), ("Pronouns", "text", None, None)]:
        conn.execute("INSERT INTO form_answers (application_id, page, question_text, field_type, answer, source, sensitive) "
                     "VALUES (?, 1, ?, ?, ?, ?, ?)", (app_id, q, kind, ans, src, int("sponsor" in q)))
    conn.execute("INSERT INTO action_log (ts, actor, action, application_id, detail) VALUES (?, 'agent', 'prepared', ?, ?)",
                 (NOW.isoformat(), app_id, json.dumps({"form": URL})))
    conn.commit()
    return resume


def fields():
    return [Field(key="first", label="First Name", kind="text", widget="input", required=True, selector="#f"),
            Field(key="cv", label="Resume", kind="file", widget="file", required=True, selector="#cv"),
            Field(key="sp", label="Do you require sponsorship?", kind="choice", widget="select", required=True,
                  options=["Yes", "No"], selector="#sp"),
            Field(key="pro", label="Pronouns", kind="text", widget="input", selector="#p")]


# ---------------------------------------------------------------- approvals and checks 1-3

def test_hash_follows_answers_and_files(conn, tmp_path):
    resume = ready_app(conn, tmp_path)
    h = SUB.submission_hash(conn, "a1")
    assert h and h == SUB.submission_hash(conn, "a1")
    conn.execute("UPDATE form_answers SET answer = 'Alexander' WHERE question_text = 'First Name'")
    assert SUB.submission_hash(conn, "a1") != h
    h2 = SUB.submission_hash(conn, "a1")
    resume.write_bytes(b"%PDF another resume")
    assert SUB.submission_hash(conn, "a1") != h2


def test_approve_only_ready_and_logged(conn, tmp_path):
    ready_app(conn, tmp_path, "a1")
    ready_app(conn, tmp_path, "a2", status="needs_answer")
    out = SUB.approve(conn, ["a1", "a2", "a1"], NOW)
    assert out == {"approved": ["a1"], "skipped": ["a2"]}
    a = SUB.latest_approval(conn, "a1")
    assert a["channel"] == "dashboard" and a["content_hash"] == SUB.submission_hash(conn, "a1")
    assert conn.execute("SELECT actor FROM action_log WHERE action = 'approved'").fetchone()["actor"] == "user"
    with pytest.raises(ValueError):
        SUB.approve(conn, ["a1"], NOW, channel="model")


def test_gate_checks_in_order(conn, tmp_path):
    ready_app(conn, tmp_path)
    assert SUB.gate(conn, "a1")[0] == "no unused approval from the dashboard"            # 1
    SUB.approve(conn, ["a1"], NOW)
    assert SUB.gate(conn, "a1")[0] is None
    conn.execute("UPDATE form_answers SET answer = 'No' WHERE question_text LIKE 'Do you require%'")
    assert SUB.gate(conn, "a1")[0] == "the application changed after it was approved"    # 2
    assert SUB.approval_state(conn, "a1") == "void" and SUB.queue(conn) == []
    conn.execute("UPDATE form_answers SET answer = 'Yes' WHERE question_text LIKE 'Do you require%'")
    conn.execute("INSERT INTO action_log (ts, actor, action, application_id) VALUES (?, 'agent', 'submit_clicked', 'a1')",
                 (NOW.isoformat(),))
    assert SUB.gate(conn, "a1")[0] == "already submitted"                                # 3


def test_queue_best_score_first(conn, tmp_path):
    ready_app(conn, tmp_path, "low", score=50)
    ready_app(conn, tmp_path, "high", score=90)
    ready_app(conn, tmp_path, "none", score=99)                       # not approved
    SUB.approve(conn, ["low", "high"], NOW)
    assert SUB.queue(conn) == ["high", "low"]


# ---------------------------------------------------------------- check 4 and the saved plan

def test_page_matches():
    job = {"url": URL, "title": "AI Engineer Intern", "company": "Acme Robotics"}
    assert SUB.page_matches(URL, "Acme Robotics — AI Engineer Intern. Apply for this job", job) is None
    assert "not the job's site" in SUB.page_matches("https://evil.example.com/x", "AI Engineer Intern Acme", job)
    assert "title" in SUB.page_matches(URL.replace("/1", "/2"), "Acme Robotics — Senior Accountant", job)
    # the company only in the address (Ashby / Greenhouse board slug) is fine
    assert SUB.page_matches("https://jobs.ashbyhq.com/acme/123", "AI Engineer Intern", job) is None
    assert "company" in SUB.page_matches(URL.replace("acme", "other"), "AI Engineer Intern at Other Co", job)
    # the job's own posting: it is this job, whatever short name or title wording the page uses (Cobot, "SWE Intern")
    assert SUB.page_matches(URL + "/application", "SWE Intern at Cobot", job) is None
    assert "title" in SUB.page_matches("https://job-boards.greenhouse.io/acme/jobs/2", "Cobot", job)
    gh = {"url": "https://boards.greenhouse.io/iconiqhandshake/jobs/8386455", "title": "AI Engineer Intern", "company": "ICONIQ Capital"}
    assert SUB.page_matches("https://job-boards.greenhouse.io/embed/job_app?for=iconiqhandshake&token=8386455",
                            "2027 AI Engineering Intern", gh) is None
    assert SUB.page_matches("https://job-boards.greenhouse.io/embed/job_app?for=iconiqhandshake&token=83864550",
                            "2027 AI Engineering Intern", gh) is not None


def test_saved_plan_maps_answers_and_notices_changes(conn, tmp_path):
    ready_app(conn, tmp_path)
    plan, unmatched, gone = SUB.saved_plan(conn, "a1", Form(ats="greenhouse", url=URL, fields=fields()))
    got = {a.key: (a.status, a.value) for a in plan.answers}
    assert got == {"first": ("ok", "Alex"), "cv": ("ok", "resume"), "sp": ("ok", "Yes"), "pro": ("blank", None)}
    assert unmatched == [] and gone == []
    extra = fields()[:1] + [Field(key="new", label="Salary", kind="text", widget="input", required=True, selector="#s")]
    plan, unmatched, gone = SUB.saved_plan(conn, "a1", Form(ats="greenhouse", url=URL, fields=extra))
    assert [f.label for f in unmatched] == ["Salary"] and "Resume" in gone


# ---------------------------------------------------------------- one submit, end to end with fakes

class _NoCover:
    def count(self):
        return 0


class FakeButton:
    def __init__(self, page):
        self.page = page

    def locator(self, sel):
        return _NoCover()                                  # no Workday cover over this button

    def click(self):
        assert self.page.allowed and self.page.context.request_guard.allowed      # locks off only for this click
        self.page.clicks += 1
        net = self.page.context.network                    # what the site does with the submission request
        if net:
            req = FakeReq()
            self.page.fire("request", req)
            if net == "failed":
                self.page.fire("requestfailed", req)
            elif net != "pending":
                status, body = net
                self.page.fire("response", FakeResp(req, status, body))
        if self.page.confirms:
            self.page.text = "Thank you for applying to Acme Robotics!"


class FakeReq:
    method, url, post_data, failure = "POST", "https://jobs.ashbyhq.com/api/non-user-graphql?op=ApiSubmitSingleApplicationFormAction", "{}", "net::ERR_FAILED"


class FakeResp:
    def __init__(self, req, status, body):
        self.request, self.status, self.body = req, status, body

    def text(self):
        return self.body


class FakePage:
    def reload(self, **kw):
        pass

    def __init__(self, ctx, confirms=True):
        self.context, self.confirms = ctx, confirms
        self.url, self.text = URL, "Acme Robotics AI Engineer Intern application"
        self.allowed, self.clicks, self.closed = False, 0, False
        self.handlers = {}

    def on(self, event, fn):
        self.handlers.setdefault(event, []).append(fn)

    def fire(self, event, arg):
        for fn in self.handlers.get(event, []):
            fn(arg)

    def evaluate(self, js):
        if "__agentSubmitAllowed = true" in js:
            self.allowed = True
        elif "__agentSubmitAllowed = false" in js:
            self.allowed = False

    def inner_text(self, sel, timeout=None):
        return self.text

    def wait_for_timeout(self, ms):
        pass

    def screenshot(self, path, full_page=True):
        Path(path).write_bytes(b"png")

    def close(self):
        self.closed = True


class FakeCtx:
    def __init__(self, confirms=True, network=None):
        self.request_guard = type("G", (), {"allowed": False})()
        self.confirms, self.pages, self.network = confirms, [], network

    def new_page(self):
        p = FakePage(self, self.confirms)
        self.pages.append(p)
        return p


class FakeAdapter:
    def open(self, sp, url, company=None):
        return None

    def read(self, sp, data):
        return Form(ats="greenhouse", url=URL, fields=fields())


@pytest.fixture
def fakes(monkeypatch):
    seen = {}

    def fake_fill(sp, form, plan, files, shot=None, reread=None, planner=None, **kw):
        seen["plan"], seen["files"] = plan, files
        missing = [f.label for f in form.fields if f.required and not plan.get(f.key)]
        if reread is not None and planner is not None:                    # a question that shows up after an answer
            now = reread()
            new = [f for f in now.fields if not form.get(f.key)]
            if new:
                extra = planner(Form(ats=form.ats, url=form.url, fields=new))
                plan = Plan(answers=plan.answers + extra.answers)
                form = Form(ats=form.ats, url=form.url, fields=form.fields + new)
                missing = [f.label for f in form.fields if f.required and not plan.get(f.key)]
        seen["plan"] = plan
        return form, plan, FillReport(missing_required=missing)
    monkeypatch.setattr("apply.adapters.adapter_for", lambda url: FakeAdapter())
    monkeypatch.setattr("apply.fill.fill_form", fake_fill)
    monkeypatch.setattr(SUB, "_submit_button", lambda page: FakeButton(page))
    return seen


def test_refused_without_approval(conn, tmp_path, fakes):
    ready_app(conn, tmp_path)
    ctx = FakeCtx()
    assert SUB.submit_one(conn, "a1", ctx, NOW, dry_run=False)["status"] == "refused"
    assert ctx.pages == []                                             # the browser is not even opened


def test_dry_run_fills_checks_and_stops(conn, tmp_path, fakes):
    resume = ready_app(conn, tmp_path)
    SUB.approve(conn, ["a1"], NOW)
    ctx = FakeCtx()
    r = SUB.submit_one(conn, "a1", ctx, NOW, dry_run=True)
    assert r["status"] == "dry_run" and ctx.pages[0].clicks == 0
    assert fakes["files"] == {"resume": resume}
    assert {a.key: a.value for a in fakes["plan"].answers if a.status == "ok"} == {"first": "Alex", "cv": "resume", "sp": "Yes"}
    assert conn.execute("SELECT status FROM applications").fetchone()["status"] == "ready"
    assert SUB.latest_approval(conn, "a1")["consumed_at"]               # used up: approve again to submit
    assert SUB.queue(conn) == []


def test_submit_confirmed(conn, tmp_path, fakes):
    ready_app(conn, tmp_path)
    SUB.approve(conn, ["a1"], NOW)
    ctx = FakeCtx()
    r = SUB.submit_one(conn, "a1", ctx, NOW, dry_run=False, confirm_wait_ms=3000)
    page = ctx.pages[0]
    assert r["status"] == "submitted" and page.clicks == 1
    assert not page.allowed and not ctx.request_guard.allowed           # locks back on
    app = conn.execute("SELECT status, submitted_at FROM applications").fetchone()
    assert app["status"] == "submitted" and app["submitted_at"]
    acts = [x["action"] for x in conn.execute("SELECT action FROM action_log ORDER BY id")]
    assert acts[-2:] == ["submit_clicked", "submitted"]
    assert SUB.submit_one(conn, "a1", FakeCtx(), NOW, dry_run=False)["status"] == "refused"   # never twice


def test_submit_unconfirmed_goes_to_user(conn, tmp_path, fakes):
    ready_app(conn, tmp_path)
    SUB.approve(conn, ["a1"], NOW)
    r = SUB.submit_one(conn, "a1", FakeCtx(confirms=False, network="pending"), NOW, dry_run=False, confirm_wait_ms=2000)
    assert r["status"] == "unconfirmed"
    app = conn.execute("SELECT status, takeover_reason FROM applications").fetchone()
    assert app["status"] == "needs_takeover" and "no answer or confirmation" in app["takeover_reason"]
    assert SUB._submitted_before(conn, "a1")                           # it may have gone out: never retried by itself


def test_site_accepts_without_thank_you_page(conn, tmp_path, fakes):
    ready_app(conn, tmp_path)
    SUB.approve(conn, ["a1"], NOW)
    ctx = FakeCtx(confirms=False, network=(200, '{"data":{"submitSingleApplicationFormAction":{"applicationFormResult":{}}}}'))
    r = SUB.submit_one(conn, "a1", ctx, NOW, dry_run=False, confirm_wait_ms=10000)
    assert r["status"] == "submitted"
    assert conn.execute("SELECT status FROM applications").fetchone()["status"] == "submitted"


@pytest.mark.parametrize("network,word", [((200, '{"errors":[{"message":"spam"}]}'), "refused"),
                                          ((500, "oops"), "refused"),
                                          ("failed", "did not get through"),
                                          (None, "nothing was sent")])
def test_not_sent_can_be_approved_again(conn, tmp_path, fakes, network, word):
    ready_app(conn, tmp_path)
    SUB.approve(conn, ["a1"], NOW)
    r = SUB.submit_one(conn, "a1", FakeCtx(confirms=False, network=network), NOW, dry_run=False, confirm_wait_ms=10000)
    assert r["status"] == "not_sent" and word in r["reason"]
    assert not SUB._submitted_before(conn, "a1")                       # surely not sent: a new approval may retry
    conn.execute("UPDATE applications SET status = 'ready'")
    SUB.approve(conn, ["a1"], NOW)
    assert SUB.submit_one(conn, "a1", FakeCtx(), NOW, dry_run=False, confirm_wait_ms=3000)["status"] == "submitted"
    SUB.approve(conn, ["a1"], NOW)                                     # not ready any more: cannot be approved again
    assert SUB.gate(conn, "a1")[0] is not None


def test_changed_form_is_not_submitted(conn, tmp_path, fakes, monkeypatch):
    ready_app(conn, tmp_path)
    SUB.approve(conn, ["a1"], NOW)

    class NewQuestion(FakeAdapter):
        def read(self, sp, data):
            return Form(ats="greenhouse", url=URL, fields=fields() + [
                Field(key="s", label="Salary", kind="text", widget="input", required=True, selector="#s")])
    monkeypatch.setattr("apply.adapters.adapter_for", lambda url: NewQuestion())
    ctx = FakeCtx()
    r = SUB.submit_one(conn, "a1", ctx, NOW, dry_run=False)
    assert r["status"] == "needs_takeover" and "Salary" in r["reason"] and ctx.pages[0].clicks == 0
    assert "Salary" in conn.execute("SELECT takeover_reason FROM applications").fetchone()[0]
    assert SUB.latest_approval(conn, "a1")["consumed_at"] is None       # nothing was sent


def test_wrong_page_is_not_submitted(conn, tmp_path, fakes, monkeypatch):
    ready_app(conn, tmp_path, title="Quantum Accountant")
    SUB.approve(conn, ["a1"], NOW)
    ctx = FakeCtx()
    monkeypatch.setattr(FakePage, "url", URL.replace("/1", "/2"), raising=False)       # redirected to another posting
    orig = FakePage.__init__

    def init(self, *a, **kw):
        orig(self, *a, **kw)
        self.url = URL.replace("/1", "/2")
    monkeypatch.setattr(FakePage, "__init__", init)
    r = SUB.submit_one(conn, "a1", ctx, NOW, dry_run=False)
    assert r["status"] == "needs_takeover" and "title" in r["reason"] and ctx.pages[0].clicks == 0


# ---------------------------------------------------------------- the dashboard page's API

def test_approve_api(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from agent.config import load_config
    from web.app import create_app
    p = tmp_path / "agent.db"
    init_db(p)
    with closing(connect(p)) as c:
        ready_app(c, tmp_path, "a1", score=90)
        ready_app(c, tmp_path, "a2", score=70)
        c.execute("UPDATE jobs SET is_open = 1")
        c.commit()
    kicked = []
    agent = type("A", (), {"kick_prepare": lambda self: kicked.append(1)})()
    client = TestClient(create_app(load_config(), db_path=p, now=lambda: NOW, agent=agent))
    d = client.get("/api/approve").json()
    assert [i["application_id"] for i in d["items"]] == ["a1", "a2"]
    it = d["items"][0]
    assert it["sensitive"] == [{"question": "Do you require sponsorship?", "answer": "Yes", "kb_id": None}]
    assert it["blank"] == 1 and it["approval"] == "none"
    assert client.post("/api/approve", json={"ids": []}).status_code == 400
    r = client.post("/api/approve", json={"ids": ["a2"]}).json()
    assert r == {"approved": ["a2"], "skipped": []} and kicked == [1]
    d = client.get("/api/approve").json()
    assert d["recent"][0]["application_id"] == "a2" and d["recent"][0]["state"] == "queued" and d["recent"][0]["position"] == 1
    assert {i["application_id"]: i["approval"] for i in d["items"]} == {"a1": "none", "a2": "approved"}


def test_question_that_appears_after_an_answer_gets_its_saved_answer(conn, tmp_path, fakes, monkeypatch):
    ready_app(conn, tmp_path)
    conn.execute("INSERT INTO form_answers (application_id, page, question_text, field_type, answer, source, sensitive) "
                 "VALUES ('a1', 1, 'Race', 'choice', 'Asian', 'kb_exact', 1)")
    conn.commit()
    SUB.approve(conn, ["a1"], NOW)

    class Conditional(FakeAdapter):
        reads = 0

        def read(self, sp, data):
            Conditional.reads += 1
            extra = [Field(key="race", label="Race", kind="choice", widget="select", required=True, options=["Asian", "White"],
                           selector="#r")] if Conditional.reads > 1 else []
            return Form(ats="greenhouse", url=URL, fields=fields() + extra)
    monkeypatch.setattr("apply.adapters.adapter_for", lambda url: Conditional())
    r = SUB.submit_one(conn, "a1", FakeCtx(), NOW, dry_run=True)
    assert r["status"] == "dry_run"
    assert {a.key: a.value for a in fakes["plan"].answers}["race"] == "Asian"


def test_saved_answer_with_no_question_stops(conn, tmp_path, fakes):
    ready_app(conn, tmp_path)
    conn.execute("INSERT INTO form_answers (application_id, page, question_text, field_type, answer, source, sensitive) "
                 "VALUES ('a1', 1, 'Years of experience', 'text', '2', 'kb_exact', 0)")
    conn.commit()
    SUB.approve(conn, ["a1"], NOW)
    r = SUB.submit_one(conn, "a1", FakeCtx(), NOW, dry_run=False)
    assert r["status"] == "needs_takeover" and "Years of experience" in r["reason"]


def test_file_never_made_stays_blank(conn, tmp_path, fakes):
    ready_app(conn, tmp_path)
    conn.execute("INSERT INTO form_answers (application_id, page, question_text, field_type, answer, source, sensitive) "
                 "VALUES ('a1', 1, 'Cover Letter', 'file', 'cover_letter', 'file', 0)")
    conn.commit()
    SUB.approve(conn, ["a1"], NOW)

    class WithLetter(FakeAdapter):
        def read(self, sp, data):
            return Form(ats="greenhouse", url=URL, fields=fields() + [
                Field(key="cl", label="Cover Letter", kind="file", widget="file", selector="#cl")])
    import apply.adapters
    apply.adapters.adapter_for = lambda url: WithLetter()            # restored by monkeypatch in the fixture
    r = SUB.submit_one(conn, "a1", FakeCtx(), NOW, dry_run=True)
    assert r["status"] == "dry_run"
    assert next(a for a in fakes["plan"].answers if a.key == "cl").status == "blank"


def test_waits_for_dropdowns_to_load(conn, tmp_path, fakes, monkeypatch):
    """Saved as a choice, read as text while the page loads: read again instead of calling it a changed form."""
    ready_app(conn, tmp_path)
    SUB.approve(conn, ["a1"], NOW)
    reads = {"n": 0}

    def read(self, sp, data):
        reads["n"] += 1
        fs = fields()
        if reads["n"] == 1:
            fs = [Field(key=f.key, label=f.label, kind="text" if f.kind == "choice" else f.kind, widget="input",
                        required=f.required, selector=f.selector) if f.kind == "choice" else f for f in fs]
        return Form(ats="greenhouse", url=URL, fields=fs)
    monkeypatch.setattr(FakeAdapter, "read", read)
    r = SUB.submit_one(conn, "a1", FakeCtx(), NOW, dry_run=False, confirm_wait_ms=3000)
    assert r["status"] == "submitted" and reads["n"] >= 2


def test_only_some_systems_are_submitted_by_themselves(conn, tmp_path):
    ready_app(conn, tmp_path)
    SUB.approve(conn, ["a1"], NOW)
    conn.execute("UPDATE jobs SET ats = 'ashby'")
    assert SUB.queue(conn) == ["a1"] and SUB.queue(conn, {"greenhouse"}) == []      # D71: captcha systems wait
    conn.execute("UPDATE jobs SET ats = 'greenhouse'")
    assert SUB.queue(conn, {"greenhouse"}) == ["a1"]
    cfg = type("C", (), {"preferences": type("P", (), {"application": type("A", (), {"auto_submit_ats": ["greenhouse"]})()})()})()
    assert SUB.auto_ats(cfg) == {"greenhouse"}


# ---------------------------------------------------------------- hand-off: you click submit (D72)

class HandPage(FakePage):
    """The user clicks submit after `after` ticks; or closes the window (after=None, close_at)."""
    def __init__(self, ctx, after=3, close_at=None):
        super().__init__(ctx, confirms=False)
        self.after, self.close_at, self.ticks, self.guard_seen = after, close_at, 0, []

    def bring_to_front(self):
        pass

    def wait_for_timeout(self, ms):
        self.ticks += 1
        self.guard_seen.append((self.allowed, self.context.request_guard.allowed))
        if self.close_at is not None and self.ticks >= self.close_at:
            raise RuntimeError("Target page, context or browser has been closed")
        if self.after is not None and self.ticks >= self.after:
            self.text = "Thank you for applying to Acme Robotics!"


class HandCtx(FakeCtx):
    def __init__(self, **kw):
        super().__init__()
        self.kw = kw

    def new_page(self):
        p = HandPage(self, **self.kw)
        self.pages.append(p)
        return p


@pytest.fixture
def live(monkeypatch):
    monkeypatch.setattr("agent.env.load_env", lambda: type("E", (), {"dry_run": False})())


def test_handoff_fills_then_you_submit(conn, tmp_path, fakes, live):
    ready_app(conn, tmp_path)
    SUB.approve(conn, ["a1"], NOW)
    states = []
    ctx = HandCtx(after=3)
    r = SUB.handoff_one(conn, "a1", ctx, NOW, on_state=states.append)
    page = ctx.pages[0]
    assert r["status"] == "submitted" and states == ["waiting"]
    assert page.clicks == 0                                           # the agent never clicks submit here
    assert page.guard_seen[0] == (True, True)                         # locks off for your click while you have it
    assert not ctx.request_guard.allowed                              # and back on afterwards
    app = conn.execute("SELECT status, last_event_source FROM applications").fetchone()
    assert app["status"] == "submitted" and app["last_event_source"] == "user"
    assert SUB.latest_approval(conn, "a1")["consumed_at"]
    assert SUB.handoff_one(conn, "a1", HandCtx(), NOW)["status"] == "refused"            # never twice


def test_handoff_closed_window_keeps_the_approval(conn, tmp_path, fakes, live):
    ready_app(conn, tmp_path)
    SUB.approve(conn, ["a1"], NOW)
    r = SUB.handoff_one(conn, "a1", HandCtx(after=None, close_at=2), NOW)
    assert r["status"] == "closed"
    assert conn.execute("SELECT status FROM applications").fetchone()["status"] == "ready"
    assert SUB.approval_state(conn, "a1") == "approved"                # open it again later
    cancelled = SUB.handoff_one(conn, "a1", HandCtx(after=None), NOW, cancelled=lambda: True)
    assert cancelled["status"] == "closed"


def test_handoff_needs_an_approval_and_dry_run_off(conn, tmp_path, fakes, monkeypatch):
    ready_app(conn, tmp_path)
    assert SUB.handoff_one(conn, "a1", HandCtx(), NOW)["status"] == "refused"
    SUB.approve(conn, ["a1"], NOW)
    monkeypatch.setattr("agent.env.load_env", lambda: type("E", (), {"dry_run": True})())
    assert SUB.handoff_one(conn, "a1", HandCtx(), NOW)["reason"] == "DRY_RUN is on"


def test_captcha_stopped_ones_become_yours(conn, tmp_path):
    ready_app(conn, tmp_path)
    SUB.approve(conn, ["a1"], NOW)
    conn.execute("UPDATE jobs SET ats = 'greenhouse'")
    SUB._log(conn, NOW, "submit_not_sent", "a1", {"why": "refused"})
    assert SUB.queue(conn, {"greenhouse"}) == [] and SUB.by_hand(conn, {"greenhouse"}) == ["a1"]


class TargetClosedError(Exception):
    pass


def test_window_closed_before_click_keeps_approval(conn, tmp_path, fakes, monkeypatch):
    """D77: closing the agent's window before the click sends nothing, so the application stays approved."""
    ready_app(conn, tmp_path)
    SUB.approve(conn, ["a1"], NOW)

    def closed(page):
        raise TargetClosedError("Page.evaluate: Target page, context or browser has been closed")
    monkeypatch.setattr(SUB, "_submit_button", closed)
    r = SUB.submit_one(conn, "a1", FakeCtx(), NOW, dry_run=False)
    assert r["status"] == "interrupted"
    assert conn.execute("SELECT status FROM applications WHERE id = 'a1'").fetchone()[0] == "ready"
    assert SUB.approval_state(conn, "a1") == "approved"
    acts = [x[0] for x in conn.execute("SELECT action FROM action_log WHERE application_id = 'a1'")]
    assert "submit_interrupted" in acts and "submit_clicked" not in acts


def test_window_closed_after_click_still_goes_to_you(conn, tmp_path, fakes, monkeypatch):
    ready_app(conn, tmp_path)
    SUB.approve(conn, ["a1"], NOW)

    class Boom(FakeButton):
        def click(self):
            raise TargetClosedError("Target page, context or browser has been closed")
    monkeypatch.setattr(SUB, "_submit_button", lambda page: Boom(page))
    r = SUB.submit_one(conn, "a1", FakeCtx(), NOW, dry_run=False)
    assert r["status"] == "needs_takeover"                             # it may have gone out: never retried by itself


def test_submit_run_uses_a_fresh_profile(monkeypatch):
    """D78: every submit round opens a browser with a new, empty profile, not the agent's long-lived one."""
    from apply.browser import PROFILE_DIR
    seen = {}

    def fake_browser(profile_dir, **kw):
        seen["dir"] = profile_dir
        return "ctx"
    monkeypatch.setattr("apply.browser.browser", fake_browser)
    assert SUB.fresh_browser(visible=False) == "ctx"
    assert seen["dir"] != PROFILE_DIR and seen["dir"].exists() and not any(seen["dir"].iterdir())


# ---------------------------------------------------------------- the emailed Greenhouse code (D79)

CAPTCHA_428 = '{"code":"captcha-failed","message":"Oops! We were unable to verify your Captcha response.","security_code_recipient":"x@example.com"}'


class CodeButton(FakeButton):
    """First click: Greenhouse refuses and emails a code. A click after the code is entered goes through."""
    entered = []

    def click(self):
        assert self.page.allowed and self.page.context.request_guard.allowed
        self.page.clicks += 1
        req = FakeReq()
        self.page.fire("request", req)
        if CodeButton.entered:
            self.page.fire("response", FakeResp(req, 200, '{"ok":true}'))
            self.page.text = "Thank you for applying to Acme Robotics!"
        else:
            self.page.fire("response", FakeResp(req, 428, CAPTCHA_428))


def _code_setup(conn, tmp_path, monkeypatch):
    ready_app(conn, tmp_path)
    SUB.approve(conn, ["a1"], NOW)
    CodeButton.entered = []
    monkeypatch.setattr(SUB, "_submit_button", lambda page: CodeButton(page))
    monkeypatch.setattr(SUB, "_enter_code", lambda page, code: CodeButton.entered.append(code) or True)


def test_emailed_code_is_read_and_entered(conn, tmp_path, fakes, monkeypatch):
    _code_setup(conn, tmp_path, monkeypatch)
    asked = []
    r = SUB.submit_one(conn, "a1", FakeCtx(confirms=False), NOW, dry_run=False, confirm_wait_ms=10000,
                       code_reader=lambda company, since, wait: asked.append(company) or "K7Q2M9XZ")
    assert r["status"] == "submitted" and asked == ["Acme Robotics"] and CodeButton.entered == ["K7Q2M9XZ"]
    logs = [json.loads(d) for (d,) in conn.execute("SELECT detail FROM action_log WHERE application_id = 'a1'")]
    assert not any("K7Q2M9XZ" in json.dumps(d) for d in logs)                   # the code itself is never logged


def test_no_emailed_code_means_not_sent(conn, tmp_path, fakes, monkeypatch):
    _code_setup(conn, tmp_path, monkeypatch)
    r = SUB.submit_one(conn, "a1", FakeCtx(confirms=False), NOW, dry_run=False, confirm_wait_ms=10000,
                       code_reader=lambda company, since, wait: None)
    assert r["status"] == "not_sent" and CodeButton.entered == []
    assert conn.execute("SELECT status FROM applications WHERE id = 'a1'").fetchone()[0] == "needs_takeover"


def test_extract_code():
    from apply.email_code import asks_for_code, extract_code
    assert extract_code("Copy and paste this security code into the security code field on your application: "
                        "Ab3dE7gH\nThis code expires in 24 hours.") == "Ab3dE7gH"
    assert extract_code("Your code is K7Q2M9XZ") == "K7Q2M9XZ"
    assert extract_code("Thank you for applying to Acme") is None
    assert asks_for_code("HTTP 428 " + CAPTCHA_428) and not asks_for_code("HTTP 428 {\"code\":\"captcha-failed\"}")


def test_find_code_prefers_fresh_greenhouse_mail_naming_the_company():
    import base64
    from datetime import timezone
    from apply.email_code import find_code

    def msg(i, sender, subject, body, when):
        return {"id": i, "threadId": i, "internalDate": str(int(when.timestamp() * 1000)), "labelIds": [],
                "payload": {"mimeType": "text/plain", "headers": [{"name": "From", "value": sender},
                                                                 {"name": "Subject", "value": subject}],
                            "body": {"data": base64.urlsafe_b64encode(body.encode()).decode()}}}
    t0 = NOW.astimezone(timezone.utc)
    box = {"old": msg("old", "no-reply@us.greenhouse-mail.io", "Security code for Acme", "security code: OLD11111", t0.replace(year=2025)),
           "other": msg("other", "no-reply@us.greenhouse-mail.io", "Security code for Globex", "security code: GLB22222", t0),
           "acme": msg("acme", "no-reply@us.greenhouse-mail.io", "Security code for Acme Robotics", "security code: ACM33333", t0),
           "fake": msg("fake", "someone@phish.example", "Security code for Acme Robotics", "security code: BAD44444", t0)}

    class G:
        def list_ids(self, q, max_pages=1):
            return list(box)

        def get(self, i):
            return box[i]
    assert find_code(G(), "Acme Robotics", NOW, timezone.utc, wait=lambda ms: None, wait_s=0) == "ACM33333"


def test_code_request_stops_stay_automatic(conn, tmp_path):
    """D79: a Greenhouse stop that only asked for the emailed code does not make it yours to click."""
    ready_app(conn, tmp_path)
    SUB.approve(conn, ["a1"], NOW)
    conn.execute("UPDATE jobs SET ats = 'greenhouse'")
    SUB._log(conn, NOW, "submit_not_sent", "a1", {"why": "refused", "note": "HTTP 428 " + CAPTCHA_428})
    assert SUB.queue(conn, {"greenhouse"}) == ["a1"] and SUB.by_hand(conn, {"greenhouse"}) == []



# ---------------------------------------------------------------- Workday (phase 6): sign in, every step again, Review

WD_URL = "https://crowe.wd12.myworkdayjobs.com/external_careers/job/Chicago-IL-USA/AI-Engineering-Intern_R-51782"


@pytest.fixture
def workday(conn, tmp_path, monkeypatch, fakes):
    """A Workday job; signing in and the steps are faked; run_steps hands each "step" the saved answers."""
    from apply.adapters import workday as wd
    ready_app(conn, tmp_path, title="AI Engineering Intern", company="Crowe")
    conn.execute("UPDATE jobs SET url = ?, ats = 'workday'", (WD_URL,))
    from kb.store import upsert
    upsert(conn, "fixed", "Email", "a@b.c", NOW)
    conn.commit()
    monkeypatch.setattr("apply.adapters.adapter_for", lambda url: None)
    monkeypatch.setattr("apply.accounts.password_for", lambda site, path=None: "pw")
    seen = {"steps": [], "signed_in": 0, "fields": fields()}
    monkeypatch.setattr(wd, "start", lambda sp, url: None)
    def sign_in(sp, user, pw, have_account=False):
        assert have_account and pw == "pw"
        seen["signed_in"] += 1
        return "signed_in"
    monkeypatch.setattr(wd, "sign_in_or_create", sign_in)
    def run_steps(sp, url, plan_for, fill, shot_prefix="workday", **kw):
        form = Form(ats="workday", url=url, fields=seen["fields"])
        plan = plan_for(form)
        form, plan, rep = fill(form, plan, f"{shot_prefix}-1")
        seen["steps"].append(plan)
        sp.page.url = WD_URL + "/apply/applyManually"
        if rep.missing_required:
            return form.fields, plan.answers, [rep], False, None
        return form.fields, plan.answers, [rep], True, None
    monkeypatch.setattr(wd, "run_steps", run_steps)
    monkeypatch.setattr(wd, "read_step", lambda sp, url: Form(ats="workday", url=url, fields=[f.model_copy() for f in seen["fields"]]))
    return seen


def test_workday_is_signed_in_filled_from_saved_answers_and_submitted(conn, tmp_path, workday):
    SUB.approve(conn, ["a1"], NOW)
    ctx = FakeCtx()
    ctx.new_page = lambda: _wd_page(ctx)
    r = SUB.submit_one(conn, "a1", ctx, NOW, dry_run=False, confirm_wait_ms=3000)
    assert r["status"] == "submitted" and workday["signed_in"] == 1
    got = {a.key: a.value for a in workday["steps"][0].answers if a.status == "ok"}
    assert got == {"first": "Alex", "cv": "resume", "sp": "Yes"}
    assert conn.execute("SELECT status FROM applications").fetchone()["status"] == "submitted"


def test_workday_step_that_changed_is_not_submitted(conn, tmp_path, workday):
    workday["fields"] = fields() + [Field(key="new", label="Desired salary", kind="text", widget="input", required=True, selector="#s")]
    SUB.approve(conn, ["a1"], NOW)
    ctx = FakeCtx()
    ctx.new_page = lambda: _wd_page(ctx)
    r = SUB.submit_one(conn, "a1", ctx, NOW, dry_run=False, confirm_wait_ms=3000)
    assert r["status"] == "needs_takeover" and "Desired salary" in r["reason"] and ctx.pages[0].clicks == 0


def _wd_page(ctx):
    p = FakePage(ctx, ctx.confirms)
    p.url, p.text = WD_URL, "Crowe AI Engineering Intern Review"
    ctx.pages.append(p)
    return p
