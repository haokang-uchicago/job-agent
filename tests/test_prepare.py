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
from apply import prepare as P
from apply.answers import Answer, Plan
from apply.fill import FillReport
from apply.form import Field, Form
from collect.store import set_baseline
from db.database import connect, init_db
from kb.store import upsert

ROOT = Path(__file__).parent.parent
FACTS = None                     # kept for the tests that import it: there is no fact sheet (D62)
TZ = ZoneInfo("America/Chicago")
NOW = datetime(2026, 11, 10, 9, 0, tzinfo=TZ)
CFG = load_config()
CFG.preferences.application.auto_prepare_directions = None      # the defaults (D63), whatever preferences.yaml says
CFG.preferences.application.auto_prepare_old_jobs = False
CFG.preferences.application.auto_prepare_min_score = None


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
    job(conn, "d", 90, url="https://acme.wd5.myworkdayjobs.com/Ext/job/x")                 # Workday too (D90)
    job(conn, "e", 80, flag="citizenship_required")
    job(conn, "f", 79, flag="explicitly_no", job_type="new_grad")                          # full-time, no sponsorship (D8)
    job(conn, "g", 78, flag="explicitly_no", job_type="intern")                            # internships stay (D24)
    job(conn, "h", 77, direction=None)
    assert [r["id"] for r in P.eligible_jobs(conn, CFG, NOW)] == ["d", "b", "g", "a"]
    cfg = CFG.model_copy(deep=True)
    cfg.preferences.application.auto_prepare_min_score = 70
    assert [r["id"] for r in P.eligible_jobs(conn, cfg, NOW)] == ["d", "b", "g"]
    cfg.preferences.application.auto_prepare_min_score = None
    cfg.preferences.application.daily_prepare_limit = 2
    P.start_application(conn, conn.execute("SELECT * FROM jobs WHERE id = 'b'").fetchone(), NOW)     # one already today
    assert [r["id"] for r in P.eligible_jobs(conn, cfg, NOW)] == ["d"]


def test_only_some_directions_and_older_jobs_too(conn):
    """D63: auto-prepare only AI E for now, including jobs from before the baseline."""
    job(conn, "new_ds", 90)
    job(conn, "new_ai", 70, direction="AI_E")
    job(conn, "old_ai", 80, direction="AI_E", first_seen=NOW - timedelta(days=3))
    job(conn, "old_ds", 85, first_seen=NOW - timedelta(days=3))
    cfg = CFG.model_copy(deep=True)
    cfg.preferences.application.auto_prepare_directions = ["AI_E"]
    assert [r["id"] for r in P.eligible_jobs(conn, cfg, NOW)] == ["new_ai"]
    cfg.preferences.application.auto_prepare_old_jobs = True
    assert [r["id"] for r in P.eligible_jobs(conn, cfg, NOW)] == ["old_ai", "new_ai"]
    cfg.preferences.application.auto_prepare_directions = None
    assert [r["id"] for r in P.eligible_jobs(conn, cfg, NOW)] == ["new_ds", "old_ds", "old_ai", "new_ai"]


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

    monkeypatch.setattr(A, "adapter_for", lambda url: None if any(x in url for x in ("myworkdayjobs", "icims")) else FakeAdapter(state["fail_open"]))

    def plan(form, conn, llm, job, source=None):
        heard = Answer(key="heard", label="How did you hear about us?", kind="choice", status="ask", source="none") \
            if state["heard"] == "ask" else Answer(key="heard", label="How did you hear about us?", kind="choice", value="LinkedIn",
                                                   source="kb_exact", kb_id=1)
        return Plan(answers=[Answer(key="first_name", label="First Name", kind="text", value="Alex", source="kb_exact", kb_id=1),
                             Answer(key="resume", label="Resume/CV", kind="file", value="resume", source="file"), heard])
    monkeypatch.setattr(ANS, "plan_answers", plan)

    def fill(sp, form, plan, files, **kw):
        if state.get("break", 0) > 0:               # the page breaks this many more times
            state["break"] -= 1
            raise RuntimeError("Target page, context or browser has been closed")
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
    return P.prepare(conn, app_id, FakeCtx(), llm=None, cfg=CFG, now=NOW, apps_root=tmp_path / "apps",
                     write_letter=fakes["letter"])


