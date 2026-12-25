"""The one place an application is submitted (CLAUDE.md hard rule 1, DESIGN §9.1, D69).

`submit_one` is the only code that lets a page submit (it turns off browser locks 1 and 4 for its
own page, right before it clicks, and back on afterwards). It runs the five checks in order and
stops at the first that fails:

  1. an approval for this application, from a dashboard click (`approve`, channel "dashboard"),
     not used yet;
  2. what would be sent now (`submission_hash`: the form's address, every saved answer, every
     attached file) is what was approved -- an answer changed or the form refilled since, and the
     approval no longer counts;
  3. not submitted before (also: the approval is marked used *before* the click, so a crash
     mid-submit never sends it twice);
  4. the page is on the job's own site or a known hiring system, and shows this job's title and
     company;
  5. DRY_RUN is off (read from .env at that moment). On: everything up to the click, a screenshot,
     the approval used up, nothing sent.

The form is filled again from the saved answers (form_answers): the model is not asked again, so
what goes out is what the user approved. A form that changed meanwhile (a required question with
no saved answer, an answer that no longer fits) is not submitted: the user takes over.
Every step is written to action_log.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import sqlite3
from datetime import datetime
from pathlib import Path

from apply.email_code import asks_for_code

from agent.paths import ROOT

log = logging.getLogger("job-agent.submit")

CHANNELS = ("dashboard", "discord")
SUBMIT_BUTTON = re.compile(r"^\s*submit(\s+(my|your))?(\s+application)?\s*$", re.I)
SUBMIT_LOOSE = re.compile(r"\bsubmit\b|\bsend application\b|\bcomplete application\b", re.I)
DONE_TEXT = re.compile(r"thank(s| you)\s+for\s+(applying|your\s+(application|interest|submission))|"
                       r"application\s+(has\s+been\s+|was\s+)?(submitted|received|sent)|"
                       r"we('ve| have)\s+received\s+your\s+application|successfully\s+(submitted|applied)|"
                       r"your\s+application\s+is\s+(in|complete)", re.I)
DONE_URL = re.compile(r"confirmation|thank|/thanks\b|/submitted\b|application-submitted", re.I)
STOP_WORDS = {"the", "and", "for", "inc", "llc", "ltd", "co", "corp", "company", "of", "a", "an", "to", "in", "at",
              "com", "ai", "us", "usa", "new", "grad"}


def _log(conn, now: datetime, action: str, app_id: str | None, detail: dict, actor: str = "agent") -> None:
    conn.execute("INSERT INTO action_log (ts, actor, action, application_id, detail) VALUES (?, ?, ?, ?, ?)",
                 (now.isoformat(timespec="seconds"), actor, action, app_id, json.dumps(detail, ensure_ascii=False)))


def _ts(now: datetime) -> str:
    return now.isoformat(timespec="seconds")


# ---------------------------------------------------------------- what would be sent

def form_url(conn: sqlite3.Connection, app_id: str) -> str | None:
    """The form address the newest successful preparation filled."""
    for r in conn.execute("SELECT detail FROM action_log WHERE application_id = ? AND action = 'prepared' "
                          "ORDER BY id DESC", (app_id,)):
        try:
            d = json.loads(r["detail"] or "{}")
        except ValueError:
            continue
        if d.get("form"):
            return d["form"]
    return None


def saved_files(conn: sqlite3.Connection, app_id: str) -> dict[str, Path]:
    out = {}
    for r in conn.execute("SELECT kind, path FROM documents WHERE application_id = ? AND kind IN ('resume', 'cover_letter', 'transcript') "
                          "ORDER BY id", (app_id,)):
        p = Path(r["path"])
        out[r["kind"]] = p if p.is_absolute() else ROOT / p
    return out


def _file_hash(p: Path) -> str | None:
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None


def submission_hash(conn: sqlite3.Connection, app_id: str) -> str | None:
    """Check 2's fingerprint: the form's address, every saved answer, every attached file. None when
    there is nothing to send (never prepared)."""
    url = form_url(conn, app_id)
    if url is None:
        return None
    answers = [(r["question_text"], r["field_type"], r["answer"]) for r in conn.execute(
        "SELECT question_text, field_type, answer FROM form_answers WHERE application_id = ? AND answer IS NOT NULL "
        "ORDER BY id", (app_id,))]
    files = {k: _file_hash(p) for k, p in sorted(saved_files(conn, app_id).items())}
    body = {"url": url, "answers": answers, "files": files}
    return hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


# ---------------------------------------------------------------- approvals (check 1)

def approve(conn: sqlite3.Connection, app_ids: list[str], now: datetime, channel: str = "dashboard") -> dict:
    """The user's approval, from a dashboard click (or later the owner's Discord button). Only
    applications that are ready and have something to send. The caller commits."""
    if channel not in CHANNELS:
        raise ValueError(f"unknown approval channel {channel!r}")
    approved, skipped = [], []
    for app_id in dict.fromkeys(app_ids):
        app = conn.execute("SELECT status FROM applications WHERE id = ?", (app_id,)).fetchone()
        h = submission_hash(conn, app_id) if app and app["status"] == "ready" else None
        if h is None:
            skipped.append(app_id)
            continue
        conn.execute("INSERT INTO approvals (application_id, content_hash, channel, approved_at) VALUES (?, ?, ?, ?)",
                     (app_id, h, channel, _ts(now)))
        conn.execute("UPDATE applications SET content_hash = ? WHERE id = ?", (h, app_id))
        _log(conn, now, "approved", app_id, {"channel": channel, "content_hash": h}, actor="user")
        approved.append(app_id)
    return {"approved": approved, "skipped": skipped}


def latest_approval(conn: sqlite3.Connection, app_id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM approvals WHERE application_id = ? ORDER BY id DESC LIMIT 1", (app_id,)).fetchone()


def approval_state(conn: sqlite3.Connection, app_id: str) -> str:
    """none | approved (waiting to be submitted) | void (changed since) | used (submitted or tried)."""
    a = latest_approval(conn, app_id)
    if a is None:
        return "none"
    if a["consumed_at"]:
        return "used"
    return "approved" if a["content_hash"] == submission_hash(conn, app_id) else "void"


def queue(conn: sqlite3.Connection, only_ats=None) -> list[str]:
    """Ready applications with a valid approval, best score first. only_ats: just these systems (D71)."""
    rows = conn.execute("""SELECT a.id, j.ats FROM applications a JOIN jobs j ON j.id = a.job_id
                           WHERE a.status = 'ready' AND EXISTS (SELECT 1 FROM approvals p WHERE p.application_id = a.id
                                                                AND p.consumed_at IS NULL)
                           ORDER BY j.score DESC, a.id""").fetchall()
    return [r["id"] for r in rows if (not only_ats or (r["ats"] in only_ats and not _not_sent_before(conn, r["id"])))
            and approval_state(conn, r["id"]) == "approved"]


def _not_sent_before(conn, app_id: str) -> bool:
    """An earlier automatic submit was stopped by the site (a captcha): from now on it is yours to click (D72).
    A stop where Greenhouse only asked for its emailed code does not count: the agent reads that code now (D79)."""
    rows = conn.execute("SELECT detail FROM action_log WHERE application_id = ? AND action = 'submit_not_sent'",
                        (app_id,)).fetchall()
    return any(not asks_for_code(r["detail"] or "") for r in rows)


def by_hand(conn: sqlite3.Connection, only_ats=None) -> list[str]:
    """Approved applications the agent does not submit by itself: you click submit in a window it fills (D72)."""
    mine = set(queue(conn, only_ats))
    return [a for a in queue(conn) if a not in mine]


def auto_ats(cfg) -> set[str] | None:
    """The systems the agent submits by itself (config auto_submit_ats, D71); None = all."""
    v = getattr(cfg.preferences.application, "auto_submit_ats", None)
    return set(v) if v else None


def _submitted_before(conn, app_id: str) -> bool:
    app = conn.execute("SELECT status, submitted_at FROM applications WHERE id = ?", (app_id,)).fetchone()
    if app is None or app["submitted_at"] or app["status"] == "submitted":
        return True
    last = conn.execute("SELECT action FROM action_log WHERE application_id = ? AND action IN "
                        "('submitted', 'submit_clicked', 'submit_not_sent') ORDER BY id DESC LIMIT 1", (app_id,)).fetchone()
    if conn.execute("SELECT 1 FROM action_log WHERE application_id = ? AND action = 'submitted'", (app_id,)).fetchone():
        return True
    return last is not None and last["action"] != "submit_not_sent"   # a click whose request surely failed can be retried


def gate(conn: sqlite3.Connection, app_id: str) -> tuple[str | None, sqlite3.Row | None]:
    """Checks 1-3 (database). Returns (why not, the approval)."""
    a = latest_approval(conn, app_id)
    if a is None or a["consumed_at"] or a["channel"] not in CHANNELS:
        return "no unused approval from the dashboard", a                       # check 1
    if a["content_hash"] != submission_hash(conn, app_id):
        return "the application changed after it was approved", a              # check 2
    if _submitted_before(conn, app_id):
        return "already submitted", a                                          # check 3
    return None, a


# ---------------------------------------------------------------- the page (check 4)

def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def _tokens(s: str) -> list[str]:
    return [t for t in _norm(s).split() if len(t) > 1 and t not in STOP_WORDS]


def same_posting(url: str, job_url: str) -> bool:
    """The page is the job's own posting: same host and its path starts with the posting's path, or the
    posting's own id (Greenhouse 8386455, a Lever / Ashby uuid) is in the page's address
    (Greenhouse's embedded form: /embed/job_app?for=acme&token=8386455)."""
    from urllib.parse import urlparse
    a, b = urlparse(url), urlparse(job_url)
    pa, pb = a.path.rstrip("/"), b.path.rstrip("/")
    if bool(pb) and a.hostname == b.hostname and pb.count("/") >= 2 and (pa == pb or pa.startswith(pb + "/")):
        return True
    ids = re.findall(r"(?<![0-9a-f-])(\d{6,}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})(?![0-9a-f-])",
                     b.path + "?" + b.query, re.I)
    return any(re.search(rf"(?<![0-9a-f]){re.escape(i)}(?![0-9a-f])", a.path + "?" + a.query, re.I) for i in ids)


def page_matches(url: str, text: str, job: dict) -> str | None:
    """Check 4: on the job's own posting, or else showing this job's title and company. Returns why not, or None."""
    from apply.browser import allowed_url
    if not allowed_url(url, job["url"]):
        return f"the page is not the job's site or a known hiring system: {url[:120]}"
    if same_posting(url, job["url"]):        # the job's own posting (or its /application, /apply page): it is this job
        return None
    page = " " + _norm(text) + " "
    title = _tokens(job["title"])
    found = [t for t in title if f" {t} " in page]
    if title and len(found) < max(1, round(len(title) * 0.8)):
        return f"the page does not show the approved title {job['title']!r}"
    company = _tokens(job["company"])
    where = page + " " + _norm(url) + " "
    if company and not any(f" {t} " in where or t in _norm(url).replace(" ", "") for t in company):
        return f"the page does not show the company {job['company']!r}"
    return None


# ---------------------------------------------------------------- filling again from the saved answers

class SavedAnswers:
    """The saved answers (form_answers), handed out to the form's questions by wording and type, in
    order. Questions that appear only after an earlier answer (Greenhouse's race after "Hispanic or
    Latino: No") take theirs when they show up."""

    def __init__(self, conn: sqlite3.Connection, app_id: str, files: dict[str, Path] | None = None):
        self.files = files
        self.rows = [dict(r) for r in conn.execute("SELECT question_text, field_type, answer, source, kb_id, sensitive "
                                                   "FROM form_answers WHERE application_id = ? ORDER BY id", (app_id,))]
        self.used: set[int] = set()

    def plan(self, form):
        from apply.answers import Answer, Plan
        answers, unmatched = [], []
        for f in form.fields:
            i = next((i for i, r in enumerate(self.rows) if i not in self.used and r["question_text"] == f.label
                      and r["field_type"] == f.kind), None)
            if i is None:
                unmatched.append(f)
                continue
            self.used.add(i)
            r = self.rows[i]
            a = Answer(key=f.key, label=f.label, kind=f.kind, source=r["source"] or "none", kb_id=r["kb_id"],
                       sensitive=bool(r["sensitive"]))
            if r["answer"] is None or r["answer"] == "" or (
                    f.kind == "file" and self.files is not None and r["answer"] not in self.files):
                a.status = "blank"          # nothing saved, or a file that was never made: blank, as it was when approved
            elif f.kind == "multi_choice":
                try:
                    a.values = json.loads(r["answer"])
                except ValueError:
                    a.values = [r["answer"]]
            else:
                a.value = r["answer"]
            answers.append(a)
        return Plan(answers=answers), unmatched

    def left(self) -> list[str]:
        """Saved answers no question on the page took: the form is not the one that was approved."""
        return [r["question_text"] for i, r in enumerate(self.rows) if i not in self.used and r["answer"]]


def _settled(sp, adapter, data, form, conn, app_id: str, files, tries: int = 5):
    """The form once its widgets are ready. A question saved as a dropdown can read as a plain text box
    while the page is still loading (Greenhouse's dropdowns); read it again a few times before judging."""
    for _ in range(tries):
        rows = SavedAnswers(conn, app_id, files).rows
        saved_kinds = {}
        for r in rows:
            saved_kinds.setdefault(r["question_text"], set()).add(r["field_type"])
        odd = [f for f in form.fields if f.label in saved_kinds and f.kind not in saved_kinds[f.label]]
        if not odd:
            return form
        sp.wait(2000)
        try:
            form = adapter.read(sp, data)
        except Exception:
            return form
    return form


def saved_plan(conn: sqlite3.Connection, app_id: str, form):
    """(plan, questions with no saved answer, saved answers left over) for a form read once."""
    s = SavedAnswers(conn, app_id)
    plan, unmatched = s.plan(form)
    return plan, unmatched, s.left()


def _submit_button(page):
    """The form's submit button: exact wording first, then anything that says submit."""
    cands = page.locator("button, input[type=submit], [role=button]")
    exact, loose = None, None
    for i in range(min(cands.count(), 200)):
        el = cands.nth(i)
        try:
            if not el.is_visible():
                continue
            text = (el.inner_text() or el.get_attribute("value") or el.get_attribute("aria-label") or "").strip()
        except Exception:
            continue
        if SUBMIT_BUTTON.match(text):
            exact = el
        elif loose is None and SUBMIT_LOOSE.search(text):
            loose = el
    return exact or loose


# What the site answered to the submission request itself. A 2xx without an error in it means the site took it,
# even when no thank-you page shows (Ashby can keep its button spinning).
REFUSED_BODY = re.compile(r'"errors"\s*:\s*\[\s*\{|"success"\s*:\s*false|"errorMessages?"\s*:\s*(\[\s*")|"error"\s*:\s*"', re.I)


class SubmitWatch:
    """Network after the click: did the submission request go out, and what came back (D69)."""

    def __init__(self):
        self.sent, self.responses, self.failed = 0, [], []

    @staticmethod
    def _is_submission(req) -> bool:
        from apply.browser import looks_like_submission
        if req.method not in ("POST", "PUT", "PATCH"):
            return False
        try:
            body = (req.post_data or "")[:2000]
        except Exception:
            body = ""
        return looks_like_submission(req.url, body)

    def on_request(self, req):
        if self._is_submission(req):
            self.sent += 1

    def on_response(self, resp):
        if self._is_submission(resp.request):
            self.responses.append(resp)

    def on_failed(self, req):
        if self._is_submission(req):
            self.failed.append(f"{req.url[:120]} {req.failure or ''}".strip())

    def settled(self) -> bool:
        return bool(self.responses or self.failed)

    def verdict(self) -> tuple[str, str]:
        """accepted | refused | failed | nothing | pending, with a short note."""
        for r in self.responses:
            try:
                body = r.text()[:2000]
            except Exception:
                body = ""
            if 200 <= r.status < 300 and not REFUSED_BODY.search(body):
                return "accepted", f"HTTP {r.status}"
            return "refused", f"HTTP {r.status} {body[:200]}"
        if self.failed:
            return "failed", self.failed[0]
        if not self.sent:
            return "nothing", ""
        return "pending", ""


def _confirmed(page, start_url: str) -> bool:
    try:
        text = page.inner_text("body", timeout=3000)
    except Exception:
        text = ""
    if DONE_TEXT.search(text or ""):
        return True
    url = page.url
    return url != start_url and bool(DONE_URL.search(url))


class _Stop(Exception):
    """Opening or filling the approved form failed; .result is what to return."""

    def __init__(self, result: dict):
        self.result = result


def _taker(conn, app_id: str, now: datetime, prefix: str, action: str):
    def takeover(reason: str, shot: Path | None = None, extra: dict | None = None) -> dict:
        reason = f"{prefix}: {reason}"
        conn.execute("UPDATE applications SET status = 'needs_takeover', takeover_reason = ?, last_event = 'needs_takeover', "
                     "last_event_at = ?, last_event_source = 'agent' WHERE id = ?", (reason, _ts(now), app_id))
        if shot:
            conn.execute("INSERT INTO documents (application_id, kind, path, created_at) VALUES (?, 'screenshot', ?, ?)",
                         (app_id, _rel(shot), _ts(now)))
        _log(conn, now, action, app_id, {"reason": reason, **(extra or {})})
        conn.commit()
        return {"status": "needs_takeover", "reason": reason}
    return takeover


def _open_filled(conn, app_id: str, page, job, files, takeover, shot_name: str):
    """Open the approved form and fill it again from the saved answers; check 4. Returns (sp, form, shot)
    or raises _Stop with a takeover result."""
    from apply.adapters import FormNotFound, adapter_for
    from apply.browser import SafePage
    from apply.fill import fill_form

    folder = next((p.parent for p in files.values()), None)
    adapter = adapter_for(job["url"])
    sp = SafePage(page, job["url"], shots_dir=(folder / "screenshots") if folder else None)
    if adapter is None:
        from apply.adapters.workday import is_workday
        if is_workday(job["url"]):                   # many steps behind a sign-in (phase 6)
            return _open_workday(conn, app_id, sp, job, files, takeover, shot_name)
        raise _Stop(takeover("submitting on this application system is not built yet: open the form and submit it yourself",
                             None))
    try:
        data = adapter.open(sp, job["url"], company=job["company"])
        form = adapter.read(sp, data)
    except FormNotFound as e:
        raise _Stop(takeover(f"the form could not be opened: {e}", _shot(sp, "submit_stopped")))
    for attempt in (1, 2):
        form = _settled(sp, adapter, data, form, conn, app_id, files)
        saved = SavedAnswers(conn, app_id, files)
        plan, _ = saved.plan(form)
        form, plan, rep = fill_form(sp, form, plan, files, shot=shot_name, reread=lambda: adapter.read(sp, data),
                                    planner=lambda f: saved.plan(f)[0])   # questions that show up after an answer
        shot = Path(rep.screenshots[-1]) if rep.screenshots else None
        gone = saved.left()
        if attempt == 2 or not (rep.missing_required or gone):
            break
        try:                                      # once more from a fresh page: it may not have finished loading
            page.reload(wait_until="domcontentloaded")
            data = adapter.open(sp, job["url"], company=job["company"])
            form = adapter.read(sp, data)
        except FormNotFound:
            break
    if rep.missing_required or gone:
        kinds = {f.label: f.kind for f in form.fields}
        raise _Stop(takeover("the form changed since it was filled: "
                             + "; ".join([f"required question with no saved answer {q!r} (on the page as {kinds.get(q, '?')})"
                                          for q in rep.missing_required]
                                         + [f"question not on the page any more {q!r}" for q in gone])[:400], shot))
    bad = [f.label for f in rep.problems]
    if bad:
        raise _Stop(takeover("some answers did not go in again: " + "; ".join(dict.fromkeys(bad))[:400], shot))
    try:
        text = page.inner_text("body", timeout=5000)
    except Exception:
        text = ""
    mismatch = page_matches(page.url, text, dict(job))                              # check 4
    if mismatch:
        raise _Stop(takeover(mismatch, shot))
    return sp, form, shot


def _open_workday(conn, app_id: str, sp, job, files, takeover, shot_name: str):
    """Workday: sign in, go through every step again with the saved answers (Save and Continue saves each),
    stop at Review; check 4 there. Any step that differs from what was approved goes to the user."""
    from apply import accounts as ac
    from apply.adapters import FormNotFound
    from apply.adapters import workday as wd
    from apply.fill import fill_form
    from apply.form import Form
    from apply.prepare import _rekey

    url = job["url"]
    user = ac.username(conn)
    try:
        password = ac.password_for(ac.site_key(url))
    except ac.NoPassword:
        raise _Stop(takeover("no Workday password saved in personal/accounts.yaml"))
    try:
        wd.start(sp, url)
        wd.sign_in_or_create(sp, user, password, have_account=True)
    except FormNotFound as e:
        raise _Stop(takeover(f"the form could not be opened: {e}", _shot(sp, "submit_stopped")))
    except wd.AccountProblem as e:
        raise _Stop(takeover(f"could not sign in to Workday: {e}", _shot(sp, "submit_stopped")))
    saved = SavedAnswers(conn, app_id, files)

    def fill(f, p, shot):
        return fill_form(sp, f, p, files, shot=shot, reread=lambda: _rekey(wd.read_step(sp, url), f),
                         planner=lambda nf: saved.plan(nf)[0])

    fields, answers, reports, review, why = wd.run_steps(sp, url, lambda f: saved.plan(f)[0], fill, shot_prefix=shot_name)
    shot = _shot(sp, shot_name)
    if why:
        raise _Stop(takeover(why, shot))
    missing = [q for r in reports for q in r.missing_required]
    gone = saved.left()
    if not review or missing or gone:
        raise _Stop(takeover("the form changed since it was filled: "
                             + "; ".join([f"required question with no saved answer {q!r}" for q in missing]
                                         + [f"question not on the page any more {q!r}" for q in gone]
                                         or ["it did not reach the Review step"])[:400], shot))
    bad = [f.label for r in reports for f in r.problems]
    if bad:
        raise _Stop(takeover("some answers did not go in again: " + "; ".join(dict.fromkeys(bad))[:400], shot))
    try:
        text = sp.page.inner_text("body", timeout=5000)
    except Exception:
        text = ""
    mismatch = page_matches(sp.page.url, text, dict(job))                          # check 4
    if mismatch:
        raise _Stop(takeover(mismatch, shot))
    return sp, Form(ats="workday", url=url, fields=fields), shot


def _mark_submitted(conn, app_id: str, now: datetime, approval, form_url: str, page_url: str, shot, note, by: str) -> None:
    ts = _ts(now)
    conn.execute("UPDATE approvals SET consumed_at = COALESCE(consumed_at, ?) WHERE id = ?", (ts, approval["id"]))
    conn.execute("UPDATE applications SET status = 'submitted', submitted_at = ?, last_event = 'submitted', last_event_at = ?, "
                 "last_event_source = ?, takeover_reason = NULL WHERE id = ?", (ts, ts, "user" if by == "user" else "agent", app_id))
    if shot:
        conn.execute("INSERT INTO documents (application_id, kind, path, created_at) VALUES (?, 'screenshot', ?, ?)",
                     (app_id, _rel(shot), ts))
    _log(conn, now, "submitted", app_id, {"approval": approval["id"], "form": form_url, "page": page_url[:300],
                                          "server": note or None, "by": by})
    conn.commit()


def _click_and_watch(page, button, guard, sp, start: str, confirm_wait_ms: int):
    """Click submit with the guard open, then wait for a confirmation page or the site's answer."""
    watch = SubmitWatch()
    page.on("request", watch.on_request)
    page.on("response", watch.on_response)
    page.on("requestfailed", watch.on_failed)
    ok = False
    try:
        page.evaluate("window.__agentSubmitAllowed = true")
        if guard is not None:
            guard.allowed = True
        # Workday lays a transparent cover over some buttons that takes the click
        cover = button.locator("xpath=../*[@data-automation-id='click_filter']")
        (cover.first if cover.count() else button).click()
        waited, after = 0, None
        while waited < confirm_wait_ms:
            sp.wait(1000)
            waited += 1000
            if _confirmed(page, start):
                ok = True
                break
            if watch.settled():                       # the site answered: a few seconds more for its page
                after = waited if after is None else after
                if waited - after >= 5000:
                    break
    finally:
        if guard is not None:
            guard.allowed = False
        try:
            page.evaluate("window.__agentSubmitAllowed = false")
        except Exception:
            pass
    return ok, watch


def _enter_code(page, code: str) -> bool:
    """Type the emailed code into Greenhouse's eight one-character boxes (#security-input-0..7)."""
    try:
        first = page.locator("#security-input-0")
        first.wait_for(state="visible", timeout=15000)
        first.click()
        page.keyboard.type(code, delay=80)                # each box moves the focus on by itself
        boxes = [page.locator(f"#security-input-{i}") for i in range(len(code))]
        if "".join(b.input_value() for b in boxes) != code:
            for b, ch in zip(boxes, code):                # fallback: one box at a time
                b.fill(ch)
        return "".join(b.input_value() for b in boxes) == code
    except Exception:
        log.exception("could not enter the emailed code")
        return False


def submit_one(conn: sqlite3.Connection, app_id: str, ctx, now: datetime, dry_run: bool | None = None,
               confirm_wait_ms: int = 90000, code_reader=None) -> dict:
    """Submit one approved application in an open guarded browser context (from apply.browser).
    Returns {"status": submitted | dry_run | refused | needs_takeover | not_sent | unconfirmed, "reason"}."""
    from agent.env import load_env

    why, approval = gate(conn, app_id)
    if why:
        _log(conn, now, "submit_refused", app_id, {"reason": why})
        conn.commit()
        return {"status": "refused", "reason": why}
    job = conn.execute("SELECT j.* FROM jobs j JOIN applications a ON a.job_id = j.id WHERE a.id = ?", (app_id,)).fetchone()
    files = saved_files(conn, app_id)
    takeover = _taker(conn, app_id, now, "submit", "submit_needs_takeover")
    page = ctx.new_page()
    guard = getattr(ctx, "request_guard", None)
    clicked = False
    try:
        try:
            sp, form, shot = _open_filled(conn, app_id, page, job, files, takeover, "before_submit")
        except _Stop as stop:
            return stop.result
        if shot:
            conn.execute("INSERT INTO documents (application_id, kind, path, created_at) VALUES (?, 'screenshot', ?, ?)",
                         (app_id, _rel(shot), _ts(now)))
        dry = load_env().dry_run if dry_run is None else dry_run
        conn.execute("UPDATE approvals SET consumed_at = ? WHERE id = ?", (_ts(now), approval["id"]))   # never used twice
        if dry:                                                                         # check 5
            _log(conn, now, "submit_dry_run", app_id, {"approval": approval["id"], "form": form.url,
                                                       "screenshot": _rel(shot) if shot else None})
            conn.commit()
            return {"status": "dry_run", "reason": "DRY_RUN is on: filled and checked, not submitted"}
        button = _submit_button(page)
        if button is None:
            conn.execute("UPDATE approvals SET consumed_at = NULL WHERE id = ?", (approval["id"],))   # nothing was sent
            return takeover("no submit button found on the page", shot)
        _log(conn, now, "submit_clicked", app_id, {"approval": approval["id"], "form": form.url})
        conn.commit()                                     # written before the click: check 3 holds even if we crash
        clicked = True
        start = page.url
        ok, watch = _click_and_watch(page, button, guard, sp, start, confirm_wait_ms)
        verdict, note = watch.verdict()
        if not ok and verdict == "refused" and asks_for_code(note) and code_reader is not None:
            # D79: Greenhouse emailed a code to the form's address (the user's Gmail); read it and enter it
            code = code_reader(job["company"], datetime.now(now.tzinfo), sp.wait)
            if not code:
                r = takeover("not sent: Greenhouse asked for the code it emailed, and none came within 3 minutes; "
                             "approve it again to retry, or apply by hand", _shot(sp, "submit_no_code"))
                _log(conn, now, "submit_not_sent", app_id, {"approval": approval["id"], "why": "no emailed code"})
                conn.commit()
                return {**r, "status": "not_sent"}
            if not _enter_code(page, code):
                r = takeover("not sent: Greenhouse asked for the emailed code but its boxes could not be filled; "
                             "approve it again to retry, or apply by hand", _shot(sp, "submit_no_code"))
                _log(conn, now, "submit_not_sent", app_id, {"approval": approval["id"], "why": "code boxes not found"})
                conn.commit()
                return {**r, "status": "not_sent"}
            _log(conn, now, "submit_clicked", app_id, {"approval": approval["id"], "form": form.url, "with_emailed_code": True})
            conn.commit()
            button = _submit_button(page)
            if button is None:
                return takeover("entered the emailed code, then found no submit button", _shot(sp, "submit_no_code"))
            ok, watch = _click_and_watch(page, button, guard, sp, start, confirm_wait_ms)
        verdict, note = watch.verdict()
        if not ok and verdict == "accepted":
            ok = True                                     # the site took it; it just showed no thank-you page
        done_shot = _shot(sp, "submitted" if ok else "submit_unconfirmed")
        if not ok and verdict in ("refused", "failed", "nothing"):
            _log(conn, now, "submit_not_sent", app_id, {"approval": approval["id"], "why": verdict, "note": note[:300]})
            why = {"refused": f"the site refused it ({note[:150]})",
                   "failed": f"the request did not get through ({note[:150]})",
                   "nothing": "nothing was sent after the click (a captcha or a check on the page may have stopped it)"}[verdict]
            r = takeover(f"not sent: {why}; approve it again to retry, or apply by hand", done_shot)
            return {**r, "status": "not_sent"}
        if not ok:
            r = takeover("clicked submit, the request went out but no answer or confirmation came; "
                         "check the site or your email before trying again", done_shot)
            return {**r, "status": "unconfirmed"}
        _mark_submitted(conn, app_id, now, approval, form.url, page.url, done_shot, note, by="agent")
        return {"status": "submitted", "reason": None}
    except Exception as e:
        if not clicked and window_closed(e):
            # the window was closed before the click (often by hand): nothing was sent, so the approval stays
            # and the application waits for the next round instead of going to takeover (D77)
            conn.execute("UPDATE approvals SET consumed_at = NULL WHERE id = ?", (approval["id"],))
            _log(conn, now, "submit_interrupted", app_id, {"approval": approval["id"], "why": str(e)[:200]})
            conn.commit()
            log.info("submit %s: window closed before the click, will retry", app_id[:8])
            return {"status": "interrupted", "reason": "the browser window was closed before submitting"}
        log.exception("submit failed for %s", app_id)
        return takeover(f"stopped: {type(e).__name__}: {str(e)[:200]}")
    finally:
        try:
            page.close()
        except Exception:
            pass


def window_closed(e: BaseException) -> bool:
    """True when Playwright failed because the page, context or browser was closed."""
    return type(e).__name__ == "TargetClosedError" or "has been closed" in str(e)


# ---------------------------------------------------------------- hand-off: you click submit (D72)

HANDOFF_JS = r"""
(() => {
  window.__agentSubmitAllowed = true;               // your own click goes through
  const old = document.getElementById('__agentBanner'); if (old) old.remove();
  if (document.getElementById('__agentHandoff') || !document.body) return;
  const b = document.createElement('div');
  b.id = '__agentHandoff';
  b.textContent = 'job-agent 已填好，轮到你了：检查一下，有人机验证就完成它，然后自己点提交。交上后 agent 会自动记下来；不想交就直接关掉窗口。'
    + ' · Filled in. Your turn: check it, solve any captcha, then click submit yourself.';
  b.style.cssText = 'position:fixed;top:0;left:0;right:0;z-index:2147483647;background:#24a148;color:#fff;'
    + 'font:13px/1.6 -apple-system,sans-serif;text-align:center;padding:6px;pointer-events:none';
  document.body.appendChild(b);
})();
"""


def handoff_one(conn: sqlite3.Connection, app_id: str, ctx, now: datetime, wait_ms: int = 20 * 60 * 1000,
                cancelled=None, on_state=None, tick_ms: int = 1000) -> dict:
    """Fill one approved application from its saved answers and hand the window to the user, who solves
    any captcha and clicks submit; then notice the confirmation. The agent never clicks submit here.
    Returns {"status": submitted | closed | refused | needs_takeover, "reason"}."""
    from agent.env import load_env

    why, approval = gate(conn, app_id)                                                  # checks 1-3
    if not why and load_env().dry_run:
        why = "DRY_RUN is on"                                                           # check 5
    if why:
        _log(conn, now, "handoff_refused", app_id, {"reason": why})
        conn.commit()
        return {"status": "refused", "reason": why}
    job = conn.execute("SELECT j.* FROM jobs j JOIN applications a ON a.job_id = j.id WHERE a.id = ?", (app_id,)).fetchone()
    files = saved_files(conn, app_id)
    takeover = _taker(conn, app_id, now, "hand-off", "handoff_needs_takeover")
    page = ctx.new_page()
    guard = getattr(ctx, "request_guard", None)
    state = on_state or (lambda s: None)
    try:
        try:
            sp, form, shot = _open_filled(conn, app_id, page, job, files, takeover, "before_handoff")
        except _Stop as stop:
            return stop.result
        button = _submit_button(page)
        _log(conn, now, "handoff_ready", app_id, {"approval": approval["id"], "form": form.url})
        conn.commit()
        start = page.url
        watch = SubmitWatch()
        page.on("request", watch.on_request)
        page.on("response", watch.on_response)
        page.on("requestfailed", watch.on_failed)
        if guard is not None:
            guard.allowed = True                                                        # lock 4 off: your click
        page.evaluate(HANDOFF_JS)                                                       # lock 1 off, green banner
        try:
            page.bring_to_front()
            if button is not None:
                button.scroll_into_view_if_needed(timeout=3000)
        except Exception:
            pass
        state("waiting")
        ok, waited = False, 0
        while waited < wait_ms:
            if cancelled is not None and cancelled():
                break
            try:
                page.wait_for_timeout(tick_ms)
                page.evaluate(HANDOFF_JS)                                               # again after a reload
            except Exception:
                break                                                                   # you closed the window
            waited += tick_ms
            if _confirmed(page, start) or watch.verdict()[0] == "accepted":
                ok = True
                break
        if not ok:
            _log(conn, now, "handoff_closed", app_id, {"approval": approval["id"], "waited_s": waited // 1000})
            conn.commit()
            return {"status": "closed", "reason": None}
        try:
            page.wait_for_timeout(2000)                                                 # let the thank-you page show
        except Exception:
            pass
        done_shot = _shot(sp, "submitted_by_you")
        _mark_submitted(conn, app_id, now, approval, form.url, page.url, done_shot, watch.verdict()[1], by="user")
        return {"status": "submitted", "reason": None}
    except Exception as e:
        log.exception("hand-off failed for %s", app_id)
        return takeover(f"stopped: {type(e).__name__}: {str(e)[:200]}")
    finally:
        if guard is not None:
            guard.allowed = False
        try:
            page.close()
        except Exception:
            pass


def _rel(p: Path) -> str:
    p = Path(p)
    return str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else str(p)


def _shot(sp, name: str) -> Path | None:
    try:
        return sp.screenshot(name)
    except Exception:
        return None


# ---------------------------------------------------------------- the queue

RUNNING: dict[str, str] = {}      # {app_id: step} -- the one being submitted now, for the dashboard


def gmail_code_reader(cfg):
    """Reads Greenhouse's emailed code from Gmail (D79); None when Gmail is not connected."""
    from zoneinfo import ZoneInfo
    from agent.env import load_env
    from apply.email_code import find_code
    from mail.gmail import Gmail, token_provider
    token_file = load_env().gmail_token_file
    if not Path(token_file).exists():
        return None
    gmail, tz = Gmail(token_provider(token_file)), ZoneInfo(cfg.schedule.timezone)
    return lambda company, since, wait: find_code(gmail, company, since, tz, wait)


def fresh_browser(**kw):
    """A guarded browser with a new, empty profile (D78). The agent's long-lived profile picked up state from
    earlier submissions that made Greenhouse's dropdowns fail to fill again; a submission needs no saved login."""
    import tempfile
    from apply.browser import browser
    return browser(profile_dir=Path(tempfile.mkdtemp(prefix="job-agent-submit-")), **kw)


def run(conn: sqlite3.Connection, cfg, now, open_browser=None, stop=None, dry_run: bool | None = None,
        only_ats: set[str] | None = None, limit: int | None = None, code_reader=None) -> list[dict]:
    """Submit every approved application, one after another, best score first. Stops when paused.
    only_ats / limit: just some of them (the `submit` command, to try a few first)."""
    def pick() -> list[str]:
        return queue(conn, only_ats)
    order = pick()
    if not order:
        return []
    if open_browser is None:
        open_browser = fresh_browser
    if code_reader is None:
        code_reader = gmail_code_reader(cfg)
    results, done = [], set()
    with open_browser(visible=cfg.preferences.application.fill_visible) as ctx:
        while True:
            if stop is not None and stop():
                break
            order = [a for a in pick() if a not in done]
            if not order or (limit is not None and len(done) >= limit):
                break
            app_id = order[0]
            done.add(app_id)
            RUNNING[app_id] = "submitting"
            try:
                r = submit_one(conn, app_id, ctx, now(), dry_run=dry_run, code_reader=code_reader)
            finally:
                RUNNING.pop(app_id, None)
            r["application_id"] = app_id
            results.append(r)
            log.info("submit %s: %s %s", app_id[:8], r["status"], r.get("reason") or "")
            if r["status"] == "interrupted":
                break                                     # the window was closed: try again next round (D77)
    return results
