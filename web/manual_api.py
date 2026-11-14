"""手动申请 view of the job panel (phase 3, mockup confirmed 2026-11-09).

GET  /api/jobs/{id}/manual             materials (apply link, resume, cover letter state, folder) + common answers
GET  /api/jobs/{id}/file/{name}        download resume.pdf / cover_letter.pdf / cover_letter.docx (fixed names only)
POST /api/jobs/{id}/cover-letter       write a cover letter now (about 30 s; one at a time per job)
POST /api/jobs/{id}/open-folder        open the job's applications/ folder in Finder / Explorer (D51)
"我已提交" uses POST /api/jobs/{id}/applied (web/applications.py), which also links the folder's
documents to the new application. Nothing here fills or submits a form.
"""
from __future__ import annotations

import json
import platform
import re
import sqlite3
import subprocess
import threading
from datetime import datetime
from pathlib import Path
from typing import Callable

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from agent.config import AppConfig
from agent.paths import ROOT
from apply.folders import APPS_DIR, find_folder, folder_for_job
from db.database import connect
from kb.store import all_entries

GROUPS = [   # (key, pattern on the question) for the common answers; anything else is found by search
    ("contact", r"\bname\b|e-?mail|phone|linkedin|github|website|portfolio|city|country|located"),
    ("education", r"school|university|degree|field of study|major|graduation|gpa|education"),
    ("authorization", r"authori[sz]|eligib|sponsor|visa|citizen|clearance"),
    ("eeo", r"gender|hispanic|latino|race|ethnic|veteran|disabilit|pronoun"),
]
FILES = {"resume.pdf": "application/pdf", "cover_letter.pdf": "application/pdf",
         "cover_letter.docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
ATS_NAME = {"greenhouse": "Greenhouse", "lever": "Lever", "ashby": "Ashby", "workday": "Workday", "icims": "iCIMS",
            "smartrecruiters": "SmartRecruiters"}


def group_answers(entries) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {k: [] for k, _ in GROUPS}
    out["other"] = []
    for e in entries:
        if e.category == "company":
            continue
        key = next((k for k, rx in GROUPS if re.search(rx, e.question, re.I)), "other")
        out[key].append({"id": e.id, "question": e.question, "answer": e.answer, "sensitive": e.sensitive})
    return out


def cover_letter_state(folder: Path | None) -> dict | None:
    if folder is None or not (folder / "cover_letter.pdf").exists():
        return None
    drafts = sorted((folder / "drafts").glob("cover_letter_v*.json"), key=lambda p: int(re.search(r"v(\d+)", p.name)[1]))
    d = json.loads(drafts[-1].read_text(encoding="utf-8")) if drafts else {}
    from docs_gen.letter import page_count
    words = len(" ".join(p["text"] for p in d.get("paragraphs", [])).split())
    return {"version": len(drafts), "created": d.get("created"), "words": words,
            "pages": page_count(folder / "cover_letter.pdf"), "problems": d.get("check", []),
            "docx": (folder / "cover_letter.docx").exists()}


def make_router(cfg: AppConfig, db_path: Path, now: Callable[[], datetime], llm_factory: Callable[[], object] | None = None,
                apps_root: Path = APPS_DIR, opener: Callable[[Path], None] | None = None,
                template_path: Path | None = None,
                source_loader: Callable[[object], object] | None = None) -> APIRouter:
    r = APIRouter()
    busy: set[str] = set()
    lock = threading.Lock()

    def db() -> sqlite3.Connection:
        return connect(db_path)

    def job_or_404(conn, job_id):
        job = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if job is None:
            raise HTTPException(404, "no such job")
        return job

    def resume_path(job) -> Path | None:
        try:
            d = cfg.directions.get(job["direction"]) if job["direction"] else None
        except KeyError:
            d = None
        return ROOT / d.resume if d and d.resume and (ROOT / d.resume).exists() else None

    def used_resume(job_id: str, job) -> Path | None:
        """The resume this job's application uses (tailored for it, D64), else the direction's."""
        folder = find_folder(job_id, apps_root)
        if folder and (folder / "resume.pdf").exists():
            return folder / "resume.pdf"
        return resume_path(job)

    @r.get("/api/jobs/{job_id}/manual")
    def manual(job_id: str) -> dict:
        conn = db()
        try:
            job = job_or_404(conn, job_id)
            entries = all_entries(conn)
        finally:
            conn.close()
        folder = find_folder(job_id, apps_root)
        resume = resume_path(job)
        d = None
        if job["direction"]:
            try:
                d = cfg.directions.get(job["direction"])
            except KeyError:
                d = None
        return {
            "apply_url": job["url"], "ats": ATS_NAME.get(job["ats"] or "", None),
            "resume": {"label": d.display if d else None, "available": bool(resume or (folder and (folder / "resume.pdf").exists()))},
            "cover_letter": cover_letter_state(folder), "writing": job_id in busy,
            "folder": str(folder.relative_to(ROOT)) if folder and folder.is_relative_to(ROOT) else (str(folder) if folder else None),
            "answers": group_answers(entries),
        }

    @r.get("/api/jobs/{job_id}/file/{name}")
    def file(job_id: str, name: str):
        if name not in FILES:
            raise HTTPException(404, "no such file")
        conn = db()
        try:
            job = job_or_404(conn, job_id)
        finally:
            conn.close()
        folder = find_folder(job_id, apps_root)
        path = folder / name if folder else None
        if name == "resume.pdf" and (path is None or not path.exists()):
            path = resume_path(job)                 # not applied yet: the current resume for this direction
        if path is None or not path.exists():
            raise HTTPException(404, "not there yet")
        nice = re.sub(r"[^A-Za-z0-9]+", "_", f"{job['company']} {name.split('.')[0]}").strip("_")
        return FileResponse(path, media_type=FILES[name], filename=f"{nice}.{name.split('.')[-1]}")

    @r.post("/api/jobs/{job_id}/cover-letter")
    def write(job_id: str) -> dict:
        with lock:
            if job_id in busy:
                raise HTTPException(409, "already writing a cover letter for this job")
            busy.add(job_id)
        try:
            from docs_gen.cover_letter import TEMPLATE_PATH, write_cover_letter
            conn = db()
            try:
                job = job_or_404(conn, job_id)
                res = write_cover_letter(conn, (llm_factory or _llm(cfg))(), job_id, now(),
                                         resume=used_resume(job_id, job), template_path=template_path or TEMPLATE_PATH,
                                         apps_root=apps_root, source=source_loader(job) if source_loader else None)
                conn.execute("INSERT INTO action_log (ts, actor, action, detail) VALUES (?, 'user', 'cover_letter', ?)",
                             (now().isoformat(timespec="seconds"),
                              json.dumps({"job_id": job_id, "version": res.version, "ok": res.check.ok})))
                conn.commit()
            finally:
                conn.close()
        except FileNotFoundError as e:
            raise HTTPException(400, str(e)) from e
        except Exception as e:                       # the model failed twice, the key is wrong ...
            raise HTTPException(502, f"could not write the letter: {e}") from e
        finally:
            busy.discard(job_id)
        return {"version": res.version, "ok": res.check.ok, "problems": res.check.problems}

    @r.post("/api/jobs/{job_id}/open-folder")
    def open_folder(job_id: str) -> dict:
        conn = db()
        try:
            job_or_404(conn, job_id)
            folder = folder_for_job(conn, job_id, now(), apps_root)
        finally:
            conn.close()
        (opener or _open)(folder)
        return {"folder": str(folder)}

    return r


def _llm(cfg: AppConfig):
    def make():
        from llm.client import from_env
        return from_env(cfg.models)
    return make


def _open(folder: Path) -> None:
    """Show the folder in Finder / Explorer. Only ever a folder under applications/."""
    if platform.system() == "Windows":
        import os
        os.startfile(folder)                         # noqa: S606
    else:
        subprocess.run(["open", str(folder)], check=False)
