"""apply/polish.py (D74): the user's own short answer polished by the model, checked before it is shown.
Fake model: no network."""
import pytest

from apply.polish import PolishError, PolishOut, polish, problem, segments


class FakeLLM:
    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def ask(self, task, instructions, data, schema, max_tokens=4000):
        self.calls.append((task, instructions, data))
        return PolishOut(**self.replies.pop(0))


DRAFT = "At Jingneng I made an agent that writes research briefs. Before it took like a day, now it is 2 minutes."


def test_polish_returns_text_hint_and_marked_changes():
    llm = FakeLLM({"text": "At Jingneng, I built an agent that writes research briefs, cutting the time from about a day to 2 minutes.",
                   "hint_zh": "可以补一句有多少人在用"})
    out = polish(llm, "Tell us about a time you used AI", DRAFT, "Mural", "AI Engineer Intern")
    assert out["hint_zh"] == "可以补一句有多少人在用"
    assert "".join(p for p, _ in out["segments"]) == out["text"]
    assert any(c for _, c in out["segments"]) and any(not c for _, c in out["segments"])
    task, _, data = llm.calls[0]
    assert task == "answer_polish" and "Mural" in data and DRAFT in data


def test_new_numbers_are_refused_then_retried():
    llm = FakeLLM({"text": "I built an agent used by 40 people that cut a day to 2 minutes."},
                  {"text": "I built an agent that cut a day of work to 2 minutes."})
    out = polish(llm, "q", DRAFT)
    assert out["text"].startswith("I built an agent that cut")
    assert "40" in llm.calls[1][1]                      # told why the first one was rejected


def test_fails_after_two_bad_rewrites():
    bad = {"text": "I saved 95% of the time for 12 analysts over 2 minutes."}
    with pytest.raises(PolishError):
        polish(FakeLLM(bad, bad), "q", DRAFT)


def test_refuses_empty_too_long_and_sensitive():
    with pytest.raises(ValueError):
        polish(FakeLLM(), "q", "   ")
    with pytest.raises(ValueError):
        polish(FakeLLM(), "q", "x" * 7000)
    with pytest.raises(ValueError):
        polish(FakeLLM(), "Will you now or in the future require visa sponsorship?", "No")


def test_checks():
    assert problem("took 1,200 hours", "took 1200 hours") is None
    assert "much longer" in problem("short answer", "word " * 100)
    assert problem("a", "") == "the rewrite is empty"
    assert segments("same words here", "same words here") == [["same words here", False]]


def test_polish_api(tmp_path):
    from fastapi.testclient import TestClient
    from agent.config import load_config
    from db.database import init_db
    from web.app import create_app
    p = tmp_path / "agent.db"
    init_db(p)
    llm = FakeLLM({"text": "I built an agent that writes research briefs in 2 minutes instead of a day.", "hint_zh": ""})
    client = TestClient(create_app(load_config(), db_path=p, manual_options={"llm_factory": lambda: llm, "apps_root": tmp_path}))
    r = client.post("/api/polish", json={"question": "q", "text": DRAFT})
    assert r.status_code == 200 and r.json()["text"].startswith("I built")
    assert client.post("/api/polish", json={"question": "q", "text": ""}).status_code == 400
