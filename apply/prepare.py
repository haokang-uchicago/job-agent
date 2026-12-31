"""Prepare applications on their own (DESIGN §6, §7.2, D4, D56). Phase 4 step ⑤.

Which jobs: open, not dismissed, first seen after the baseline (new), with a direction and a score,
no application yet, a form an adapter can fill (phase 4: Greenhouse, Lever, Ashby), not
"citizenship required", and for full-time roles not "explicitly no sponsorship" (D8, D24:
internships stay, CPT). Best score first; `application.auto_prepare_min_score` and
`daily_prepare_limit` in preferences.yaml are off unless the user sets them.
`auto_prepare_directions` limits it to some directions and `auto_prepare_old_jobs` lets jobs from
before the baseline in too (D63).

One application, in order:
  preparing -> cover letter (if not written yet) -> resume and letter copied for upload -> open the
  form -> read -> answers -> fill, read back, screenshot -> save answers, questions, documents ->
  needs_answer   a question only the user can answer (kb_pending; the app resumes once answered)
  needs_takeover the form could not be opened or filled (the reason is saved; the manual view stays)
  ready          everything filled: review level and content fingerprint saved, waiting for approval
Nothing here submits: the browser cannot, and submission is apply/submit.py's alone (phase 5).
Every step is written to action_log.
"""
from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from agent.config import AppConfig
from agent.paths import ROOT
from apply.folders import APPS_DIR, copy_resume, folder_for_job, upload_copies
from collect.store import get_baseline, latest_full_run, missed_latest_full_run
from docs_gen.resume_source import read_resume
from kb.store import find_exact, same_question

log = logging.getLogger("job-agent.prepare")

# What the application being prepared right now is doing, for the dashboard (same process as the
# scheduler under `agent run`): {app_id: {"step": ..., "done": n, "total": m}}.
PROGRESS: dict[str, dict] = {}
REQUESTS_KEY = "prepare_requests"      # settings: {app_id: {"visible": bool, "at": ts}} -- "start now" from the dashboard
STOPPED_KEY = "prepare_stopped"        # settings: {"at": ts, "reason": ...} -- the circuit breaker tripped (§9.3)
BUSY_KEY = "workday_busy"              # settings: {server: until ts} -- a Workday server keeping us out (D88, D90)
BUSY_HOURS = 3
BUSY_WORDS = ("human check", "limiting requests")


def _setting(conn, key: str):
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    try:
        return json.loads(row["value"]) if row else None
    except ValueError:
        return None


def _put_setting(conn, key: str, value) -> None:
    if value is None:
        conn.execute("DELETE FROM settings WHERE key = ?", (key,))
    else:
        conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                     (key, json.dumps(value, ensure_ascii=False)))


def _server(url: str) -> str | None:
    from urllib.parse import urlparse
    from apply.adapters.workday import is_workday
    from collect.sources.workday import server_of
    return server_of(urlparse(url).netloc) if is_workday(url) else None


def busy_servers(conn, now: datetime) -> set[str]:
    """Workday servers that kept us out within the last few hours: their jobs wait instead of opening (D90)."""
    busy = _setting(conn, BUSY_KEY) or {}
    return {s for s, until in busy.items() if until > now.isoformat(timespec="seconds")}


def _mark_busy(conn, server: str, now: datetime) -> None:
    busy = {s: u for s, u in (_setting(conn, BUSY_KEY) or {}).items() if u > now.isoformat(timespec="seconds")}
    busy[server] = (now + timedelta(hours=BUSY_HOURS)).isoformat(timespec="seconds")
    _put_setting(conn, BUSY_KEY, busy)


def requests(conn) -> dict[str, dict]:
    return _setting(conn, REQUESTS_KEY) or {}


def request_now(conn, app_id: str, visible: bool | None, now: datetime) -> None:
    """The user asked for this application to be prepared next (optionally watching or not). The caller commits."""
    reqs = requests(conn)
    reqs[app_id] = {"visible": visible, "at": now.isoformat(timespec="seconds")}
    _put_setting(conn, REQUESTS_KEY, reqs)


def _drop_request(conn, app_id: str) -> None:
    reqs = requests(conn)
    if reqs.pop(app_id, None) is not None:
        _put_setting(conn, REQUESTS_KEY, reqs or None)


