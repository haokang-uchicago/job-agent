"""Where each auto application stands, for the dashboard (phase 4 step ⑥). Reads only.

    auto_state(conn, cfg, job_id, now)   the job detail panel's 自动申请 view
    auto_tags(conn, cfg, now)            one short tag per job for the job lists
    auto_summary(conn, cfg, now)         the 今天 page's rows (questions, takeovers, filled ones, breaker)

States: unsupported (no adapter for this hiring system yet), idle (not started), queued, preparing
(being filled right now), needs_answer, needs_takeover, ready, done (submitted or later, or dismissed).
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from agent.config import AppConfig
from apply import prepare as prep
from apply.folders import APPS_DIR, find_folder
from kb.store import looks_sensitive, normalize

ATS_NAME = {"greenhouse": "Greenhouse", "lever": "Lever", "ashby": "Ashby", "workday": "Workday", "icims": "iCIMS",
            "smartrecruiters": "SmartRecruiters", "jobvite": "Jobvite", "taleo": "Taleo", "successfactors": "SuccessFactors"}
# Application systems the agent can't fill yet, named from the link's site, so the
# "not supported" button says which one (e.g. Rippling) instead of "this system".
HOST_NAME = {"oraclecloud.com": "Oracle", "ultipro.com": "UKG", "ukg.net": "UKG", "saashr.com": "UKG",
             "workable.com": "Workable", "jobvite.com": "Jobvite", "paylocity.com": "Paylocity",
             "rippling.com": "Rippling", "applytojob.com": "JazzHR", "adp.com": "ADP", "eightfold.ai": "Eightfold",
             "avature.net": "Avature", "jibeapply.com": "Jibe", "dayforcehcm.com": "Dayforce",
             "bamboohr.com": "BambooHR", "taleo.net": "Taleo", "paycomonline.net": "Paycom",
             "recruitingbypaycor.com": "Paycor", "csod.com": "Cornerstone", "successfactors.com": "SuccessFactors",
             "successfactors.eu": "SuccessFactors", "cloud.sap": "SuccessFactors", "brassring.com": "BrassRing",
             "governmentjobs.com": "NEOGOV", "pinpointhq.com": "Pinpoint", "breezy.hr": "Breezy",
             "clearcompany.com": "ClearCompany", "recruitee.com": "Recruitee", "yello.co": "Yello",
             "workatastartup.com": "Work at a Startup", "myworkdayjobs.com": "Workday", "greenhouse.io": "Greenhouse",
             "lever.co": "Lever", "ashbyhq.com": "Ashby", "icims.com": "iCIMS", "smartrecruiters.com": "SmartRecruiters",
             "teamtailor.com": "Teamtailor", "personio.de": "Personio", "personio.com": "Personio"}


def ats_name(ats: str | None, url: str | None) -> str | None:
    """Display name of a job's application system: the known one, else from the link's site, else None."""
    if ats and ats in ATS_NAME:
        return ATS_NAME[ats]
    host = urlparse(url or "").netloc.lower().split(":")[0]
    parts = host.split(".")
    for n in (2, 3):
        if len(parts) >= n and ".".join(parts[-n:]) in HOST_NAME:
            return HOST_NAME[".".join(parts[-n:])]
    return None
OPEN_STATES = ("preparing", "needs_answer", "needs_takeover", "ready")
APPLIED_STATES = ("submitted", "assessment", "interview", "offer", "rejected")   # sent: the job stays listed, tagged (D60)


def supported(url: str) -> bool:
    from apply.adapters import adapter_for
    from apply.adapters.workday import is_workday
    return adapter_for(url or "") is not None or is_workday(url or "")


def running_id() -> str | None:
    return next(iter(prep.PROGRESS), None)


def _positions(conn, cfg: AppConfig, now: datetime) -> dict[str, int]:
    """id (application or job) -> place in line, 1 = next. The one being filled now is not in line."""
    run = running_id()
    order = [i for _, i in prep.queue_order(conn, cfg, now) if i != run]
    return {i: n + 1 for n, i in enumerate(order)}


def takeover_code(reason: str | None) -> str:
    r = reason or ""
    if r.startswith("the form could not be opened"):
        return "form"
    if r.startswith("filling stopped"):
        return "broke"
    if r.startswith("required questions could not be filled"):
        return "stuck"
    if r.startswith("no resume set"):
        return "resume"
    return "other"


def _last_prepared(conn, app_id: str) -> dict:
    row = conn.execute("SELECT detail FROM action_log WHERE application_id = ? AND action = 'prepared' ORDER BY id DESC LIMIT 1",
                       (app_id,)).fetchone()
    try:
        return json.loads(row["detail"]) if row else {}
    except ValueError:
        return {}


def _answer_text(raw: str | None) -> str | None:
    if raw is None:
        return None
    if raw.startswith("["):
        try:
            return "; ".join(json.loads(raw))
        except ValueError:
            pass
    return raw


def open_questions(conn, app_id: str | None = None) -> list[dict]:
    """Open questions from applications, the same question asked by several applications given once
    (answering one answers the others, apply.prepare.answered)."""
    rows = conn.execute(
        """SELECT p.id, p.question_text, p.description, p.section, p.field_type, p.options, p.application_id, p.asked_at, p.suggestion,
                  a.job_id, j.company, j.title
           FROM kb_pending p JOIN applications a ON a.id = p.application_id JOIN jobs j ON j.id = a.job_id
           WHERE p.answered_at IS NULL ORDER BY p.asked_at, p.id""").fetchall()
    groups: dict[str, dict] = {}
    for r in rows:
        # the same wording with another explanation is another question ("Privacy": the notice, or ads)
        key = "\n".join(normalize(x or "") for x in (r["question_text"], r["description"], r["section"]))
        g = groups.get(key)
        if g is None:
            opts = json.loads(r["options"]) if r["options"] else []
            g = groups[key] = {"id": r["id"], "ids": [], "question": r["question_text"], "description": r["description"],
                               "section": r["section"],
                               "field_type": r["field_type"] or "text", "options": opts,
                               "sensitive": looks_sensitive(r["question_text"]) or looks_sensitive((r["description"] or "")[:200]),
                               "apps": [],
                               "company_default": False, "suggestion": None}
        g["ids"].append(r["id"])
        if g["suggestion"] is None and r["suggestion"]:   # recommended answers to pick from (D65, apply/suggest.py)
            try:
                g["suggestion"] = json.loads(r["suggestion"])
            except ValueError:
                pass
        g["apps"].append({"application_id": r["application_id"], "job_id": r["job_id"], "company": r["company"], "title": r["title"]})
        if r["company"] and normalize(r["company"]) and normalize(r["company"]) in key:
            g["company_default"] = True              # names this one company (or its explanation does): kept for it by default
    out = list(groups.values())
    if app_id is not None:
        out = [g for g in out if any(a["application_id"] == app_id for a in g["apps"])]
        for g in out:                                # answer this application's own copy of the question
            g["id"] = next(i for i, a in zip(g["ids"], g["apps"]) if a["application_id"] == app_id)
    for g in out:
        companies = {a["company"] for a in g["apps"]}
        g["one_company"] = companies.pop() if len(companies) == 1 else None
    return out


def _answers(conn, app_id: str, cover_letter_counts: bool) -> dict:
    rows = conn.execute("""SELECT f.question_text, f.field_type, f.answer, f.source, f.sensitive, f.kb_id, k.answer AS kb_answer
                           FROM form_answers f LEFT JOIN kb_entries k ON k.id = f.kb_id
                           WHERE f.application_id = ? ORDER BY f.id""", (app_id,)).fetchall()
    asked = {normalize(r["question_text"]) for r in conn.execute(
        "SELECT question_text FROM kb_pending WHERE application_id = ? AND answered_at IS NULL", (app_id,))}
    counts = {"total": len(rows), "kb_exact": 0, "kb_semantic": 0, "generated": 0, "files": 0, "ask": 0, "blank": 0}
    look, rest = [], []
    for r in rows:
        ans = _answer_text(r["answer"])
        src = r["source"]
        if ans is None:
            counts["ask" if normalize(r["question_text"]) in asked else "blank"] += 1
            continue
        if src == "file":
            counts["files"] += 1
            if ans == "cover_letter" and cover_letter_counts:
                look.insert(0, {"question": r["question_text"], "answer": None, "source": "cover_letter", "sensitive": False})
            else:
                rest.append({"question": r["question_text"], "answer": None, "file": ans})
            continue
        counts[src] = counts.get(src, 0) + 1
        item = {"question": r["question_text"], "answer": ans, "source": src, "sensitive": bool(r["sensitive"])}
        if src == "generated":
            look.append(item)
        elif src == "kb_semantic":
            if r["kb_answer"] and normalize(r["kb_answer"]) != normalize(ans):
                item["kb_answer"] = r["kb_answer"]
            look.append(item)
        else:
            rest.append(item)
    order = {"cover_letter": 0, "generated": 1, "page_filled": 2, "kb_semantic": 3}
    look.sort(key=lambda x: (order.get(x["source"], 9), not x.get("sensitive")))
    return {"counts": counts, "look": look, "rest": rest}


def _page_filled(detail: dict) -> list[dict]:
    out = []
    for s in detail.get("page_filled") or []:
        q, _, v = s.partition(": ")
        out.append({"question": q, "answer": v, "source": "page_filled", "sensitive": False})
    return out


def auto_state(conn: sqlite3.Connection, cfg: AppConfig, job_id: str, now: datetime, apps_root: Path = APPS_DIR) -> dict | None:
    job = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if job is None:
        return None
    app = conn.execute("SELECT * FROM applications WHERE job_id = ?", (job_id,)).fetchone()
    try:
        d = cfg.directions.get(job["direction"]) if job["direction"] else None
    except KeyError:
        d = None
    out = {"ats": ats_name(job["ats"], job["url"]), "supported": supported(job["url"]),
           "resume": d.short if d else None, "application_id": app["id"] if app else None,
           "status": app["status"] if app else None, "queue": None, "progress": None, "questions": [],
           "look": [], "rest": [], "counts": None, "screenshots": [], "takeover": None, "prepared_at": None,
           "stopped": prep.stopped(conn), "request": None, "has_letter": False}
    pos = _positions(conn, cfg, now) if out["supported"] else {}
    if app is None:
        out["state"] = "idle" if out["supported"] else "unsupported"
        if job_id in pos:
            out["queue"] = {"position": pos[job_id], "busy": running_id() is not None}
        return out
    status = app["status"]
    folder = find_folder(job_id, apps_root)
    out["has_letter"] = bool(folder and (folder / "cover_letter.pdf").exists())
    out["prepared_at"] = app["prepared_at"]
    out["request"] = prep.requests(conn).get(app["id"])
    if status not in OPEN_STATES:
        out["state"] = "done"
        return out
    if status == "preparing":
        if app["id"] in prep.PROGRESS:
            out["state"], out["progress"] = "preparing", dict(prep.PROGRESS[app["id"]])
        else:
            out["state"] = "queued"
            if app["id"] in pos:
                out["queue"] = {"position": pos[app["id"]], "busy": running_id() is not None}
        return out
    out["state"] = status
    a = _answers(conn, app["id"], cfg.preferences.application.cover_letter_needs_look)
    detail = _last_prepared(conn, app["id"])
    out["counts"] = a["counts"]
    letter = [x for x in a["look"] if x["source"] == "cover_letter"]
    out["look"] = letter + _page_filled(detail) + [x for x in a["look"] if x["source"] != "cover_letter"]
    out["rest"] = a["rest"]
    out["questions"] = open_questions(conn, app["id"])
    n = conn.execute("SELECT COUNT(*) FROM documents WHERE application_id = ? AND kind = 'screenshot'", (app["id"],)).fetchone()[0]
    out["screenshots"] = [f"/api/applications/{app['id']}/screenshots/{i}" for i in range(n)]
    if status == "needs_takeover":
        reason = app["takeover_reason"] or ""
        out["takeover"] = {"code": takeover_code(reason), "detail": reason.split(": ", 1)[1] if ": " in reason else reason}
    return out


def auto_tags(conn: sqlite3.Connection, cfg: AppConfig, now: datetime) -> dict[str, dict]:
    """job id -> {"state", "n"}: n is the place in line (queued) or the number of open questions (needs_answer).
    A job already applied to is {"state": "applied", "date": "YYYY-MM-DD..."} (D60)."""
    tags: dict[str, dict] = {}
    run = running_id()
    open_q = dict(conn.execute("""SELECT application_id, COUNT(*) FROM kb_pending WHERE answered_at IS NULL
                                  AND application_id IS NOT NULL GROUP BY application_id""").fetchall())
    apps = conn.execute(f"SELECT id, job_id, status FROM applications WHERE status IN ({','.join('?' * len(OPEN_STATES))})",
                        OPEN_STATES).fetchall()
    pos = _positions(conn, cfg, now)
    for a in apps:
        if a["status"] == "preparing":
            tags[a["job_id"]] = {"state": "preparing"} if a["id"] == run else {"state": "queued", "n": pos.get(a["id"])}
        elif a["status"] == "needs_answer":
            tags[a["job_id"]] = {"state": "needs_answer", "n": open_q.get(a["id"], 0)}
        else:
            tags[a["job_id"]] = {"state": a["status"]}
    for a in conn.execute(f"""SELECT job_id, COALESCE(submitted_at, last_event_at) AS d FROM applications
                              WHERE status IN ({','.join('?' * len(APPLIED_STATES))})""", APPLIED_STATES):
        tags[a["job_id"]] = {"state": "applied", "date": a["d"]}
    for i, n in pos.items():
        if i not in tags and not conn.execute("SELECT 1 FROM applications WHERE id = ?", (i,)).fetchone():
            tags.setdefault(i, {"state": "queued", "n": n})       # an eligible job with no application yet
    return tags


def auto_summary(conn: sqlite3.Connection, cfg: AppConfig, now: datetime) -> dict:
    rows = conn.execute(f"""SELECT a.id, a.job_id, a.status, a.takeover_reason, j.company, j.title FROM applications a
                            JOIN jobs j ON j.id = a.job_id WHERE a.status IN ('needs_answer', 'needs_takeover', 'ready')
                            ORDER BY a.last_event_at""").fetchall()
    waiting = [r for r in rows if r["status"] == "needs_answer"]
    groups = open_questions(conn)
    out = {"waiting": {"apps": len(waiting), "questions": len(groups),
                       "companies": [r["company"] for r in waiting]},
           "takeover": [{"job_id": r["job_id"], "company": r["company"], "title": r["title"], "code": takeover_code(r["takeover_reason"])}
                        for r in rows if r["status"] == "needs_takeover"],
           "ready": [], "stopped": prep.stopped(conn)}
    for r in rows:
        if r["status"] == "ready":
            a = _answers(conn, r["id"], cfg.preferences.application.cover_letter_needs_look)
            look = len(a["look"]) + len(_page_filled(_last_prepared(conn, r["id"])))
            out["ready"].append({"job_id": r["job_id"], "company": r["company"], "title": r["title"], "look": look})
    run = running_id()
    if run:
        j = conn.execute("SELECT j.id, j.company, j.title FROM applications a JOIN jobs j ON j.id = a.job_id WHERE a.id = ?",
                         (run,)).fetchone()
        out["preparing"] = {"job_id": j["id"], "company": j["company"], "title": j["title"], **prep.PROGRESS.get(run, {})} if j else None
    else:
        out["preparing"] = None
    return out
