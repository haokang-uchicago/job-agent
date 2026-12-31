"""Answer matching (phase 4 step ③): a made-up candidate "Alex", a made-up form, a fake model."""
import json
from contextlib import closing
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from docs_gen.resume_source import ResumeSource
from apply.answers import agrees, is_sensitive, pick_option, plan_answers, save_plan, shortlist
from apply.form import Field, Form
from db.database import connect, init_db
from kb.store import upsert
from llm.client import LLMError

ROOT = Path(__file__).parent.parent
FACTS = ResumeSource.from_text("Alex Example\nalex@example.com | (555) 010-0199\nAcme Corp Chicago, IL\n"
                               "Data Science Intern 06/2026 – 08/2026\n"
                               "• Built a weekly demand forecast for 120 stores in Python that cut stock-outs by 8%\n", "DS.pdf")
NOW = datetime(2026, 11, 10, 9, 0, tzinfo=ZoneInfo("America/Chicago"))
IDS: dict[str, int] = {}
JOB = {"company": "Acme", "title": "Data Science Intern", "job_type": "intern",
       "jd_text": "Acme builds forecasting tools for 5,000 retailers."}


class FakeLLM:
    def __init__(self, **replies):
        self.replies, self.calls = replies, []

    def ask(self, task, instructions, data, schema, max_tokens=4000):
        self.calls.append((task, data))
        r = self.replies.get(task)
        if r is None or isinstance(r, Exception):
            raise r or LLMError("no reply")
        return schema.model_validate(r)


def F(key, label, kind="text", widget="input", required=True, options=(), **kw):
    return Field(key=key, label=label, kind=kind, widget=widget, required=required, options=list(options),
                 selector=f'[id="{key}"]', **kw)


@pytest.fixture
def conn(tmp_path):
    p = tmp_path / "agent.db"
    init_db(p)
    with closing(connect(p)) as c:
        ids = {}
        for cat, q, a in [("fixed", "First name", "Alex"), ("fixed", "Email", "alex@example.com"),
                          ("fixed", "LinkedIn profile", "https://www.linkedin.com/in/alex-example"),
                          ("fixed", "School / university", "State University"),
                          ("fixed", "Field of study / discipline / major", "Data Science (if it is a dropdown: Data Science)"),
                          ("standard", "Are you legally authorized to work in the United States?", "Yes (F-1 student; internships via CPT)"),
                          ("standard", "Will you NOW require visa sponsorship? (asked separately from the future)", "No (F-1: internships on CPT)"),
                          ("standard", "Will you require visa sponsorship IN THE FUTURE? (asked separately from now)", "Yes (H-1B later)"),
                          ("standard", "Gender", "Male"), ("standard", "Race / ethnicity", "Asian"),
                          ("standard", "Have you worked at this company before?", "No"),
                          ("fixed", "Current location (city)", "Springfield, Illinois, United States")]:
            ids[q] = upsert(c, cat, q, a, NOW)
        c.commit()
        IDS.clear()
        IDS.update(ids)
        yield c


def test_pick_option():
    assert pick_option("Yes (F-1 student; internships via CPT)", ["Yes", "No"]) == "Yes"
    assert pick_option("No", ["Yes", "No", "Decline"]) == "No"
    assert pick_option("Asian", ["Asian (Not Hispanic or Latinx)", "White"]) == "Asian (Not Hispanic or Latinx)"
    assert pick_option("Male", ["Female", "Male"]) == "Male"                 # not "Female", which merely contains it
    assert pick_option("Maybe", ["Yes", "No"]) is None
    assert pick_option("Yes", ["Yes, I am", "Yes, I was"]) is None           # two candidates: not plain


def test_a_long_list_is_cut_to_the_options_near_the_answers():
    schools = [f"College {i:04d}" for i in range(3000)] + ["University of Chicago", "Loyola University Chicago"] \
        + [f"Institute {i}" for i in range(200)] + ["Did not attend university", "Other - School Not Listed"]
    sent = shortlist(schools, ["The University of Chicago", "Data Science", "Yes"])
    assert len(sent) == 80 and "University of Chicago" in sent and "Loyola University Chicago" in sent
    assert sent[-1] == "Other - School Not Listed" and "Did not attend university" in sent
    assert sent.index("University of Chicago") < sent.index("Other - School Not Listed")        # the form's order
    assert shortlist(["Yes", "No"], ["Yes"]) == ["Yes", "No"]


def test_sensitive_and_agreement():
    assert is_sensitive(F("q", "Will you require sponsorship?")) and is_sensitive(F("g", "I identify as", section="Diversity"))
    assert not is_sensitive(F("n", "First Name"))
    assert agrees("No - I do not", "No (F-1 ...)") and not agrees("Yes", "No (F-1 ...)") and agrees("Chicago", "No")


