"""D40 fill accuracy test (phase 4 step ⑦): picking unrelated jobs, one run with fakes (nothing goes
into applications / kb_pending), and the report."""
import json
from contextlib import closing
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from agent.config import load_config
from apply import accuracy as acc
from apply.answers import Answer, Plan
from apply.fill import Filled, FillReport
from apply.form import Field, Form
from collect.filters import TitleRules
from collect.sources.boards import Posting
from db.database import connect, init_db
from kb.store import upsert

ROOT = Path(__file__).parent.parent
NOW = datetime(2026, 11, 10, 9, 0, tzinfo=ZoneInfo("America/Chicago"))
CFG = load_config()
RULES = acc.all_direction_rules(CFG)


def post(ats, slug, title, loc="New York, NY", n=0):
    url = {"greenhouse": f"https://boards.greenhouse.io/{slug}/jobs/{100 + n}",
           "lever": f"https://jobs.lever.co/{slug}/{n:08d}-0000-0000-0000-000000000000",
           "ashby": f"https://jobs.ashbyhq.com/{slug}/{n:08d}-0000-0000-0000-000000000000"}[ats]
    return Posting(ats, slug, None, title, url, [loc], None)


def test_function_buckets():
    assert acc.function_of("Senior Account Executive, Enterprise") == "sales"
    assert acc.function_of("Product Designer") == "design"
    assert acc.function_of("Corporate Counsel, Privacy") == "legal"
    assert acc.function_of("Staff Software Engineer") == "engineering"
    assert acc.function_of("Chef") == "other"


def test_candidates_are_outside_every_direction_in_the_us_and_fillable():
    ps = [post("greenhouse", "acme", "Data Scientist Intern", n=1),          # a direction: not unrelated
          post("greenhouse", "acme", "Account Executive", n=2),
          post("greenhouse", "acme", "Recruiter", loc="London, UK", n=3),     # not US
          post("lever", "beta", "Product Designer", n=4),
          Posting("ashby", "gamma", None, "Counsel", "https://gamma.example.com/careers/1", ["Remote"], None)]   # not fillable
    from apply.adapters import adapter_for
    cs = acc.candidates(ps, {("lever", "beta"): "Beta Inc"}, RULES, lambda u: adapter_for(u) is not None)
    assert [(c.company, c.title, c.function) for c in cs] == [("Acme", "Account Executive", "sales"),
                                                              ("Beta Inc", "Product Designer", "design")]


def test_switched_off_directions_count_as_related():
    assert TitleRules.from_config(CFG).classify("Senior Staff Machine Learning Engineer") is None    # ML is off
    assert RULES.classify("Senior Staff Machine Learning Engineer") == "ML"                         # still not "unrelated"
    assert RULES.classify("Account Executive") is None


def _cands(ats, companies, per):
    out = []
    for ci, co in enumerate(companies):
        for j, title in enumerate(["Account Executive", "Product Designer", "Recruiter", "Counsel", "Chef"][:per]):
            out.append(acc.Candidate(ats, co, co.title(), title, f"https://{ats}/{co}/{j}", "NY", acc.function_of(title)))
    return out


def test_pick_spreads_over_companies_and_functions():
    cands = _cands("greenhouse", [f"c{i}" for i in range(10)], 5) + _cands("lever", ["l1", "l2"], 5) + _cands("ashby", ["a1"], 2)
    picks = acc.pick(cands, per_ats=6)
    gh = [c for c in picks if c.ats == "greenhouse"]
    assert len(gh) == 6 and max(sum(c.company == x.company for x in gh) for c in gh) <= 2
    assert len({c.function for c in gh}) >= 4
    lever = [c for c in picks if c.ats == "lever"]
    assert len(lever) == 6                                   # only 2 companies: the per-company cap is raised
    assert len([c for c in picks if c.ats == "ashby"]) == 2  # fewer than asked: all there are
    assert acc.pick(cands, per_ats=6) == picks               # same seed, same pick
    again = acc.pick(cands, per_ats=6, skip={c.url for c in picks})
    assert not {c.url for c in again} & {c.url for c in picks}


def test_no_letter_leaves_the_cover_letter_box_empty():
    plan = Plan(answers=[Answer(key="resume", label="Resume", kind="file", value="resume", source="file"),
                         Answer(key="cl", label="Cover Letter", kind="file", value="cover_letter", source="file")])
    acc.no_letter(plan, {"resume": Path("r.pdf")})
    assert plan.answers[0].status == "ok"
    assert plan.answers[1].status == "blank" and plan.answers[1].note.startswith(acc.LETTER_NOTE)


