from dataclasses import replace
from pathlib import Path

import pytest

from llm.client import LLMError
from mail.classify import ModelVerdict, classify, load_cases, rule_verdict

CASES = {c["id"]: (c, m) for c, m in load_cases(Path(__file__).parent / "fixtures" / "mail" / "cases.yaml")}


class FakeLLM:
    def __init__(self, answer=None, fail=False):
        self.answer, self.fail, self.calls = answer, fail, []

    def ask(self, task, instructions, data, schema, max_tokens=4000):
        self.calls.append((task, instructions, data, schema))
        if self.fail:
            raise LLMError("down")
        return schema.model_validate(self.answer)


def test_cases_cover_every_category():
    assert {c["expect"] for c, _ in CASES.values()} == {
        "received", "rejection", "assessment", "interview", "request_info", "offer", "suspicious", "other",
        "linkedin_accept", "linkedin_export_ready"}


def test_linkedin_mail_is_handled_by_rules_and_never_sent_to_the_model():
    llm = FakeLLM()
    a = classify(CASES["linkedin_accept"][1], llm)
    e = classify(CASES["linkedin_export"][1], llm)
    assert (a.category, a.by, a.summary_zh) == ("linkedin_accept", "rule", "Taylor 接受了你的 LinkedIn 邀请。")
    assert (e.category, e.by) == ("linkedin_export_ready", "rule")
    assert llm.calls == []


def test_other_mail_goes_to_the_model_as_data():
    _, m = CASES["rejection_plain"]
    llm = FakeLLM({"category": "rejection", "company": "Fabrikam", "role": "AI Engineer New Grad", "deadline": None,
                   "confidence": 0.95, "summary_en": "Declined.", "summary_zh": "被拒。", "suspicious_reason": ""})
    v = classify(m, llm)
    task, instructions, data, schema = llm.calls[0]
    assert task == "email_classify" and schema is ModelVerdict and "Pick exactly one category" in instructions
    assert data.startswith("From: Fabrikam Recruiting <talent@fabrikam.com>") and "move forward with other" in data
    assert (v.category, v.company, v.by, v.suspicious_reason) == ("rejection", "Fabrikam", "model", None)


def test_model_cannot_claim_a_linkedin_category():
    _, m = CASES["other_collab"]
    with pytest.raises(Exception):
        classify(m, FakeLLM({"category": "linkedin_accept", "confidence": 1}))


def test_model_failure_means_ask_the_user():
    assert classify(CASES["offer"][1], FakeLLM(fail=True)) is None


def test_non_linkedin_sender_is_not_a_rule_match():
    _, m = CASES["other_job_alert"]
    assert rule_verdict(m) is None


def test_an_application_systems_account_mail_is_not_an_application_event():
    """2026-12-27: Workday's "Verify your candidate account" (sent when the agent signs up) was read as
    "application received" and marked Invenergy and Relativity submitted."""
    _, base = CASES["other_job_alert"]
    llm = FakeLLM()
    for subject in ("Verify your candidate account", "Security code for your application to Acme"):
        m = replace(base, subject=subject, sender="invenergyllc@otp.workday.com",
                    sender_addr="invenergyllc@otp.workday.com", body="Click this link to confirm your email address")
        v = classify(m, llm)
        assert (v.category, v.by) == ("other", "rule")
    assert llm.calls == []