def test_exact_answers_need_no_model(conn):
    form = Form(ats="greenhouse", url="u", fields=[
        F("first_name", "First Name"), F("email", "Email", kind="email"),
        F("auth", "Are you legally authorized to work in the United States?", kind="choice", widget="combobox", options=["Yes", "No"]),
        F("g", "Gender", kind="choice", widget="select", required=False, options=["Female", "Male", "Decline"], section="EEO"),
        F("resume", "Resume/CV", kind="file", widget="file"), F("cover_letter", "Cover Letter", kind="file", widget="file", required=False),
        F("tr", "Transcript", kind="file", widget="file", required=False)])
    llm = FakeLLM()
    plan = plan_answers(form, conn, llm, JOB, FACTS)
    assert llm.calls == []
    assert plan.get("first_name").value == "Alex" and plan.get("first_name").source == "kb_exact"
    assert plan.get("auth").value == "Yes" and plan.get("auth").sensitive
    assert plan.get("g").value == "Male"
    assert (plan.get("resume").value, plan.get("cover_letter").value) == ("resume", "cover_letter")   # optional letter attached
    assert plan.get("tr").status == "blank"                                                           # optional, nothing to give (D54)
    assert not plan.needs_answer and plan.review_level() == "look"           # the cover letter is written by the model
    assert plan.review_level(cover_letter_counts=False) == "direct"


def test_model_matches_are_checked(conn):
    ids = IDS
    form = Form(ats="ashby", url="u", fields=[
        F("name", "Legal First Name"), F("li", "LinkedIn URL", kind="url"),
        F("now", "Do you currently require employer sponsorship?", kind="choice", widget="yesno", options=["Yes", "No"]),
        F("future", "Will you in the future require sponsorship (e.g. H-1B)?", kind="choice", widget="yesno", options=["Yes", "No"]),
        F("before", "Have you worked at Acme before?", kind="choice", widget="radio", options=["Yes", "No"]),
        F("school", "School", kind="choice", widget="combobox", searchable=True),
        F("major", "Discipline", kind="choice", widget="combobox", searchable=True),
        F("loc", "Current location", widget="combobox", searchable=True),
        F("race", "Ethnicity", kind="multi_choice", widget="checkboxes", required=False, options=["Asian", "White"], section="Survey"),
        F("heard", "How did you hear about us?", kind="choice", widget="select", options=["LinkedIn", "Other"]),
        F("fake", "Favourite colour", kind="choice", widget="select", options=["Red", "Blue"]),
    ])
    llm = FakeLLM(form_match={"matches": [
        {"key": "name", "kb_id": ids["First name"], "value": "Alex", "confidence": 0.95},
        {"key": "li", "kb_id": ids["LinkedIn profile"], "value": "(private: the program fills this in)", "confidence": 0.95},
        {"key": "now", "kb_id": ids["Will you NOW require visa sponsorship? (asked separately from the future)"], "value": "No", "confidence": 0.95},
        {"key": "future", "kb_id": ids["Will you require visa sponsorship IN THE FUTURE? (asked separately from now)"], "value": "No", "confidence": 0.95},
        {"key": "before", "kb_id": ids["Have you worked at this company before?"], "value": "No", "confidence": 0.9},
        {"key": "school", "kb_id": ids["School / university"], "value": "State University", "confidence": 0.95},
        {"key": "major", "kb_id": ids["Field of study / discipline / major"], "value": "Data Science", "confidence": 0.9},
        {"key": "loc", "kb_id": ids["Current location (city)"], "value": "Springfield", "confidence": 0.9},
        {"key": "race", "kb_id": ids["Race / ethnicity"], "values": ["Asian"], "confidence": 0.95},
        {"key": "heard", "kb_id": None, "note": "no entry"},
        {"key": "fake", "kb_id": 9999, "value": "Red", "confidence": 0.99},
    ]})
    plan = plan_answers(form, conn, llm, JOB, FACTS)
    assert [c[0] for c in llm.calls] == ["form_match", "option_guess", "option_guess"]    # heard, fake: minor (D89)
    assert plan.get("name").value == "Alex" and plan.get("name").source == "kb_semantic"
    assert plan.get("li").value == "https://www.linkedin.com/in/alex-example"
    assert plan.get("now").value == "No" and plan.get("now").problems          # sensitive matches are flagged for a look
    fut = plan.get("future")                                                    # the model turned the user's Yes into No
    assert fut.status == "ask" and fut.value is None and "does not say what your answer says" in fut.note
    assert plan.get("before").value == "No"
    assert plan.get("school").value == "State University" and plan.get("major").value == "Data Science"
    assert plan.get("race").values == ["Asian"]
    assert plan.get("loc").value == "Springfield, Illinois, United States"       # the full answer goes into the search box
    assert plan.get("heard").status == "ask" and plan.get("fake").status == "ask"     # the agent could not pick either
    assert plan.needs_answer and plan.review_level() == "look"
    sent = json.loads(llm.calls[0][1].split("=== QUESTIONS ===\n")[1].split("\n=== KNOWLEDGE_BASE")[0])
    assert {q["key"] for q in sent} == {f.key for f in form.fields}
    assert "alex@example.com" not in llm.calls[0][1] and "linkedin.com/in" not in llm.calls[0][1]   # contact details stay here


@pytest.mark.parametrize("match,why", [
    ({"kb_id": "first", "value": "Maybe", "confidence": 0.99}, "not on the form"),
    ({"kb_id": "first", "value": "Yes", "confidence": 0.6}, "not sure enough"),
    ({"kb_id": None, "open": True}, "sensitive: only your own answer"),
])
def test_sensitive_rules(conn, match, why):
    match = {**match, "key": "q"}
    if match["kb_id"] == "first":
        match["kb_id"] = IDS["Are you legally authorized to work in the United States?"]
    form = Form(ats="lever", url="u", fields=[F("q", "Do you have US work authorization?", kind="choice", widget="radio",
                                                options=["Yes", "No"])])     # (the plain "authorized to work in the US" has a rule)
    plan = plan_answers(form, conn, FakeLLM(form_match={"matches": [match]}), JOB, FACTS)
    assert plan.get("q").status == "ask" and why in plan.get("q").note