def test_needs_answer_then_ready_after_the_answer(conn, tmp_path, fakes):
    job(conn, "a", 80, company="Acme")
    app = P.start_application(conn, conn.execute("SELECT * FROM jobs WHERE id = 'a'").fetchone(), NOW)
    r = run(conn, tmp_path, fakes, app)
    assert r["status"] == "needs_answer" and r["ask"] == 1
    assert [w["q"] for w in r["why"] if w["status"] == "ask"] == ["How did you hear about us?"]
    a = conn.execute("SELECT * FROM applications WHERE id = ?", (app,)).fetchone()
    assert a["status"] == "needs_answer" and a["resume_variant"] == "DS" and a["content_hash"] is None
    p = conn.execute("SELECT * FROM kb_pending WHERE application_id = ?", (app,)).fetchone()
    assert p["question_text"] == "How did you hear about us?" and json.loads(p["options"]) == ["LinkedIn", "Other"]
    rows = conn.execute("SELECT question_text, answer FROM form_answers WHERE application_id = ? ORDER BY id", (app,)).fetchall()
    assert [tuple(x) for x in rows] == [("First Name", "Alex"), ("Resume/CV", "resume"), ("How did you hear about us?", None)]
    kinds = sorted(d["kind"] for d in conn.execute("SELECT kind FROM documents WHERE application_id = ?", (app,)))
    assert kinds == ["cover_letter", "resume", "screenshot"]
    assert fakes["files"]["resume"].name == "Alex_Example_Resume_Acme.pdf"                     # named for the recruiter, with the company (D64)
    assert fakes["files"]["cover_letter"].name == "Alex_Example_Cover_Letter_Acme.pdf"
    assert fakes["files"]["resume"].parent.name.startswith("2026-11-10_Acme")                  # in the job's folder itself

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
    assert r["status"] == "skipped" and a["status"] == "dismissed" and "the job is closed" in a["takeover_reason"]   # D70
    fakes["fail_open"], fakes["heard"], fakes["stuck"] = False, "kb", ["Discipline"]
    r = run(conn, tmp_path, fakes, app)
    assert r["status"] == "needs_takeover" and "Discipline" in r["reason"]


def test_a_broken_page_is_tried_three_times_then_skipped(conn, tmp_path, fakes):
    job(conn, "a", 80)
    app = P.start_application(conn, conn.execute("SELECT * FROM jobs WHERE id = 'a'").fetchone(), NOW)
    fakes["heard"], fakes["break"] = "kb", 2                     # breaks twice, the third try works
    assert run(conn, tmp_path, fakes, app)["status"] == "ready"
    job(conn, "b", 70)
    app2 = P.start_application(conn, conn.execute("SELECT * FROM jobs WHERE id = 'b'").fetchone(), NOW)
    fakes["break"] = 3                                           # breaks every time: set aside
    r = run(conn, tmp_path, fakes, app2)
    a = conn.execute("SELECT status, takeover_reason FROM applications WHERE id = ?", (app2,)).fetchone()
    assert r["status"] == "skipped" and a["status"] == "dismissed" and "filling stopped" in a["takeover_reason"]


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

    def fake_prepare(conn_, app_id, ctx, llm, cfg, now, **kw):
        seen.append(conn_.execute("SELECT job_id FROM applications WHERE id = ?", (app_id,)).fetchone()["job_id"])
        return {"status": "needs_takeover", "reason": "x"}
    monkeypatch.setattr(P, "prepare", fake_prepare)
    conn.execute("INSERT INTO jobs (id, source, company, title, url, first_seen, last_seen) VALUES ('z', 'manual', 'Z', 'T', 'u', 'x', 'x')")
    conn.execute("INSERT INTO applications (id, job_id, status, last_event_at) VALUES ('back', 'z', 'preparing', 'x')")
    out = P.run_queue(conn, CFG, lambda: NOW, None, visible=False, open_browser=fake_browser)
    assert seen == ["z", "a", "b"] and len(out) == 3                       # three takeovers in a row: stop
    assert conn.execute("SELECT COUNT(*) FROM action_log WHERE action = 'prepare_paused'").fetchone()[0] == 1
    seen.clear()
    out = P.run_queue(conn, CFG, lambda: NOW, None, visible=False, open_browser=fake_browser, stop=lambda: True)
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


def test_the_resume_is_tailored_once_and_its_changes_make_it_a_look(conn, tmp_path, fakes):
    """D64: tailoring is decided once per job; the tailored file is what is uploaded and what the letter uses."""
    from docs_gen.tailor import Tailored
    job(conn, "a", 80, company="Acme")
    calls = []

    def fake_tailor(llm, jobd, resume, folder, full_name):
        calls.append(jobd["company"])
        out = folder / "Alex_Example_Resume_Acme.pdf"
        out.write_bytes(b"%PDF tailored")
        (folder / "tailor.json").write_text(json.dumps({"tailored": True, "file": out.name}))
        return Tailored(out, None, True, "RAG was low", ["Skills: RAG first"])
    fakes["heard"] = "kb"
    app = P.start_application(conn, conn.execute("SELECT * FROM jobs WHERE id = 'a'").fetchone(), NOW)
    r = P.prepare(conn, app, FakeCtx(), llm=None, cfg=CFG, now=NOW, apps_root=tmp_path / "apps",
                  write_letter=fakes["letter"], tailor=fake_tailor)
    folder = fakes["files"]["resume"].parent
    assert calls == ["Acme"] and (folder / "resume.pdf").read_bytes() == b"%PDF tailored"
    assert fakes["files"]["resume"].read_bytes() == b"%PDF tailored"
    assert r["status"] == "ready" and r["review_level"] == "look"                              # the user looks at the changes
    acts = [x["action"] for x in conn.execute("SELECT action FROM action_log WHERE application_id = ?", (app,))]
    assert "resume_tailored" in acts
    P.prepare(conn, app, FakeCtx(), llm=None, cfg=CFG, now=NOW, apps_root=tmp_path / "apps",
              write_letter=fakes["letter"], tailor=fake_tailor)
    assert calls == ["Acme"]                                                                    # not decided again on a refill


