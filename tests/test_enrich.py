import json
from contextlib import closing
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest

from collect import enrich as e
from collect.models import Job
from collect.store import upsert_jobs
from db.database import connect, init_db

FIX = Path(__file__).parent / "fixtures" / "enrich"
NOW = datetime(2026, 11, 8, 7, 0, tzinfo=ZoneInfo("America/Chicago"))


def _load(name):
    return json.loads((FIX / name).read_text())


# ------------------------------------------------------------ parsers on real samples

def test_parse_greenhouse_text_and_pay_from_text():
    d = e.parse_greenhouse(_load("greenhouse_job.json"))
    assert d.status == "live" and d.text.startswith("Here at Appian") and "<" not in d.text[:500]
    assert d.pay is None and e.find_pay(d.text) == {"min": 50.0, "max": 50.0, "unit": "hour", "currency": "USD", "src": "text"}
    assert d.posted.startswith("2026-07-23")


def test_parse_greenhouse_structured_pay():
    raw = _load("greenhouse_job.json")
    raw["pay_input_ranges"] = [{"min_cents": 12000000, "max_cents": 15000000, "currency_type": "USD", "title": "Annual salary"}]
    assert e.parse_greenhouse(raw).pay == {"min": 120000.0, "max": 150000.0, "unit": "year", "currency": "USD", "src": "structured"}


def test_parse_lever():
    d = e.parse_lever(_load("lever_job.json"))
    assert d.status == "live" and len(d.text) > 1000
    assert d.pay == {"min": 21, "max": 21, "unit": "hour", "currency": "USD", "src": "structured"}


def test_parse_ashby():
    d = e.parse_ashby_job(_load("ashby_board.json")["jobs"][0])
    assert d.pay["min"] == 138000 and d.pay["unit"] == "year" and len(d.text) > 1000


def test_parse_workday():
    d = e.parse_workday(_load("workday_job.json"))
    assert d.status == "live" and d.posted == "2026-10-26"
    assert e.find_pay(d.text)["min"] == 23.25 and e.find_pay(d.text)["unit"] == "hour"
    raw = _load("workday_job.json")
    raw["jobPostingInfo"]["canApply"] = False
    assert e.parse_workday(raw).status == "closed"


def test_parse_smartrecruiters_flags_no_sponsorship():
    d = e.parse_smartrecruiters(_load("smartrecruiters_job.json"))
    assert e.sponsorship_from_text(d.text) == "explicitly_no"      # "Future sponsorship ... unavailable"


# ------------------------------------------------------------ text rules

@pytest.mark.parametrize("text,expected", [
    ("The base salary range is $120,000 - $150,000 per year.", (120000, 150000, "year")),
    ("Hourly pay: $35 - $45", (35, 45, "hour")),
    ("Compensation $110K–$140K", (110000, 140000, "year")),
    ("Monthly stipend range $8,000 - $9,000 monthly", (8000, 9000, "month")),
    ("You will earn $45/hour.", (45, 45, "hour")),
    ("Signing bonus $10,000 - $20,000 for eligible hires.", None),
    ("We raised $50 - $60 million in funding.", None),
    ("Annual review in May. Each internship has an hourly rate which varies from $23-$43 per hour.", (23, 43, "hour")),
    ("Benefits include a 401k match up to $7,200 per year.", None),
    ("The base salary range is $60,000 to $65,000. This position is paid on an hourly basis.", (60000, 65000, "year")),
])
def test_find_pay(text, expected):
    p = e.find_pay(text)
    assert (p and (p["min"], p["max"], p["unit"])) == expected