def test_now_or_future_is_not_answered_no_from_an_entry_about_now(conn):
    """Nuro, 2026-11-13: "now, or in the future" answered "No" from the entry about now only."""
    now_id = IDS["Will you NOW require visa sponsorship? (asked separately from the future)"]
    later_id = IDS["Will you require visa sponsorship IN THE FUTURE? (asked separately from now)"]
    q = "Do you now, or will you in the future, require sponsorship for employment?"
    form = Form(ats="lever", url="u", fields=[F("a", q, kind="choice", widget="radio", options=["Yes", "No"]),
                                              F("b", q + " (b)", kind="choice", widget="radio", options=["Yes", "No"]),
                                              F("c", "Do you require sponsorship now?", kind="choice", widget="radio", options=["Yes", "No"])])
    plan = plan_answers(form, conn, FakeLLM(form_match={"matches": [
        {"key": "a", "kb_id": now_id, "value": "No", "confidence": 0.95},
        {"key": "b", "kb_id": later_id, "value": "Yes", "confidence": 0.95},
        {"key": "c", "kb_id": now_id, "value": "No", "confidence": 0.95}]}), JOB, FACTS)
    assert plan.get("a").status == "ask" and "asks about the future too" in plan.get("a").note
    assert plan.get("b").value == "Yes" and plan.get("c").value == "No"       # the future entry, and a question about now only


@pytest.mark.parametrize("label,entry,values,refused", [
    ("Will you now or in the future require sponsorship?", "Will you need sponsorship for this internship itself?", ["No"], True),
    ("Will you now or ever require sponsorship?", "Do you NOW require sponsorship?", ["I will not require sponsorship"], True),
    ("Will you now or in the future require sponsorship?", "Do you NOW require sponsorship?", ["Yes, I require sponsorship"], False),
    ("Will you now or in the future require sponsorship?", "Will you require sponsorship IN THE FUTURE?", ["No"], False),
    ("Do you currently require sponsorship?", "Do you NOW require sponsorship?", ["No"], False),
    ("Are you authorized to work in the future?", "Are you authorized to work?", ["No"], False),   # not about sponsorship
])
def test_now_entry_for_later(label, entry, values, refused):
    from apply.answers import now_entry_for_later
    assert now_entry_for_later(label, entry, values) is refused


@pytest.mark.parametrize("label,entry,refused", [
    ("Are you legally authorized to work in the United States for any employer?", "Are you legally authorized to work in the United States?", True),
    ("Are you authorized to work without restriction in the US?", "Are you legally authorized to work in the United States?", True),
    ("Are you authorized to work in the US without requiring visa sponsorship now or in the future?", "Are you legally authorized to work in the United States?", True),
    ("Are you independently authorized to work in the United States without restrictions or time limitations?", "Are you legally authorized to work in the United States?", True),
    ("Are you authorized to work for any employer in the US?", "Are you authorized to work for any employer in the United States?", False),
    ("Are you legally authorized to work in this country?", "Are you legally authorized to work in the United States?", False),
    ("Will you now or in the future require sponsorship?", "Will you now or in the future require visa sponsorship (e.g. H-1B)?", False),
])
def test_plain_entry_for_qualified(label, entry, refused):
    from apply.answers import plain_entry_for_qualified
    assert plain_entry_for_qualified(label, entry) is refused


def test_any_employer_is_not_answered_from_authorized_to_work(conn):
    """Sola, 2026-11-13: "for any employer" got "Yes" from the plain authorized-to-work entry."""
    form = Form(ats="ashby", url="u", fields=[F("q", "Are you legally authorized to work in the United States for any employer?",
                                                kind="choice", widget="yesno", options=["Yes", "No"])])
    plan = plan_answers(form, conn, FakeLLM(form_match={"matches": [
        {"key": "q", "kb_id": IDS["Are you legally authorized to work in the United States?"], "value": "Yes", "confidence": 0.95}]}), JOB, FACTS)
    assert plan.get("q").status == "ask" and "narrower" in plan.get("q").note


def test_any_employer_falls_back_to_the_users_any_employer_entry(conn):
    kb = upsert(conn, "standard", "Are you authorized to work for any employer in the United States?", "No (F-1: CPT for one employer)", NOW)
    form = Form(ats="ashby", url="u", fields=[F("q", "Are you legally authorized to work in the United States for any employer?",
                                                kind="choice", widget="yesno", options=["Yes", "No"])])
    plan = plan_answers(form, conn, FakeLLM(form_match={"matches": [
        {"key": "q", "kb_id": IDS["Are you legally authorized to work in the United States?"], "value": "Yes", "confidence": 0.6}]}), JOB, FACTS)
    q = plan.get("q")
    assert q.status == "ok" and q.value == "No" and q.kb_id == kb and q.problems      # still flagged for a look


def test_sensitive_text_keeps_the_users_words(conn):
    form = Form(ats="lever", url="u", fields=[F("v", "Work authorization status")])
    kb = IDS["Are you legally authorized to work in the United States?"]
    plan = plan_answers(form, conn, FakeLLM(form_match={"matches": [
        {"key": "v", "kb_id": kb, "value": "Yes, I am a citizen", "confidence": 0.9}]}), JOB, FACTS)
    assert plan.get("v").value == "Yes (F-1 student; internships via CPT)"


