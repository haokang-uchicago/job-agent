from contextlib import closing
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from collect.models import Job
from collect.store import close_missing, get_baseline, job_key, keep_blocked_sites, new_jobs_on, set_baseline, upsert_jobs
from db.database import connect, init_db

TZ = ZoneInfo("America/Chicago")
D1 = datetime(2026, 11, 7, 7, 0, tzinfo=TZ)


def _job(**kw):
    base = dict(source="simplify_intern", company="Acme", title="Data Analyst Intern",
                url="https://boards.greenhouse.io/acme/jobs/1", job_type="intern", direction="DA")
    return Job(**{**base, **kw})


@pytest.fixture
def conn(tmp_path):
    db = tmp_path / "agent.db"
    init_db(db)
    with closing(connect(db)) as c:
        yield c


def _iso(d: datetime) -> str:
    return d.isoformat(timespec="seconds")


def test_insert_then_update_keeps_first_seen(conn):
    assert upsert_jobs(conn, [_job()], _iso(D1)).counts() == {"inserted": 1, "updated": 0, "merged": 0}
    again = _job(source="greenhouse", url="https://job-boards.greenhouse.io/acme/jobs/1?utm_source=x", locations=["Chicago, IL"])
    assert upsert_jobs(conn, [again], _iso(D1 + timedelta(days=1))).counts() == {"inserted": 0, "updated": 1, "merged": 0}
    row = conn.execute("SELECT * FROM jobs").fetchone()
    assert row["first_seen"].startswith("2026-11-07") and row["last_seen"].startswith("2026-11-08")
    assert row["source"] == "simplify_intern" and row["location"] == "Chicago, IL"


def test_same_company_title_type_merged(conn):
    # Palantir-style: one role posted once per city, each with its own URL
    a = _job(company="Palantir", title="Forward Deployed Engineer, Internship", url="https://jobs.lever.co/palantir/0b2c6a41-5a6c-4a0b-9c47-0d4f1e5e2a11", locations=["New York, NY"])
    b = _job(company="palantir", title="Forward Deployed Engineer - Internship", url="https://jobs.lever.co/palantir/1b2c6a41-5a6c-4a0b-9c47-0d4f1e5e2a11", locations=["Washington, D.C."])
    res = upsert_jobs(conn, [a, b], _iso(D1))
    assert res.counts() == {"inserted": 1, "updated": 0, "merged": 1}
    rows = conn.execute("SELECT location FROM jobs").fetchall()
    assert [r["location"] for r in rows] == ["New York, NY; Washington, D.C."]
    # next day the second URL alone still maps to the same row
    res = upsert_jobs(conn, [b], _iso(D1 + timedelta(days=1)))
    assert res.counts() == {"inserted": 0, "updated": 0, "merged": 1}
    assert conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 1



def test_a_workday_address_differing_only_in_case_is_the_same_posting(conn):
    """KLA, 2026-12-26: one posting listed as "KLA" under /Search/ and as "KLA Corporation" under /search/."""
    a = _job(source="workday", company="KLA", title="AI/ML Software Engineer - Intern",
             url="https://kla.wd1.myworkdayjobs.com/Search/job/Ann-Arbor-MI/AI-ML-Software-Engineer---Intern_2641701-1")
    b = _job(source="workday", company="KLA Corporation", title="AI/ML Software Engineer - Intern",
             url="https://kla.wd1.myworkdayjobs.com/search/job/Ann-Arbor-MI/AI-ML-Software-Engineer---Intern_2641701-1")
    assert upsert_jobs(conn, [a, b], _iso(D1)).counts() == {"inserted": 1, "updated": 0, "merged": 1}
    assert upsert_jobs(conn, [b], _iso(D1 + timedelta(days=1))).counts() == {"inserted": 0, "updated": 0, "merged": 1}

def test_intern_and_new_grad_not_merged(conn):
    upsert_jobs(conn, [_job(), _job(job_type="new_grad", url="https://boards.greenhouse.io/acme/jobs/2")], _iso(D1))
    assert conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 2


