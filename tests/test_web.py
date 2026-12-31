import json
from contextlib import closing
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from agent.config import load_config
from collect.models import Job
from collect.score import score_jobs
from collect.store import set_baseline, upsert_jobs
from db.database import connect, init_db
from web.app import create_app, sponsor_label

TZ = ZoneInfo("America/Chicago")
CFG = load_config()
BASE = datetime(2026, 11, 8, 2, 0, tzinfo=TZ)
NOW = datetime(2026, 11, 8, 16, 0, tzinfo=TZ)


@pytest.fixture
def client(tmp_path):
    db = tmp_path / "agent.db"
    init_db(db)
    with closing(connect(db)) as c:
        old = [Job(source="simplify_intern", company="Tempus", title="Data Scientist Intern", job_type="intern", direction="DS",
                   url="https://boards.greenhouse.io/tempus/jobs/1", locations=["Chicago, IL"]),
               Job(source="simplify_newgrad", company="Gov Co", title="Data Analyst", job_type="new_grad", direction="DA",
                   url="https://boards.greenhouse.io/gov/jobs/2", locations=["Chantilly, VA"])]
        upsert_jobs(c, old, BASE.isoformat(timespec="seconds"))
        set_baseline(c, BASE)
        new = [Job(source="simplify_intern", company="Acme", title="Data Engineer Intern", job_type="intern", direction="DE",
                   url="https://boards.greenhouse.io/acme/jobs/3", locations=["Remote; United States"])]
        upsert_jobs(c, new, datetime(2026, 11, 8, 14, 0, tzinfo=TZ).isoformat(timespec="seconds"))
        c.execute("UPDATE jobs SET sponsorship_flag = 'citizenship_required' WHERE company = 'Gov Co'")
        c.execute("UPDATE jobs SET jd_text = ?, pay_min = 40, pay_max = 48, pay_unit = 'hour', "
                  "h1b_summary = '{\"total\": 50, \"filings\": 23}' WHERE company = 'Tempus'",
                  ("We use Python, SQL and experimentation. " * 20,))
        c.commit()
        score_jobs(c, CFG, NOW)
    return TestClient(create_app(CFG, db_path=db, now=lambda: NOW))


def test_index_and_static(client):
    page = client.get("/").text
    assert "求职" in page and 'data-lang="en"' in page
    js = client.get("/static/app.js")
    assert js.status_code == 200 and js.headers["cache-control"] == "no-cache"


def test_every_string_key_exists_in_both_languages(client):
    import re
    js = client.get("/static/app.js").text
    zh, en = (set(re.findall(r"(?:^ +|, |\{)(\w+): ", block, re.M))
              for block in re.search(r"zh: \{(.*?)\n  \},\n  en: \{(.*?)\n  \},", js, re.S).groups())
    assert zh == en
    html = client.get("/").text
    assert set(re.findall(r'data-i18n(?:-ph|-aria)?="(\w+)"', html)) <= zh


def test_no_string_key_is_defined_twice(client):
    """A second definition silently replaces the first (an object literal keeps the last one)."""
    import re
    from collections import Counter
    js = client.get("/static/app.js").text
    for block in re.search(r"zh: \{(.*?)\n  \},\n  en: \{(.*?)\n  \},", js, re.S).groups():
        depth, keys = 0, []
        for m in re.finditer(r"[{}]|(?:^ {4}|, )(\w+): ", block, re.M):
            if m.group(0) in "{}":
                depth += 1 if m.group(0) == "{" else -1
            elif depth == 0:
                keys.append(m.group(1))
        assert [k for k, n in Counter(keys).items() if n > 1] == []


def test_status(client):
    s = client.get("/api/status").json()
    assert s["dry_run"] in (True, False) and [d["short"] for d in s["directions"]] == ["AI_E", "DS", "DE", "PM", "DA"]


def test_today_lists_only_jobs_after_the_baseline(client):
    t = client.get("/api/today").json()
    assert t["date"] == "2026-11-08" and t["weekday"] == 7 and t["baseline_today"]
    assert t["new_count"] == 1 and t["new_top"][0]["company"] == "Acme"
    assert t["stats"] == {"applied": 0, "waiting": 0, "interview": 0, "rejected": 0}