def test_open_questions_written_from_the_resume_and_checked(conn):
    form = Form(ats="ashby", url="u", fields=[
        F("why", "Why do you want to work at Acme?", kind="long_text", widget="textarea"),
        F("built", "Show us something you've built", kind="long_text", widget="textarea", max_length=200),
        F("extra", "Anything else you'd like to share?", kind="long_text", widget="textarea", required=False)])
    llm = FakeLLM(form_match={"matches": [{"key": k, "open": True} for k in ("why", "built", "extra")]},
                  open_question={"answers": [
                      {"key": "why", "answer": "Acme builds forecasting tools for 5,000 retailers; I built a weekly demand forecast "
                                               "for 120 stores that cut stock-outs by 8%.", "sources": ["r4"]},
                      {"key": "built", "answer": "A churn model on 2 million records that reached 0.99 AUC. " * 4,
                       "sources": ["made.up"]}]})
    plan = plan_answers(form, conn, llm, JOB, FACTS)
    assert [c[0] for c in llm.calls] == ["form_match", "open_question"]
    assert "=== RESUME ===" in llm.calls[1][1] and "alex@example.com" not in llm.calls[1][1] and "555" not in llm.calls[1][1]
    why = plan.get("why")
    assert why.source == "generated" and why.status == "ok" and why.problems == ["written by the model from your resume"]
    built = plan.get("built")
    assert any("numbers not in the resume" in p for p in built.problems)
    assert any("do not exist: made.up" in p for p in built.problems) and any("the form allows 200" in p for p in built.problems)
    assert plan.get("extra").status == "blank" and "D54" in plan.get("extra").note
    assert "extra" not in llm.calls[1][1]                                       # optional open questions are not written


def test_model_down_means_ask_not_guess(conn):
    form = Form(ats="lever", url="u", fields=[F("x", "Preferred name"), F("y", "Pronouns", required=False)])
    plan = plan_answers(form, conn, FakeLLM(), JOB, FACTS)
    assert plan.get("x").status == "ask" and plan.get("y").status == "blank"


def test_save_plan_writes_answers_and_questions_for_the_user(conn):
    conn.execute("INSERT INTO jobs (id, source, company, title, url, first_seen, last_seen) VALUES ('j1', 'manual', 'Acme', 'DS', 'u', 'x', 'x')")
    conn.execute("INSERT INTO applications (id, job_id, status) VALUES ('a1', 'j1', 'preparing')")
    form = Form(ats="greenhouse", url="u", fields=[
        F("first_name", "First Name"),
        F("heard", "How did you hear about us?", kind="choice", widget="select", options=["LinkedIn", "Other"]),
        F("pron", "Pronouns", required=False)])
    plan = plan_answers(form, conn, FakeLLM(form_match={"matches": [{"key": "heard"}, {"key": "pron"}]}), JOB, FACTS)
    pending = save_plan(conn, "a1", form, plan, NOW)
    rows = conn.execute("SELECT question_text, answer, source FROM form_answers WHERE application_id = 'a1' ORDER BY id").fetchall()
    assert [tuple(r) for r in rows] == [("First Name", "Alex", "kb_exact"), ("How did you hear about us?", None, None),
                                        ("Pronouns", None, None)]
    p = conn.execute("SELECT question_text, application_id, options FROM kb_pending WHERE id = ?", (pending[0],)).fetchone()
    assert len(pending) == 1 and p["question_text"] == "How did you hear about us?" and json.loads(p["options"]) == ["LinkedIn", "Other"]
    assert save_plan(conn, "a1", form, plan, NOW) == pending                    # again: replaced, not doubled
    assert conn.execute("SELECT COUNT(*) FROM form_answers WHERE application_id = 'a1'").fetchone()[0] == 3
    # answered by a rule on the next run: the old question leaves the waiting page, with or without new ones
    for a in plan.answers:
        if a.status == "ask":
            a.status, a.value = "ok", "LinkedIn"
    assert save_plan(conn, "a1", form, plan, NOW) == []
    assert conn.execute("SELECT COUNT(*) FROM kb_pending WHERE application_id = 'a1' AND answered_at IS NULL").fetchone()[0] == 0


def test_a_confirmed_wording_is_used_while_its_entries_stay_the_same(conn):
    from kb.store import add_alias, find_alias
    loc = IDS["Current location (city)"]
    add_alias(conn, [loc], "Are you currently living in the San Francisco Bay Area?", "No", NOW)
    form = Form(ats="x", url="u", fields=[F("bay", "Are you currently living in the San Francisco Bay Area?", "choice", "radio",
                                            options=["Yes", "No"])])
    llm = FakeLLM()
    p = plan_answers(form, conn, llm, JOB)
    a = p.answers[0]
    assert (a.value, a.source, a.kb_id, a.status) == ("No", "kb_exact", loc, "ok") and not llm.calls
    # the entry changes (the user moved): the old answer no longer follows from it, so it is worked out again
    conn.execute("UPDATE kb_entries SET answer = 'Oakland, California' WHERE id = ?", (loc,))
    assert find_alias(conn, "Are you currently living in the San Francisco Bay Area?") is None
    p = plan_answers(form, conn, FakeLLM(), JOB)
    assert p.answers[0].status == "ask"


