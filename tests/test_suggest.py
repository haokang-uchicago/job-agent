"""Recommended answers for waiting questions (D65): made-up candidate "Alex", a fake model."""
import json
from contextlib import closing
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from apply.suggest import Candidate, Suggested, check, missing, run
from db.database import connect, init_db
from kb.store import Entry, add_pending, upsert
from llm.client import LLMError

NOW = datetime(2026, 12, 20, 9, 0, tzinfo=ZoneInfo("America/Chicago"))
E = {1: Entry(1, "standard", None, "Do you now or in the future require visa sponsorship?", "Yes (H-1B later)", True, 0),
     2: Entry(2, "standard", None, "Will you need sponsorship for this internship itself?", "No (CPT)", True, 0),
     3: Entry(3, "standard", None, "Do you have a non-compete agreement?", "No", False, 0),
     4: Entry(4, "standard", None, "Are you legally authorized to work in the United States?", "Yes (F-1)", True, 0)}
R = {"r1", "r5"}


def C(answer, kb=(), resume=(), warn=""):
    return Candidate(answer=answer, meaning_zh="m", basis_kb=list(kb), basis_resume=list(resume), basis_zh="b", warn_zh=warn)


def test_choice_answers_must_be_options_and_the_best_is_marked():
    q = {"question": "Which option best describes your proficiency?", "field_type": "choice",
         "options": ["Proficient in multiple languages", "Proficient in one language", "Completed coursework"]}
    s = Suggested(key="1", explain_zh="编程水平", candidates=[C("Proficient in multiple languages", resume=["r5", "r99"]),
                                                             C("Expert in everything"), C("Completed coursework", warn="低估了你")])
    out = check(q, s, E, R)
    assert [c["answer"] for c in out["candidates"]] == ["Proficient in multiple languages", "Completed coursework"]
    assert out["best"] == 0 and out["candidates"][0]["basis_resume"] == ["r5"]      # a made-up resume line is dropped


def test_multi_choice_only_form_options():
    q = {"question": "Languages", "field_type": "multi_choice", "options": ["English (ENG)", "Mandarin (MAN)", "Hindi (HIN)"]}
    s = Suggested(key="1", candidates=[C("English (ENG); Mandarin (MAN)"), C("English (ENG); Klingon")])
    out = check(q, s, E, R)
    assert [c["answer"] for c in out["candidates"]] == ["English (ENG); Mandarin (MAN)"]


def test_sensitive_never_from_the_resume_and_never_flips_the_users_answer():
    q = {"question": "Do you require any visas to work in California?", "field_type": "choice", "options": ["Yes", "No"],
         "sensitive": True}
    out = check(q, Suggested(key="1", candidates=[C("No", kb=[1], resume=["r1"]), C("Yes", kb=[1])]), E, R)
    no, yes = out["candidates"]
    assert no["basis_resume"] == [] and "相反" in no["warn_zh"] and out["best"] is None   # a wrong first answer is not "best"
    out = check(q, Suggested(key="1", candidates=[C("Yes", kb=[1]), C("No", kb=[1])]), E, R)
    assert out["best"] == 0


def test_sensitive_without_an_entry_has_no_best():
    q = {"question": "Are you a U.S. person?", "field_type": "choice", "options": ["Yes", "No"], "sensitive": True}
    out = check(q, Suggested(key="1", candidates=[C("No", resume=["r1"])]), E, R)
    assert out["best"] is None and out["candidates"][0]["basis_resume"] == []


def test_now_or_future_not_answered_no_from_an_entry_about_now():
    q = {"question": "Do you now, or will you in the future, require sponsorship?", "field_type": "choice",
         "options": ["Yes", "No"], "sensitive": True}
    out = check(q, Suggested(key="1", candidates=[C("No", kb=[2])]), E, R)
    assert out["best"] is None and out["candidates"][0]["warn_zh"]


def test_personal_has_no_best_and_unknowable_has_no_candidates():
    q = {"question": "Do you consent to AI notetakers?", "field_type": "choice", "options": ["Yes, I consent", "No, I do not consent"],
         "sensitive": True}
    out = check(q, Suggested(key="1", personal=True, candidates=[C("Yes, I consent"), C("No, I do not consent")]), E, R)
    assert out["best"] is None and len(out["candidates"]) == 2 and not out["unknowable"]
    out = check({"question": "High School Name", "field_type": "text"},
                Suggested(key="1", unknowable=True, candidates=[C("Springfield High")]), E, R)
    assert out["candidates"] == [] and out["unknowable"]


class FakeLLM:
    def __init__(self, reply):
        self.reply, self.calls = reply, 0

    def ask(self, task, instructions, data, schema, max_tokens=4000):
        self.calls += 1
        if isinstance(self.reply, Exception):
            raise self.reply
        keys = [q["key"] for q in json.loads(data.split("=== QUESTIONS ===\n")[1].split("\n=== KNOWLEDGE_BASE")[0])]
        return schema.model_validate({"questions": [{"key": k, "explain_zh": "解释", "candidates": [
            {"answer": "No non-compete.", "meaning_zh": "没有", "basis_kb": [1], "basis_zh": "第 1 条"}]} for k in keys]})


def _app(c, app):
    c.execute("INSERT INTO jobs (id, source, company, title, url, first_seen, last_seen, is_open) "
              "VALUES (?, 'manual', 'Acme', 'AI Engineer', 'https://x', ?, ?, 1)", ("j" + app, NOW.isoformat(), NOW.isoformat()))
    c.execute("INSERT INTO applications (id, job_id, status, last_event_at) VALUES (?, ?, 'needs_answer', ?)",
              (app, "j" + app, NOW.isoformat()))


@pytest.fixture
def conn(tmp_path):
    p = tmp_path / "agent.db"
    init_db(p)
    with closing(connect(p)) as c:
        upsert(c, "standard", "Do you have a non-compete agreement?", "No", NOW)
        for app in ("a1", "a2"):
            _app(c, app)
            add_pending(c, "Non-compete/Notice period comments", NOW, app, "text")
        c.commit()
        yield c


def test_run_stores_one_suggestion_per_question_and_reuses_it(conn):
    llm = FakeLLM(None)
    assert run(conn, llm, NOW) == {"groups": 1, "suggested": 1} and llm.calls == 1
    rows = [json.loads(r[0]) for r in conn.execute("SELECT suggestion FROM kb_pending")]
    assert len(rows) == 2 and rows[0]["candidates"][0]["answer"] == "No non-compete." and rows[0]["best"] == 0
    # a new application asks the same question: it gets the suggestion without asking the model
    _app(conn, "a3")
    add_pending(conn, "Non-compete/Notice period comments", NOW, "a3", "text")
    assert missing(conn) == [] and run(conn, llm, NOW)["groups"] == 0 and llm.calls == 1
    assert conn.execute("SELECT count(*) FROM kb_pending WHERE suggestion IS NULL").fetchone()[0] == 0


def test_model_down_leaves_questions_plain(conn):
    assert run(conn, FakeLLM(LLMError("down")), NOW) == {"groups": 1, "suggested": 0}
    assert conn.execute("SELECT count(*) FROM kb_pending WHERE suggestion IS NOT NULL").fetchone()[0] == 0