def stopped(conn) -> dict | None:
    return _setting(conn, STOPPED_KEY)


def clear_stopped(conn) -> None:
    _put_setting(conn, STOPPED_KEY, None)


def _log(conn, now: datetime, action: str, app_id: str | None, detail: dict) -> None:
    conn.execute("INSERT INTO action_log (ts, actor, action, application_id, detail) VALUES (?, 'agent', ?, ?, ?)",
                 (now.isoformat(timespec="seconds"), action, app_id, json.dumps(detail, ensure_ascii=False)))


# ---------------------------------------------------------------- which jobs

def eligible_jobs(conn: sqlite3.Connection, cfg: AppConfig, now: datetime) -> list[sqlite3.Row]:
    from apply.adapters import adapter_for
    base = get_baseline(conn)
    latest = latest_full_run(conn)
    if base is None:                                  # no baseline yet: nothing counts as new
        return []
    prefs = cfg.preferences.application
    rows = conn.execute(
        """SELECT j.* FROM jobs j LEFT JOIN applications a ON a.job_id = j.id
           WHERE j.is_open = 1 AND j.dismissed = 0 AND a.id IS NULL AND j.direction IS NOT NULL AND j.score IS NOT NULL
             AND (j.first_seen > ? OR ?) ORDER BY j.score DESC, j.first_seen DESC""",
        (base.isoformat(timespec="seconds"), 1 if prefs.auto_prepare_old_jobs else 0)).fetchall()
    dirs = set(prefs.auto_prepare_directions) if prefs.auto_prepare_directions is not None else None
    busy = busy_servers(conn, now)
    from collect.store import url_key
    taken = {url_key(r["url"]) for r in conn.execute(
        "SELECT j.url FROM applications a JOIN jobs j ON j.id = a.job_id")}     # the same posting under another row
    out = []
    for r in rows:
        if url_key(r["url"]) in taken:
            continue
        if dirs is not None and r["direction"] not in dirs:
            continue
        if r["sponsorship_flag"] == "citizenship_required":
            continue
        if r["sponsorship_flag"] == "explicitly_no" and r["job_type"] != "intern" and cfg.preferences.work_authorization.skip_explicit_no_sponsorship:
            continue
        if prefs.auto_prepare_min_score is not None and r["score"] < prefs.auto_prepare_min_score:
            continue
        server = _server(r["url"])
        if adapter_for(r["url"]) is None and server is None:    # Greenhouse / Lever / Ashby, or Workday (D90)
            continue
        if server in busy:                        # that Workday server is keeping us out: later (D90)
            continue
        if missed_latest_full_run(r, latest):     # most likely closed: don't spend a fill on it
            continue
        taken.add(url_key(r["url"]))
        out.append(r)
    if prefs.daily_prepare_limit is not None:
        today = now.date().isoformat()
        done = conn.execute("SELECT COUNT(*) FROM action_log WHERE action = 'prepare_started' AND substr(ts, 1, 10) = ?",
                            (today,)).fetchone()[0]
        out = out[: max(0, prefs.daily_prepare_limit - done)]
    return out


def start_application(conn: sqlite3.Connection, job: sqlite3.Row, now: datetime) -> str:
    """The application row for a job the agent prepares (status preparing)."""
    existing = conn.execute("SELECT id FROM applications WHERE job_id = ?", (job["id"],)).fetchone()
    if existing:
        return existing["id"]
    app_id = uuid.uuid4().hex
    ts = now.isoformat(timespec="seconds")
    conn.execute("""INSERT INTO applications (id, job_id, status, resume_variant, last_event, last_event_at, last_event_source)
                    VALUES (?, ?, 'preparing', ?, 'preparing', ?, 'agent')""", (app_id, job["id"], job["direction"], ts))
    _log(conn, now, "prepare_started", app_id, {"job_id": job["id"], "company": job["company"], "title": job["title"]})
    conn.commit()
    return app_id


# ---------------------------------------------------------------- one application

def file_hash(p: Path | None) -> str | None:
    return hashlib.sha256(p.read_bytes()).hexdigest() if p and Path(p).exists() else None


