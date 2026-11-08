from contextlib import closing

from collect.models import Job
from collect.store import upsert_jobs
from db.database import connect, init_db


def _job(**kw):
    base = dict(source="simplify_intern", company="Acme", title="Data Analyst Intern",
                url="https://boards.greenhouse.io/acme/jobs/1", job_type="intern", direction="DA")
    return Job(**{**base, **kw})


def test_insert_then_update_keeps_first_seen(tmp_path):
    db = tmp_path / "agent.db"
    init_db(db)
    with closing(connect(db)) as conn:
        assert upsert_jobs(conn, [_job()], "2026-11-07T07:00:00-06:00") == {"inserted": 1, "updated": 0}
        # same posting from another source the next day: same id, not new
        again = _job(source="greenhouse", url="https://job-boards.greenhouse.io/acme/jobs/1?utm_source=x",
                     locations=["Chicago, IL"])
        assert upsert_jobs(conn, [again], "2026-11-08T07:00:00-06:00") == {"inserted": 0, "updated": 1}
        row = conn.execute("SELECT * FROM jobs").fetchone()
        assert row["first_seen"].startswith("2026-11-07") and row["last_seen"].startswith("2026-11-08")
        assert row["source"] == "simplify_intern"      # original source kept
        assert row["location"] == "Chicago, IL"         # empty field filled
        assert row["ats"] == "greenhouse"


def test_reopens_closed_job(tmp_path):
    db = tmp_path / "agent.db"
    init_db(db)
    with closing(connect(db)) as conn:
        upsert_jobs(conn, [_job()], "2026-11-07T07:00:00-06:00")
        conn.execute("UPDATE jobs SET is_open = 0, closed_at = '2026-11-08'")
        upsert_jobs(conn, [_job()], "2026-11-09T07:00:00-06:00")
        row = conn.execute("SELECT is_open, closed_at FROM jobs").fetchone()
        assert row["is_open"] == 1 and row["closed_at"] is None