def test_job_key_normalises_punctuation_and_case():
    assert job_key("Acme, Inc.", "Data Analyst — Intern", "intern") == job_key("acme inc", "data analyst intern", "intern")


def test_direction_follows_config(conn):
    upsert_jobs(conn, [_job(direction="DA")], _iso(D1))
    upsert_jobs(conn, [_job(direction="DS")], _iso(D1 + timedelta(days=1)))
    assert conn.execute("SELECT direction FROM jobs").fetchone()[0] == "DS"


def test_close_after_three_missed_full_runs_and_reopen(conn):
    runs = [D1 + timedelta(days=i) for i in range(5)]
    upsert_jobs(conn, [_job()], _iso(runs[0]))
    # runs 1..3 do not see it
    for i in (1, 2):
        assert close_missing(conn, sorted(runs[: i + 1], reverse=True), 3, runs[i]) == 0
    assert close_missing(conn, sorted(runs[:4], reverse=True), 3, runs[3]) == 1
    row = conn.execute("SELECT is_open, closed_at FROM jobs").fetchone()
    assert row["is_open"] == 0 and row["closed_at"].startswith("2026-11-10")
    # it comes back
    upsert_jobs(conn, [_job()], _iso(runs[4]))
    row = conn.execute("SELECT is_open, closed_at FROM jobs").fetchone()
    assert row["is_open"] == 1 and row["closed_at"] is None


def test_nothing_closed_before_enough_full_runs(conn):
    upsert_jobs(conn, [_job()], _iso(D1))
    assert close_missing(conn, [D1 + timedelta(days=2), D1 + timedelta(days=1)], 3, D1 + timedelta(days=2)) == 0


def test_close_ignores_dst_offset_change(conn):
    # first_seen in CDT (-05:00), cutoff in CST (-06:00): compare as datetimes, not strings
    summer = datetime(2026, 10, 31, 23, 30, tzinfo=TZ)
    upsert_jobs(conn, [_job()], _iso(summer))
    later = [datetime(2026, 11, 1, 0, 30, tzinfo=TZ) + timedelta(hours=h) for h in (0, 1, 2)]
    assert close_missing(conn, sorted([summer] + later[:2], reverse=True), 3, later[1]) == 0


def test_baseline_and_new_jobs_on(conn):
    assert new_jobs_on(conn, D1.date()) == []                 # no baseline yet: nothing is new
    upsert_jobs(conn, [_job()], _iso(D1))
    set_baseline(conn, D1)
    assert get_baseline(conn) == D1
    assert new_jobs_on(conn, D1.date()) == []                 # baseline jobs are not new
    later = D1 + timedelta(hours=5)                           # same calendar day, later run
    upsert_jobs(conn, [_job(url="https://boards.greenhouse.io/acme/jobs/9", title="Data Engineer Intern", direction="DE")], _iso(later))
    assert [r["title"] for r in new_jobs_on(conn, D1.date())] == ["Data Engineer Intern"]
    assert new_jobs_on(conn, date(2026, 11, 8)) == []


def test_jobs_on_a_blocked_workday_site_do_not_close(conn):
    runs = [D1 + timedelta(days=i) for i in range(4)]
    wd = "https://acme.wd1.myworkdayjobs.com/Careers/job/Chicago/AI-Intern_R1"
    other = "https://beta.wd1.myworkdayjobs.com/Careers/job/Chicago/AI-Intern_R2"
    upsert_jobs(conn, [_job(source="workday", url=wd, title="AI Intern"),
                       _job(source="workday", url=other, title="AI Intern", company="Beta")], _iso(runs[0]))
    for i in (1, 2, 3):          # acme's site blocks us three days running; beta's jobs are simply gone
        assert keep_blocked_sites(conn, ["acme.wd1.myworkdayjobs.com/Careers"], _iso(runs[i])) == 1
    assert close_missing(conn, sorted(runs, reverse=True), 3, runs[3]) == 1
    rows = dict(conn.execute("SELECT company, is_open FROM jobs").fetchall())
    assert rows == {"Acme": 1, "Beta": 0}