def content_hash(form_url: str, plan, files: dict[str, Path]) -> str:
    """Everything that would be sent: the form's address, every answer, every attached file (§9.1 check 2)."""
    answers = sorted((a.key, a.label, a.values if a.values else a.value) for a in plan.answers if a.status == "ok")
    body = {"url": form_url, "answers": answers, "files": {k: file_hash(v) for k, v in sorted(files.items())}}
    return hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()


def _set_status(conn, app_id: str, now: datetime, status: str, **cols) -> None:
    ts = now.isoformat(timespec="seconds")
    sets = ", ".join(f"{k} = ?" for k in cols)
    conn.execute(f"UPDATE applications SET status = ?, last_event = ?, last_event_at = ?, last_event_source = 'agent'"
                 f"{', ' + sets if sets else ''} WHERE id = ?", (status, status, ts, *cols.values(), app_id))


def _documents(conn, app_id: str, now: datetime, items: list[tuple[str, Path]]) -> None:
    conn.execute("DELETE FROM documents WHERE application_id = ? AND kind IN ('cover_letter', 'resume', 'transcript', 'screenshot')", (app_id,))
    for kind, path in items:
        p = Path(path)
        rel = str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else str(p)
        conn.execute("INSERT INTO documents (application_id, kind, path, created_at) VALUES (?, ?, ?, ?)",
                     (app_id, kind, rel, now.isoformat(timespec="seconds")))


def prepare(conn: sqlite3.Connection, app_id: str, ctx, llm, cfg: AppConfig, now: datetime,
            apps_root: Path = APPS_DIR, write_letter=None, tailor=None) -> dict:
    """Prepare one application in an open guarded browser context. Returns a summary; the status is saved."""
    app = conn.execute("SELECT * FROM applications WHERE id = ?", (app_id,)).fetchone()
    job = conn.execute("SELECT * FROM jobs WHERE id = ?", (app["job_id"],)).fetchone()
    jobd = {k: job[k] for k in ("company", "title", "job_type", "jd_text", "location")}
    _set_status(conn, app_id, now, "preparing")
    conn.commit()
    PROGRESS[app_id] = {"step": "start"}
    try:
        for attempt in range(1, BROKE_TRIES + 1):    # a page that broke: try again, up to two more times (D70)
            r = _prepare(conn, app_id, app, job, jobd, ctx, llm, cfg, now, apps_root, write_letter, tailor)
            if r["status"] != "needs_takeover" or not (r.get("reason") or "").startswith("filling stopped") \
                    or attempt == BROKE_TRIES:
                break
            log.info("prepare %s: page broke (try %d of %d), trying again", app_id[:8], attempt, BROKE_TRIES)
        if r["status"] == "needs_takeover" and (r.get("reason") or "").startswith(SKIP_REASONS):
            r = _skip(conn, app_id, now, r["reason"])
        return r
    finally:
        PROGRESS.pop(app_id, None)


# The form would not open, or the page kept breaking: nothing the user can do in the agent either, so the
# application is set aside as "not applying" instead of waiting in Take over (D70).
BROKE_TRIES = 3
SKIP_REASONS = ("the form could not be opened", "filling stopped")


def _not_opened(e: Exception) -> str:
    """Why the form did not open. A human check (captcha) is not a closed job: it stays in Take over
    for the user to apply on the site themselves, and is never skipped."""
    from apply.adapters.base import HumanCheck, SiteBusy
    if isinstance(e, SiteBusy):
        return f"the site is limiting requests right now; try again later or apply on the site yourself ({e})"
    if isinstance(e, HumanCheck):
        return f"the site showed a human check (captcha) before the form; apply on the site yourself ({e})"
    return f"the form could not be opened: {e}"


def _skip(conn, app_id: str, now: datetime, reason: str) -> dict:
    why = f"skipped by the agent: {reason}"
    _set_status(conn, app_id, now, "dismissed", takeover_reason=why)
    _log(conn, now, "prepare_skipped", app_id, {"reason": reason[:400]})
    conn.commit()
    return {"status": "skipped", "reason": why}


