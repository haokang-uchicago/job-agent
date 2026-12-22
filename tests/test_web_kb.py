import json
from contextlib import closing
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from agent.config import load_config
from collect.models import Job
from collect.store import upsert_jobs
from db.database import connect, init_db
from kb.seed import Seed, import_seed
from kb.store import add_pending
from mail.actions import create_application
from web.app import create_app

NOW = datetime(2026, 11, 9, 10, 0, tzinfo=ZoneInfo("America/Chicago"))


@pytest.fixture
def env(tmp_path):
    db = tmp_path / "agent.db"
    init_db(db)
    with closing(connect(db)) as c:
        import_seed(c, Seed.model_validate({"entries": [
            {"q": "First name", "a": "Hao", "cat": "fixed"},
            {"q": "Gender", "a": "Male", "cat": "standard", "sensitive": True, "confirmed": True},
            {"q": "Desired salary", "a": "ASK", "cat": "standard"},
        ]}), NOW)
        upsert_jobs(c, [Job(source="greenhouse", company="Ramp", title="Data Analyst Intern", job_type="intern",
                            direction="DA", url="https://boards.greenhouse.io/ramp/jobs/1", locations=["New York, NY"])], NOW.isoformat())
        app = create_application(c, "Ramp", "Data Analyst Intern", NOW.isoformat(), NOW.isoformat())
        add_pending(c, "Are you willing to relocate to New York?", NOW, application_id=app)
        c.commit()
    return TestClient(create_app(load_config(), db_path=db, now=lambda: NOW)), db


def test_kb_lists_answers_and_open_questions(env):
    client, _ = env
    d = client.get("/api/kb").json()
    assert [(e["question"], e["sensitive"]) for e in d["entries"]] == [("First name", False), ("Gender", True)]
    assert [p["question"] for p in d["early"]] == ["Desired salary"] and d["early"][0]["sensitive"]
    a = d["from_applications"][0]
    assert a["question"] == "Are you willing to relocate to New York?" and len(a["ids"]) == 1
    assert [(x["company"], x["title"]) for x in a["apps"]] == [("Ramp", "Data Analyst Intern")]


def test_edit_and_delete_are_logged(env):
    client, db = env
    gid = next(e["id"] for e in client.get("/api/kb").json()["entries"] if e["question"] == "Gender")
    assert client.post(f"/api/kb/{gid}", json={"answer": "Decline to self-identify"}).json()["answer"] == "Decline to self-identify"
    assert client.post(f"/api/kb/{gid}", json={"answer": "  "}).status_code == 400
    assert client.post(f"/api/kb/{gid}/delete").json() == {"deleted": gid}
    assert client.post("/api/kb/999", json={"answer": "x"}).status_code == 404
    with closing(connect(db)) as c:
        log = [(r["actor"], r["action"], json.loads(r["detail"])) for r in c.execute("SELECT * FROM action_log WHERE action LIKE 'kb_%' ORDER BY id")]
    assert [(a, b) for a, b, _ in log] == [("user", "kb_edit"), ("user", "kb_delete")]
    assert log[0][2]["from"] == "Male" and log[0][2]["sensitive"]


def test_answer_from_an_application_company_only(env):
    client, db = env
    pid = client.get("/api/kb").json()["from_applications"][0]["id"]
    r = client.post(f"/api/kb/pending/{pid}/answer", json={"answer": "Yes", "scope": "company"}).json()
    entry = next(e for e in client.get("/api/kb").json()["entries"] if e["id"] == r["kb_id"])
    assert (entry["category"], entry["company"], entry["answer"]) == ("company", "Ramp", "Yes")
    assert client.get("/api/kb").json()["from_applications"] == []
    assert client.post(f"/api/kb/pending/{pid}/answer", json={"answer": "No"}).status_code == 404      # already answered


