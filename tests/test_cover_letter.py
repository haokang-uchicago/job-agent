import json
from contextlib import closing
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from apply.folders import find_folder, folder_for_job, slug
from collect.models import Job
from collect.store import upsert_jobs
from db.database import connect, init_db
from docs_gen.cover_letter import letter_date, write_cover_letter
from docs_gen.factcheck import check_letter
from docs_gen.letter import Header, header_from_kb
from docs_gen.resume_source import ResumeSource, read_resume

ROOT = Path(__file__).parent.parent
HEADER = Header("Alex Example", "Chicago, IL", "alex@example.edu", "(555) 010-0199", {"linkedin": "https://www.linkedin.com/in/alex-example"})
RESUME_TEXT = """Alex Example
Chicago, IL | (555) 010-0199 | alex@example.edu | linkedin.com/in/alex-example | github.com/alex-example
EDUCATION
State University Springfield, IL
M.S. Data Science 09/2026 – Expected 12/2027
PROFESSIONAL EXPERIENCE
Acme Corp Chicago, IL
Data Science Intern 06/2026 – 08/2026
• Built a weekly demand forecast for 120 stores in Python that cut 
stock-outs by 8%
• Explained the forecast to planners 
every week
PROJECTS
Thesis | State University 01/2026 – 05/2026
• Trained a gradient-boosted model on 50K records to 0.91 AUC
"""
SRC = ResumeSource.from_text(RESUME_TEXT, "DS.pdf")
NOW = datetime(2026, 11, 10, 9, 0, tzinfo=ZoneInfo("America/Chicago"))
JD = "Acme Analytics builds forecasting tools for 5,000 retailers. You will build demand models in Python and SQL. " * 5
GOOD = ["I am applying for the Data Science Intern role for Summer 2027. I am an M.S. Data Science student at State University, "
        "and most of my work has been forecasting that changes a decision. That is what I want to learn more of at Acme.",
        "Last summer I was a Data Science Intern at Acme Corp, where I built a weekly demand forecast for 120 stores in Python "
        "that cut stock-outs by 8%. I tested it against the old method, wrote up what changed for the planners, and "
        "walked each store manager through the new numbers so they could trust the forecast before using it in their "
        "weekly orders. The work taught me that a model only matters once the people who use it can check it themselves.",
        "I also trained a gradient-boosted model on 50K records to 0.91 AUC in my thesis project, checking it carefully "
        "for leakage, comparing it against simpler baselines, and explaining each feature to my adviser before using it. "
        "I wrote down every choice I made so that someone else could rerun the whole analysis from the raw files and get "
        "the same answer, which is the habit I would bring to any team that depends on numbers being right.",
        "Acme Analytics builds forecasting tools for 5,000 retailers, and I would like to learn how you keep them reliable "
        "across so many stores while the data keeps changing underneath them. I would bring careful work from the first "
        "query to the last chart, and I would like to learn how your team decides which forecast errors matter most to a "
        "retailer and which ones can safely wait until the next release.",
        "Thank you for your time and consideration. I would welcome the chance to talk."]
SOURCES = [[], ["r9"], ["r13"], [], []]


def test_check_passes_a_good_letter():
    assert check_letter(GOOD, SOURCES, SRC, JD).problems == []


@pytest.mark.parametrize("change,problem", [
    (lambda p, s: p.__setitem__(1, p[1].replace("8%", "12%")), "numbers not in the resume or the posting: 12"),
    (lambda p, s: s.__setitem__(1, ["r99"]), "cites resume lines that do not exist: r99"),
    (lambda p, s: s.__setitem__(2, []), "paragraph 3 has numbers (0.91, 50) but cites no resume line"),
    (lambda p, s: (s.__setitem__(1, []), s.__setitem__(2, []), p.__setitem__(1, "No numbers here. " * 20)), "fewer than 2 resume lines"),
    (lambda p, s: p.__setitem__(4, p[4] + " I will need H-1B sponsorship."), "mentions 'H-1B'"),
    (lambda p, s: p.__setitem__(2, "Short."), "words (aim for 300-380)"),
])
def test_check_catches(change, problem):
    p, s = list(GOOD), [list(x) for x in SOURCES]
    change(p, s)
    assert any(problem in x for x in check_letter(p, s, SRC, JD).problems)