def _full_run(conn, at):
    conn.execute("INSERT INTO runs (task, started_at, finished_at, ok, summary) VALUES ('collect', ?, ?, 1, ?)",
                 (at.isoformat(timespec="seconds"), at.isoformat(timespec="seconds"), json.dumps({"full": True})))
    conn.commit()


def test_jobs_missed_by_the_newest_full_collection_are_skipped(conn):
    """A job the newest full collection did not see has most likely closed (it only counts as closed
    after three such runs): it is not started, and an application waiting in `preparing` waits."""
    job(conn, "seen", 80)
    job(conn, "gone", 90)
    job(conn, "waiting", 70)
    app = P.start_application(conn, conn.execute("SELECT * FROM jobs WHERE id = 'waiting'").fetchone(), NOW)
    conn.execute("UPDATE applications SET status = 'preparing' WHERE id = ?", (app,))
    conn.commit()
    assert [i for _, i in P.queue_order(conn, CFG, NOW)] == [app, "gone", "seen"]      # no full run yet: nothing skipped
    later = NOW + timedelta(hours=2)
    _full_run(conn, later)
    conn.execute("UPDATE jobs SET last_seen = ? WHERE id = 'seen'", (later.isoformat(timespec="seconds"),))
    conn.commit()
    assert [r["id"] for r in P.eligible_jobs(conn, CFG, later)] == ["seen"]
    assert [i for _, i in P.queue_order(conn, CFG, later)] == ["seen"]
    P.request_now(conn, app, None, later)                                             # the user asks: it runs
    assert [i for _, i in P.queue_order(conn, CFG, later)] == [app, "seen"]


def test_a_workday_server_keeping_us_out_makes_its_jobs_wait_not_a_takeover(conn, monkeypatch):
    """D90: a rate limit or human check on a Workday server is not the user's job: that application goes back
    to the queue, the server's other jobs wait a few hours, and the circuit breaker does not count it."""
    job(conn, "w1", 90, url="https://acme.wd5.myworkdayjobs.com/Ext/job/x")
    job(conn, "w2", 85, url="https://other.wd5.myworkdayjobs.com/Ext/job/y")     # same server
    job(conn, "w3", 80, url="https://third.wd1.myworkdayjobs.com/Ext/job/z")     # another server
    job(conn, "g", 70)
    app_id = P.start_application(conn, conn.execute("SELECT * FROM jobs WHERE id = 'w1'").fetchone(), NOW)
    monkeypatch.setattr(P, "fill_workday", lambda *a, **k: P.WorkdayStop(
        "the site showed a human check (captcha) before the form; apply on the site yourself (x)"))
    jobrow = conn.execute("SELECT * FROM jobs WHERE id = 'w1'").fetchone()

    def no_takeover(*a, **k):
        raise AssertionError("not a takeover")
    r = P._fill_workday(conn, app_id, jobrow, {}, None, None, CFG, NOW, None, {}, None, None, no_takeover, None)
    assert r["status"] == "server_busy"
    row = conn.execute("SELECT status, last_event FROM applications WHERE id = ?", (app_id,)).fetchone()
    assert tuple(row) == ("preparing", "waiting_for_server")
    assert P.busy_servers(conn, NOW) == {"wd5"}
    assert [r["id"] for r in P.eligible_jobs(conn, CFG, NOW)] == ["w3", "g"]           # wd5 waits
    assert ("app", app_id) not in P.queue_order(conn, CFG, NOW)
    P.request_now(conn, app_id, None, NOW)                                             # the user asks: it goes
    assert P.queue_order(conn, CFG, NOW)[0] == ("app", app_id)
    later = NOW + timedelta(hours=P.BUSY_HOURS, minutes=1)
    assert P.busy_servers(conn, later) == set()
    assert "w2" in [r["id"] for r in P.eligible_jobs(conn, CFG, later)]
    # a stop after some pages were filled is a real stop: the user takes over
    monkeypatch.setattr(P, "fill_workday", lambda *a, **k: P.WorkdayStop("the site is limiting requests right now", partial=(1, 2, 3)))
    assert P._fill_workday(conn, app_id, jobrow, {}, None, None, CFG, later, None, {}, None, None,
                           lambda reason, shot=None: {"status": "needs_takeover"}, None)["status"] == "needs_takeover"


def test_the_same_posting_under_two_rows_is_filled_once(conn):
    """KLA, 2026-12-26: two rows for one Workday posting (address case differs) make one application, not two."""
    job(conn, "k1", 70, url="https://kla.wd1.myworkdayjobs.com/Search/job/Ann-Arbor-MI/AI-ML_2641701-1")
    job(conn, "k2", 70, url="https://kla.wd1.myworkdayjobs.com/search/job/Ann-Arbor-MI/AI-ML_2641701-1")
    assert len(P.eligible_jobs(conn, CFG, NOW)) == 1
    P.start_application(conn, P.eligible_jobs(conn, CFG, NOW)[0], NOW)
    assert P.eligible_jobs(conn, CFG, NOW) == []