def test_a_company_only_wording_is_for_that_company(conn):
    from kb.store import add_alias, find_alias
    loc = IDS["Current location (city)"]
    add_alias(conn, [loc], "Which office would you prefer?", "No preference", NOW, company="Acme")
    assert find_alias(conn, "Which office would you prefer?", "Acme").answer == "No preference"
    assert find_alias(conn, "Which office would you prefer?", "Globex") is None
    assert find_alias(conn, "Which office would you prefer?") is None


def test_an_alias_needs_real_entries(conn):
    from kb.store import add_alias
    with pytest.raises(ValueError):
        add_alias(conn, [99999], "Anything?", "Yes", NOW)
    with pytest.raises(ValueError):
        add_alias(conn, [], "Anything?", "Yes", NOW)


@pytest.mark.parametrize("label,options,kind,want", [
    ("I have read and agree to the Terms and Conditions", ["I agree"], "checkbox", "I agree"),
    ("Privacy notice", ["I acknowledge", "I do not acknowledge"], "choice", "I acknowledge"),
    ("The Mutual Arbitration Agreement is legally binding ...", ["I Agree I Have Read and Agree to the Mutual Arbitration Agreement"],
     "choice", "I Agree I Have Read and Agree to the Mutual Arbitration Agreement"),
    ("We may use AI notetakers. Do you consent?", ["Yes, I consent", "No, I do not consent"], "choice", "Yes, I consent"),
    ("I certify that the information I provided is true and accurate", ["Yes", "No"], "choice", "Yes"),
    # not agreements, or not ours to agree: never by the rule
    ("Do you now or in the future require visa sponsorship?", ["Yes", "No"], "choice", None),
    ("Are you legally authorized to work in the U.S.? I confirm that ...", ["Yes", "No"], "choice", None),
    ("Are you 18 years of age or older? I certify ...", ["Yes", "No"], "choice", None),
    ("This role requires 25% travel. Do you accept?", ["Yes", "No"], "choice", None),
    ("What is your favourite language?", ["Python", "Go"], "choice", None),
    ("Do you have any agreement with your current employer or any other employer that you had in the past?", ["Yes", "No"],
     "choice", None),
    ("Have you read our privacy notice?", ["Yes", "No"], "choice", "Yes"),
    ("I acknowledge that I will comply with all Intermountain policies, including expectations related to "
     "confidentiality and conflicts of interest.", ["Yes", "No"], "choice", "Yes"),
    ("I certify that I am not related to any current employee of Acme.", ["Yes", "No"], "choice", None),
])
def test_required_agreements_are_agreed_by_rule(label, options, kind, want):
    from apply.answers import consent_option
    assert consent_option(F("k", label, kind, "radio", options=options)) == want
    assert consent_option(F("k", label, kind, "radio", required=False, options=options)) is None   # optional: blank (D54)


def test_demographics_not_in_the_kb_are_declined():
    from apply.answers import decline_option
    f = F("t", "Do you identify as transgender?", "choice", "radio", options=["Yes", "No", "I don't wish to answer"])
    assert decline_option(f) == "I don't wish to answer"
    assert decline_option(F("t", "Do you identify as transgender?", "choice", "radio", options=["Yes", "No"])) is None
    assert decline_option(F("t", "I identify as transgender:", "multi_choice", "checkboxes", section="Voluntary EEOC Demographics",
                            options=["No", "Yes", "I don't wish to answer"])) == "I don't wish to answer"
    assert decline_option(F("s", "Do you require sponsorship?", "choice", "radio", options=["Yes", "No", "Prefer not to say"])) is None


def test_plan_uses_the_rules(conn):
    form = Form(ats="x", url="u", fields=[
        F("terms", "I agree to the terms of service", "checkbox", "checkbox", options=["I agree"]),
        F("trans", "Do you identify as transgender?", "choice", "radio", options=["Yes", "No", "Decline to self-identify"])])
    p = plan_answers(form, conn, FakeLLM(form_match={"matches": []}), JOB)
    assert [(a.value, a.source, a.status) for a in p.answers] == [("I agree", "rule", "ok"), ("Decline to self-identify", "rule", "ok")]
    assert p.review_level() == "direct"


def test_transcript_attached_when_on_file(conn, monkeypatch, tmp_path):
    import apply.answers
    t = tmp_path / "transcript.pdf"
    t.write_bytes(b"%PDF transcript")
    monkeypatch.setattr(apply.answers, "transcript_path", lambda: t)
    form = Form(ats="greenhouse", url="u", fields=[
        F("tr", "Please upload a copy of your unofficial transcript.", kind="file", widget="file"),
        F("ws", "Upload your best work sample", kind="file", widget="file")])
    plan = plan_answers(form, conn, FakeLLM(), JOB, FACTS)
    assert (plan.get("tr").value, plan.get("tr").source, plan.get("tr").status) == ("transcript", "file", "ok")
    assert plan.get("ws").status == "ask"                     # other files are still the user's to give