def _prepare(conn, app_id, app, job, jobd, ctx, llm, cfg, now, apps_root, write_letter, tailor) -> dict:
    from apply.adapters import FormNotFound, adapter_for
    from apply.answers import option_chooser, plan_answers, save_plan
    from apply.browser import SafePage
    from apply.fill import fill_form

    files: dict[str, Path] = {}

    def step(name: str, **kw) -> None:
        PROGRESS[app_id] = {"step": name, **kw}

    def takeover(reason: str, extra: dict | None = None, shot: Path | None = None) -> dict:
        _set_status(conn, app_id, now, "needs_takeover", takeover_reason=reason, prepared_at=now.isoformat(timespec="seconds"))
        if shot:                                      # where it stopped, next to the files made so far
            _documents(conn, app_id, now, [(k, v) for k, v in files.items() if k in ("resume", "cover_letter", "transcript")]
                       + [("screenshot", shot)])
        _log(conn, now, "prepare_needs_takeover", app_id, {"reason": reason, **(extra or {})})
        conn.commit()
        return {"status": "needs_takeover", "reason": reason}

    def stop_shot(sp) -> Path | None:
        try:
            return sp.screenshot("stopped")
        except Exception:
            return None

    folder = folder_for_job(conn, job["id"], now, apps_root)
    conn.commit()
    d = cfg.directions.get(job["direction"]) if job["direction"] else None
    resume = ROOT / d.resume if d and d.resume and (ROOT / d.resume).exists() else None
    if resume is None:
        return takeover(f"no resume set for the direction {job['direction']!r}")
    name = find_exact(conn, "Full name")
    full_name = name.answer if name else None
    tailor_note = None
    if (rec := folder / "tailor.json").exists():          # decided once per job, like the letter
        used = folder / json.loads(rec.read_text(encoding="utf-8"))["file"]
        resume = used if used.exists() else resume
    else:
        if tailor is None and llm is not None:
            from docs_gen.tailor import tailor_resume as tailor
        if tailor is not None and full_name:
            step("resume")
            try:
                t = tailor(llm, jobd, resume, folder, full_name)
                resume = t.pdf
                if t.tailored:
                    tailor_note = "resume tailored for this job: " + "; ".join(t.changes)[:300]
                _log(conn, now, "resume_tailored" if t.tailored else "resume_as_is", app_id,
                     {"file": t.pdf.name, "reason": t.reason, "changes": t.changes, "dropped": t.dropped, "note": t.note})
            except Exception as e:                        # the original resume is always good enough
                log.warning("tailoring failed for %s: %s", job["company"], e)
    conn.commit()
    copy_resume(folder, resume)
    letter_note = None
    if not (folder / "cover_letter.pdf").exists():
        step("cover_letter")
        try:
            if write_letter is not None:
                write_letter(conn, job["id"], folder)
            else:
                from docs_gen.cover_letter import write_cover_letter
                write_cover_letter(conn, llm, job["id"], now, resume=resume, apps_root=apps_root)
            _log(conn, now, "cover_letter", app_id, {"job_id": job["id"], "by": "prepare"})
        except Exception as e:                        # the form may not need one; if it does, the fill says so
            letter_note = f"cover letter not written: {type(e).__name__}: {e}"[:300]
    conn.commit()                                     # model calls log their usage on their own connection: never
                                                      # hold a write open while the model is asked
    from apply.answers import transcript_path
    files = upload_copies(folder, full_name, {"resume": folder / "resume.pdf", "cover_letter": folder / "cover_letter.pdf",
                                              "transcript": transcript_path()}, company=job["company"])
    upload_copies(folder, full_name, {"cover_letter": folder / "cover_letter.docx"}, company=job["company"])   # for the user

    from apply.adapters.workday import is_workday
    if is_workday(job["url"]):
        got = _fill_workday(conn, app_id, job, jobd, ctx, llm, cfg, now, folder, files, resume, step, takeover, stop_shot)
        if isinstance(got, dict):                     # stopped: the user takes over
            return got
        form, plan, rep = got
    else:
        adapter = adapter_for(job["url"])
        page = ctx.new_page()
        sp = None
        try:
            sp = SafePage(page, job["url"], shots_dir=folder / "screenshots")
            step("open")
            try:
                data = adapter.open(sp, job["url"], company=job["company"])
                form = adapter.read(sp, data)
            except FormNotFound as e:
                return takeover(_not_opened(e), shot=stop_shot(sp))
            step("answers", total=len(form.fields))
            source = read_resume(resume)
            plan = plan_answers(form, conn, llm, jobd, source)
            step("fill", done=0, total=len(form.fields))
            form, plan, rep = fill_form(sp, form, plan, files, reread=lambda: adapter.read(sp, data),
                                        planner=lambda f: plan_answers(f, conn, llm, jobd, source), chooser=option_chooser(llm, job=jobd),
                                        progress=lambda done, total: step("fill", done=done, total=total))
        except Exception as e:                        # a page that broke under us: the user takes over
            return takeover(f"filling stopped: {type(e).__name__}: {str(e)[:200]}", shot=stop_shot(sp) if sp else None)
        finally:
            page.close()

    pending = save_plan(conn, app_id, form, plan, now)
    used = {a.value for a in plan.answers if a.source == "file" and a.status == "ok"}
    docs = [("resume", files["resume"])] + ([("cover_letter", files["cover_letter"])] if "cover_letter" in files else []) \
        + ([("transcript", files["transcript"])] if "transcript" in files and "transcript" in used else []) \
        + [("screenshot", Path(s)) for s in rep.screenshots]
    _documents(conn, app_id, now, docs)
    asked = {a.label for a in plan.answers if a.status == "ask"}
    stuck = [x for x in rep.missing_required if x not in asked]
    summary = {"form": form.url, "questions": len(form.fields), "answered": sum(a.status == "ok" for a in plan.answers),
               "ask": len(asked), "blank": sum(a.status == "blank" for a in plan.answers), "stuck": stuck,
               "page_filled": rep.page_filled, "new_fields": rep.new_fields, "blocked_submits": rep.blocked_submit_log,
               "pending": pending, "letter": letter_note,
               # why each question went to the user or was left blank (shown later on the answer page, D65)
               "why": [{"q": a.label[:160], "status": a.status, "why": a.note} for a in plan.answers if a.status in ("ask", "blank")]}
    ts = now.isoformat(timespec="seconds")
    if pending:
        _set_status(conn, app_id, now, "needs_answer", prepared_at=ts, takeover_reason=None)
        status = "needs_answer"
    elif stuck:
        conn.commit()
        return {**takeover("required questions could not be filled: " + "; ".join(stuck)[:400], summary), **summary}
    else:
        level = plan.review_level(cfg.preferences.application.cover_letter_needs_look)
        if rep.page_filled or letter_note or tailor_note:
            level = "look"
        _set_status(conn, app_id, now, "ready", review_level=level, content_hash=content_hash(form.url, plan, files),
                    prepared_at=ts, takeover_reason=None)
        status = "ready"
        summary["review_level"] = level
    _log(conn, now, "prepared", app_id, {"status": status, **summary})
    conn.commit()
    return {"status": status, **summary}


