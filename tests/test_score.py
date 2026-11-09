import json
from contextlib import closing
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from agent.config import load_config
from collect import score as s
from collect.filters import TitleRules
from collect.models import Job
from collect.store import upsert_jobs
from db.database import connect, init_db

NOW = datetime(2026, 11, 8, 7, 0, tzinfo=ZoneInfo("America/Chicago"))
CFG = load_config()


def zh(reasons):
    return [r["zh"] for r in reasons]


# ------------------------------------------------------------ classification fixes (step 6)

@pytest.mark.parametrize("title,direction", [
    ("AI Agent Product Manager Intern - Customer Service Platform", "PM"),
    ("Forward Deployed AI Analyst", "DA"),
    ("Forward Deployed Engineer Intern", "AI_E"),
    ("LLM/AI Operations Development Engineer Graduate", "AI_E"),
    ("Forward Deployed Operations Intern", None),
    ("[2027] Associate Product Designer, Early Career", None),
    ("Associate Product Engineer", None),
    ("Associate Product Manager - Early Career", "PM"),
    ("Internship: Generative AI Designer", None),
])
def test_classification(title, direction):
    assert TitleRules.from_config(CFG).classify(title) == direction


def test_new_exclusions():
    rules = TitleRules.from_config(CFG)
    assert rules.exclusion("PCB Design EDA and AI Engineer - New College Graduate 2027", "X") == "other_field"
    assert rules.exclusion("Associate Vice President, Product Management", "X") == "senior"


# ------------------------------------------------------------ components

@pytest.mark.parametrize("loc,tier", [
    ("Chicago, IL", 100), ("Chicago IL USA", 100), ("Naperville, IL", 100), ("Geneva, IL; New York, NY", 100),
    ("Boston, MA; Chicago, IL", 100), ("Aurora, CO", 50), ("Remote; United States", 75),
    ("Remote Opportunity - VA, NC, TX", 75), ("New York, NY", 50), (None, 50),
])
def test_location(loc, tier):
    assert s.location_score(loc, CFG)[0] == tier


def test_skill_matching():
    rx = s._skill_rx
    assert rx("A/B testing").search("design A/B tests") and rx("statistics").search("strong statistical skills")
    assert rx("SQL").search("SQL, Python") and not rx("SQL").search("NoSQLite")
    assert rx("LLM").search("LLMs and agents") and rx("APIs").search("REST API") and rx("AWS").search("AWS Glue")
    assert not rx("RAG").search("average storage") and not rx("dbt").search("dbtx")
    assert rx("Power BI").search("Power-BI dashboards")


@pytest.mark.parametrize("text,years", [
    ("3+ years of experience with SQL", 3), ("0-2 years of relevant experience", None),
    ("At least 1 year of professional experience", 1), ("We have been around 25 years.", None),
    ("2 to 4 years working experience; 5+ years of industry experience preferred", 2),
])
def test_years_required(text, years):
    assert (s.years_required(text) or None) == years


def test_fit():
    de = CFG.directions.get("DE")
    jd = "We use SQL, Python, Spark and Airflow daily. " * 10
    fit, skills, pros, cons = s.fit_score(de, jd)
    assert skills == ["SQL", "Python", "Spark", "Airflow"] and fit == pytest.approx(86 * 0.8 + 20 * 4 / 8)
    assert s.fit_score(de, "")[0] == pytest.approx(86 * 0.8 + 10)                  # no JD: neutral
    fit3, *_, cons3 = s.fit_score(de, jd + " Requires 3+ years of experience in data engineering.")
    assert fit3 == pytest.approx(fit - 20) and zh(cons3) == ["要求 3 年以上工作经验"]       # D22
    da = CFG.directions.get("DA")
    assert s.fit_score(da, "", "Data Analyst Intern")[0] - s.fit_score(da, "", "Fuel Supply Analyst Intern")[0] == 10
    phd = "Open to students currently enrolled in a PhD program. " * 10
    assert "JD 写的是招博士生" in zh(s.fit_score(de, phd)[3])
    assert "JD 写的是招博士生" not in zh(s.fit_score(de, phd + " Master's students welcome.")[3])


