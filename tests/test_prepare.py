"""The prepare pipeline (phase 4 step ⑤) with a made-up candidate, a fake form, a fake filler and a
fake browser: statuses, what is saved, eligibility, answers coming back. Real filling is tested in
test_fill.py."""
import json
from contextlib import closing, contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from agent.config import load_config
from agent.facts import load_facts
from apply import prepare as P
from apply.answers import Answer, Plan
from apply.fill import FillReport
from apply.form import Field, Form
from collect.store import set_baseline
from db.database import connect, init_db
from kb.store import upsert

ROOT = Path(__file__).parent.parent
FACTS = load_facts(ROOT / "profile" / "facts.example.yaml")
TZ = ZoneInfo("America/Chicago")
NOW = datetime(2026, 11, 10, 9, 0, tzinfo=TZ)
CFG = load_config()


@pytest.fixture
def conn(tmp_path):
    p = tmp_path / "agent.db"
    init_db(p)
    with closing(connect(p)) as c:
        set_baseline(c, NOW - timedelta(days=1))
        upsert(c, "fixed", "Full name", "Alex Example", NOW)
        c.commit()
        yield c


def job(conn, jid, score, url=None, flag="none_stated", job_type="intern", first_seen=NOW, direction="DS", company=None):
    conn.execute("""INSERT INTO jobs (id, source, ats, company, title, url, direction, job_type, first_seen, last_seen, score,
                    sponsorship_flag, jd_text) VALUES (?, 'greenhouse', 'greenhouse', ?, 'Data Science Intern', ?, ?, ?, ?, ?, ?, ?, 'jd')""",
                 (jid, company or f"Co {jid}", url or f"https://boards.greenhouse.io/co{jid}/jobs/{jid}", direction, job_type,
                  first_seen.isoformat(timespec="seconds"), first_seen.isoformat(timespec="seconds"), score, flag))
    conn.commit()


def test_eligible_jobs_best_first_and_filtered(conn):
    job(conn, "a", 61)
    job(conn, "b", 88)
    job(conn, "c", 70, first_seen=NOW - timedelta(days=3))                                   # before the baseline: not new
    job(conn, "d", 90, url="https://acme.wd5.myworkdayjobs.com/Ext/job/x")                 # Workday: phase 6
    job(conn, "e", 80, flag="citizenship_required")
    job(conn, "f", 79, flag="explicitly_no", job_type="new_grad")                          # full-time, no sponsorship (D8)
    job(conn, "g", 78, flag="explicitly_no", job_type="intern")                            # internships stay (D24)
    job(conn, "h", 77, direction=None)
    assert [r["id"] for r in P.eligible_jobs(conn, CFG, NOW)] == ["b", "g", "a"]
    cfg = CFG.model_copy(deep=True)
    cfg.preferences.application.auto_prepare_min_score = 70
    assert [r["id"] for r in P.eligible_jobs(conn, cfg, NOW)] == ["b", "g"]
    cfg.preferences.application.auto_prepare_min_score = None
    cfg.preferences.application.daily_prepare_limit = 2
    P.start_application(conn, conn.execute("SELECT * FROM jobs WHERE id = 'b'").fetchone(), NOW)     # one already today
    assert [r["id"] for r in P.eligible_jobs(conn, cfg, NOW)] == ["g"]


# ---------------------------------------------------------------- one application, with fakes

FORM = Form(ats="greenhouse", url="https://job-boards.greenhouse.io/embed/job_app?for=x&token=1", fields=[
    Field(key="first_name", label="First Name", kind="text", widget="input", required=True, selector="#first_name"),
    Field(key="resume", label="Resume/CV", kind="file", widget="file", required=True, selector="#resume"),
    Field(key="heard", label="How did you hear about us?", kind="choice", widget="select", required=True, options=["LinkedIn", "Other"],
          selector="#heard")])


class FakeAdapter:
    def __init__(self, fail=False):
        self.fail = fail

    def open(self, sp, url, company=None):
        if self.fail:
            from apply.adapters import FormNotFound
            raise FormNotFound("the job is closed")
        return None

    def read(self, sp, data=None):
        return FORM


class FakePage:
    url = FORM.url

    def close(self):
        pass


class FakeCtx:
    def new_page(self):
        return FakePage()


@contextmanager
def fake_browser(visible=True):
    yield FakeCtx()