def _fill_workday(conn, app_id, job, jobd, ctx, llm, cfg, now, folder, files, resume, step, takeover, stop_shot):
    """Workday (phase 6): sign in or create the account (D83, D84), then fill step by step up to Review.
    Returns (form, plan, report) or a takeover dict."""
    got = fill_workday(conn, ctx, llm, cfg, now, job["url"], jobd, files, resume, folder, app_id, step)
    if isinstance(got, WorkdayStop) and got.partial is None and any(w in got.reason for w in BUSY_WORDS):
        server = _server(job["url"])          # the server is keeping us out: wait and try again later (D90)
        _mark_busy(conn, server, now)
        _set_status(conn, app_id, now, "preparing")
        conn.execute("UPDATE applications SET last_event = 'waiting_for_server' WHERE id = ?", (app_id,))
        _log(conn, now, "prepare_server_busy", app_id, {"server": server, "reason": got.reason})
        conn.commit()
        return {"status": "server_busy", "reason": got.reason}
    if isinstance(got, WorkdayStop):
        return takeover(got.reason, shot=got.shot)
    return got[:3]


class WorkdayStop:
    """Workday filling stopped before Review: why, and a screenshot of where."""

    def __init__(self, reason: str, shot: Path | None = None, partial: tuple | None = None):
        self.reason, self.shot, self.partial = reason, shot, partial      # partial: (form, plan, report) so far


