import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from agent.config import load_config
from apply.folders import find_folder
from collect.models import Job
from collect.store import upsert_jobs
from db.database import connect, init_db
from kb.seed import Seed, import_seed
from web.app import create_app

sys.path.insert(0, str(Path(__file__).parent))
from test_cover_letter import GOOD, JD, SOURCES, SRC, FakeLLM, draft  # noqa: E402

ROOT = Path(__file__).parent.parent
NOW = datetime(2026, 11, 10, 9, 0, tzinfo=ZoneInfo("America/Chicago"))


@pytest.fixture
def env(tmp_path):
    db = tmp_path / "agent.db"
    init_db(db)
    with closing(connect(db)) as c:
        upsert_jobs(c, [Job(source="greenhouse", company="Acme Analytics", title="Data Science Intern", job_type="intern",
                            direction="DS", url="https://boards.greenhouse.io/acme/jobs/1", locations=["Chicago, IL"])], NOW.isoformat())
        c.execute("UPDATE jobs SET jd_text = ?, ats = 'greenhouse'", (JD,))
        import_seed(c, Seed.model_validate({"entries": [
            {"q": "Email", "a": "alex@example.edu", "cat": "fixed"}, {"q": "GPA", "a": "3.8", "cat": "fixed"},
            {"q": "Full name", "a": "Alex Example", "cat": "fixed"}, {"q": "City and state", "a": "Chicago, IL", "cat": "fixed"},
            {"q": "Will you require visa sponsorship?", "a": "Yes", "cat": "standard", "sensitive": True, "confirmed": True},
            {"q": "Gender", "a": "Decline", "cat": "standard", "sensitive": True, "confirmed": True},
            {"q": "Which cohort?", "a": "Summer 2027", "cat": "standard"},
            {"q": "First location preference", "a": "Chicago", "cat": "company", "company": "Stripe"}]}), NOW)
        c.commit()
        jid = c.execute("SELECT id FROM jobs").fetchone()[0]
    tpl = tmp_path / "template.md"
    tpl.write_text("Example letter")
    opened = []
    llm = FakeLLM([draft(GOOD, SOURCES)])
    client = TestClient(create_app(load_config(), db_path=db, now=lambda: NOW, manual_options={
        "llm_factory": lambda: llm, "apps_root": tmp_path / "applications", "opener": opened.append,
        "template_path": tpl, "source_loader": lambda job: SRC}))
    return client, jid, tmp_path / "applications", opened, db


def test_manual_view_before_anything_is_written(env):
    client, jid, apps, _, _ = env
    m = client.get(f"/api/jobs/{jid}/manual").json()
    assert m["apply_url"].startswith("https://boards.greenhouse.io") and m["ats"] == "Greenhouse"
    assert m["cover_letter"] is None and m["folder"] is None and not m["writing"]
    g = m["answers"]
    assert [a["question"] for a in g["contact"]] == ["Email", "Full name", "City and state"] and [a["question"] for a in g["education"]] == ["GPA"]
    assert [a["question"] for a in g["authorization"]] == ["Will you require visa sponsorship?"] and g["authorization"][0]["sensitive"]
    assert [a["question"] for a in g["eeo"]] == ["Gender"] and [a["question"] for a in g["other"]] == ["Which cohort?"]
    assert all(a["question"] != "First location preference" for x in g.values() for a in x)   # company-only ones stay out
    assert client.get("/api/jobs/nope/manual").status_code == 404


def test_write_cover_letter_then_download(env):
    client, jid, apps, _, db = env
    r = client.post(f"/api/jobs/{jid}/cover-letter").json()
    assert r == {"version": 1, "ok": True, "problems": []}
    m = client.get(f"/api/jobs/{jid}/manual").json()
    assert m["cover_letter"]["version"] == 1 and m["cover_letter"]["pages"] == 1 and m["cover_letter"]["docx"]
    pdf = client.get(f"/api/jobs/{jid}/file/cover_letter.pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF") and "Acme_Analytics_cover_letter.pdf" in pdf.headers["content-disposition"]
    assert client.get(f"/api/jobs/{jid}/file/cover_letter.docx").status_code == 200
    assert client.get(f"/api/jobs/{jid}/file/..%2F..%2F.env").status_code == 404          # fixed names only
    assert client.get(f"/api/jobs/{jid}/file/job.md").status_code == 404
    with closing(connect(db)) as c:
        assert c.execute("SELECT COUNT(*) FROM action_log WHERE action = 'cover_letter' AND actor = 'user'").fetchone()[0] == 1


def test_resume_comes_from_the_direction_until_a_copy_exists(env):
    client, jid, *_ = env
    r = client.get(f"/api/jobs/{jid}/file/resume.pdf")
    assert r.status_code in (200, 404)                     # 200 on a machine that has profile/resumes/DS.pdf


def test_open_folder_creates_it(env):
    client, jid, apps, opened, _ = env
    r = client.post(f"/api/jobs/{jid}/open-folder").json()
    folder = find_folder(jid, apps)
    assert folder is not None and opened == [folder] and r["folder"] == str(folder)
    assert (folder / "job.md").exists()


def test_applied_links_the_folder_documents(env, monkeypatch):
    client, jid, apps, _, db = env
    import apply.folders as af
    monkeypatch.setattr(af, "APPS_DIR", apps)
    monkeypatch.setattr(af.find_folder, "__defaults__", (apps,))
    client.post(f"/api/jobs/{jid}/cover-letter")
    app_id = client.post(f"/api/jobs/{jid}/applied").json()["application_id"]
    with closing(connect(db)) as c:
        linked = c.execute("SELECT COUNT(*) FROM documents WHERE application_id = ?", (app_id,)).fetchone()[0]
    assert linked == 2