@pytest.mark.parametrize("text,flag", [
    ("Applicants must be authorized to work in the US without the need for visa sponsorship now or in the future.", "explicitly_no"),
    ("We are unable to provide visa sponsorship for this role.", "explicitly_no"),
    ("Visa sponsorship is available for this position.", "offers"),
    ("International students are welcome; we support CPT/OPT.", "offers"),
    ("Must be a U.S. citizen and able to obtain a security clearance.", "citizenship_required"),
    ("We sponsor visas for engineers. We will not sponsor visa for interns.", None),   # mixed: unclear
    ("Join our data team in Chicago.", None),
    ("We are not able to sponsor visas for this role.", "explicitly_no"),
    ("Candidates must not require sponsorship now or in the future.", "explicitly_no"),
    ("Sponsorship Available:  No", "explicitly_no"),
    ("Visa sponsorship: Yes, we sponsor visas.", "offers"),
    ("H-1B sponsorship available; OPT/CPT candidates welcome.", "offers"),
    ("Students on CPT, OPT, or STEM OPT usually require future sponsorship.", None),
    ("Perform data cleaning and system optimization.", None),             # "stem opt" inside "system optimization"
    ("A veteran of the U.S. military is entitled to compensation.", None),  # "itar" inside "military"
    ("Subject to ITAR: you must be a U.S. citizen or permanent resident.", "citizenship_required"),
    ("US Citizenship Required:  No", None),
    ("Security Clearance None required.", None),
    ("Ability to obtain a Secret clearance.", "citizenship_required"),
    ("Select all that apply: U.S. citizen; U.S. permanent resident (Green Card holder); asylee", None),
    ("Open to U.S. citizens and lawful permanent residents (Green Card holders) only.", "citizenship_required"),
])
def test_sponsorship_from_text(text, flag):
    assert e.sponsorship_from_text(text) == flag


def test_combine_flag_keeps_strongest_evidence():
    assert e.combine_flag("offers", "explicitly_no") == "explicitly_no"
    assert e.combine_flag("explicitly_no", "offers") == "explicitly_no"
    assert e.combine_flag("none_stated", None) == "none_stated"
    assert e.combine_flag(None, "citizenship_required") == "citizenship_required"


def test_host_limiter_spaces_requests_per_host():
    slept = []
    lim = e.HostLimiter(workday_interval=2.0, default_interval=0.0, sleep=slept.append)
    for _ in range(3):
        lim.wait("acme.wd5.myworkdayjobs.com")
    lim.wait("other.wd1.myworkdayjobs.com")
    assert len(slept) == 2 and slept[1] > slept[0] > 1.5
    lim.wait("another.wd5.myworkdayjobs.com")        # another company on the same server waits its turn too (D88)
    assert len(slept) == 3 and slept[2] > slept[1]


# ------------------------------------------------------------ the whole step

JOBS = {
    "gh_live": "https://boards.greenhouse.io/appian/jobs/8041243",
    "lever_gone": "https://jobs.lever.co/protective/00000000-0000-0000-0000-000000000000",
    "ashby_live": "https://jobs.ashbyhq.com/netic/ffd6af1a-cebb-41f5-ac1d-e695adfd067c",
    "ashby_gone": "https://jobs.ashbyhq.com/netic/11111111-1111-1111-1111-111111111111",
    "wd_live": "https://medline.wd5.myworkdayjobs.com/Medline/job/Northfield-Illinois/Product-Management-Intern---Summer-2027_R2616983",
    "sr_live": "https://jobs.smartrecruiters.com/BoschGroup/744000146524429",
    "page_closed": "https://careers.example.com/jobs/1",
    "page_down": "https://careers.example.com/jobs/2",
}


def _handler(req: httpx.Request) -> httpx.Response:
    u = str(req.url)
    if "boards-api.greenhouse.io/v1/boards/appian/jobs/8041243" in u:
        return httpx.Response(200, content=(FIX / "greenhouse_job.json").read_bytes())
    if "posting-api/job-board/netic" in u:
        return httpx.Response(200, content=(FIX / "ashby_board.json").read_bytes())
    if "/wday/cxs/medline/Medline/job/" in u:
        return httpx.Response(200, content=(FIX / "workday_job.json").read_bytes())
    if "api.smartrecruiters.com/v1/companies/BoschGroup/postings/744000146524429" in u:
        return httpx.Response(200, content=(FIX / "smartrecruiters_job.json").read_bytes())
    if u.endswith("/jobs/1"):
        return httpx.Response(200, text="<html><h1>Sorry, this position has been filled.</h1></html>")
    if u.endswith("/jobs/2"):
        return httpx.Response(503)
    return httpx.Response(404)