def fill_workday(conn, ctx, llm, cfg, now, url: str, jobd: dict, files: dict, resume: Path, folder: Path,
                 app_id: str | None = None, step=lambda *a, **k: None):
    """Sign in or create the account, then fill each step up to (never past) Review.
    Returns (form, plan, report, reached_review) or a WorkdayStop. Shared by preparing and the accuracy
    test (D40): nothing here saves answers or questions; the account is recorded and logged."""
    from apply import accounts as ac
    from apply.adapters import FormNotFound
    from apply.adapters import workday as wd
    from apply.answers import Plan, option_chooser, plan_answers
    from apply.browser import SafePage
    from apply.fill import FillReport, fill_form
    from apply.form import Form

    def shot(sp) -> Path | None:
        try:
            return sp.screenshot("stopped")
        except Exception:
            return None

    site = ac.site_key(url)
    user = ac.username(conn)
    try:
        password = ac.password_for(site)
    except ac.NoPassword as e:
        return WorkdayStop(f"no Workday password: {e}")
    if not user:
        return WorkdayStop("no application email in the knowledge base")
    page = ctx.new_page()
    sp = SafePage(page, url, shots_dir=folder / "screenshots")
    try:
        step("open")
        try:
            wd.start(sp, url)
        except FormNotFound as e:
            return WorkdayStop(_not_opened(e), shot(sp))
        step("account")
        try:
            how = wd.sign_in_or_create(sp, user, password, have_account=ac.known(conn, "workday", site))
            if how == "verify_email":
                tried: set[str] = set()
                link = _workday_verify_link(cfg, now, sp, site)
                for attempt in (1, 2):
                    if link:
                        tried.add(link)
                        _log(conn, now, "workday_verify_link", app_id, {"site": site})
                        sp.goto(link)
                        sp.wait(5000)
                    wd.start(sp, url)
                    how = wd.sign_in_or_create(sp, user, password, have_account=True)
                    if how == "signed_in" or attempt == 2:
                        break
                    asked = datetime.now(now.tzinfo)
                    if not wd.resend_verification(sp):   # an old link no longer works: ask the site for a new email
                        break
                    _log(conn, now, "workday_verify_resent", app_id, {"site": site})
                    link = _workday_verify_link(cfg, asked, sp, site, fresh=True, exclude=tried)
                    if not link:
                        return WorkdayStop("Workday re-sent the account verification email but it was not found in Gmail",
                                           shot(sp))
                if how != "signed_in":
                    if not tried:
                        return WorkdayStop("Workday sent an account verification email that was not found in Gmail", shot(sp))
                    return WorkdayStop("Workday still asks to verify the account email", shot(sp))
                how = "created"
        except wd.AccountProblem as e:
            return WorkdayStop(f"Workday account: {e}", shot(sp))
        except FormNotFound as e:                       # a human check on the sign-in step: not a closed job
            return WorkdayStop(_not_opened(e), shot(sp))
        ac.record(conn, "workday", site, user, now, app_id, created=how == "created")
        conn.commit()
        source = read_resume(resume)
        chooser = option_chooser(llm, job=jobd)

        def plan_for(f):
            step("answers", total=len(f.fields))
            return plan_answers(f, conn, llm, jobd, source)

        def fill(f, p, shot_name, given_for=None):
            step("fill", done=0, total=len(f.fields))
            return fill_form(sp, f, p, files, reread=lambda: _rekey(wd.read_step(sp, url), f),
                             planner=lambda nf: _tidied(nf, _plan_new(nf, given_for, lambda rest: plan_answers(rest, conn, llm, jobd, source))),
                             chooser=chooser,
                             shot=shot_name, progress=lambda done, total: step("fill", done=done, total=total))

        links = [e.answer for q in ("LinkedIn profile", "GitHub profile") if (e := find_exact(conn, q))]
        fields, answers, reports, review, why = wd.run_steps(sp, url, plan_for, fill,
                                                             experience=wd.load_experience(), links=links)
        rep = FillReport()
        for r in reports:
            for k in ("filled", "missing_required", "new_fields", "page_filled", "screenshots", "blocked_submit_log",
                      "blocked_requests"):
                getattr(rep, k).extend(getattr(r, k))
            rep.blocked_submits += r.blocked_submits
        got = (Form(ats="workday", url=url, fields=fields), Plan(answers=answers), rep)
        if why:
            return WorkdayStop(why, shot(sp), got)
        return (*got, review)
    except Exception as e:
        return WorkdayStop(f"filling stopped: {type(e).__name__}: {str(e)[:200]}", shot(sp))
    finally:
        page.close()


