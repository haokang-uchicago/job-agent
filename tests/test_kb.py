from contextlib import closing
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import yaml

from db.database import connect, init_db
from kb.seed import Seed, import_seed, load_seed
from kb.store import all_entries, find_exact, looks_sensitive, normalize, upsert

NOW = datetime(2026, 11, 9, 10, 0, tzinfo=ZoneInfo("America/Chicago"))


@pytest.fixture
def conn(tmp_path):
    p = tmp_path / "agent.db"
    init_db(p)
    with closing(connect(p)) as c:
        yield c


def test_normalize():
    assert normalize("  First Name * (required)") == "first name"
    assert normalize("LinkedIn, GitHub or website?") == "linkedin github or website"


@pytest.mark.parametrize("q,sensitive", [
    ("Will you now or in the future require visa sponsorship?", True), ("Are you legally authorized to work in the US?", True),
    ("Desired salary", True), ("Veteran status", True), ("Gender", True), ("Race / ethnicity", True),
    ("I acknowledge the privacy notice", True), ("Do you have a criminal conviction?", True),
    ("Do you now or in the future require sponorship to work in the country?", True),   # a real form's typo
    ("This position may require access to information subject to export controls, such as EAR. Are you any of the following?", True),
    ("First name", False), ("Expected graduation date", False), ("Which cohort?", False), ("Traceability experience", False),
])
def test_looks_sensitive(q, sensitive):
    assert looks_sensitive(q) is sensitive


def test_upsert_updates_same_wording_and_marks_sensitive(conn):
    a = upsert(conn, "fixed", "First name", "Hao", NOW)
    assert upsert(conn, "fixed", "first name *", "Hao", NOW) == a                  # same question, no duplicate
    s = upsert(conn, "standard", "Will you require visa sponsorship?", "Yes", NOW)
    assert [e.sensitive for e in all_entries(conn)] == [False, True] and s != a
    with pytest.raises(ValueError):
        upsert(conn, "company", "Q", "A", NOW)                                        # company entry needs a company
    with pytest.raises(ValueError):
        upsert(conn, "fixed", "Q", "  ", NOW)


def test_the_same_wording_with_another_explanation_is_another_entry(conn):
    from kb.store import add_pending, same_question
    assert same_question("Privacy *", "Read the notice.", "privacy", "read the notice")
    assert not same_question("Privacy", "Read the notice.", "Privacy", "We may send you ads.")
    n = upsert(conn, "standard", "Privacy", "Yes", NOW, description="Read the notice.")
    m = upsert(conn, "standard", "Privacy", "No", NOW, description="We may send you ads.")
    assert n != m and upsert(conn, "standard", "Privacy", "Yes", NOW, description="read the notice") == n
    assert find_exact(conn, "Privacy", description="We may send you ads.").answer == "No"
    assert find_exact(conn, "Privacy") is None                             # an explained entry needs the same explanation
    upsert(conn, "standard", "First name", "Alex", NOW)
    assert find_exact(conn, "First name", description="As on your passport.").answer == "Alex"   # one without matches by wording
    assert add_pending(conn, "Privacy", NOW, description="x") == add_pending(conn, "Privacy", NOW, description="x")
    assert add_pending(conn, "Privacy", NOW, description="x") != add_pending(conn, "Privacy", NOW, description="y")


def test_the_part_of_the_form_tells_generic_questions_apart(conn):
    from kb.store import add_pending, kb_wording, same_question
    assert not same_question("Start date month", None, "Start date month", None, "Education", "Employment")
    assert kb_wording("Start date month", "Education") == "Start date month (Education)"
    assert kb_wording("How did you hear about us?", "Additional information") == "How did you hear about us?"   # only generic parts
    assert kb_wording("School", None) == "School"
    e = add_pending(conn, "Start date month", NOW, application_id=None, section="Education")
    assert add_pending(conn, "Start date month", NOW, section="Employment") != e
    assert add_pending(conn, "Start date month", NOW, section="Education") == e


def test_company_answer_wins_for_that_company(conn):
    upsert(conn, "standard", "First location preference", "Chicago", NOW)
    upsert(conn, "company", "First location preference", "San Francisco", NOW, company="Stripe")
    assert find_exact(conn, "First location preference *", company="Stripe, Inc.").answer == "San Francisco"
    assert find_exact(conn, "First location preference", company="Acme").answer == "Chicago"
    assert find_exact(conn, "First location preference").answer == "Chicago"
    assert find_exact(conn, "Something else") is None


def seed(entries):
    return Seed.model_validate({"entries": entries})


def test_sensitive_needs_confirmation_and_ask_is_never_imported(conn):
    out = import_seed(conn, seed([
        {"q": "First name", "a": "Hao", "cat": "fixed"},
        {"q": "Will you require visa sponsorship?", "a": "Yes", "cat": "standard"},               # recognised, unconfirmed
        {"q": "Gender", "a": "Decline", "cat": "standard", "sensitive": True, "confirmed": True},
        {"q": "Desired salary", "a": "ASK", "cat": "standard", "sensitive": True, "confirmed": True},
        {"q": "Street address", "a": "", "cat": "fixed"},
    ]), NOW)
    assert out == {"imported": 2, "sensitive": 1, "already_there": 0, "skipped_unconfirmed": ["Will you require visa sponsorship?"],
                   "skipped_no_answer": ["Desired salary", "Street address"]}
    assert {e.question for e in all_entries(conn)} == {"First name", "Gender"}
    pending = [r["question_text"] for r in conn.execute("SELECT question_text FROM kb_pending WHERE application_id IS NULL")]
    assert pending == ["Desired salary", "Street address"]                       # open questions to answer early


def test_reimport_keeps_user_edits_and_adds_no_duplicates(conn):
    s = seed([{"q": "First name", "a": "Hao", "cat": "fixed"}, {"q": "Desired salary", "a": "ASK", "cat": "standard"}])
    import_seed(conn, s, NOW)
    conn.execute("UPDATE kb_entries SET answer = 'Hao (edited)'")
    conn.commit()
    out = import_seed(conn, s, NOW)
    assert out["already_there"] == 1 and all_entries(conn)[0].answer == "Hao (edited)"
    assert conn.execute("SELECT COUNT(*) FROM kb_pending").fetchone()[0] == 1


def test_check_mode_writes_nothing(conn):
    out = import_seed(conn, seed([{"q": "First name", "a": "Hao", "cat": "fixed"}]), NOW, commit=False)
    assert out["imported"] == 1 and all_entries(conn) == []


def test_seed_format_errors():
    with pytest.raises(ValueError):
        seed([{"q": "Q", "a": "A", "cat": "company"}])                                  # no company
    with pytest.raises(ValueError):
        seed([{"q": "Q", "a": "A", "cat": "fixed", "note": "x"}])                       # unknown field


def test_real_seed_file_parses_if_present():
    p = Path(__file__).parent.parent / "profile" / "kb_seed.yaml"
    if not p.exists():
        pytest.skip("no profile/kb_seed.yaml on this machine")
    s = load_seed(p)
    assert all(not e.is_sensitive or e.cat != "fixed" or e.q == "Street address / ZIP code" for e in s.entries)