@pytest.fixture
def conn(tmp_path):
    db = tmp_path / "agent.db"
    init_db(db)
    with closing(connect(db)) as c:
        jobs = [Job(source="simplify_intern", company=f"Co {k}", title=f"Data Analyst Intern {k}", url=u,
                    job_type="intern", direction="DA") for k, u in JOBS.items()]
        upsert_jobs(c, jobs, NOW.isoformat(timespec="seconds"))
        yield c


def _row(conn, key):
    from collect.urls import job_id
    return conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id(JOBS[key]),)).fetchone()


def _run(conn, cache):
    lim = e.HostLimiter(0, 0, sleep=lambda s: None)
    with httpx.Client(transport=httpx.MockTransport(_handler)) as client:
        return e.enrich_jobs(conn, client, NOW, cache, workday_interval=0, workers=2, limiter=lim)


def test_enrich_updates_jobs_and_closes_dead_postings(conn, tmp_path):
    cache = tmp_path / "jd"
    rep = _run(conn, cache)
    assert rep["checked"] == 8 and rep["live"] == 4 and rep["closed"] == 3 and rep["error"] == 1
    gh = _row(conn, "gh_live")
    assert gh["is_open"] == 1 and gh["jd_text"].startswith("Here at Appian") and (gh["pay_min"], gh["pay_unit"]) == (50.0, "hour")
    assert _row(conn, "ashby_live")["pay_max"] == 160000
    assert _row(conn, "wd_live")["posted_at"] == "2026-10-26"
    assert _row(conn, "sr_live")["sponsorship_flag"] == "explicitly_no"
    for k in ("lever_gone", "ashby_gone", "page_closed"):
        assert _row(conn, k)["is_open"] == 0 and _row(conn, k)["closed_at"].startswith("2026-11-08"), k
    assert set(rep["closed_ids"]) == {_row(conn, k)["id"] for k in ("lever_gone", "ashby_gone", "page_closed")}
    # the 503 page left no record and stays open: it is retried next time
    down = _row(conn, "page_down")
    assert down["is_open"] == 1 and not (cache / f"{down['id']}.json").exists()
    assert json.loads((cache / f"{gh['id']}.json").read_text())["status"] == "live"


def test_enrich_only_checks_unchecked_or_reappeared_jobs(conn, tmp_path):
    cache = tmp_path / "jd"
    _run(conn, cache)
    assert _run(conn, cache)["checked"] == 1                      # only the 503 page again
    # a closed job shows up in a list again: upsert reopens it, enrich checks it again and closes it
    conn.execute("UPDATE jobs SET is_open = 1, closed_at = NULL WHERE id = ?", (_row(conn, "lever_gone")["id"],))
    rep = _run(conn, cache)
    assert rep["checked"] == 2 and _row(conn, "lever_gone")["is_open"] == 0