def test_resume_lines_bullets_and_contact():
    """Each bullet is one line even when the PDF wraps it; contact details never reach the model."""
    assert SRC.units["r9"] == "Built a weekly demand forecast for 120 stores in Python that cut stock-outs by 8%"
    assert SRC.units["r10"] == "Explained the forecast to planners every week"        # wrapped line (ends in a space) joined
    assert SRC.units["r11"] == "PROJECTS"
    text = SRC.for_model()
    assert "alex@example.edu" not in text and "555" not in text and "linkedin" not in text and "github" not in text
    assert "r2: Chicago, IL" in text
    assert {"120", "8", "50", "0.91"} <= SRC.numbers()
    assert read_resume(None) is None


def test_posting_numbers_and_years_are_allowed():
    assert check_letter(GOOD, SOURCES, SRC, JD).problems == []                  # 5,000 is the posting's own number
    assert check_letter(GOOD, SOURCES, SRC, "Summer 2027").problems == [
        "numbers not in the resume or the posting: 5000", "paragraph 4 has numbers (5000) but cites no resume line"]


def test_letter_date():
    assert letter_date(NOW) == "November 10, 2026"


# ------------------------------------------------------------ the whole step with a fake model

class FakeLLM:
    def __init__(self, drafts):
        self.drafts, self.calls = drafts, []

    def ask(self, task, instructions, data, schema, max_tokens=4000):
        self.calls.append((task, instructions, data))
        FakeLLM.last_data = data
        return schema.model_validate(self.drafts.pop(0))


def draft(paragraphs, sources):
    return {"re": "Data Science Intern (Summer 2027)", "recipient": ["Acme Analytics University Recruiting", "Acme Analytics"],
            "salutation": "Dear Acme Analytics Recruiting Team,", "company_specifics": ["forecasting tools for 5,000 retailers"],
            "paragraphs": [{"text": t, "sources": s} for t, s in zip(paragraphs, sources)]}


@pytest.fixture
def env(tmp_path):
    db = tmp_path / "agent.db"
    init_db(db)
    with closing(connect(db)) as c:
        upsert_jobs(c, [Job(source="greenhouse", company="Acme Analytics", title="Data Science Intern, Summer 2027",
                            job_type="intern", direction="DS", url="https://boards.greenhouse.io/acme/jobs/1",
                            locations=["Chicago, IL"])], NOW.isoformat())
        c.execute("UPDATE jobs SET jd_text = ?", (JD,))
        c.commit()
        jid = c.execute("SELECT id FROM jobs").fetchone()[0]
    tpl = tmp_path / "template.md"
    tpl.write_text("Five paragraphs. Example letter: ...")
    return db, jid, tpl, tmp_path / "applications"


def test_write_cover_letter_retries_once_with_the_problems(env, tmp_path):
    db, jid, tpl, apps = env
    bad = list(GOOD)
    bad[1] = bad[1].replace("8%", "12%")
    llm = FakeLLM([draft(bad, SOURCES), draft(GOOD, SOURCES)])
    resume = tmp_path / "DS.pdf"
    resume.write_bytes(b"%PDF-1.4 fake")
    with closing(connect(db)) as c:
        r = write_cover_letter(c, llm, jid, NOW, resume=resume, template_path=tpl, apps_root=apps, source=SRC, header=HEADER)
        docs = c.execute("SELECT kind, path, version FROM documents").fetchall()
    assert r.attempts == 2 and r.check.ok and r.pages == 1 and r.review_level == "ok"
    assert "12" in llm.calls[1][1] and "fix every one" in llm.calls[1][1]       # the rewrite was told what was wrong
    data = llm.calls[0][2]
    assert "=== TEMPLATE ===" in data and "Example letter" in data and "alex@example.edu" not in data
    assert "=== RESUME ===" in data and "r9: Built a weekly demand forecast" in data and "=== FACTS ===" not in data
    assert r.folder.name == "2026-11-10_Acme-Analytics_Data-Science-Intern-Summer-2027"
    assert {p.name for p in r.folder.iterdir()} >= {"job.md", "resume.pdf", "cover_letter.pdf", "cover_letter.docx", "drafts"}
    assert "Acme Analytics builds forecasting" in (r.folder / "job.md").read_text()
    saved = json.loads(r.draft_json.read_text())
    assert saved["attempts"] == 2 and saved["check"] == []
    assert [(d["kind"], d["version"]) for d in docs] == [("cover_letter", 1), ("cover_letter", 1)]
    # a second letter for the same job goes in the same folder as version 2
    with closing(connect(db)) as c:
        r2 = write_cover_letter(c, FakeLLM([draft(GOOD, SOURCES)]), jid, NOW, template_path=tpl, apps_root=apps, header=HEADER,
                                source=SRC)
    assert r2.folder == r.folder and r2.version == 2 and find_folder(jid, apps) == r.folder


