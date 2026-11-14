"""D64: a lightly tailored resume, only reorderings and the posting's words for what a bullet already says."""
import json
from pathlib import Path

import pytest
from docx import Document

from docs_gen import tailor as T

JOB = {"company": "Moody's", "title": "Applied AI Intern", "jd_text": "retrieval-augmented generation, pandas, predictive models"}


def make_resume(path: Path) -> Path:
    d = Document()
    d.add_paragraph("Alex Example")
    d.add_paragraph("Chicago, IL | alex@example.edu")
    d.add_paragraph("SKILLS")
    p = d.add_paragraph()
    p.add_run("Data: ").bold = True
    p.add_run("Snowflake, MySQL | pandas, XGBoost")
    p = d.add_paragraph()
    p.add_run("LLM: ").bold = True
    p.add_run("MCP, RAG")
    d.add_paragraph("PROFESSIONAL EXPERIENCE")
    d.add_paragraph("Acme Corp\tChicago, IL")
    d.add_paragraph("Data Intern\t06/2026 – 08/2026")
    d.add_paragraph("Built a weekly demand forecast for 120 stores in Python", style="List Paragraph")
    d.add_paragraph("Co-built a RAG agent over 57 documents with 98% citation accuracy", style="List Paragraph")
    d.add_paragraph("PROJECTS")
    d.add_paragraph("Thesis | State University\t01/2026 – 05/2026")
    d.add_paragraph("Trained an XGBoost model on 50K records", style="List Paragraph")
    d.save(path)
    return path


@pytest.fixture
def resume(tmp_path):
    return Document(str(make_resume(tmp_path / "AI_E.docx")))


def test_structure(resume):
    s = T.read_structure(resume)
    assert [(u.id, u.kind) for u in s.units] == [("s1", "skill"), ("s2", "skill"), ("e1", "entry"), ("b1", "bullet"),
                                                 ("b2", "bullet"), ("e2", "entry"), ("b3", "bullet")]
    assert s.by_id()["e1"].text.startswith("Acme Corp") and "Data Intern" in s.by_id()["e1"].text   # both header lines
    assert s.bullets_of("e1") == ["b1", "b2"] and "alex@example.edu" not in s.for_model()


def test_every_rule_is_checked(resume):
    s = T.read_structure(resume)
    text = "\n".join(u.text for u in s.units)
    plan = T.Plan(tailor=True, skill_lines=[T.SkillLine(id="s1", items="MySQL, Snowflake | XGBoost, pandas"),
                                            T.SkillLine(id="s2", items="RAG, MCP, LangChain")],          # added a skill
                  skill_line_order=["s2", "s1"],
                  bullet_orders=[T.EntryOrder(entry="e1", bullets=["b2", "b1"]), T.EntryOrder(entry="e2", bullets=["b1"])],
                  rewrites=[T.Rewrite(id="b2", text="Co-built a retrieval RAG agent over 57 documents with 98% citation accuracy"),
                            T.Rewrite(id="b1", text="Built a weekly demand forecast for 150 stores in Python"),        # number changed
                            T.Rewrite(id="b3", text="Trained a PyTorch model on 50K records")])        # a new tool
    ok, dropped = T.check_plan(plan, s, text)
    assert [x.id for x in ok.skill_lines] == ["s1"] and ok.skill_line_order == ["s2", "s1"]
    assert [x.entry for x in ok.bullet_orders] == ["e1"] and [x.id for x in ok.rewrites] == ["b2"]
    assert any("s2" in d and "not only their order" in d for d in dropped)
    assert any("e2" in d for d in dropped) and any("b1: the numbers changed" in d for d in dropped)
    assert any("b3" in d and "pytorch" in d for d in dropped)


def test_moving_a_skill_between_groups_is_refused(resume):
    s = T.read_structure(resume)
    ok, dropped = T.check_plan(T.Plan(tailor=True, skill_lines=[T.SkillLine(id="s1", items="pandas, Snowflake | MySQL, XGBoost")]), s, "")
    assert ok.skill_lines == [] and dropped