# ---------------------------------------------------------------- one run with fakes

FORM = Form(ats="greenhouse", url="https://boards.greenhouse.io/acme/jobs/102", fields=[
    Field(key="first_name", label="First Name", kind="text", widget="input", required=True, selector="#f"),
    Field(key="resume", label="Resume/CV", kind="file", widget="file", required=True, selector="#r"),
    Field(key="cl", label="Cover Letter", kind="file", widget="file", required=True, selector="#c"),
    Field(key="auth", label="Are you legally authorized to work in the US?", kind="choice", widget="select", required=True,
          options=["Yes", "No"], selector="#a"),
    Field(key="heard", label="How did you hear about us?", kind="choice", widget="select", required=True,
          options=["LinkedIn", "Other"], selector="#h")])


class FakeAdapter:
    def __init__(self, fail):
        self.fail = fail

    def open(self, sp, url, company=None):
        if self.fail:
            from apply.adapters import FormNotFound
            raise FormNotFound("the job is closed")

    def read(self, sp, data=None):
        return FORM


class FakePage:
    url = FORM.url

    def close(self):
        pass


class FakeCtx:
    def new_page(self):
        return FakePage()


@pytest.fixture
def conn(tmp_path):
    p = tmp_path / "agent.db"
    init_db(p)
    with closing(connect(p)) as c:
        upsert(c, "fixed", "Full name", "Alex Example", NOW)
        c.commit()
        yield c


@pytest.fixture
def fakes(monkeypatch, tmp_path):
    state = {"fail": False}
    import apply.adapters as A
    import apply.answers as ANS
    import apply.fill as FILL
    monkeypatch.setattr(A, "adapter_for", lambda url: FakeAdapter(state["fail"]))

    def plan(form, conn, llm, job, source=None):
        return Plan(answers=[
            Answer(key="first_name", label="First Name", kind="text", value="Alex", source="kb_exact"),
            Answer(key="resume", label="Resume/CV", kind="file", value="resume", source="file"),
            Answer(key="cl", label="Cover Letter", kind="file", value="cover_letter", source="file"),
            Answer(key="auth", label="Are you legally authorized to work in the US?", kind="choice", value="Yes",
                   source="kb_semantic", confidence=0.91, sensitive=True),
            Answer(key="heard", label="How did you hear about us?", kind="choice", status="ask", note="nothing in the knowledge base")])
    monkeypatch.setattr(ANS, "plan_answers", plan)

    def fill(sp, form, plan, files, **kw):
        state["files"], state["plan"] = files, plan
        shot = tmp_path / "shot.png"
        shot.write_bytes(b"png")
        return form, plan, FillReport(
            filled=[Filled(key="first_name", label="First Name", wanted="Alex", got="Alex", ok=True),
                    Filled(key="resume", label="Resume/CV", wanted="resume", got="Alex_Example_Resume.pdf", ok=True),
                    Filled(key="auth", label="Are you legally authorized to work in the US?", wanted="Yes", got="", ok=False)],
            missing_required=["Cover Letter", "How did you hear about us?", "Are you legally authorized to work in the US?"],
            screenshots=[str(shot)], blocked_submits=1,
            blocked_submit_log=["form.submit() https://www.linkedin.com/talentwidgets/apply-with-linkedin"])
    monkeypatch.setattr(FILL, "fill_form", fill)
    return state


def test_run_one_writes_results_and_touches_no_application(conn, tmp_path, fakes):
    resume = tmp_path / "r.pdf"
    resume.write_bytes(b"%PDF resume")
    c = acc.Candidate("greenhouse", "acme", "Acme", "Account Executive", FORM.url, "NY", "sales")
    res = acc.run_one(FakeCtx(), c, tmp_path / "run" / "01_x", resume, conn, None, "the JD")
    assert res["status"] == "filled"
    assert fakes["files"]["resume"].name == "Alex_Example_Resume.pdf" and "cover_letter" not in fakes["files"]
    assert fakes["plan"].get("cl").status == "blank"                           # no letter: left empty, not an error
    s = res["summary"]
    assert (s["questions"], s["answered"], s["ask"], s["blank"]) == (5, 3, 1, 0)
    assert s["letter_required"] and s["read_ok"] == 2 and s["filled"] == 3
    assert s["mismatch"] == ["Are you legally authorized to work in the US?"]
    assert s["stuck"] == ["Are you legally authorized to work in the US?"]   # not the letter, not the question for the user
    folder = tmp_path / "run" / "01_x"
    assert json.loads((folder / "result.json").read_text())["status"] == "filled"
    assert "? * How did you hear about us?" in (folder / "answers.md").read_text()
    for table in ("applications", "form_answers", "kb_pending"):
        assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