@pytest.fixture
def fakes(monkeypatch, tmp_path):
    state = {"heard": "ask", "stuck": [], "fail_open": False}
    import apply.adapters as A
    import apply.answers as ANS
    import apply.fill as FILL

    monkeypatch.setattr(A, "adapter_for", lambda url: None if "myworkdayjobs" in url else FakeAdapter(state["fail_open"]))

    def plan(form, conn, llm, job, facts=None):
        heard = Answer(key="heard", label="How did you hear about us?", kind="choice", status="ask", source="none") \
            if state["heard"] == "ask" else Answer(key="heard", label="How did you hear about us?", kind="choice", value="LinkedIn",
                                                   source="kb_exact", kb_id=1)
        return Plan(answers=[Answer(key="first_name", label="First Name", kind="text", value="Alex", source="kb_exact", kb_id=1),
                             Answer(key="resume", label="Resume/CV", kind="file", value="resume", source="file"), heard])
    monkeypatch.setattr(ANS, "plan_answers", plan)

    def fill(sp, form, plan, files, **kw):
        shot = tmp_path / "apps" / "shots" / "01_filled.png"
        shot.parent.mkdir(parents=True, exist_ok=True)
        shot.write_bytes(b"png")
        state["files"] = files
        return form, plan, FillReport(missing_required=list(state["stuck"]), screenshots=[str(shot)])
    monkeypatch.setattr(FILL, "fill_form", fill)

    def letter(conn, job_id, folder):
        (folder / "cover_letter.pdf").write_bytes(b"%PDF letter")
    state["letter"] = letter
    return state


def run(conn, tmp_path, fakes, app_id):
    return P.prepare(conn, app_id, FakeCtx(), llm=None, facts=FACTS, cfg=CFG, now=NOW, apps_root=tmp_path / "apps",
                     write_letter=fakes["letter"])


def test_needs_answer_then_ready_after_the_answer(conn, tmp_path, fakes):
    job(conn, "a", 80, company="Acme")
    app = P.start_application(conn, conn.execute("SELECT * FROM jobs WHERE id = 'a'").fetchone(), NOW)
    r = run(conn, tmp_path, fakes, app)
    assert r["status"] == "needs_answer" and r["ask"] == 1
    a = conn.execute("SELECT * FROM applications WHERE id = ?", (app,)).fetchone()
    assert a["status"] == "needs_answer" and a["resume_variant"] == "DS" and a["content_hash"] is None
    p = conn.execute("SELECT * FROM kb_pending WHERE application_id = ?", (app,)).fetchone()
    assert p["question_text"] == "How did you hear about us?" and json.loads(p["options"]) == ["LinkedIn", "Other"]
    rows = conn.execute("SELECT question_text, answer FROM form_answers WHERE application_id = ? ORDER BY id", (app,)).fetchall()
    assert [tuple(x) for x in rows] == [("First Name", "Alex"), ("Resume/CV", "resume"), ("How did you hear about us?", None)]
    kinds = sorted(d["kind"] for d in conn.execute("SELECT kind FROM documents WHERE application_id = ?", (app,)))
    assert kinds == ["cover_letter", "resume", "screenshot"]
    assert fakes["files"]["resume"].name == "Alex_Example_Resume.pdf"                          # named for the recruiter
    assert fakes["files"]["cover_letter"].name == "Alex_Example_Cover_Letter.pdf"

    # the same question waits on a second application; answering one answers both and resumes both
    job(conn, "b", 70, company="Beta")
    app2 = P.start_application(conn, conn.execute("SELECT * FROM jobs WHERE id = 'b'").fetchone(), NOW)
    run(conn, tmp_path, fakes, app2)
    kb = upsert(conn, "standard", "How did you hear about us?", "LinkedIn", NOW)
    conn.execute("UPDATE kb_pending SET answered_at = 'x', kb_id = ? WHERE id = ?", (kb, p["id"]))
    back = P.answered(conn, p["id"], kb, NOW)
    assert sorted(back) == sorted([app, app2])
    assert {x["status"] for x in conn.execute("SELECT status FROM applications")} == {"preparing"}

    fakes["heard"] = "kb"
    r = run(conn, tmp_path, fakes, app)
    a = conn.execute("SELECT * FROM applications WHERE id = ?", (app,)).fetchone()
    assert r["status"] == "ready" and a["status"] == "ready" and a["review_level"] == "direct"   # all the user's own words; no letter field
    assert len(a["content_hash"]) == 64 and a["prepared_at"]
    actions = [x["action"] for x in conn.execute("SELECT action FROM action_log WHERE application_id = ? ORDER BY id", (app,))]
    assert actions[0] == "prepare_started" and "prepare_resumed" in actions and actions[-1] == "prepared"