def test_a_draft_that_stays_wrong_is_kept_and_marked_look(env):
    db, jid, tpl, apps = env
    bad = list(GOOD)
    bad[1] = bad[1].replace("8%", "12%")
    with closing(connect(db)) as c:
        r = write_cover_letter(c, FakeLLM([draft(bad, SOURCES), draft(bad, SOURCES)]), jid, NOW, header=HEADER,
                               template_path=tpl, apps_root=apps, source=SRC)
    assert r.attempts == 2 and not r.check.ok and r.review_level == "look" and r.pdf.exists()


def test_missing_template(env):
    db, jid, tpl, apps = env
    with closing(connect(db)) as c, pytest.raises(FileNotFoundError, match="D48"):
        write_cover_letter(c, FakeLLM([]), jid, NOW, template_path=tpl.parent / "none.md", apps_root=apps, source=SRC, header=HEADER)
    with closing(connect(db)) as c, pytest.raises(FileNotFoundError, match="D61"):     # no resume: no letter
        write_cover_letter(c, FakeLLM([]), jid, NOW, template_path=tpl, apps_root=apps, header=HEADER)


def test_slug_and_same_name_folders(env):
    db, jid, tpl, apps = env
    assert slug("Data Scientist Intern, Summer 2027 (NYC)") == "Data-Scientist-Intern-Summer-2027-NYC"
    with closing(connect(db)) as c:
        a = folder_for_job(c, jid, NOW, apps)
        assert folder_for_job(c, jid, NOW, apps) == a                          # found again, not duplicated


def test_header_comes_from_the_knowledge_base(tmp_path):
    """D62: name, city, phone, email and links are the user's fixed knowledge-base answers."""
    from kb.store import upsert
    db = tmp_path / "agent.db"
    init_db(db)
    with closing(connect(db)) as c:
        with pytest.raises(LookupError, match="Full name"):
            header_from_kb(c)
        for q, a in (("Full name", "Alex Example"), ("City and state", "Chicago, IL"), ("Email", "alex@example.edu"),
                     ("Phone", "+1 (555) 010-0199"), ("LinkedIn profile", "https://www.linkedin.com/in/alex-example")):
            upsert(c, "fixed", q, a, NOW)
        h = header_from_kb(c)
    assert (h.name, h.location, h.email, h.phone) == ("Alex Example", "Chicago, IL", "alex@example.edu", "(555) 010-0199")
    assert h.links == {"linkedin": "https://www.linkedin.com/in/alex-example"}


def test_school_year_from_the_knowledge_base(tmp_path):
    from docs_gen.cover_letter import school_year
    from kb.store import upsert
    db = tmp_path / "agent.db"
    init_db(db)
    with closing(connect(db)) as c:
        assert school_year(c, NOW) is None                                   # no start date: the letter leaves it out
        upsert(c, "fixed", "Education start month / date", "September 2026", NOW)
        assert school_year(c, NOW) == "first-year"
        assert school_year(c, datetime(2027, 9, 1, tzinfo=NOW.tzinfo)) == "second-year"
        assert school_year(c, datetime(2026, 8, 1, tzinfo=NOW.tzinfo)) is None


def test_layout_follows_the_uchicago_guidance(env):
    """D48: left-aligned header (name, city, phone, email, date), recipient, salutation, body,
    Sincerely and the name; no "Re:" line and no links; one page."""
    from pypdf import PdfReader
    db, jid, tpl, apps = env
    with closing(connect(db)) as c:
        r = write_cover_letter(c, FakeLLM([draft(GOOD, SOURCES)]), jid, NOW, template_path=tpl, apps_root=apps,
                               source=SRC, header=HEADER)
    lines = [x.strip() for x in PdfReader(str(r.pdf)).pages[0].extract_text().splitlines() if x.strip()]
    assert lines[:5] == ["Alex Example", "Chicago, IL", "(555) 010-0199", "alex@example.edu", "November 10, 2026"]
    assert lines[5:8] == ["Acme Analytics University Recruiting", "Acme Analytics", "Dear Acme Analytics Recruiting Team,"]
    assert lines[-2:] == ["Sincerely,", "Alex Example"] and not any(x.startswith("Re:") or "linkedin" in x for x in lines)
    assert r.pages == 1
    from docx import Document
    d = Document(str(r.docx))
    assert [p.text for p in d.paragraphs[:5]] == lines[:5] and d.sections[0].left_margin.inches == 1.0
    assert "=== SCHOOL_YEAR ===" in FakeLLM.last_data