def test_could_not_open_and_the_report(conn, tmp_path, fakes):
    resume = tmp_path / "r.pdf"
    resume.write_bytes(b"%PDF resume")
    run = tmp_path / "run"
    a = acc.Candidate("greenhouse", "acme", "Acme", "Account Executive", FORM.url, "NY", "sales")
    b = acc.Candidate("lever", "beta", "Beta", "Recruiter", "https://jobs.lever.co/beta/x", "NY", "people")
    acc.run_one(FakeCtx(), a, acc.job_folder(run, 1, a), resume, conn, None, "")
    fakes["fail"] = True
    r = acc.run_one(FakeCtx(), b, acc.job_folder(run, 2, b), resume, conn, None, "")
    assert r["status"] == "could_not_open" and "closed" in r["reason"]
    page = acc.write_report(run, 2, NOW).read_text()
    assert "已跑 2 个：填完 1 个，表打不开 1 个" in page
    assert "读回来和要填的一致：2/3（67%）" in page
    assert "<span class=tag>敏感</span>" in page and "0.91" in page              # the matched answer to spot-check
    assert "How did you hear about us?" in page and "LinkedIn / Other" in page  # asked, with the form's options
    assert "必填题没填上" in page and "表打不开" in page
    assert "拦下的提交动作 1 次，发往：www.linkedin.com 1 次" in page


