from contextlib import closing
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

import agent.resume_watch as rw
from agent.config import load_config
from db.database import connect, init_db
from web.app import create_app

NOW = datetime(2026, 11, 12, 9, 0, tzinfo=ZoneInfo("America/Chicago"))


@pytest.fixture
def env(tmp_path):
    db = tmp_path / "agent.db"
    init_db(db)
    resumes = tmp_path / "resumes"
    resumes.mkdir()
    (resumes / "DS.pdf").write_bytes(b"%PDF old")
    return db, resumes


def test_changed_and_new_resumes_are_noticed_once(env):
    """D62: no fact sheet to keep in step; a changed resume is only noticed (and used as it is)."""
    db, resumes = env
    with closing(connect(db)) as c:
        assert rw.check_resumes(c, NOW, resumes) == []                    # first run: only recorded
        assert rw.check_resumes(c, NOW, resumes) == []
        (resumes / "DS.pdf").write_bytes(b"%PDF new")
        (resumes / "AI_E.pdf").write_bytes(b"%PDF ai")
        assert sorted(rw.check_resumes(c, NOW, resumes)) == ["AI_E.pdf", "DS.pdf"]
        assert rw.check_resumes(c, NOW, resumes) == []                    # not noticed again
        assert not c.in_transaction


def test_old_reviews_can_still_be_listed_and_closed(env):
    db, _ = env
    with closing(connect(db)) as c:
        rw.save_review(c, {"file": "DS.pdf", "hash": "x", "found_at": NOW.isoformat(),
                           "items": [{"n": 0, "kind": "missing", "fact_id": "a.b", "status": "open"}]})
    client = TestClient(create_app(load_config(), db_path=db, now=lambda: NOW))
    d = client.get("/api/resume-reviews").json()
    assert [r["file"] for r in d["reviews"]] == ["DS.pdf"] and d["reviews"][0]["open"] == 1 and d["fact_items"] == []
    assert client.post("/api/resume-reviews/DS.pdf/items/0", json={"action": "delete"}).status_code in (404, 405)
    assert client.post("/api/resume-reviews/DS.pdf/done").json() == {"closed": 1}
    assert client.get("/api/resume-reviews").json()["reviews"] == []
    with closing(connect(db)) as c:
        assert [r[0] for r in c.execute("SELECT action FROM action_log")] == ["resume_review"]