def test_company_only_answer_resumes_only_that_company(conn, tmp_path, fakes):
    for jid, co in (("a", "Acme"), ("b", "Beta")):
        job(conn, jid, 80, company=co)
        run(conn, tmp_path, fakes, P.start_application(conn, conn.execute("SELECT * FROM jobs WHERE id = ?", (jid,)).fetchone(), NOW))
    first = conn.execute("SELECT p.id FROM kb_pending p JOIN applications a ON a.id = p.application_id JOIN jobs j ON j.id = a.job_id "
                         "WHERE j.company = 'Acme'").fetchone()["id"]
    conn.execute("UPDATE kb_pending SET answered_at = 'x', kb_id = 1 WHERE id = ?", (first,))
    back = P.answered(conn, first, 1, NOW, scope="company")
    assert len(back) == 1
    assert conn.execute("SELECT COUNT(*) FROM kb_pending WHERE answered_at IS NULL").fetchone()[0] == 1


def test_takeover_when_the_form_cannot_be_opened_or_filled(conn, tmp_path, fakes):
    job(conn, "a", 80)
    app = P.start_application(conn, conn.execute("SELECT * FROM jobs WHERE id = 'a'").fetchone(), NOW)
    fakes["fail_open"] = True
    r = run(conn, tmp_path, fakes, app)
    a = conn.execute("SELECT * FROM applications WHERE id = ?", (app,)).fetchone()
    assert r["status"] == "needs_takeover" and "the job is closed" in a["takeover_reason"]
    fakes["fail_open"], fakes["heard"], fakes["stuck"] = False, "kb", ["Discipline"]
    r = run(conn, tmp_path, fakes, app)
    assert r["status"] == "needs_takeover" and "Discipline" in r["reason"]


def test_content_hash_changes_with_any_answer_or_file(tmp_path):
    f = tmp_path / "r.pdf"
    f.write_bytes(b"one")
    plan = Plan(answers=[Answer(key="a", label="A", kind="text", value="x", source="kb_exact")])
    h = P.content_hash("u", plan, {"resume": f})
    assert h == P.content_hash("u", plan, {"resume": f})
    plan2 = Plan(answers=[Answer(key="a", label="A", kind="text", value="y", source="kb_exact")])
    assert P.content_hash("u", plan2, {"resume": f}) != h
    f.write_bytes(b"two")
    assert P.content_hash("u", plan, {"resume": f}) != h


def test_queue_resumed_first_then_new_and_circuit_breaker(conn, tmp_path, fakes, monkeypatch):
    for jid, score in (("a", 90), ("b", 80), ("c", 70), ("d", 60), ("e", 50)):
        job(conn, jid, score)
    seen = []

    def fake_prepare(conn_, app_id, ctx, llm, facts, cfg, now, **kw):
        seen.append(conn_.execute("SELECT job_id FROM applications WHERE id = ?", (app_id,)).fetchone()["job_id"])
        return {"status": "needs_takeover", "reason": "x"}
    monkeypatch.setattr(P, "prepare", fake_prepare)
    conn.execute("INSERT INTO jobs (id, source, company, title, url, first_seen, last_seen) VALUES ('z', 'manual', 'Z', 'T', 'u', 'x', 'x')")
    conn.execute("INSERT INTO applications (id, job_id, status, last_event_at) VALUES ('back', 'z', 'preparing', 'x')")
    out = P.run_queue(conn, CFG, lambda: NOW, None, FACTS, visible=False, open_browser=fake_browser)
    assert seen == ["z", "a", "b"] and len(out) == 3                       # three takeovers in a row: stop
    assert conn.execute("SELECT COUNT(*) FROM action_log WHERE action = 'prepare_paused'").fetchone()[0] == 1
    seen.clear()
    out = P.run_queue(conn, CFG, lambda: NOW, None, FACTS, visible=False, open_browser=fake_browser, stop=lambda: True)
    assert out == [] and seen == []                                         # paused


def test_i_applied_on_a_prepared_job_marks_it_submitted(conn, tmp_path, fakes):
    from fastapi.testclient import TestClient
    from web.app import create_app
    job(conn, "a", 80)
    app = P.start_application(conn, conn.execute("SELECT * FROM jobs WHERE id = 'a'").fetchone(), NOW)
    run(conn, tmp_path, fakes, app)
    db = Path(conn.execute("PRAGMA database_list").fetchone()["file"])
    c = TestClient(create_app(CFG, db_path=db, now=lambda: NOW))
    r = c.post("/api/jobs/a/applied").json()
    a = conn.execute("SELECT status, submitted_at FROM applications WHERE id = ?", (app,)).fetchone()
    assert r["application_id"] == app and a["status"] == "submitted" and a["submitted_at"]
    assert conn.execute("SELECT COUNT(*) FROM kb_pending WHERE application_id = ? AND answered_at IS NULL", (app,)).fetchone()[0] == 0