def _plan_new(form, given_for, plan):
    """Questions that show up while filling: resume entry fields (Education 1's degree, read again under a new
    key) keep the resume's answers and alternatives; the rest are planned as usual."""
    from apply.answers import Plan
    from apply.form import Form
    given = given_for(form) if given_for else {}
    rest = Form(ats=form.ats, url=form.url, fields=[f for f in form.fields if f.key not in given])
    planned = {a.key: a for a in plan(rest).answers} if rest.fields else {}
    return Plan(answers=[given.get(f.key) or planned[f.key] for f in form.fields if f.key in given or f.key in planned])


def _tidied(form, plan):
    """Questions that show up after an answer get the same Workday tidy-up as the rest (the phone without +1)."""
    from apply.adapters import workday as wd
    wd.tidy_answers(form, plan)
    return plan


def _rekey(form, like):
    """Keys of a re-read step carry the same step prefix as the first read."""
    prefix = like.fields[0].key.split("::", 1)[0] + "::" if like.fields and "::" in like.fields[0].key else ""
    for f in form.fields:
        f.key = prefix + f.key
    return form


def _workday_verify_link(cfg, now, sp, site: str, fresh: bool = False, exclude: set | None = None) -> str | None:
    from zoneinfo import ZoneInfo
    from agent.env import load_env
    from apply.adapters.workday import find_verify_link
    from mail.gmail import Gmail, token_provider
    try:
        gmail = Gmail(token_provider(load_env().gmail_token_file))
    except Exception:
        return None
    return find_verify_link(gmail, now, ZoneInfo(cfg.schedule.timezone), sp.wait, site=site, fresh=fresh, exclude=exclude)


# ---------------------------------------------------------------- answers coming back

def answered(conn: sqlite3.Connection, pending_id: int, kb_id: int, now: datetime, scope: str = "all") -> list[str]:
    """After the user answers an open question: the same open question elsewhere is answered too
    (for "only this company": that company's applications only), and every application left with
    no open question goes back to preparing. Returns those application ids. The caller commits."""
    from mail.match import same_company
    p = conn.execute("""SELECT p.*, j.company FROM kb_pending p LEFT JOIN applications a ON a.id = p.application_id
                        LEFT JOIN jobs j ON j.id = a.job_id WHERE p.id = ?""", (pending_id,)).fetchone()
    if p is None:
        return []
    ts = now.isoformat(timespec="seconds")
    touched = {p["application_id"]} if p["application_id"] else set()
    for o in conn.execute("""SELECT p.id, p.question_text, p.description, p.section, p.application_id, j.company FROM kb_pending p
                             LEFT JOIN applications a ON a.id = p.application_id LEFT JOIN jobs j ON j.id = a.job_id
                             WHERE p.answered_at IS NULL AND p.id != ?""", (pending_id,)).fetchall():
        if not same_question(o["question_text"], o["description"], p["question_text"], p["description"], o["section"], p["section"]):
            continue
        if scope == "company" and not (o["company"] and p["company"] and same_company(o["company"], p["company"])):
            continue
        conn.execute("UPDATE kb_pending SET answered_at = ?, kb_id = ? WHERE id = ?", (ts, kb_id, o["id"]))
        if o["application_id"]:
            touched.add(o["application_id"])
    back = []
    for app_id in touched:
        status = conn.execute("SELECT status FROM applications WHERE id = ?", (app_id,)).fetchone()
        left = conn.execute("SELECT COUNT(*) FROM kb_pending WHERE application_id = ? AND answered_at IS NULL", (app_id,)).fetchone()[0]
        if status and status["status"] == "needs_answer" and left == 0:
            _set_status(conn, app_id, now, "preparing")
            _log(conn, now, "prepare_resumed", app_id, {"after": "the user answered every open question"})
            back.append(app_id)
    return back


# ---------------------------------------------------------------- the queue