def test_minor_questions_are_picked_by_the_agent_and_sensitive_ones_still_wait(conn):
    """D89 (2026-12-26): "这种不重要的问题你不用问我了…又不是什么敏感隐私". Capital One's "How Did You Hear About
    Us?" has no LinkedIn option; the agent picks. A sponsorship question with no fitting answer still waits."""
    heard_id = upsert(conn, "standard", "How did you hear about us?", "LinkedIn", NOW)
    form = Form(ats="workday", url="https://x", fields=[
        F("heard", "How Did You Hear About Us?", kind="choice", widget="listbox",
          options=["Capital One Event", "College / University Recruiting", "Contacted by Recruiter", "Internet", "Walk In"]),
        F("visa", "Which visa will you need?", kind="choice", widget="select", options=["H-1B", "O-1", "None"]),
        F("office", "Preferred office", kind="choice", widget="select", required=False, options=["NYC", "Chicago"]),
    ])
    llm = FakeLLM(form_match={"matches": [
        {"key": "heard", "kb_id": heard_id, "value": "Internet", "confidence": 0.72},
        {"key": "visa", "kb_id": None, "note": "no entry"},
        {"key": "office", "kb_id": None, "note": "no entry"},
    ]}, option_guess={"index": 3, "confidence": 0.8})
    plan = plan_answers(form, conn, llm, JOB, FACTS)
    heard = plan.get("heard")
    assert (heard.status, heard.value, heard.source) == ("ok", "Internet", "guessed") and "D89" in heard.note
    guess_data = [d for t, d in llm.calls if t == "option_guess"]
    assert len(guess_data) == 1 and "How did you hear about us?: LinkedIn" in guess_data[0]   # the saved answer is a hint
    assert "School / university: State University" in guess_data[0]             # who the user is rides along
    assert plan.get("visa").status == "ask"                                       # sensitive: only the user's answer
    assert plan.get("office").status == "blank"                                   # optional: still left blank (D54)


def test_a_guess_off_the_list_or_a_model_failure_still_asks(conn):
    form = Form(ats="greenhouse", url="https://x", fields=[
        F("pref", "Preferred contact method", kind="choice", widget="select", options=["Email", "Phone"])])
    llm = FakeLLM(form_match={"matches": [{"key": "pref", "kb_id": None, "note": "no entry"}]},
                  option_guess={"index": 7, "confidence": 0.9})
    assert plan_answers(form, conn, llm, JOB, FACTS).get("pref").status == "ask"
    llm = FakeLLM(form_match={"matches": [{"key": "pref", "kb_id": None, "note": "no entry"}]})
    assert plan_answers(form, conn, llm, JOB, FACTS).get("pref").status == "ask"


def test_the_filler_picks_a_minor_answer_itself_when_no_option_means_the_same():
    """Intermountain, 2026-12-26: "LinkedIn" was in no category of "How did you hear about us?"; D89 lets the
    agent pick a sensible option instead of stopping, never on a sensitive question."""
    from apply.answers import option_chooser
    llm = FakeLLM(form_match={"index": None, "confidence": 0.0}, option_guess={"index": 1, "confidence": 0.6})
    choose = option_chooser(llm, job=JOB)
    hear = F("src", "How Did You Hear About Us?", kind="choice", widget="prompt")
    assert choose(hear, "Linkedin", ["Career Event", "Job Board", "Social Media"]) == 1
    task, data = llm.calls[-1]
    assert task == "option_guess" and "Linkedin" in data and "Acme" in data
    llm.calls.clear()
    visa = F("v", "Will you require visa sponsorship?", kind="choice", widget="prompt")
    assert choose(visa, "No", ["Maybe", "Later"]) is None
    assert [t for t, _ in llm.calls] == ["form_match"]                     # sensitive: never guessed
    optional = F("o", "Preferred office", kind="choice", widget="prompt", required=False)
    assert choose(optional, "Chicago", ["Remote", "Austin"]) is None


def test_a_one_box_acknowledgement_group_is_agreed_to(conn):
    """iManage, 2026-12-26: the privacy notice came as a checkbox group with one box; D68 ticks it."""
    from apply.answers import consent_option
    label = ("By submitting this application, you acknowledge that the data collected during the recruitment process will be "
             "processed in accordance with iManage's Recruitment Privacy Notice. By clicking \u201cI have read and understood "
             "the privacy notice,\u201d you confirm that you have read and agree to the Privacy Notice.")
    box = F("pn", label, "multi_choice", "checkbox", options=["I have read and understood the privacy notice"])
    assert consent_option(box) == "I have read and understood the privacy notice"
    plan = plan_answers(Form(ats="greenhouse", url="u", fields=[box]), conn, FakeLLM(), JOB, FACTS)
    a = plan.get("pn")
    assert (a.status, a.values, a.source) == ("ok", ["I have read and understood the privacy notice"], "rule")
    assert consent_option(F("m", "Which privacy notices have you read?", "multi_choice", "checkbox",
                            options=["US notice", "EU notice"])) is None                  # a real multi-pick
    assert consent_option(F("n", "Privacy notice", "multi_choice", "checkbox", options=["Email me updates"])) is None