def test_apply_reorders_and_rewords_keeping_the_format(resume, tmp_path):
    s = T.read_structure(resume)
    plan = T.Plan(tailor=True, skill_lines=[T.SkillLine(id="s1", items="MySQL, Snowflake | pandas, XGBoost")],
                  skill_line_order=["s2", "s1"], bullet_orders=[T.EntryOrder(entry="e1", bullets=["b2", "b1"])],
                  rewrites=[T.Rewrite(id="b2", text="Co-built a retrieval RAG agent over 57 documents with 98% citation accuracy")])
    T.apply_plan(resume, s, plan)
    texts = [p.text for p in resume.paragraphs]
    assert texts[3:5] == ["LLM: MCP, RAG", "Data: MySQL, Snowflake | pandas, XGBoost"]
    assert texts[8:10] == ["Co-built a retrieval RAG agent over 57 documents with 98% citation accuracy",
                           "Built a weekly demand forecast for 120 stores in Python"]
    assert resume.paragraphs[4].runs[0].bold and resume.paragraphs[8].style.name == "List Paragraph"
    assert any("bullets reordered" in x for x in T.describe(plan, s))


def test_file_names_carry_the_company():
    assert T.recruiter_name("Hao Kang", "Resume", "Moody's") == "Hao_Kang_Resume_Moodys"
    assert T.recruiter_name("Hao Kang", "Cover_Letter", "Jump Trading") == "Hao_Kang_Cover_Letter_JumpTrading"


class FakeLLM:
    def __init__(self, plan):
        self.plan = plan

    def ask(self, task, instructions, data, schema, max_tokens=4000):
        assert task == "resume_tailor" and "=== RESUME ===" in data and "alex@example.edu" not in data
        return schema.model_validate(self.plan)


def _pdf_for(tmp_path):
    """The direction's PDF, here with the same text as the Word file (LibreOffice is not needed in tests)."""
    pdf = tmp_path / "AI_E.pdf"
    pdf.write_bytes(b"%PDF")
    return pdf


def test_no_tailoring_uses_the_original_named_for_the_company(tmp_path, monkeypatch):
    make_resume(tmp_path / "AI_E.docx")
    pdf = _pdf_for(tmp_path)
    monkeypatch.setattr(T, "_same_text", lambda a, b: True)
    folder = tmp_path / "job"
    folder.mkdir()
    t = T.tailor_resume(FakeLLM({"tailor": False, "reason": "already leads with it"}), JOB, pdf, folder, "Alex Example")
    assert not t.tailored and t.pdf.name == "Alex_Example_Resume_Moodys.pdf" and t.pdf.read_bytes() == b"%PDF"
    assert json.loads((folder / "tailor.json").read_text())["reason"] == "already leads with it"


def test_tailored_resume_is_converted_and_must_stay_one_page(tmp_path, monkeypatch):
    make_resume(tmp_path / "AI_E.docx")
    pdf = _pdf_for(tmp_path)
    monkeypatch.setattr(T, "_same_text", lambda a, b: True)
    plan = {"tailor": True, "reason": "RAG is low", "bullet_orders": [{"entry": "e1", "bullets": ["b2", "b1"]}],
            "rewrites": [{"id": "b2", "text": "Co-built a retrieval RAG agent over 57 documents with 98% citation accuracy"}]}

    def convert(docx, out_dir):
        p = out_dir / (docx.stem + ".pdf")
        p.write_bytes(b"%PDF tailored " + str(len(Document(str(docx)).paragraphs[8].text)).encode())
        return p
    pages = iter([2, 1])                                         # the rewording overflows: only the reordering is kept
    folder = tmp_path / "job"
    folder.mkdir()
    t = T.tailor_resume(FakeLLM(plan), JOB, pdf, folder, "Alex Example", convert=convert, page_count=lambda p: next(pages))
    assert t.tailored and t.pdf.name == "Alex_Example_Resume_Moodys.pdf" and t.docx.exists()
    assert any("one page" in d for d in t.dropped) and all("Reworded" not in c for c in t.changes)
    assert Document(str(t.docx)).paragraphs[8].text.startswith("Co-built a RAG agent")      # reordered, not reworded


def test_word_and_pdf_that_disagree_are_not_tailored(tmp_path, monkeypatch):
    make_resume(tmp_path / "AI_E.docx")
    pdf = _pdf_for(tmp_path)
    monkeypatch.setattr(T, "_same_text", lambda a, b: False)
    folder = tmp_path / "job"
    folder.mkdir()
    t = T.tailor_resume(FakeLLM({"tailor": True}), JOB, pdf, folder, "Alex Example")
    assert not t.tailored and "different" in t.note
