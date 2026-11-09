import shutil
from contextlib import closing
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

import agent.resume_watch as rw
from agent.config import load_config
from agent.facts import FactsError, load_facts
from agent.facts_edit import add_fact, replace_fact
from db.database import connect, init_db
from llm.client import LLMError
from web.app import create_app

ROOT = Path(__file__).parent.parent
EXAMPLE = ROOT / "profile" / "facts.example.yaml"
NOW = datetime(2026, 11, 10, 9, 0, tzinfo=ZoneInfo("America/Chicago"))


class FakeLLM:
    def __init__(self, items=None, fail=False):
        self.items, self.fail, self.calls = items or [], fail, 0

    def ask(self, task, instructions, data, schema, max_tokens=4000):
        self.calls += 1
        assert task == "resume_diff" and "=== RESUME ===" in data and "alex@example.edu" not in data
        if self.fail:
            raise LLMError("down")
        return schema.model_validate({"items": self.items})


@pytest.fixture
def env(tmp_path, monkeypatch):
    db = tmp_path / "agent.db"
    init_db(db)
    resumes = tmp_path / "resumes"
    resumes.mkdir()
    (resumes / "DS.pdf").write_bytes(b"%PDF old")
    facts = tmp_path / "facts.yaml"
    shutil.copy(EXAMPLE, facts)
    monkeypatch.setattr(rw, "resume_text", lambda p: p.read_bytes().decode(errors="ignore"))
    return db, resumes, facts


DIFFS = [
    {"kind": "new", "text": "Agent: Built a job-search agent", "suggested_item": None, "suggested_name": "Job Agent"},
    {"kind": "changed", "fact_id": "acme.forecast", "text": "Built a weekly demand forecast for 150 stores in Python that cut stock-outs by 8%"},
    {"kind": "missing", "fact_id": "thesis.model"},
    {"kind": "changed", "fact_id": "acme.invented", "text": "made up"},          # unknown fact: dropped
    {"kind": "new", "text": "  "},                                              # empty: dropped
]


def test_first_run_only_records_then_a_change_is_compared_once(env):
    db, resumes, facts = env
    f = load_facts(facts)
    with closing(connect(db)) as c:
        llm = FakeLLM(DIFFS)
        assert rw.check_resumes(c, f, llm, NOW, resumes) == [] and llm.calls == 0        # baseline
        assert rw.check_resumes(c, f, llm, NOW, resumes) == [] and llm.calls == 0        # unchanged: no model call
        (resumes / "DS.pdf").write_bytes(b"%PDF new")
        assert rw.check_resumes(c, f, llm, NOW, resumes) == ["DS.pdf"] and llm.calls == 1
        assert rw.check_resumes(c, f, llm, NOW, resumes) == [] and llm.calls == 1        # not compared again
        rv = rw.reviews(c)[0]
    assert [(i["kind"], i["fact_id"]) for i in rv["items"]] == [("new", None), ("changed", "acme.forecast"), ("missing", "thesis.model")]
    assert rv["items"][1]["old_text"].startswith("Built a weekly demand forecast for 120 stores")


def test_model_failure_tries_again_later(env):
    db, resumes, facts = env
    f = load_facts(facts)
    with closing(connect(db)) as c:
        rw.check_resumes(c, f, FakeLLM(), NOW, resumes)
        (resumes / "DS.pdf").write_bytes(b"%PDF new")
        assert rw.check_resumes(c, f, FakeLLM(fail=True), NOW, resumes) == []
        assert rw.check_resumes(c, f, FakeLLM(DIFFS), NOW, resumes) == ["DS.pdf"]


def test_fact_edits_keep_comments_back_up_and_validate(env):
    _, _, facts = env
    replace_fact("acme.forecast", "Built a weekly demand forecast for 150 stores in Python that cut stock-outs by 8%", NOW, facts)
    fid = add_fact("Agent: Built a job-search agent", NOW, new_item={"name": "Job Agent", "start": "2026-11"}, path=facts)
    add_fact("Ran the reading group", NOW, item_id="thesis", path=facts)
    f = load_facts(facts)
    assert fid == "job_agent.agent" and f.index()[fid] == "Built a job-search agent"
    assert f.index()["thesis.ran_the_reading_group"] == "Ran the reading group" and "150" in f.numbers()
    assert f.updated == "2026-11-10" and "# Format of profile/facts.yaml" in facts.read_text()      # comments kept
    assert len(list((facts.parent / "backups").glob("facts-*.yaml"))) == 3
    with pytest.raises(ValueError):
        add_fact("x", NOW, new_item={"name": "No date"}, path=facts)
    with pytest.raises(KeyError):
        replace_fact("acme.nope", "x", NOW, facts)