def test_questions_answered_once_for_every_wording_need_no_model(conn):
    """2026-12-26: Axos, Bose, Micron, Invenergy waited on questions Hao had already answered; the model was
    unsure the wordings matched. Plain patterns now point at his "(any wording)" entries (D91)."""
    n = datetime(2026, 12, 27, tzinfo=ZoneInfo("America/Chicago"))
    for q, a in [("Have you ever been convicted of a crime (any wording)?", "No"),
                 ("Will you need any accommodation to do the job (any wording)?", "No"),
                 ("Current salary / compensation / CTC / bonus / stock (any wording)", "N/A"),
                 ("Are you bonded to your current employer or school (any wording)?", "No"),
                 ("Desired salary / expected compensation (any wording)", "Negotiable")]:
        upsert(conn, "standard", q, a, n, sensitive=True)
    yn = ["Yes", "No"]
    fields = [
        F("c", "Have you ever been convicted of, plead guilty or no contest to, any criminal offense?", "choice", "radio", options=yn),
        F("acc", "If hired, are there any accommodations the company would need to provide?", "choice", "radio", options=yn),
        F("able", "Are you able to perform the essential functions with or without reasonable accommodation?", "choice", "radio", options=yn),
        F("ctc", "What is your current CTC (Cost to Company)?", "long_text", "textarea"),
        F("rsu", "Current RSUs/Stock Options:", "long_text", "textarea"),
        F("bond", "Are you bonded by your current company/school? If yes, pls state the bond value.", "long_text", "textarea"),
        F("want", "What is your desired annual salary?", "text"),
        F("exp", "What is your Expected CTC (Cost to Company)?", "long_text", "textarea"),
        F("bg", "Do you consent to a criminal background check?", "choice", "radio", options=yn),
    ]
    plan = plan_answers(Form(ats="workday", url="u", fields=fields), conn, FakeLLM(), JOB, FACTS)
    got = {k: (plan.get(k).value, plan.get(k).source) for k in ("c", "acc", "ctc", "rsu", "bond", "want", "exp")}
    assert got == {"c": ("No", "kb_exact"), "acc": ("No", "kb_exact"), "ctc": ("N/A", "kb_exact"),
                   "rsu": ("N/A", "kb_exact"), "bond": ("No", "kb_exact"), "want": ("Negotiable", "kb_exact"),
                   "exp": ("Negotiable", "kb_exact")}
    assert plan.get("able").source != "kb_exact"           # "able to perform ... with accommodation" is another question
    assert plan.get("bg").source != "kb_exact"             # a background-check consent is not a conviction question


def test_current_pay_is_never_answered_with_the_desired_pay(conn):
    from apply.answers import any_wording
    n = datetime(2026, 12, 27, tzinfo=ZoneInfo("America/Chicago"))
    upsert(conn, "standard", "Desired salary / expected compensation (any wording)", "Negotiable", n, sensitive=True)
    entries = {e.id: e for e in __import__("kb.store", fromlist=["all_entries"]).all_entries(conn)}
    assert any_wording(F("p", "What was your previous salary and expected increase?"), entries) is None
    assert any_wording(F("d", "Salary expectations", "text"), entries).answer == "Negotiable"


def test_a_long_statement_with_one_affirming_option_is_agreed_to():
    """TRI and ASM, 2026-12-23: the legal text mentions export control and citizenship, the only option is
    "I have read and understand" / "Yes"; there is nothing else to answer (D68)."""
    from apply.answers import consent_option
    tri = ("Selection criteria should be part of the application process and be provided in writing to all candidates on a "
           "consistent basis. TRI is committed to compliance with U.S. and other applicable export control laws. Under U.S. "
           "export control laws, the release of controlled technology to foreign nationals is deemed to be an export.")
    assert consent_option(F("t", tri, "choice", "radio", options=["I have read and understand the selection criteria."])) \
        == "I have read and understand the selection criteria."
    asm = ("I hereby authorize ASM to contact, obtain and verify the accuracy of information contained in this application "
           "from all previous employers. ASM will require a document confirming my citizenship / residency status.")
    assert consent_option(F("a", asm, "choice", "radio", options=["Yes"])) == "Yes"
    # a short real question with one option is still not answered by the rule
    assert consent_option(F("c", "Are you a U.S. citizen?", "choice", "radio", options=["Yes"])) is None


def test_now_or_future_sponsorship_uses_the_users_now_or_future_answer(conn):
    """ASM, 2026-12-27: "Will you now or in the future require visa sponsorship for employment?" waited although
    Hao's "now or in the future" answer is Yes."""
    from apply.answers import any_wording
    from kb.store import all_entries
    n = datetime(2026, 12, 27, tzinfo=ZoneInfo("America/Chicago"))
    upsert(conn, "standard", "Will you now or in the future require visa sponsorship (e.g. H-1B)?", "Yes", n, sensitive=True)
    entries = {e.id: e for e in all_entries(conn)}
    yn = ["Yes", "No"]
    assert any_wording(F("s", "Will you now or in the future require visa sponsorship for employment?", "choice", "radio", options=yn), entries).answer == "Yes"
    assert any_wording(F("s2", "Do you require sponsorship now or in the future?", "choice", "radio", options=yn), entries).answer == "Yes"
    assert any_wording(F("s3", "Are you authorized to work without sponsorship now or in the future?", "choice", "radio", options=yn), entries) is None
    assert any_wording(F("s4", "Will you now or in the future require sponsorship? (authorized to work without it?)", "choice", "radio", options=yn), entries) is None
    assert any_wording(F("s5", "Do you require sponsorship now?", "choice", "radio", options=yn), entries) is None


def test_can_you_legally_work_here_uses_the_users_yes(conn):
    """Axos, Finastra, 2026-12-28: "can you legally work in this country" is always Hao's Yes, in any wording."""
    from apply.answers import any_wording
    from kb.store import all_entries
    n = datetime(2026, 12, 28, tzinfo=ZoneInfo("America/Chicago"))
    upsert(conn, "standard", "Are you legally authorized to work in the United States?", "Yes", n, sensitive=True)
    entries = {e.id: e for e in all_entries(conn)}
    yn = ["Yes", "No"]
    axos = ("Are you legally permitted to work in the country where this job is located? (Are you legally authorized "
            "to work in the United States for all employers?)")
    assert any_wording(F("a", "Are you authorized to work in the country you are applying?", "choice", "radio", options=yn), entries).answer == "Yes"
    assert any_wording(F("b", "Are you eligible to work in the U.S.?", "choice", "radio", options=yn), entries).answer == "Yes"
    assert any_wording(F("c", "Are you authorized to work in the United States without sponsorship?", "choice", "radio", options=yn), entries) is None
    assert any_wording(F("d", "Are you authorized to work for any employer in the United States?", "choice", "radio", options=yn), entries) is None
    assert any_wording(F("e", axos, "choice", "radio", options=yn), entries) is None      # "all employers": saved for that wording