def test_jobs_sorted_by_score_with_list_fields(client):
    jobs = client.get("/api/jobs").json()["jobs"]
    assert [j["score"] for j in jobs] == sorted((j["score"] for j in jobs), reverse=True)
    by = {j["company"]: j for j in jobs}
    assert by["Tempus"]["loc_tier"] == "preferred" and by["Acme"]["loc_tier"] == "remote" and by["Gov Co"]["loc_tier"] == "other"
    assert by["Tempus"]["sponsor"] == "h1b_similar" and by["Gov Co"]["sponsor"] == "citizenship_required" and by["Gov Co"]["skip"]
    assert by["Acme"]["new"] and not by["Tempus"]["new"]


def test_job_detail(client):
    jid = next(j["id"] for j in client.get("/api/jobs").json()["jobs"] if j["company"] == "Tempus")
    d = client.get(f"/api/jobs/{jid}").json()
    assert d["url"].startswith("https://") and d["pay"] == {"min": 40, "max": 48, "unit": "hour"}
    assert d["h1b"]["filings"] == 23 and d["resume"] == {"label": "DS", "skills_total": 6}
    assert set(d["reasons"]["skills"]) >= {"Python", "SQL", "experimentation"}
    assert all(set(x) == {"zh", "en"} and x["en"] for x in d["reasons"]["pros"] + d["reasons"]["cons"])
    assert client.get("/api/jobs/nope").status_code == 404


def test_hidden_and_dismissed_jobs_are_not_listed(client, tmp_path):
    with closing(connect(tmp_path / "agent.db")) as c:
        c.execute("UPDATE jobs SET dismissed = 1 WHERE company = 'Acme'")
        c.execute("UPDATE jobs SET score = NULL, direction = NULL WHERE company = 'Gov Co'")
        c.commit()
    assert [j["company"] for j in client.get("/api/jobs").json()["jobs"]] == ["Tempus"]


def test_api_is_read_only(client):
    assert client.post("/api/jobs").status_code == 405


@pytest.mark.parametrize("flag,h1b,label", [
    ("offers", None, "offers"), ("explicitly_no", None, "explicitly_no"), ("none_stated", None, "unknown"),
    ("none_stated", {"total": 5, "filings": 3}, "h1b_similar"),
    ("none_stated", {"total": 5, "filings": 0}, "h1b_other_roles"), ("none_stated", {"total": 0, "filings": 0}, "h1b_none"),
])
def test_sponsor_label(flag, h1b, label):
    assert sponsor_label(flag, h1b) == label


def test_a_job_already_applied_to_stays_listed_and_tagged(client, tmp_path):
    """D60: the job stays in the lists with its date; the panel knows it was applied to (and how)."""
    jid = next(j["id"] for j in client.get("/api/jobs").json()["jobs"] if j["company"] == "Tempus")
    with closing(connect(tmp_path / "agent.db")) as c:
        c.execute("""INSERT INTO applications (id, job_id, status, submitted_at, last_event, last_event_at, last_event_source)
                     VALUES ('a1', ?, 'submitted', '2026-11-08T10:49:16-06:00', 'received', '2026-11-08T10:49:16-06:00', 'email')""", (jid,))
        c.commit()
    jobs = {j["company"]: j for j in client.get("/api/jobs").json()["jobs"]}
    assert jobs["Tempus"]["auto"] == {"state": "applied", "date": "2026-11-08T10:49:16-06:00"}
    d = client.get(f"/api/jobs/{jid}").json()["application"]
    assert d["applied"] is True and d["by_email"] is True and d["applied_at"].startswith("2026-11-08") and d["status"] == "submitted"
    assert client.get("/api/today").json()["stats"]["applied"] == 1
    with closing(connect(tmp_path / "agent.db")) as c:
        c.execute("UPDATE applications SET status = 'rejected' WHERE id = 'a1'")      # later states still count as applied
        c.commit()
    assert {j["company"]: j for j in client.get("/api/jobs").json()["jobs"]}["Tempus"]["auto"]["state"] == "applied"