def queue_order(conn: sqlite3.Connection, cfg: AppConfig, now: datetime, skip: set[str] = frozenset()) -> list[tuple[str, str]]:
    """What the queue does next, in order: ("app", id) for applications the user asked for now, then
    applications back in `preparing` (answered, retried, or interrupted), oldest first; ("job", id) for
    eligible new jobs, best score first."""
    reqs = requests(conn)
    latest = latest_full_run(conn)
    rows = conn.execute("""SELECT a.id, j.source, j.last_seen, j.is_open, j.url FROM applications a JOIN jobs j ON j.id = a.job_id
                           WHERE a.status = 'preparing' ORDER BY a.last_event_at, a.id""").fetchall()
    preparing = [r["id"] for r in rows]
    # not picked up by itself while its job looks gone (closed, or missed by the newest full collection);
    # it continues if a later collection sees the job again, or when the user asks for it
    busy = busy_servers(conn, now)
    gone = {r["id"] for r in rows if not r["is_open"] or missed_latest_full_run(r, latest) or _server(r["url"]) in busy}
    asked = sorted((a for a in preparing if a in reqs), key=lambda a: reqs[a].get("at") or "")
    out = [("app", a) for a in asked] + [("app", a) for a in preparing if a not in reqs and a not in gone]
    out += [("job", j["id"]) for j in eligible_jobs(conn, cfg, now)]
    return [x for x in out if x[1] not in skip]


def work_order(conn: sqlite3.Connection, cfg: AppConfig, now: datetime, skip: set[str] | None = None) -> list:
    """What the queue would prepare now: queue_order, or only what the user asked for while the circuit
    breaker is on. The agent checks this before starting a prepare process (D81)."""
    order = queue_order(conn, cfg, now, skip=skip or set())
    if stopped(conn):
        asked = requests(conn)
        order = [x for x in order if x[1] in asked]
    return order


def run_queue(conn: sqlite3.Connection, cfg: AppConfig, now, llm, visible: bool | None = None,
              open_browser=None, stop=None, max_failures: int = 3) -> list[dict]:
    """Prepare one application after another (queue_order, looked at again after each one, so a
    "start now" or an answered question is picked up). Stops early when the agent is paused
    (`stop()`), or after `max_failures` takeovers in a row: the circuit breaker (§9.3 -- not a quantity
    limit, D4) keeps auto-preparing off until the user turns it back on; meanwhile only what the user
    asks for ("start now", "try again") is prepared."""
    def order_now():
        return work_order(conn, cfg, now(), done)
    done: set[str] = set()
    if not order_now():
        return []
    if open_browser is None:
        from apply.browser import browser
        open_browser = browser
    default_vis = cfg.preferences.application.fill_visible if visible is None else visible
    results, failures = [], 0
    cm, ctx, ctx_vis = None, None, None
    try:
        while True:
            if stop is not None and stop():
                log.info("prepare queue: paused")
                break
            order = order_now()
            if not order:
                break
            kind, item = order[0]
            if kind == "job":
                job = conn.execute("SELECT * FROM jobs WHERE id = ?", (item,)).fetchone()
                app_id = start_application(conn, job, now())
            else:
                app_id = item
            done.add(item)
            done.add(app_id)
            req = requests(conn).get(app_id)
            vis = req["visible"] if req and req.get("visible") is not None else default_vis
            if ctx is None or vis != ctx_vis:         # one browser for the run; a new one only to switch watching / not
                if cm is not None:
                    cm.__exit__(None, None, None)
                cm = open_browser(visible=vis)
                ctx, ctx_vis = cm.__enter__(), vis
            try:
                r = prepare(conn, app_id, ctx, llm, cfg, now())
            finally:                                  # kept while it runs: the dashboard shows "watch it" or not
                _drop_request(conn, app_id)
                conn.commit()
            r["application_id"] = app_id
            results.append(r)
            log.info("prepared %s: %s", app_id[:8], r["status"])
            if r["status"] == "needs_answer" and llm is not None:      # recommended answers right away (D65)
                try:
                    from apply.suggest import run as suggest_run
                    suggest_run(conn, llm, now(), limit=24)
                except Exception:
                    log.exception("suggesting answers failed")
            failures = failures + 1 if r["status"] in ("needs_takeover", "skipped") else 0
            if failures >= max_failures and not stopped(conn):
                reason = f"{failures} applications in a row could not be prepared"
                _put_setting(conn, STOPPED_KEY, {"at": now().isoformat(timespec="seconds"), "reason": reason})
                _log(conn, now(), "prepare_paused", None, {"reason": reason})
                conn.commit()
                log.warning("prepare queue stopped: %d takeovers in a row", failures)
                break
    finally:
        if cm is not None:
            cm.__exit__(None, None, None)
    return results
