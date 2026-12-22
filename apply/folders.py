"""One folder per application (D51): applications/<date>_<Company>_<Title>/ in the project root, not in git.

The folder belongs to a job: a hidden `.job_id` file inside says which, so the folder made when
the cover letter was written is the same one the application later uses. It holds job.md (link,
place, pay, the full JD, readable after the posting closes), the resume used (a copy), the cover
letter (final PDF and Word, drafts in drafts/), and from phase 4 answers.md and screenshots/.
Form-filling accuracy tests (D40) go under applications/_tests/.
"""
from __future__ import annotations

import re
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

from agent.paths import ROOT

APPS_DIR = ROOT / "applications"
TRANSCRIPT = ROOT / "profile" / "documents" / "transcript.pdf"   # the user's unofficial transcript, sent when a form asks for one
TESTS_DIR = APPS_DIR / "_tests"
MARKER = ".job_id"


def slug(s: str, limit: int = 40) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "-", s).strip("-")
    return s[:limit].rstrip("-") or "untitled"


def find_folder(job_id: str, root: Path = APPS_DIR) -> Path | None:
    if not root.exists():
        return None
    for marker in root.glob(f"*/{MARKER}"):
        if marker.read_text(encoding="utf-8").strip() == job_id:
            return marker.parent
    return None


def folder_for_job(conn: sqlite3.Connection, job_id: str, now: datetime, root: Path = APPS_DIR) -> Path:
    """The job's folder, created (with job.md) the first time."""
    if (found := find_folder(job_id, root)) is not None:
        return found
    job = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if job is None:
        raise KeyError(f"no job {job_id}")
    base = root / f"{now:%Y-%m-%d}_{slug(job['company'], 30)}_{slug(job['title'])}"
    folder, n = base, 2
    while folder.exists():                         # two different jobs with the same name on one day
        folder, n = base.with_name(f"{base.name}-{n}"), n + 1
    folder.mkdir(parents=True)
    (folder / MARKER).write_text(job_id, encoding="utf-8")
    write_job_md(folder, job, now)
    return folder


def write_job_md(folder: Path, job: sqlite3.Row, now: datetime) -> Path:
    pay = ""
    if job["pay_min"] or job["pay_max"]:
        lo, hi = job["pay_min"] or job["pay_max"], job["pay_max"] or job["pay_min"]
        pay = f"${lo:,.0f}" + (f"-${hi:,.0f}" if hi != lo else "") + f" / {job['pay_unit'] or '?'}"
    lines = [
        f"# {job['company']} - {job['title']}",
        "",
        f"- Link: {job['url']}",
        f"- Location: {job['location'] or 'not stated'}",
        f"- Type: {'internship' if job['job_type'] == 'intern' else 'full-time' if job['job_type'] else 'not stated'}",
        f"- Pay: {pay or 'not stated'}",
        f"- Posted: {(job['posted_at'] or '')[:10] or 'unknown'}; first seen by the agent: {job['first_seen'][:10]}",
        f"- Folder created: {now:%Y-%m-%d %H:%M}",
        "",
        "## Job description",
        "",
        job["jd_text"] or "(no JD text was captured; open the link)",
        "",
    ]
    p = folder / "job.md"
    p.write_text("\n".join(lines), encoding="utf-8")
    return p


def copy_resume(folder: Path, resume: Path) -> Path:
    """A copy of the resume used, so a later resume change does not alter this application's record."""
    dest = folder / "resume.pdf"
    shutil.copy2(resume, dest)
    return dest


def upload_copies(folder: Path, full_name: str | None, files: dict[str, Path], company: str | None = None) -> dict[str, Path]:
    """Copies named for the recruiter: the system shows them the file name, and "resume.pdf" says
    nothing. With `company` (D64) they carry it and sit in the job's folder itself
    ("Alex_Example_Resume_Moodys.pdf"); without, in <folder>/upload/ ("Alex_Example_Resume.pdf").
    Missing files are left out."""
    who = re.sub(r"[^A-Za-z0-9]+", "_", full_name or "").strip("_")
    co = "".join(w[:1].upper() + w[1:] for w in re.findall(r"[A-Za-z0-9]+", re.sub(r"['’]", "", company or "")))
    names = {"resume": "Resume", "cover_letter": "Cover_Letter", "transcript": "Unofficial_Transcript"}
    out = {}
    for kind, src in files.items():
        if src is None or not Path(src).exists():
            continue
        stem = f"{who + '_' if who else ''}{names.get(kind, kind)}" + (f"_{co}" if co else "")
        dest = (folder if co else folder / "upload") / f"{stem}{Path(src).suffix}"
        if Path(src).resolve() == dest.resolve():
            out[kind] = dest
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        out[kind] = dest
    return out
