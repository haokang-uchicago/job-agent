"""Changing one filled answer on the approve page (D73): only that application's saved answer changes,
an earlier approval becomes void, and with save_kb the answer also goes into the knowledge base."""
import json
from contextlib import closing

import pytest

from apply import submit as SUB
from db.database import connect, init_db
from tests.test_submit import NOW, ready_app
from web.approve_api import EditError, edit_answer


@pytest.fixture
def conn(tmp_path):
    p = tmp_path / "agent.db"
    init_db(p)
    with closing(connect(p)) as c:
        ready_app(c, tmp_path, "a1")
        c.execute("UPDATE form_answers SET options = ? WHERE question_text LIKE 'Do you require%'", (json.dumps(["Yes", "No"]),))
        c.execute("INSERT INTO form_answers (application_id, page, question_text, field_type, options, answer, source) "
                  "VALUES ('a1', 1, 'Languages', 'multi_choice', ?, ?, 'kb_exact')",
                  (json.dumps(["English", "Mandarin", "Spanish"]), json.dumps(["English"])))
        c.commit()
        yield c


def row(conn, q):
    return conn.execute("SELECT * FROM form_answers WHERE question_text = ?", (q,)).fetchone()


def test_edit_text_voids_the_approval_and_logs(conn):
    SUB.approve(conn, ["a1"], NOW)
    assert SUB.approval_state(conn, "a1") == "approved"
    out = edit_answer(conn, row(conn, "First Name")["id"], "  Hao ", False, NOW)
    assert out["answer"] == "Hao" and out["voided"] and out["approval"] == "void"
    r = row(conn, "First Name")
    assert r["answer"] == "Hao" and r["source"] == "user"
    assert SUB.queue(conn) == []                        # not submitted with the old approval
    log = conn.execute("SELECT actor, detail FROM action_log WHERE action = 'answer_edited'").fetchone()
    assert log["actor"] == "user" and json.loads(log["detail"])["old"] == "Alex"
    assert conn.execute("SELECT COUNT(*) FROM kb_entries").fetchone()[0] == 0


def test_choice_must_be_an_option_and_can_go_to_the_kb(conn):
    rid = row(conn, "Do you require sponsorship?")["id"]
    with pytest.raises(EditError):
        edit_answer(conn, rid, "Maybe", False, NOW)
    out = edit_answer(conn, rid, "No", True, NOW)
    kb = conn.execute("SELECT category, question, answer, sensitive FROM kb_entries WHERE id = ?", (out["kb_id"],)).fetchone()
    assert (kb["category"], kb["question"], kb["answer"], kb["sensitive"]) == ("standard", "Do you require sponsorship?", "No", 1)
    assert row(conn, "Do you require sponsorship?")["kb_id"] == out["kb_id"]


def test_multi_choice_saved_as_a_list(conn):
    rid = row(conn, "Languages")["id"]
    out = edit_answer(conn, rid, ["English", "Mandarin"], True, NOW)
    assert out["answer"] == ["English", "Mandarin"]
    assert json.loads(row(conn, "Languages")["answer"]) == ["English", "Mandarin"]
    assert conn.execute("SELECT answer FROM kb_entries WHERE id = ?", (out["kb_id"],)).fetchone()[0] == "English, Mandarin"
    with pytest.raises(EditError):
        edit_answer(conn, rid, ["French"], False, NOW)
    with pytest.raises(EditError):
        edit_answer(conn, rid, [], False, NOW)


def test_refused_for_files_empty_answers_and_other_states(conn):
    with pytest.raises(EditError):
        edit_answer(conn, row(conn, "Resume")["id"], "x.pdf", False, NOW)
    with pytest.raises(EditError):
        edit_answer(conn, row(conn, "First Name")["id"], "  ", False, NOW)
    SUB.RUNNING["a1"] = "submitting"
    try:
        with pytest.raises(EditError) as e:
            edit_answer(conn, row(conn, "First Name")["id"], "Hao", False, NOW)
        assert e.value.status == 409
    finally:
        SUB.RUNNING.pop("a1", None)
    conn.execute("UPDATE applications SET status = 'submitted' WHERE id = 'a1'")
    with pytest.raises(EditError) as e:
        edit_answer(conn, row(conn, "First Name")["id"], "Hao", False, NOW)
    assert e.value.status == 409


def test_answer_api(tmp_path):
    from fastapi.testclient import TestClient
    from agent.config import load_config
    from web.app import create_app
    p = tmp_path / "agent.db"
    init_db(p)
    with closing(connect(p)) as c:
        ready_app(c, tmp_path, "a1")
        c.execute("UPDATE jobs SET is_open = 1")
        c.commit()
    client = TestClient(create_app(load_config(), db_path=p, now=lambda: NOW))
    it = client.get("/api/approve").json()["items"][0]
    first = next(a for a in it["answers"] if a["question"] == "First Name")
    assert first["editable"] and first["answer"] == "Alex"
    assert not next(a for a in it["answers"] if a["kind"] == "file")["editable"]
    assert client.post("/api/answer", json={"id": first["id"], "answer": "Hao"}).json()["answer"] == "Hao"
    assert client.post("/api/answer", json={"id": 9999, "answer": "x"}).status_code == 404
    it = client.get("/api/approve").json()["items"][0]
    assert next(a for a in it["answers"] if a["question"] == "First Name")["source"] == "user"