def test_a_change_that_breaks_the_file_is_undone(env, monkeypatch):
    _, _, facts = env
    before = facts.read_text()
    import agent.facts_edit as fe
    monkeypatch.setattr(fe, "load_facts", lambda p: (_ for _ in ()).throw(FactsError("broken")))
    with pytest.raises(FactsError):
        replace_fact("acme.forecast", "x", NOW, facts)
    assert facts.read_text() == before


def test_review_api(env):
    db, resumes, facts = env
    f = load_facts(facts)
    with closing(connect(db)) as c:
        rw.check_resumes(c, f, FakeLLM(), NOW, resumes)
        (resumes / "DS.pdf").write_bytes(b"%PDF new")
        rw.check_resumes(c, f, FakeLLM(DIFFS), NOW, resumes)
    client = TestClient(create_app(load_config(), db_path=db, now=lambda: NOW, resume_options={"facts_path": facts}))
    d = client.get("/api/resume-reviews").json()
    rv = d["reviews"][0]
    assert rv["file"] == "DS.pdf" and rv["label"] == "DS" and rv["open"] == 3
    assert {"acme", "thesis", "state_u"} <= {x["id"] for x in d["fact_items"]}
    base = "/api/resume-reviews/DS.pdf/items"
    assert client.post(f"{base}/1", json={"action": "add"}).status_code == 400            # a "changed" item cannot be added
    assert client.post(f"{base}/0", json={"action": "add", "new_name": "Job Agent"}).status_code == 400   # no start month
    assert client.post(f"{base}/0", json={"action": "add", "new_name": "Job Agent", "new_start": "2026-11"}).json()["fact_id"] == "job_agent.agent"
    assert client.post(f"{base}/1", json={"action": "replace"}).json()["status"] == "replaced"
    assert "150" in load_facts(facts).numbers()
    assert client.post(f"{base}/1", json={"action": "keep"}).status_code == 404            # already handled
    assert client.post("/api/resume-reviews/DS.pdf/done").json() == {"closed": 1}
    assert client.get("/api/resume-reviews").json()["reviews"] == []
    with closing(connect(db)) as c:
        acts = [r[0] for r in c.execute("SELECT action FROM action_log ORDER BY id")]
    assert acts == ["facts_edit", "facts_edit", "resume_review"]


def _review_with(env, items):
    db, resumes, facts = env
    f = load_facts(facts)
    with closing(connect(db)) as c:
        rw.check_resumes(c, f, FakeLLM(), NOW, resumes)
        (resumes / "DS.pdf").write_bytes(b"%PDF newer")
        rw.check_resumes(c, f, FakeLLM(items), NOW, resumes)
    return TestClient(create_app(load_config(), db_path=db, now=lambda: NOW, resume_options={"facts_path": facts}))


def test_missing_fact_can_be_kept_or_deleted(env):
    client = _review_with(env, [{"kind": "missing", "fact_id": "acme.forecast"}, {"kind": "missing", "fact_id": "thesis.model"}])
    base = "/api/resume-reviews/DS.pdf/items"
    assert client.post(f"{base}/0", json={"action": "keep"}).json()["status"] == "kept"
    assert client.post(f"{base}/1", json={"action": "delete"}).json()["status"] == "deleted"
    f = load_facts(env[2])
    assert "acme.forecast" in f.index() and "thesis.model" not in f.index()
    assert any(i.id == "thesis" for i in f.projects)                          # the project itself stays


def test_whole_item_can_be_deleted_in_one_step(env):
    client = _review_with(env, [{"kind": "missing", "fact_id": "thesis.model"},
                                {"kind": "changed", "fact_id": "thesis.model", "text": "Trained a model on 60K records"}])
    assert client.post("/api/resume-reviews/DS.pdf/items/0", json={"action": "delete_item"}).json()["status"] == "deleted"
    f = load_facts(env[2])
    assert not any(i.id == "thesis" for i in f.projects)
    assert client.get("/api/resume-reviews").json()["reviews"] == []          # the related "changed" item closed with it


def test_closing_the_review_never_deletes(env):
    client = _review_with(env, [{"kind": "missing", "fact_id": "acme.forecast"}])
    assert client.post("/api/resume-reviews/DS.pdf/done").json() == {"closed": 1}
    assert "acme.forecast" in load_facts(env[2]).index()