def test_picks_round_trip(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    resume = tmp_path / "r.pdf"
    resume.write_bytes(b"%PDF")
    picks = [acc.Candidate("ashby", "g", "G", "Chef", "https://jobs.ashbyhq.com/g/1", "", "other")]
    acc.save_picks(run, picks, resume)
    assert acc.load_picks(run) == picks and (run / "resume.pdf").exists()


# ---------------------------------------------------------------- Workday (phase 6)

class _Resp:
    def __init__(self, code, rows=()):
        self.status_code, self._rows = code, list(rows)

    def json(self):
        return {"jobPostings": self._rows}


class _Client:
    def __init__(self, answers):
        self.answers, self.asked = answers, []

    def post(self, url, json=None, headers=None):
        self.asked.append(url)
        return self.answers[url.split("/")[2]]


def test_workday_postings_skip_a_server_that_does_not_answer_and_stop_when_enough():
    row = {"title": "Payroll Specialist", "externalPath": "/job/Chicago-IL/Payroll_R1", "locationsText": "Chicago, IL"}
    client = _Client({"a.wd1.myworkdayjobs.com": _Resp(303), "b.wd1.myworkdayjobs.com": _Resp(200, [row]),
                      "c.wd12.myworkdayjobs.com": _Resp(200, [row]), "d.wd12.myworkdayjobs.com": _Resp(200, [row])})
    sites = [("a.wd1.myworkdayjobs.com", "A"), ("b.wd1.myworkdayjobs.com", "B"),
             ("c.wd12.myworkdayjobs.com", "C"), ("d.wd12.myworkdayjobs.com", "D")]
    said = []
    got = acc.workday_postings(client, sites, enough=lambda ps: len(ps) >= 1, say=said.append)
    assert [u.split("/")[2] for u in client.asked] == ["a.wd1.myworkdayjobs.com", "c.wd12.myworkdayjobs.com"]
    assert "wd1" in said[0]                                       # b is on the same server as a: not asked
    assert got[0].url == "https://c.wd12.myworkdayjobs.com/C/job/Chicago-IL/Payroll_R1"
    assert got[0].slug == "c.wd12.myworkdayjobs.com/C" and got[0].locations == ["Chicago, IL"]
    names = {("workday", "c.wd12.myworkdayjobs.com/C"): "Cee"}
    from apply.adapters.workday import is_workday
    cands = acc.candidates(got, names, RULES, is_workday)
    assert [(c.company, c.function) for c in cands] == [("Cee", "finance")]


WD_URL = "https://c.wd12.myworkdayjobs.com/C/job/Chicago-IL/Payroll_R1"


def _wd_parts(tmp_path):
    form = Form(ats="workday", url=WD_URL, fields=[
        Field(key="My Information::first", label="First Name", kind="text", widget="input", required=True, selector="#f")])
    plan = Plan(answers=[Answer(key="My Information::first", label="First Name", kind="text", value="Alex", source="rule")])
    shot = tmp_path / "wd.png"
    shot.write_bytes(b"png")
    rep = FillReport(filled=[Filled(key="My Information::first", label="First Name", wanted="Alex", got="Alex", ok=True)],
                     screenshots=[str(shot)])
    return form, plan, rep


def test_a_workday_run_keeps_what_it_filled_when_it_stops_on_a_later_step(conn, tmp_path, monkeypatch):
    import apply.answers as ANS
    import apply.prepare as P
    resume = tmp_path / "r.pdf"
    resume.write_bytes(b"%PDF resume")
    monkeypatch.setattr(ANS, "transcript_path", lambda: None)
    parts = _wd_parts(tmp_path)
    seen = {}

    def stopped(conn, ctx, llm, cfg, now, url, job, files, resume, folder, app_id=None, step=None):
        seen.update(url=url, job=job, files=files, app_id=app_id)
        return P.WorkdayStop("Workday did not accept the My Experience step: Error", None, parts)
    monkeypatch.setattr(P, "fill_workday", stopped)
    run = tmp_path / "run"
    c = acc.Candidate("workday", "c.wd12.myworkdayjobs.com/C", "Cee", "Payroll Specialist", WD_URL, "Chicago, IL", "finance")
    r = acc.run_one(FakeCtx(), c, acc.job_folder(run, 1, c), resume, conn, None, "the JD")
    assert seen["app_id"] is None and seen["job"]["location"] == "Chicago, IL" and "resume" in seen["files"]
    assert r["status"] == "filled" and r["reached_review"] is False and "My Experience" in r["stop_reason"]
    assert r["summary"]["answered"] == 1 and r["summary"]["read_ok"] == 1

    monkeypatch.setattr(P, "fill_workday", lambda *a, **k: (*_wd_parts(tmp_path), True))
    d = acc.Candidate("workday", "d.wd12.myworkdayjobs.com/D", "Dee", "Recruiter", WD_URL.replace("c.", "d."), "", "people")
    r2 = acc.run_one(FakeCtx(), d, acc.job_folder(run, 2, d), resume, conn, None, "")
    assert r2["status"] == "filled" and r2["reached_review"] is True and r2["stop_reason"] is None

    monkeypatch.setattr(P, "fill_workday", lambda *a, **k: P.WorkdayStop("the form could not be opened: no Apply button"))
    e = acc.Candidate("workday", "e.wd12.myworkdayjobs.com/E", "Eee", "Chef", WD_URL.replace("c.", "e."), "", "other")
    r3 = acc.run_one(FakeCtx(), e, acc.job_folder(run, 3, e), resume, conn, None, "")
    assert r3["status"] == "could_not_open"

    page = acc.write_report(run, 3, NOW).read_text()
    assert "没填到最后一页（Review）" in page and "workday 2/3" in page and "固定规则" in page
    for table in ("applications", "form_answers", "kb_pending"):
        assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


def test_a_job_the_site_kept_out_is_tried_again_later(tmp_path):
    f = tmp_path / "01_x"
    f.mkdir()
    assert not acc.done(f)
    (f / "result.json").write_text(json.dumps({"status": "could_not_open", "reason": "the site showed a human check (captcha)"}))
    assert not acc.done(f)                                       # blocked, not a filling result: retried
    (f / "result.json").write_text(json.dumps({"status": "could_not_open", "reason": "the form could not be opened: closed"}))
    assert acc.done(f)


def test_a_workday_posting_without_a_location_is_not_taken_for_the_us():
    from apply.adapters.workday import is_workday
    p = Posting("workday", "e.wd5.myworkdayjobs.com/x", None, "Payroll Specialist",
                "https://e.wd5.myworkdayjobs.com/x/job/GBR---London/Payroll_R1", [], None)
    assert acc.candidates([p], {}, RULES, is_workday) == []