def test_background_check_consent_uses_the_users_answer(conn):
    """Worldpac, 2026-12-27: Hao answered Yes once for every wording."""
    from apply.answers import any_wording
    from kb.store import all_entries
    n = datetime(2026, 12, 27, tzinfo=ZoneInfo("America/Chicago"))
    upsert(conn, "standard", "Are you willing to consent to a background check (any wording)?", "Yes", n, sensitive=True)
    entries = {e.id: e for e in all_entries(conn)}
    q = "Are you willing to consent to a criminal background check if you are made an offer of employment?"
    assert any_wording(F("b", q, "choice", "radio", options=["Yes", "No"]), entries).answer == "Yes"
    assert any_wording(F("c", "Have you ever failed a background check?", "choice", "radio", options=["Yes", "No"]), entries) is None


def test_the_disability_form_uses_the_users_answer_whatever_its_question_says(conn):
    """Worldpac, 2026-12-27: CC-305's question was only "Please check one of the boxes below:"."""
    n = datetime(2026, 12, 27, tzinfo=ZoneInfo("America/Chicago"))
    upsert(conn, "standard", "Disability status (Form CC-305)", "No, I do not have a disability", n, sensitive=True)
    opts = ["Yes, I have a disability, or have had one in the past",
            "No, I do not have a disability and have not had one in the past", "I do not want to answer"]
    box = F("d", "Please check one of the boxes below:", "multi_choice", "checkboxes", options=opts, section="Self Identify")
    plan = plan_answers(Form(ats="workday", url="u", fields=[box]), conn, FakeLLM(), JOB, FACTS)
    assert plan.get("d").values == [opts[1]]


def test_relatives_connections_and_sanctioned_countries_use_the_users_answers(conn):
    """Hao, 2026-12-27: "我在任何公司都没有亲属什么之类的" — no relatives or connections anywhere, no public-official relatives."""
    from apply.answers import any_wording
    from kb.store import all_entries
    n = datetime(2026, 12, 27, tzinfo=ZoneInfo("America/Chicago"))
    for q, a in [("Are you a relative of a public official (any wording)?", "No"),
                 ("Are you a citizen of a sanctioned country such as Cuba, Iran, North Korea, Syria (any wording)?", "No"),
                 ("Are you related to, or do you know, anyone who works at this company (any wording)?", "No"),
                 ("If yes, give the person's name / relationship (follow-up to a relative or connection question, any wording)", "N/A")]:
        upsert(conn, "standard", q, a, n, sensitive=True)
    e = {x.id: x for x in all_entries(conn)}
    yn = ["Yes", "No"]
    ask = lambda label, kind="choice": any_wording(F("k", label, kind, "radio" if kind == "choice" else "textarea",
                                                     options=yn if kind == "choice" else []), e)
    assert ask("Definitions: Public Official ... Are you a relative of a current Public Official?").question.startswith("Are you a relative of a public")
    assert ask("Are you a citizen of, or do you hold dual citizenship with, Cuba, Iran, North Korea or Syria?").answer == "No"
    assert ask("Do you have any relatives currently employed by Acme?").answer == "No"
    assert ask("Do you have a familial, romantic, or close personal relationship with a current Crowe employee?").answer == "No"
    assert ask("Do you know anyone who currently works at Smartsheet?").answer == "No"
    assert ask("If yes, what is your relationship with this individual? Enter N/A if not applicable.", "long_text").answer == "N/A"
    assert ask("If yes, please state the bond value.", "long_text") is None
    assert ask("Have you previously worked for Acme?") is None


def test_a_plain_name_box_gets_the_full_name(conn):
    """Worldpac's CC-305 asks just "Name"; it sits in a self-identification section, so the model needed 0.85."""
    from apply.answers import any_wording
    from kb.store import all_entries
    n = datetime(2026, 12, 27, tzinfo=ZoneInfo("America/Chicago"))
    upsert(conn, "fixed", "Full name", "Hao Kang", n)
    e = {x.id: x for x in all_entries(conn)}
    assert any_wording(F("n", "Name", "text", section="Voluntary Self-Identification of Disability"), e).answer == "Hao Kang"
    assert any_wording(F("s", "Signature", "text"), e).answer == "Hao Kang"
    assert any_wording(F("r", "Name of your referrer", "text"), e) is None


def test_current_company_is_blank_when_optional_and_the_school_when_required(conn):
    form = Form(ats="x", url="u", fields=[
        F("co", "Current company", required=False),
        F("co2", "What is your current employer?"),
        F("last", "Current or most recent employer", required=False)])
    llm = FakeLLM(form_match={"matches": []})
    p = {a.key: a for a in plan_answers(form, conn, llm, JOB).answers}
    assert (p["co"].value, p["co"].status) == (None, "blank")
    assert (p["co2"].value, p["co2"].source) == ("University of Chicago", "rule")
    assert p["last"].source != "rule"                 # "most recent" still takes the last job