def test_company_page_with_gh_jid_gets_the_jd_from_greenhouse(tmp_path):
    """The company page is mostly menus (the JD is in an iframe): the Greenhouse API under the board name
    the page and company suggest gives the real JD. A wrong guess (404) never closes the job, and a page
    read the old way (before the API was tried) is checked once more."""
    db = tmp_path / "agent.db"
    init_db(db)
    page = "https://www.acmeblair.com/Careers/job-description?gh_jid=8041243"
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        u = str(req.url)
        seen.append(u)
        if "boards-api.greenhouse.io/v1/boards/acmeblair/jobs/8041243" in u:
            return httpx.Response(200, content=(FIX / "greenhouse_job.json").read_bytes())
        if "acmeblair.com/Careers" in u:
            return httpx.Response(200, text="<html>Skip to Content Contact Us Client Login</html>")
        return httpx.Response(404)

    lim = e.HostLimiter(0, 0, sleep=lambda s: None)
    cache = tmp_path / "jd"
    with closing(connect(db)) as c:
        upsert_jobs(c, [Job(source="simplify_intern", company="Acme Blair", title="AI Intern", url=page,
                            job_type="intern", direction="AI E")], NOW.isoformat(timespec="seconds"))
        from collect.urls import job_id
        jid = job_id(page)
        cache.mkdir()
        (cache / f"{jid}.json").write_text(json.dumps({"status": "unknown", "http": 200}))   # read the old way
        c.execute("UPDATE jobs SET jd_text = 'Skip to Content Contact Us' WHERE id = ?", (jid,))
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            rep = e.enrich_jobs(c, client, NOW, cache, workday_interval=0, workers=1, limiter=lim)
            assert rep["checked"] == 1 and rep["live"] == 1
            row = c.execute("SELECT * FROM jobs WHERE id = ?", (jid,)).fetchone()
            assert row["is_open"] == 1 and row["jd_text"].startswith("Here at Appian")
            assert not any("acmeblair.com/Careers" in u for u in seen)          # the menu page was not needed
            rec = json.loads((cache / f"{jid}.json").read_text())
            assert rec["gh_board"] == "acmeblair" and rec["gh_tried"] == e.GH_TRY
            assert e.enrich_jobs(c, client, NOW, cache, workday_interval=0, workers=1, limiter=lim)["checked"] == 0

        # no board name works: the page is read as before, and the job stays open
        other = "https://careers.nothere.com/job?gh_jid=55"
        upsert_jobs(c, [Job(source="simplify_intern", company="Nothere", title="AI Intern", url=other,
                            job_type="intern", direction="AI E")], NOW.isoformat(timespec="seconds"))

        def h2(req):
            return httpx.Response(200, text="<html>Data Intern at Nothere</html>") if "careers.nothere.com" in str(req.url) else httpx.Response(404)
        with httpx.Client(transport=httpx.MockTransport(h2)) as client:
            rep = e.enrich_jobs(c, client, NOW, cache, workday_interval=0, workers=1, limiter=lim)
        r2 = c.execute("SELECT * FROM jobs WHERE id = ?", (job_id(other),)).fetchone()
        assert rep["unknown"] == 1 and r2["is_open"] == 1 and "Data Intern at Nothere" in r2["jd_text"]


def test_company_page_that_names_its_greenhouse_board(tmp_path):
    """No guessed name works, but the page's embed script names the board (West Monroe: westmonroe5)."""
    db = tmp_path / "agent.db"
    init_db(db)
    page = "https://westacme.com/careers/job-details-students?gh_jid=8041243"

    def handler(req):
        u = str(req.url)
        if "boards-api.greenhouse.io/v1/boards/westacme5/jobs/8041243" in u:
            return httpx.Response(200, content=(FIX / "greenhouse_job.json").read_bytes())
        if "westacme.com/careers" in u:
            return httpx.Response(200, text='<html>Menu<script src="https://boards.greenhouse.io/embed/job_board/js?for=westacme5"></script></html>')
        return httpx.Response(404)
    with closing(connect(db)) as c:
        upsert_jobs(c, [Job(source="simplify_intern", company="West Acme", title="Data Intern", url=page,
                            job_type="intern", direction="DA")], NOW.isoformat(timespec="seconds"))
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            rep = e.enrich_jobs(c, client, NOW, tmp_path / "jd", workday_interval=0, workers=1,
                                limiter=e.HostLimiter(0, 0, sleep=lambda s: None))
        from collect.urls import job_id
        row = c.execute("SELECT jd_text FROM jobs WHERE id = ?", (job_id(page),)).fetchone()
    assert rep["live"] == 1 and row["jd_text"].startswith("Here at Appian")
