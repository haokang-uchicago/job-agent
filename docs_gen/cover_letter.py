"""Write a cover letter for one job (DESIGN §7.5, D48, D51).

posting + the resume it goes with (D61) + template -> model (task cover_letter, thinking on) -> fact check -> one
rewrite with the problems listed if the check fails -> Word + PDF in the job's folder.

The candidate's experience comes only from that resume, with its email, phone and links removed (the
letter header is added locally). The template (profile/cover_letter_template.md, not in git)
holds the user's own example letter. A draft that still has problems is kept and marked
"look" so the user reviews it; nothing here uploads or submits anything.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, Field

from agent.paths import PROFILE_DIR, ROOT
from apply.folders import APPS_DIR, copy_resume, folder_for_job
from docs_gen.factcheck import Check, check_letter
from docs_gen.resume_source import ResumeSource
from docs_gen.letter import Header, Letter, header_from_kb, page_count, preview_png, render_docx, render_pdf
from llm.client import load_prompt

TEMPLATE_PATH = PROFILE_DIR / "cover_letter_template.md"
JD_LIMIT = 9000


class DraftParagraph(BaseModel):
    text: str
    sources: list[str] = []


class Draft(BaseModel):
    re: str
    recipient: list[str] = Field(min_length=1, max_length=3)
    salutation: str
    paragraphs: list[DraftParagraph] = Field(min_length=3, max_length=6)
    company_specifics: list[str] = []


@dataclass
class Result:
    folder: Path
    pdf: Path
    docx: Path
    preview: Path
    draft_json: Path
    letter: Letter
    check: Check
    pages: int
    version: int
    attempts: int

    @property
    def review_level(self) -> str:                # D: generated text is always at least "look" in phase 4
        return "ok" if self.check.ok and self.pages == 1 else "look"


def job_for_model(job: sqlite3.Row) -> str:
    jd = (job["jd_text"] or "(no job description captured)")[:JD_LIMIT]
    return (f"Company: {job['company']}\nTitle: {job['title']}\nLocation: {job['location'] or 'not stated'}\n"
            f"Type: {'internship' if job['job_type'] == 'intern' else 'full-time new grad'}\n\nJob description:\n{jd}")


def letter_date(now: datetime) -> str:
    return f"{now:%B} {now.day}, {now.year}"


MONTHS = {m: i for i, m in enumerate(("january", "february", "march", "april", "may", "june", "july", "august",
                                      "september", "october", "november", "december"), 1)}
YEARS = ("first-year", "second-year", "third-year")


def school_year(conn: sqlite3.Connection, now: datetime) -> str | None:
    """"first-year" etc. from the knowledge base's program start ("September 2026"), or None."""
    from kb.store import find_exact
    import re
    e = find_exact(conn, "Education start month / date")
    m = re.search(r"([A-Za-z]+)\s+(\d{4})", e.answer) if e else None
    if not m or m.group(1).lower() not in MONTHS:
        return None
    months = (now.year - int(m.group(2))) * 12 + now.month - MONTHS[m.group(1).lower()]
    return YEARS[months // 12] if 0 <= months < 12 * len(YEARS) else None


def _ask(llm, data: str, feedback: list[str] | None) -> Draft:
    instructions = load_prompt("cover_letter")
    if feedback:
        instructions += ("\n\nYour previous draft for this job was rejected by the fact check for these reasons. "
                         "Write it again and fix every one:\n- " + "\n- ".join(feedback))
    return llm.ask("cover_letter", instructions, data, Draft, max_tokens=12000)


def write_cover_letter(conn: sqlite3.Connection, llm, job_id: str, now: datetime,
                       resume: Path | None = None, template_path: Path = TEMPLATE_PATH, apps_root: Path = APPS_DIR,
                       source: ResumeSource | None = None, header: Header | None = None) -> Result:
    """`resume`: the PDF uploaded with this application; the letter may only use what it says (D61).
    The header (name, city, phone, email, links) comes from the knowledge base (D62). `source`: the resume
    already read (tests)."""
    job = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if job is None:
        raise KeyError(f"no job {job_id}")
    if not template_path.exists():
        raise FileNotFoundError(f"missing {template_path}: the cover letter template (D48)")
    if source is None:
        if resume is None or not resume.exists():
            raise FileNotFoundError("no resume for this job: the letter can only use what the resume says (D61)")
        source = ResumeSource.from_pdf(resume)
    header = header or header_from_kb(conn)
    date = letter_date(now)
    year = school_year(conn, now)
    data = (f"=== JOB ===\n{job_for_model(job)}\n\n=== RESUME ===\n{source.for_model()}\n"
            f"=== SCHOOL_YEAR ===\n{year or '(not known: leave the year out)'}\n"
            f"=== TEMPLATE ===\n{template_path.read_text(encoding='utf-8')}\n\n=== LETTER_DATE ===\n{date}\n")
    job_text = f"{job['title']} {job['company']} {job['jd_text'] or ''}"

    draft, check, attempts = None, None, 0
    for feedback in (None, "retry"):
        attempts += 1
        draft = _ask(llm, data, check.problems if feedback else None)
        check = check_letter([p.text for p in draft.paragraphs], [p.sources for p in draft.paragraphs], source, job_text)
        if check.ok:
            break

    letter = Letter(company=job["company"], re=draft.re, date=date, recipient=draft.recipient,
                    salutation=draft.salutation, paragraphs=[p.text for p in draft.paragraphs])
    folder = folder_for_job(conn, job_id, now, apps_root)
    drafts = folder / "drafts"
    drafts.mkdir(exist_ok=True)
    version = 1 + len(list(drafts.glob("cover_letter_v*.json")))
    draft_json = drafts / f"cover_letter_v{version}.json"
    draft_json.write_text(json.dumps({"created": now.isoformat(timespec="seconds"), "job_id": job_id,
                                      "check": check.problems, "attempts": attempts, **draft.model_dump()},
                                     ensure_ascii=False, indent=1), encoding="utf-8")
    pdf = render_pdf(letter, header, folder / "cover_letter.pdf")
    docx = render_docx(letter, header, folder / "cover_letter.docx")
    preview = preview_png(pdf, drafts / f"cover_letter_v{version}.png")
    pages = page_count(pdf)
    if pages != 1:
        check.problems.append(f"{pages} pages: the letter must fit on one page")
    if resume is not None and resume.exists():
        copy_resume(folder, resume)

    app = conn.execute("SELECT id FROM applications WHERE job_id = ?", (job_id,)).fetchone()
    ts = now.isoformat(timespec="seconds")
    for kind, path in (("cover_letter", pdf), ("cover_letter", docx)):
        conn.execute("INSERT INTO documents (application_id, kind, path, version, created_at) VALUES (?, ?, ?, ?, ?)",
                     (app["id"] if app else None, kind, str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path),
                      version, ts))
    conn.commit()
    return Result(folder, pdf, docx, preview, draft_json, letter, check, pages, version, attempts)