def test_today_collect_block(tmp_path):
    """Today page: did today's collect run, how many new jobs, which ones the user wants and where each stands."""
    db = tmp_path / "agent.db"
    init_db(db)
    day = datetime(2026, 12, 26, 3, 0, tzinfo=TZ)
    with closing(connect(db)) as c:
        upsert_jobs(c, [Job(source="simplify_intern", company="Old", title="AI Engineer Intern", job_type="intern",
                            direction="AI_E", url="https://boards.greenhouse.io/old/jobs/9", locations=["Chicago, IL"])],
                    datetime(2026, 12, 20, tzinfo=TZ).isoformat(timespec="seconds"))
        set_baseline(c, datetime(2026, 12, 21, tzinfo=TZ))
        mk = lambda co, url, d="AI_E": Job(source="simplify_intern", company=co, job_type="intern", direction=d, url=url,
                                          title="AI Engineer Intern" if d == "AI_E" else "Data Scientist Intern",
                                          locations=["Chicago, IL"])
        upsert_jobs(c, [mk("Filled", "https://boards.greenhouse.io/filled/jobs/1"),
                        mk("Busy", "https://busy.wd1.myworkdayjobs.com/en-US/careers/job/Chicago/AI-Intern_R1"),
                        mk("Other", "https://careers.other.example/jobs/3"),
                        mk("Next", "https://boards.greenhouse.io/next/jobs/4"),
                        mk("Low", "https://boards.greenhouse.io/low/jobs/5"),
                        mk("Data", "https://boards.greenhouse.io/data/jobs/6", "DS")],
                    datetime(2026, 12, 26, 6, 0, tzinfo=TZ).isoformat(timespec="seconds"))
        score_jobs(c, CFG, day)
        c.execute("UPDATE jobs SET score = 80, is_open = 1, dismissed = 0")
        c.execute("UPDATE jobs SET score = 40 WHERE company = 'Low'")
        fid = c.execute("SELECT id FROM jobs WHERE company = 'Filled'").fetchone()[0]
        c.execute("INSERT INTO applications (id, job_id, status, last_event_at) VALUES ('a1', ?, 'ready', '2026-12-26T09:30:00-06:00')", (fid,))
        c.execute("INSERT INTO settings (key, value) VALUES ('workday_busy', ?)", (json.dumps({"wd1": "2026-12-26T12:00:00-06:00"}),))
        c.commit()

    def today(at):
        return TestClient(create_app(CFG, db_path=db, now=lambda: at)).get("/api/today").json()["collect"]

    early = today(datetime(2026, 12, 26, 4, 0, tzinfo=TZ))
    assert early["state"] == "not_started" and early["next_at"] == "05:00"
    assert today(datetime(2026, 12, 26, 10, 0, tzinfo=TZ))["state"] == "missed"       # the computer was off at 5
    with closing(connect(db)) as c:
        c.execute("INSERT INTO runs (task, started_at) VALUES ('collect', '2026-12-26T05:00:00-06:00')")
        c.commit()
    assert today(datetime(2026, 12, 26, 7, 0, tzinfo=TZ))["state"] == "running"
    with closing(connect(db)) as c:
        c.execute("UPDATE runs SET finished_at = '2026-12-26T09:00:00-06:00', ok = 1")
        c.commit()
    t = today(datetime(2026, 12, 26, 10, 0, tzinfo=TZ))
    assert t["state"] == "done" and t["finished_at"].startswith("2026-12-26T09:00")
    assert t["new_count"] == 6                                       # every new job today, the old one not
    rule = CFG.preferences.application
    assert rule.auto_prepare_directions == ["AI_E"] and rule.auto_prepare_min_score == 70
    got = {w["company"]: w["progress"]["state"] for w in t["wanted"]}
    assert got == {"Filled": "ready", "Busy": "server_busy", "Other": "manual", "Next": "queued"}   # no DS, no low score
    assert t["filled"] == 1 and t["server_busy"] == 1 and t["manual"] == 1
    assert next(w for w in t["wanted"] if w["company"] == "Busy")["progress"]["until"] == "2026-12-26T12:00:00-06:00"
    why = {o["company"]: o["why"] for o in t["others"]}                # the rest of today's new jobs, with the reason
    assert why == {"Data": {"kind": "direction"}, "Low": {"kind": "score", "min": 70}}
    assert [o["company"] for o in t["others"]] == ["Data", "Low"]      # highest score first