@pytest.mark.parametrize("flag,jt,h1b,expected", [
    ("citizenship_required", "intern", None, (0, "citizenship_required")),        # D23
    ("explicitly_no", "new_grad", None, (0, "no_sponsorship")),                   # D8
    ("explicitly_no", "intern", None, (40, None)),                                # D24
    ("offers", "new_grad", None, (100, None)),
    ("none_stated", "new_grad", {"total": 500, "filings": 25}, (90, None)),
    ("none_stated", "new_grad", {"total": 9, "filings": 0}, (60, None)),
    ("none_stated", "new_grad", {"total": 0, "filings": 0}, (35, None)),
    ("none_stated", "new_grad", None, (50, None)),
])
def test_sponsorship(flag, jt, h1b, expected):
    assert s.sponsorship_score(flag, jt, h1b, skip_no=True)[:2] == expected


def test_sponsorship_skip_can_be_turned_off():
    assert s.sponsorship_score("explicitly_no", "new_grad", None, skip_no=False)[:2] == (0, None)


def test_pay_and_freshness():
    assert s.yearly_pay(40, 50, "hour") == 45 * 2080 and s.yearly_pay(None, None, "year") is None
    assert s.freshness_score("2026-11-05T01:00:00-06:00", NOW) == (100, 3)
    assert s.freshness_score("2026-10-09T07:00:00-05:00", NOW)[0] == pytest.approx(100 - (30 - 7) * 1.5)
    assert s.freshness_score("2026-01-01", NOW)[0] == 30


# ------------------------------------------------------------ the whole step

@pytest.fixture
def conn(tmp_path):
    db = tmp_path / "agent.db"
    init_db(db)
    with closing(connect(db)) as c:
        jobs = [Job(source="simplify_intern", company=co, title=t, url=f"https://boards.greenhouse.io/x/jobs/{i}",
                    locations=[loc], job_type=jt, direction=d, posted_at="2026-11-06T00:00:00-06:00")
                for i, (co, t, loc, jt, d) in enumerate([
                    ("Tempus", "Data Scientist Intern", "Chicago, IL", "intern", "DS"),
                    ("Acme", "Data Scientist", "Austin, TX", "new_grad", "DS"),
                    ("Gov Co", "Data Analyst Intern", "Chantilly, VA", "intern", "DA"),
                    ("Old Co", "Associate Product Designer", "Remote", "new_grad", "PM"),        # rules changed since
                ])]
        upsert_jobs(c, jobs, NOW.isoformat(timespec="seconds"))
        c.execute("UPDATE jobs SET pay_min = 40, pay_max = 50, pay_unit = 'hour', "
                  "h1b_summary = '{\"total\": 100, \"filings\": 30}' WHERE company = 'Tempus'")
        c.execute("UPDATE jobs SET sponsorship_flag = 'explicitly_no' WHERE company = 'Acme'")
        c.execute("UPDATE jobs SET sponsorship_flag = 'citizenship_required' WHERE company = 'Gov Co'")
        c.commit()
        yield c


def test_score_jobs(conn):
    rep = s.score_jobs(conn, CFG, NOW)
    assert rep == {"scored": 3, "hidden": 1, "skip": 2, "score_70_plus": 1}
    rows = {r["company"]: r for r in conn.execute("SELECT company, direction, score, score_reasons FROM jobs")}
    assert rows["Old Co"]["direction"] is None and rows["Old Co"]["score"] is None
    t = json.loads(rows["Tempus"]["score_reasons"])
    assert t["skip"] is None and t["components"]["location"] == 100 and t["components"]["network"] is None
    assert "近两年给类似职位办过 30 份 H-1B" in zh(t["pros"]) and "Chicago 地区（首选）" in zh(t["pros"])
    assert "Chicago area (first choice)" in [x["en"] for x in t["pros"]]
    # network has no data yet: the total is the weighted mean of the other five components
    w = CFG.preferences.scoring.weights
    c = t["components"]
    used = ("fit", "sponsorship", "location", "pay", "freshness")
    expect = sum(getattr(w, k) * c[k] for k in used) / sum(getattr(w, k) for k in used)
    assert rows["Tempus"]["score"] == pytest.approx(expect, abs=0.6)
    assert json.loads(rows["Acme"]["score_reasons"])["skip"] == "no_sponsorship"
    gov = json.loads(rows["Gov Co"]["score_reasons"])
    assert gov["skip"] == "citizenship_required" and gov["cons"][0] == s.SKIP_TEXT["citizenship_required"]
    assert rows["Tempus"]["score"] > rows["Acme"]["score"]