def test_answer_early_and_later(env):
    client, _ = env
    pid = client.get("/api/kb").json()["early"][0]["id"]
    assert client.post(f"/api/kb/pending/{pid}/answer", json={"answer": "Open", "scope": "company"}).status_code == 400
    r = client.post(f"/api/kb/pending/{pid}/answer", json={"answer": "Open to discuss"}).json()
    e = next(x for x in client.get("/api/kb").json()["entries"] if x["id"] == r["kb_id"])
    assert (e["category"], e["sensitive"]) == ("standard", True)                  # salary is recognised as sensitive
    with closing(connect(env[1])) as c:
        add_pending(c, "How did you hear about us?", NOW)
        c.commit()
    early = client.get("/api/kb").json()["early"]
    assert client.post(f"/api/kb/pending/{early[0]['id']}/later").json() == {"removed": early[0]["id"]}
    assert client.get("/api/kb").json()["early"] == []
    app_q = client.get("/api/kb").json()["from_applications"][0]["id"]
    assert client.post(f"/api/kb/pending/{app_q}/later").status_code == 409      # an application waits on it


def _suggest(db, question, sug):
    with closing(connect(db)) as c:
        c.execute("UPDATE kb_pending SET suggestion = ? WHERE question_text = ?", (json.dumps(sug), question))
        c.commit()


def test_picking_a_recommended_answer_remembers_the_wording(env):
    client, db = env
    first = next(e["id"] for e in client.get("/api/kb").json()["entries"] if e["question"] == "First name")
    q = "Are you willing to relocate to New York?"
    _suggest(db, q, {"v": 1, "explain_zh": "问你愿不愿意搬到纽约", "personal": False, "unknowable": False, "best": 0,
                     "candidates": [{"answer": "Yes", "meaning_zh": "愿意", "basis_kb": [first], "basis_resume": [],
                                     "basis_zh": "b", "warn_zh": ""}]})
    g = client.get("/api/kb").json()["from_applications"][0]
    assert g["suggestion"]["candidates"][0]["answer"] == "Yes"
    r = client.post(f"/api/kb/pending/{g['id']}/answer", json={"answer": "Yes"}).json()
    assert r["kb_id"] == first
    entries = client.get("/api/kb").json()["entries"]
    assert all(e["question"] != q for e in entries)                              # no new entry: a wording under entry `first`
    with closing(connect(db)) as c:
        al = c.execute("SELECT kb_id, question, answer FROM kb_aliases").fetchall()
    assert [tuple(a) for a in al] == [(first, q, "Yes")]


def test_writing_your_own_answer_saves_an_entry(env):
    client, db = env
    first = next(e["id"] for e in client.get("/api/kb").json()["entries"] if e["question"] == "First name")
    q = "Are you willing to relocate to New York?"
    _suggest(db, q, {"v": 1, "best": 0, "candidates": [{"answer": "Yes", "basis_kb": [first], "basis_resume": []}]})
    pid = client.get("/api/kb").json()["from_applications"][0]["id"]
    r = client.post(f"/api/kb/pending/{pid}/answer", json={"answer": "Only for a full-time role"}).json()
    assert any(e["id"] == r["kb_id"] and e["question"] == q for e in client.get("/api/kb").json()["entries"])
    with closing(connect(db)) as c:
        assert c.execute("SELECT count(*) FROM kb_aliases").fetchone()[0] == 0


def test_accept_best_skips_sensitive_and_unsure(env):
    client, db = env
    with closing(connect(db)) as c:
        app = c.execute("SELECT id FROM applications").fetchone()[0]
        add_pending(c, "Do you require visa sponsorship?", NOW, application_id=app)
        add_pending(c, "Do you consent to AI notetakers?", NOW, application_id=app)
        c.commit()
    cand = [{"answer": "Yes", "basis_kb": [], "basis_resume": []}]
    _suggest(db, "Are you willing to relocate to New York?", {"best": 0, "candidates": cand})
    _suggest(db, "Do you require visa sponsorship?", {"best": 0, "candidates": cand})
    _suggest(db, "Do you consent to AI notetakers?", {"best": None, "personal": True, "candidates": cand})
    ids = [g["id"] for g in client.get("/api/kb").json()["from_applications"]]
    r = client.post("/api/kb/pending/accept-best", json={"ids": ids}).json()
    left = [g["question"] for g in client.get("/api/kb").json()["from_applications"]]
    assert len(r["answered"]) == 1
    assert left == ["Do you require visa sponsorship?", "Do you consent to AI notetakers?"]
