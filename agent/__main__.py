"""Command line entry point.

    uv run python -m agent check-config   # validate config/ and print a summary
    uv run python -m agent init-db        # create data/agent.db (safe to re-run)
    uv run python -m agent collect        # one full collection (+ enrich and H-1B)
    uv run python -m agent enrich         # only enrich + H-1B for open jobs not checked yet
    uv run python -m agent score          # re-score all open jobs with the current config
    uv run python -m agent run            # keep running: scheduled tasks + dashboard at http://127.0.0.1:8000
    uv run python -m agent web            # only the dashboard (no scheduled tasks)
    uv run python -m agent gmail-auth     # connect Gmail (read + labels only); again when it expires (D44)
    uv run python -m agent mail-preview [--days N] [--classify]   # list (and label) candidate emails; changes nothing
    uv run python -m agent mail-eval      # run the made-up test emails through the live classifier
    uv run python -m agent mail-check     # check new mail once now (updates applications and organises Gmail; never school mail)
    uv run python -m agent mail-trial [--days 30]   # classify recent mail, write a report of what would happen; changes nothing
    uv run python -m agent kb-import [--check]      # import profile/kb_seed.yaml into the knowledge base (--check: report only)
    uv run python -m agent kb-list        # print the knowledge base
    uv run python -m agent cover-letter <job id | company words>   # write a cover letter into applications/<job>/
    uv run python -m agent resume-check   # note changed resumes now (D49 / D62; edits nothing)
    uv run python -m agent make-app       # build the "Job Agent" desktop app and put its shortcut on the Desktop (D57, Mac)
    uv run python -m agent prepare [<job id | company words>] [--show]   # prepare one job, or the whole queue now (never submits)
    uv run python -m agent form-fill <job id | company words> [--show] [--keep]   # fill a real form up to (never past) submit; screenshot
    uv run python -m agent form-read <job id | company words | url> [--show] [--json] [--answers]   # list a form's questions (and the answers it would give); fills nothing
    uv run python -m agent accuracy-test [--count 60] [--resume-file PDF] [--continue RUN] [--pick-only] [--show]
                                          # D40: fill forms of unrelated jobs up to (never past) submit; report in applications/_tests/
"""
from __future__ import annotations

import argparse
import sys

from agent.config import ConfigError, load_config
from agent.env import load_env
from agent.paths import DB_PATH
from db.database import init_db


def cmd_check_config() -> int:
    try:
        cfg = load_config()
    except ConfigError as e:
        print(f"Config error: {e}", file=sys.stderr)
        return 1
    env = load_env()
    d = cfg.directions
    print("Directions (match order):")
    for s in d.match_order:
        x = d.get(s)
        print(f"  {'on ' if x.enabled else 'off'}  {x.display:5} {x.name}  base={x.base_score:g}  resume={x.resume}")
    b = cfg.sources.company_boards
    print(f"Sources: {len(cfg.sources.github_lists)} GitHub lists; boards greenhouse={len(b.greenhouse)} "
          f"lever={len(b.lever)} ashby={len(b.ashby)} unresolved={len(b.unresolved)}")
    s = cfg.schedule
    print(f"Schedule ({s.timezone}): collect {s.collect}, email {s.email_check}, summary {s.daily_summary}")
    print(f"DRY_RUN: {'ON' if env.dry_run else 'OFF'}   DeepSeek key: {'set' if env.deepseek_api_key else 'missing'}")
    return 0


def cmd_init_db() -> int:
    tables = init_db()
    print(f"Database ready: {DB_PATH}")
    print(f"{len(tables)} tables: {', '.join(tables)}")
    return 0


def cmd_collect(sources: str) -> int:
    from collect.http import make_client
    from collect.pipeline import ALL_SOURCES, run_collect
    from db.database import connect

    chosen = tuple(x.strip() for x in sources.split(",") if x.strip())
    bad = [x for x in chosen if x not in ALL_SOURCES]
    if bad:
        print(f"Unknown source(s) {bad}; choose from {list(ALL_SOURCES)}", file=sys.stderr)
        return 2
    cfg = load_config()
    init_db()
    conn = connect()
    try:
        with make_client() as client:
            s = run_collect(conn, cfg, client, sources=chosen, progress=lambda m: print(m, flush=True))
    finally:
        conn.close()
    for name, st in s["sources"].items():
        if "error" in st:
            print(f"  {name:18} ERROR {st['error']}")
            continue
        drop_items = [(k, v) for k, v in st.items() if k.startswith("drop_") and isinstance(v, int)]
        drops = ", ".join(f"{k[5:]}={v}" for k, v in sorted(drop_items, key=lambda kv: -kv[1]))
        extra = {k: st[k] for k in ("boards_answered", "sites", "sites_answered", "requests") if k in st}
        print(f"  {name:18} listed={st.get('listed', 0)} kept={st.get('kept', 0)} {extra}  ({drops})")
        for k in ("boards_no_answer", "unresolved_found"):
            if st.get(k):
                print(f"  {'':18} {k}: {', '.join(st[k])}")
    print(f"Unique jobs this run: {s['total_unique']}  (rows added {s['inserted']}, seen again {s['updated']}, "
          f"merged into an existing row {s['merged']})")
    if s["baseline"]:
        print("This was the first full collection: it is the baseline, so none of these jobs count as new (D26).")
    elif not s["full"]:
        print("Partial run (not every source): it does not close jobs or set the baseline.")
    print(f"New jobs: {s['new']}   Closed (missing {load_config().sources.close_after_missed_runs} full runs): {s['closed']}")
    print(f"By source: {s['by_source']}")
    print(f"By direction: {s['by_direction']}   By type: {s['by_job_type']}")
    if "enrich" in s:
        _print_enrich(s)
    _print_score(s["score"])
    return 0


def _print_score(sc: dict) -> None:
    print(f"Scored {sc['scored']} open jobs ({sc['score_70_plus']} at 70+; {sc['skip']} listed but not auto-prepared); "
          f"{sc['hidden']} no longer pass the title / location rules and are hidden")


def _print_enrich(s: dict) -> None:
    e, h = s["enrich"], s["h1b"]
    flags = {k[5:]: v for k, v in e.items() if k.startswith("flag_")}
    print(f"Enrich: checked {e['checked']}  open {e.get('live', 0)}  closed {e.get('closed', 0)}  "
          f"can't tell {e.get('unknown', 0)}  failed (retry next run) {e.get('error', 0)}  with pay {e.get('with_pay', 0)}  "
          f"sponsorship wording found {flags or '{}'}")
    print(f"H-1B: {h['companies']} employers, looked up {h['looked_up']} (failed {h['failed']}"
          f"{', stopped early: site not answering' if h['stopped_early'] else ''}); "
          f"sponsor H-1B at all {h['sponsors']}, for roles like ours {h['with_filings']}")


def cmd_enrich() -> int:
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from agent.runs import finish_run, start_run
    from collect.http import make_client
    from collect.pipeline import enrich_and_h1b
    from db.database import connect

    cfg = load_config()
    init_db()
    conn = connect()
    now = datetime.now(ZoneInfo(cfg.schedule.timezone))
    run_id = start_run(conn, "enrich", now)
    try:
        with make_client() as client:
            s = enrich_and_h1b(conn, cfg, client, now, lambda m: print(m, flush=True))
        s["enrich"]["closed"] = len(s["enrich"].pop("closed_ids"))
        finish_run(conn, run_id, datetime.now(now.tzinfo), ok=True, summary=s)
    except Exception as ex:
        finish_run(conn, run_id, datetime.now(now.tzinfo), ok=False, error=repr(ex)[:2000])
        raise
    finally:
        conn.close()
    _print_enrich(s)
    return 0


def cmd_score() -> int:
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from collect.score import score_jobs
    from db.database import connect

    cfg = load_config()
    init_db()
    conn = connect()
    try:
        _print_score(score_jobs(conn, cfg, datetime.now(ZoneInfo(cfg.schedule.timezone))))
    finally:
        conn.close()
    return 0


def cmd_run(port: int) -> int:
    import logging

    import uvicorn

    from agent.scheduler import Agent, setup_logging
    from web.app import create_app

    cfg = load_config()
    init_db()
    setup_logging()
    log = logging.getLogger("agent")
    agent = Agent(cfg)
    missed = agent.setup()
    agent.scheduler.start()
    log.info("agent running (DRY_RUN %s). Dashboard: http://127.0.0.1:%d  Press Ctrl+C to stop.",
             "ON" if load_env().dry_run else "OFF", port)
    if missed:
        log.info("catching up now: %s", ", ".join(missed))
    for job_id, when in agent.next_runs():
        log.info("next %s at %s", job_id, when.strftime("%Y-%m-%d %H:%M %Z"))
    try:
        # only this computer for now; Tailscale access comes in phase 7
        uvicorn.run(create_app(cfg, scheduler=True, agent=agent), host="127.0.0.1", port=port, log_level="warning")
    finally:
        log.info("stopping")
        agent.scheduler.shutdown(wait=False)
        from agent.scheduler import stop_prepare_process
        from apply.handoff import stop_all as stop_handoffs
        stop_prepare_process()                    # D81: filling runs in processes of their own; never submits
        stop_handoffs()
    # A task still running (a collection takes over an hour) would keep the program alive after the
    # dashboard is gone, and a second start would then run beside it. Leave now: an unfinished
    # collection runs again at the next start, an application being filled is prepared again.
    import logging
    import os
    logging.shutdown()
    os._exit(0)


def cmd_web(port: int) -> int:
    import uvicorn

    from web.app import create_app

    cfg = load_config()
    init_db()
    print(f"Dashboard: http://127.0.0.1:{port}  (web only, no scheduled tasks; Ctrl+C to stop)")
    uvicorn.run(create_app(cfg), host="127.0.0.1", port=port, log_level="warning")
    return 0


def cmd_gmail_auth() -> int:
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from db.database import connect
    from mail.fetch import set_start
    from mail.gmail import GmailAuthError, authorize, record_auth_state

    cfg, env = load_config(), load_env()
    init_db()
    sys.stdout.reconfigure(line_buffering=True)      # show the consent link at once, even when output is piped
    try:
        granted = authorize(env.gmail_credentials_file, env.gmail_token_file)
    except GmailAuthError as e:
        print(f"Gmail not connected: {e}", file=sys.stderr)
        return 1
    now = datetime.now(ZoneInfo(cfg.schedule.timezone))
    conn = connect()
    try:
        set_start(conn, now)
        record_auth_state(conn, "ok", now)
        start = conn.execute("SELECT value FROM settings WHERE key = 'gmail_start_at'").fetchone()["value"]
    finally:
        conn.close()
    print("Gmail connected with: " + ", ".join(s.rsplit("/", 1)[-1] for s in granted))
    print(f"Mail is read from {start[:16].replace('T', ' ')} on (D43).")
    return 0


def cmd_mail_preview(days: int | None, classify: bool = False) -> int:
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo

    from db.database import connect
    from mail.fetch import fetch_new, fetch_since
    from mail.gmail import Gmail, GmailAuthError, token_provider

    cfg, env = load_config(), load_env()
    tz = ZoneInfo(cfg.schedule.timezone)
    init_db()
    try:
        gmail = Gmail(token_provider(env.gmail_token_file))
        if days:
            msgs = fetch_since(gmail, datetime.now(tz) - timedelta(days=days), tz)
        else:
            conn = connect()
            try:
                msgs = fetch_new(conn, gmail, tz)
            finally:
                conn.close()
    except GmailAuthError as e:
        print(str(e), file=sys.stderr)
        return 1
    print(f"{len(msgs)} candidate email(s){f' in the last {days} days' if days else ' since the last check'} (nothing changed in Gmail):")
    llm = None
    if classify:
        from llm.client import from_env
        from mail.classify import classify as label
        llm = from_env(cfg.models)
    for m in msgs:
        print(f"  {m.received_at[:16].replace('T', ' ')}  {m.sender_addr[:40]:40}  {m.subject[:90]}")
        if llm:
            v = label(m, llm)
            print("      -> " + (f"{v.category} ({v.by}, {v.confidence:.2f})  company={v.company}  role={v.role}  {v.summary_zh}"
                                 if v else "model failed: would go to 待确认"))
    return 0


def cmd_resume_check() -> int:
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from agent.resume_watch import check_resumes, reviews
    from db.database import connect

    cfg = load_config()
    init_db()
    conn = connect()
    try:
        changed = check_resumes(conn, datetime.now(ZoneInfo(cfg.schedule.timezone)))
        open_reviews = reviews(conn)
    finally:
        conn.close()
    print(f"Changed resumes since the last check: {', '.join(changed) or 'none'}")
    for rv in open_reviews:
        n = sum(i["status"] == "open" for i in rv["items"])
        print(f"  {rv['file']}: {n} difference(s) waiting on the dashboard (Today)")
    return 0


def cmd_cover_letter(query: str) -> int:
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from db.database import connect
    from docs_gen.cover_letter import write_cover_letter
    from llm.client import from_env

    cfg = load_config()
    init_db()
    conn = connect()
    try:
        row = conn.execute("SELECT id, company, title, direction, score FROM jobs WHERE id = ? OR id LIKE ?",
                           (query, query + "%")).fetchone()
        if row is None:                              # company / title words: the best-scored open match
            words = query.lower().split()
            rows = [r for r in conn.execute("SELECT id, company, title, direction, score FROM jobs WHERE is_open = 1 "
                                            "AND score IS NOT NULL ORDER BY score DESC")
                    if all(w in (r["company"] + " " + r["title"]).lower() for w in words)]
            if not rows:
                print(f"no open job matches {query!r}", file=sys.stderr)
                return 1
            row = rows[0]
        d = cfg.directions.get(row["direction"]) if row["direction"] else None
        from agent.paths import ROOT
        resume = ROOT / d.resume if d and d.resume else None
        print(f"Writing a cover letter for {row['company']} - {row['title']} ({row['id'][:10]}) ...", flush=True)
        r = write_cover_letter(conn, from_env(cfg.models), row["id"],
                               datetime.now(ZoneInfo(cfg.schedule.timezone)), resume=resume)
    finally:
        conn.close()
    print(f"{r.letter.words()} words, {r.pages} page(s), version {r.version}, {r.attempts} attempt(s)")
    print("Fact check: " + ("passed" if r.check.ok else "needs a look:\n  - " + "\n  - ".join(r.check.problems)))
    print(f"Folder: {r.folder}")
    return 0


def _find_job(conn, query: str):
    row = conn.execute("SELECT id, company, title, url, direction, score, job_type, jd_text FROM jobs WHERE id = ? OR id LIKE ?",
                       (query, query + "%")).fetchone()
    if row is None:                              # company / title words: the best-scored open match
        words = query.lower().split()
        rows = [r for r in conn.execute("SELECT id, company, title, url, direction, score, job_type, jd_text FROM jobs WHERE is_open = 1 "
                                        "AND score IS NOT NULL ORDER BY score DESC")
                if all(w in (r["company"] + " " + r["title"]).lower() for w in words)]
        row = rows[0] if rows else None
    return row


def cmd_form_read(query: str, show: bool, as_json: bool, answers: bool = False) -> int:
    from apply.adapters import FormNotFound, read_form
    from apply.browser import SafePage, browser
    from db.database import connect

    if query.startswith("https://"):
        url, name, company, job = query, query, None, {"company": None, "title": None, "job_type": None, "jd_text": None}
    else:
        init_db()
        conn = connect()
        try:
            row = _find_job(conn, query)
        finally:
            conn.close()
        if row is None:
            print(f"no open job matches {query!r}", file=sys.stderr)
            return 1
        url, name, company = row["url"], f"{row['company']} - {row['title']}", row["company"]
        job = {k: row[k] for k in ("company", "title", "job_type", "jd_text", "direction")}
    print(f"Reading the form of {name} ({'window' if show else 'background'}; nothing is filled) ...", flush=True)
    with browser(visible=show) as ctx:
        sp = SafePage(ctx.new_page(), url)
        try:
            form = read_form(sp, url, company=company)
        except FormNotFound as e:
            print(f"Could not read the form: {e}", file=sys.stderr)
            return 1
        blocked = list(ctx.request_guard.blocked)
    if answers:
        return _print_answers(form, job)
    if as_json:
        print(form.model_dump_json(indent=1))
        return 0
    print(f"{form.ats} form at {form.url}")
    print(f"{len(form.fields)} questions, {len(form.required())} required; captcha: {form.captcha or 'none seen'}")
    section = object()
    for f in form.fields:
        if f.section != section:
            section = f.section
            print(f"  -- {section or 'Application'}")
        opts = (" [" + " / ".join(f.options[:6]) + (" ..." if len(f.options) > 6 else "") + "]") if f.options else ""
        print(f"  {'*' if f.required else ' '} {f.label[:90]}  ({f.kind}{', type to search' if f.searchable else ''}){opts}")
    for n in form.notes:
        print(f"  note: {n}")
    if blocked:
        print(f"  blocked requests: {blocked}")
    return 0


def cmd_app_check() -> int:
    """Can this process write what the agent writes? Run by the desktop app (JOB_AGENT_MODE=app-check)
    to check its macOS permissions; every test file / row is removed again."""
    from agent.paths import DATA_DIR, ROOT
    from db.database import connect
    results = {}
    try:
        c = connect()
        c.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('app_check', 'x')")
        c.execute("DELETE FROM settings WHERE key = 'app_check'")
        c.commit()
        c.close()
        results["database"] = "ok"
    except Exception as e:
        results["database"] = f"FAILED {type(e).__name__}: {e}"
    for name, path in (("log", DATA_DIR / "logs" / "agent.log"), ("applications", ROOT / "applications" / ".app_check")):
        try:
            if name == "log":
                with path.open("a", encoding="utf-8"):
                    pass
            else:
                path.write_text("x")
                path.unlink()
            results[name] = "ok"
        except Exception as e:
            results[name] = f"FAILED {type(e).__name__}: {e}"
    print("app-check:", results, flush=True)
    return 0 if all(v == "ok" for v in results.values()) else 1


def cmd_make_app(alias: bool) -> int:
    from agent.desktop import make_app
    try:
        app, link = make_app(alias=alias)
    except (RuntimeError, FileExistsError) as e:
        print(e, file=sys.stderr)
        return 1
    print(f"Built {app}")
    if link:
        print(f"Shortcut on the Desktop: {link}")
    print("Double-click it: it starts the agent if needed and opens the dashboard in its own window.")
    return 0


def cmd_prepare(query: str | None, show: bool | None, db: str | None = None, stop_when_paused: bool = False) -> int:
    """What the scheduler does every 10 minutes (D4, D56), now: one job, or the whole queue. The agent runs the
    queue this way in its own process (D81), with stop_when_paused: it stops between applications once the agent
    is paused or something is approved (submitting goes first, D69)."""
    from datetime import datetime
    from pathlib import Path as _P
    from zoneinfo import ZoneInfo

    from apply.adapters import adapter_for
    from apply.browser import browser
    from apply.prepare import eligible_jobs, prepare, run_queue, start_application
    from db.database import connect
    from llm.client import from_env

    cfg = load_config()
    db_path = _P(db) if db else None
    if db_path is None:
        init_db()
    tz = ZoneInfo(cfg.schedule.timezone)
    now = lambda: datetime.now(tz)                    # noqa: E731
    conn = connect(db_path) if db_path else connect()
    stop = None
    if stop_when_paused:
        from agent.scheduler import is_paused
        from apply.submit import auto_ats, queue as submit_queue

        def stop() -> bool:
            c = connect(db_path) if db_path else connect()
            try:
                return is_paused(c) or bool(submit_queue(c, auto_ats(cfg)))
            finally:
                c.close()
    try:
        llm = from_env(cfg.models, db_path) if db_path else from_env(cfg.models)
        if query:
            row = _find_job(conn, query)
            if row is None:
                print(f"no open job matches {query!r}", file=sys.stderr)
                return 1
            from apply.adapters.workday import is_workday
            if adapter_for(row["url"]) is None and not is_workday(row["url"]):   # Workday: by hand only until phase 6 is done
                print(f"no adapter for {row['url']} (Greenhouse, Lever, Ashby, Workday)", file=sys.stderr)
                return 1
            print(f"Preparing {row['company']} - {row['title']} (it will not submit) ...", flush=True)
            app_id = start_application(conn, row, now())
            vis = cfg.preferences.application.fill_visible if show is None else show
            with browser(visible=vis) as ctx:
                results = [{**prepare(conn, app_id, ctx, llm, cfg, now()), "application_id": app_id}]
        else:
            print(f"{len(eligible_jobs(conn, cfg, now()))} new job(s) to prepare, plus any application whose questions were answered ...",
                  flush=True)
            results = run_queue(conn, cfg, now, llm, visible=show, stop=stop)
    finally:
        conn.close()
    for r in results:
        print(f"  {r['application_id'][:8]} {r['status']}" + (f" ({r.get('review_level')})" if r.get("review_level") else "")
              + (f": {r['reason']}" if r.get("reason") else ""))
        if r.get("answered") is not None:
            print(f"      {r['answered']} answered, {r['ask']} for you, {r['blank']} left blank" +
                  (f"; the page filled by itself: {r['page_filled']}" if r.get("page_filled") else "") +
                  (f"; {r['letter']}" if r.get("letter") else ""))
    if not results:
        print("Nothing to prepare.")
    return 0


def cmd_form_fill(query: str, show: bool, keep: bool) -> int:
    """Phase 4 step ④ check by hand: open, read, answer, fill, read back, screenshot. Never submits
    (the guarded browser stops it); nothing is saved to the database yet (step ⑤)."""
    import time
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from docs_gen.resume_source import read_resume
    from agent.paths import ROOT
    from apply.adapters import FormNotFound, adapter_for
    from apply.answers import option_chooser, plan_answers
    from apply.browser import SafePage, browser
    from apply.fill import fill_form
    from apply.folders import copy_resume, folder_for_job, upload_copies
    from db.database import connect
    from kb.store import find_exact
    from llm.client import from_env

    cfg = load_config()
    init_db()
    conn = connect()
    try:
        row = _find_job(conn, query)
        if row is None:
            print(f"no open job matches {query!r}", file=sys.stderr)
            return 1
        adapter = adapter_for(row["url"])
        if adapter is None:
            print(f"no adapter for {row['url']} (phase 4: Greenhouse, Lever, Ashby)", file=sys.stderr)
            return 1
        now = datetime.now(ZoneInfo(cfg.schedule.timezone))
        folder = folder_for_job(conn, row["id"], now)
        d = cfg.directions.get(row["direction"]) if row["direction"] else None
        resume = ROOT / d.resume if d and d.resume and (ROOT / d.resume).exists() else None
        if resume:
            copy_resume(folder, resume)
        name = find_exact(conn, "Full name")
        files = upload_copies(folder, name.answer if name else None,
                              {"resume": folder / "resume.pdf", "cover_letter": folder / "cover_letter.pdf"})
        job = {k: row[k] for k in ("company", "title", "job_type", "jd_text")}
        llm = from_env(cfg.models)
        print(f"Filling {row['company']} - {row['title']} ({'window' if show else 'background'}; it will not submit) ...", flush=True)
        t = time.time()
        with browser(visible=show) as ctx:
            sp = SafePage(ctx.new_page(), row["url"], shots_dir=folder / "screenshots")
            try:
                data = adapter.open(sp, row["url"], company=row["company"])
            except FormNotFound as e:
                print(f"Could not open the form: {e}", file=sys.stderr)
                return 1
            form = adapter.read(sp, data)
            source = read_resume(folder / "resume.pdf")
            plan = plan_answers(form, conn, llm, job, source)
            form, plan, rep = fill_form(sp, form, plan, files, reread=lambda: adapter.read(sp, data),
                                        planner=lambda f: plan_answers(f, conn, llm, job, source), chooser=option_chooser(llm))
            print(f"Done in {time.time() - t:.0f} s. Still on the form: {sp.page.url}")
            for f in rep.filled:
                got = " / ".join(f.got) if isinstance(f.got, list) else (f.got or "")
                print(f"  {'✓' if f.ok else '✗'} {f.label[:70]}: {got[:80]!r}" + (f"   ({f.note})" if f.note else ""))
            for a in plan.answers:
                if a.status == "ask":
                    print(f"  ? {a.label[:70]}: for you to answer")
            for x in rep.page_filled:
                print(f"  ! left blank, but the page filled it by itself: {x}")
            if rep.new_fields:
                print(f"  appeared after an answer: {rep.new_fields}")
            print(f"Required and still empty: {rep.missing_required or 'none'}")
            print(f"Blocked submits: {rep.blocked_submits} {rep.blocked_submit_log or ''}; blocked requests: {rep.blocked_requests or 'none'}")
            print(f"Screenshot: {', '.join(rep.screenshots)}")
            if keep and show:
                input("The window stays open for you to look (it cannot submit). Press Enter to close it. ")
    finally:
        conn.close()
    return 0


def cmd_accuracy_test(count: int, resume_file: str | None, cont: str | None, pick_only: bool, show: bool, seed: int,
                      limit: int | None = None, system: str = "boards") -> int:
    """D40: unrelated jobs filled up to (never past) submit, one report. `system`: "boards" = Greenhouse,
    Lever, Ashby (phase 4); "workday" = one job per Workday company, a new account on each (phase 6)."""
    from concurrent.futures import ThreadPoolExecutor
    from datetime import datetime
    from pathlib import Path
    from urllib.parse import urlparse
    from zoneinfo import ZoneInfo

    from agent.paths import DATA_DIR, ROOT
    from apply import accuracy as acc
    from apply.adapters import adapter_for
    from apply.browser import browser
    from apply.folders import TESTS_DIR
    from collect.enrich import Fetcher, HostLimiter
    from collect.http import make_client
    from collect.pipeline import _known_from_db
    from collect.sources.boards import fetch_board
    from db.database import connect
    from llm.client import from_env

    cfg = load_config()
    init_db()
    tz = ZoneInfo(cfg.schedule.timezone)
    conn = connect()
    client = make_client()
    try:
        if cont:
            run_dir = Path(cont) if Path(cont).is_absolute() else TESTS_DIR / cont
            picks = acc.load_picks(run_dir)
            print(f"Continuing {run_dir} ({len(picks)} jobs)", flush=True)
        else:
            resume = Path(resume_file).expanduser() if resume_file else None
            if resume is None:
                d = cfg.directions.get("DE")
                resume = ROOT / d.resume if d and d.resume else None
            if resume is None or not resume.exists():
                print(f"no resume file at {resume}", file=sys.stderr)
                return 1
            names, wd_sites = _known_from_db(conn)
            rules = acc.all_direction_rules(cfg)
            done = {c.url for p in TESTS_DIR.glob("*/picks.json") for c in acc.load_picks(p.parent)}
            if system == "workday":
                import random
                from apply.adapters.workday import is_workday
                from collect.sources.workday import ServerPacer
                have = {r[0] for r in conn.execute("SELECT company FROM accounts WHERE ats = 'workday'")}
                tested = {c.slug for p in TESTS_DIR.glob("*/picks.json") for c in acc.load_picks(p.parent) if c.ats == "workday"}
                sites = sorted(s for s in wd_sites if s[0] not in have and f"{s[0]}/{s[1]}" not in tested)
                random.Random(seed).shuffle(sites)
                print(f"Reading Workday sites ({len(sites)} without an account yet) ...", flush=True)

                def enough(ps):
                    return len({c.company for c in acc.candidates(ps, names, rules, is_workday)}) >= count * 2

                postings = acc.workday_postings(client, sites, enough,
                                                ServerPacer(cfg.sources.workday.max_requests_per_minute_per_server),
                                                say=lambda m: print(m, flush=True))
                cands = acc.candidates(postings, names, rules, is_workday)
                picks = acc.pick(cands, per_ats=count, per_company=1, seed=seed, skip=done, systems=("workday",))
            else:
                boards = cfg.sources.company_boards
                tasks = [(ats, s) for ats in acc.SYSTEMS for s in getattr(boards, ats)]
                print(f"Reading {len(tasks)} job boards ...", flush=True)
                with ThreadPoolExecutor(8) as ex:
                    postings = [p for res in ex.map(lambda t: fetch_board(client, *t), tasks) if res for p in res]
                cands = acc.candidates(postings, names, rules, lambda u: adapter_for(u) is not None)
                picks = acc.pick(cands, per_ats=count // len(acc.SYSTEMS), seed=seed, skip=done)
            print(f"{len(postings)} postings, {len(cands)} unrelated US ones; picked {len(picks)}"
                  + (f" (skipping {len(done)} tested before)" if done else ""), flush=True)
            run_dir = acc.new_run(datetime.now(tz), suffix="phase6" if system == "workday" else "phase4")
            acc.save_picks(run_dir, picks, resume)
            acc.log(conn, datetime.now(tz), "accuracy_test_start", {"run": run_dir.name, "jobs": len(picks), "resume": resume.name})
            for i, c in enumerate(picks, 1):
                print(f"  {i:2d}. {c.ats:10s} {c.function:11s} {c.company} - {c.title}")
        if pick_only:
            print(f"Picked only; run it with: accuracy-test --continue {run_dir.name}")
            return 0
        llm = from_env(cfg.models)
        todo = [(i, c) for i, c in enumerate(picks, 1) if not acc.done(acc.job_folder(run_dir, i, c))]
        if limit:                                     # a few first, one per system
            from itertools import zip_longest
            by = [[t for t in todo if t[1].ats == a] for a in dict.fromkeys(c.ats for c in picks)]
            todo = [t for row in zip_longest(*by) for t in row if t][:limit]
        print(f"Filling {len(todo)} form(s) ({'window' if show else 'background'}; nothing is submitted) ...", flush=True)
        fetcher = Fetcher(client, HostLimiter(1.0))
        from collect.sources.workday import server_of
        kept_out: set[str] = set()                    # Workday servers blocking us in this run (D88)
        with browser(visible=show, profile_dir=DATA_DIR / "browser-profile-test") as ctx:
            for i, c in todo:
                server = server_of(urlparse(c.url).netloc) if c.ats == "workday" else ""
                if server and server in kept_out:
                    print(f"  {i:2d}. {c.company}: skipped, {server} is blocking us now (next --continue tries again)", flush=True)
                    continue
                jd = acc.fetch_jd(client, fetcher, c)
                res = acc.run_one(ctx, c, acc.job_folder(run_dir, i, c), run_dir / "resume.pdf", conn, llm, jd)
                x = res["summary"]
                acc.log(conn, datetime.now(tz), "accuracy_test_filled",
                        {"run": run_dir.name, "company": c.company, "title": c.title, "url": c.url, "status": res["status"],
                         "blocked_submits": x.get("blocked_submits")})
                acc.write_report(run_dir, len(picks), datetime.now(tz))
                if server and acc.blocked(res):
                    kept_out.add(server)
                line = (f"{x['answered']}/{x['questions']} filled, {x['ask']} would ask you, read back {x['read_ok']}/{x['filled']}"
                        + (f", stuck: {x['stuck']}" if x["stuck"] else "")) if res["status"] == "filled" else res.get("reason", "")
                print(f"  {i:2d}. {c.company} - {c.title[:50]}: {res['status']} ({res['seconds']} s) {line}", flush=True)
        print(f"Report: {acc.write_report(run_dir, len(picks), datetime.now(tz))}")
    finally:
        client.close()
        conn.close()
    return 0


def _print_answers(form, job: dict) -> int:
    """What the agent would answer (task form_match / open_question); saves nothing, fills nothing."""
    import time

    from docs_gen.resume_source import read_resume
    from agent.paths import ROOT
    from apply.answers import plan_answers
    from db.database import connect
    from llm.client import from_env

    cfg = load_config()
    conn = connect()
    try:
        t = time.time()
        d = cfg.directions.get(job["direction"]) if job.get("direction") else None
        resume = ROOT / d.resume if d and d.resume and (ROOT / d.resume).exists() else None
        plan = plan_answers(form, conn, from_env(cfg.models), job, read_resume(resume))
    finally:
        conn.close()
    mark = {"ok": "✓", "ask": "?", "blank": "-"}
    print(f"Answers ({time.time() - t:.0f} s):")
    for a in plan.answers:
        v = " / ".join(a.values) if a.values else (a.value or "")
        v = v if len(v) <= 110 else v[:107] + "..."
        tag = a.source if a.status == "ok" else ("ASK YOU" if a.status == "ask" else "left blank")
        if a.confidence is not None and a.source == "kb_semantic":
            tag += f" {a.confidence:.2f}"
        print(f"  {mark[a.status]} {a.label[:70]}{' [sensitive]' if a.sensitive else ''}\n      -> {v or '(' + a.note + ')'}   [{tag}]")
        for p in a.problems:
            print(f"      look: {p}")
    n = {s: sum(a.status == s for a in plan.answers) for s in mark}
    print(f"{n['ok']} answered, {n['ask']} for you to answer, {n['blank']} optional left blank; review: {plan.review_level()}")
    return 0


def cmd_kb_import(check: bool) -> int:
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from agent.paths import PROFILE_DIR
    from db.database import connect
    from kb.seed import import_seed, load_seed

    path = PROFILE_DIR / "kb_seed.yaml"
    if not path.exists():
        print(f"missing {path}", file=sys.stderr)
        return 1
    seed = load_seed(path)
    init_db()
    conn = connect()
    try:
        out = import_seed(conn, seed, datetime.now(ZoneInfo(load_config().schedule.timezone)), commit=not check)
    finally:
        conn.close()
    verb = "Would import" if check else "Imported"
    print(f"{verb} {out['imported']} answer(s) ({out['sensitive']} sensitive, confirmed by you); "
          f"{out['already_there']} already in the knowledge base were left as they are.")
    for k, label in (("skipped_unconfirmed", "Sensitive, not confirmed yet (set confirmed: true after checking)"),
                     ("skipped_no_answer", "No answer yet (ASK): asked when an application meets it")):
        if out[k]:
            print(f"{label}: {len(out[k])}")
            for q in out[k]:
                print(f"  - {q}")
    return 0


def cmd_kb_list() -> int:
    from db.database import connect
    from kb.store import all_entries

    init_db()
    conn = connect()
    try:
        rows = all_entries(conn)
    finally:
        conn.close()
    for e in rows:
        where = f"{e.category}:{e.company}" if e.company else e.category
        print(f"  [{where}{', sensitive' if e.sensitive else ''}] {e.question} -> {e.answer}")
    print(f"{len(rows)} answer(s)")
    return 0


def cmd_mail_trial(days: int) -> int:
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo

    from agent.paths import DATA_DIR
    from db.database import connect
    from llm.client import from_env
    from mail.fetch import fetch_since
    from mail.gmail import Gmail, GmailAuthError, token_provider
    from mail.trial import render, run_trial, write_report

    cfg, env = load_config(), load_env()
    tz = ZoneInfo(cfg.schedule.timezone)
    now = datetime.now(tz)
    init_db()
    try:
        msgs = fetch_since(Gmail(token_provider(env.gmail_token_file)), now - timedelta(days=days), tz)
    except GmailAuthError as e:
        print(str(e), file=sys.stderr)
        return 1
    conn = connect()
    try:
        rows = run_trial(conn, msgs, from_env(cfg.models))
    finally:
        conn.close()
    path = write_report(render(rows, days, now), DATA_DIR / "reports", now)
    print(f"{len(rows)} email(s) classified; nothing changed in Gmail or the database. Report: {path}")
    return 0


def cmd_suggest(limit: int | None, db: str | None) -> int:
    """Recommended answers for the questions waiting for the user (D65); fills nothing."""
    from datetime import datetime
    from pathlib import Path as _P
    from zoneinfo import ZoneInfo

    from apply.suggest import run
    from db.database import connect
    from llm.client import from_env

    cfg = load_config()
    tz = ZoneInfo(cfg.schedule.timezone)
    if db is None:
        init_db()
    conn = connect(_P(db)) if db else connect()
    try:
        s = run(conn, from_env(cfg.models), datetime.now(tz), limit=limit)
    finally:
        conn.close()
    print(f"Suggested answers for {s['suggested']} of {s['groups']} waiting question(s).")
    return 0


def cmd_handoff(app_id: str, db: str | None, cancel_file: str | None) -> int:
    """One hand-off (D72) in its own process (D81): fill an approved application from its saved answers and leave
    the window to the user. Prints "STATE <state>" lines while it runs and "RESULT <json>" at the end; the agent
    reads them. It stops (closes the window, nothing sent) once `cancel_file` exists."""
    import json
    from datetime import datetime
    from pathlib import Path as _P
    from zoneinfo import ZoneInfo
    from apply.browser import browser
    from apply.handoff import PROFILE
    from apply.submit import handoff_one
    from db.database import connect
    cfg = load_config()
    tz = ZoneInfo(cfg.schedule.timezone)
    cancel = _P(cancel_file) if cancel_file else None
    conn = connect(_P(db)) if db else connect()
    try:
        try:
            with browser(visible=True, profile_dir=PROFILE) as ctx:
                r = handoff_one(conn, app_id, ctx, datetime.now(tz),
                                cancelled=(lambda: cancel.exists()) if cancel else None,
                                on_state=lambda st: print(f"STATE {st}", flush=True))
        except Exception as e:                               # the browser did not open, or the page broke
            r = {"status": "needs_takeover", "reason": f"{type(e).__name__}: {e}"[:300]}
    finally:
        conn.close()
    print("RESULT " + json.dumps({"status": r.get("status"), "reason": r.get("reason")}, ensure_ascii=False), flush=True)
    return 0


def cmd_submit(only: str | None, limit: int | None, db: str | None = None, stop_when_paused: bool = False) -> int:
    """Submit approved applications now through apply/submit.py (all five checks). The agent runs this in its own
    process (D80) with stop_when_paused; by hand, pause the agent first."""
    from datetime import datetime
    from pathlib import Path as _P
    from zoneinfo import ZoneInfo
    from agent.scheduler import is_paused
    from apply.submit import run, queue
    from db.database import connect
    cfg = load_config()
    tz = ZoneInfo(cfg.schedule.timezone)
    conn = connect(_P(db)) if db else connect()
    try:
        ats = {a.strip() for a in only.split(",")} if only else None
        print(f"{len(queue(conn))} approved and waiting; submitting {limit or 'all'} ({only or 'any system'})", flush=True)
        for r in run(conn, cfg, lambda: datetime.now(tz), only_ats=ats, limit=limit,
                     stop=(lambda: is_paused(conn)) if stop_when_paused else None):
            print(r["application_id"][:8], r["status"], r.get("reason") or "")
    finally:
        conn.close()
    return 0


def cmd_mail_check() -> int:
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from db.database import connect
    from llm.client import from_env
    from mail.check import check_mail
    from mail.gmail import Gmail, GmailAuthError, token_provider

    cfg, env = load_config(), load_env()
    tz = ZoneInfo(cfg.schedule.timezone)
    init_db()
    conn = connect()
    try:
        s = check_mail(conn, Gmail(token_provider(env.gmail_token_file)), from_env(cfg.models), tz, lambda: datetime.now(tz))
    except GmailAuthError as e:
        print(str(e), file=sys.stderr)
        return 1
    finally:
        conn.close()
    print(f"Checked mail: {s}")
    return 0


def cmd_mail_eval() -> int:
    from agent.paths import ROOT
    from llm.client import from_env
    from mail.classify import classify, load_cases

    cfg = load_config()
    init_db()
    llm = from_env(cfg.models)
    cases = load_cases(ROOT / "tests" / "fixtures" / "mail" / "cases.yaml")
    right, company_off = 0, []
    for c, m in cases:
        v = classify(m, llm)
        got = v.category if v else "FAILED"
        ok = got == c["expect"]
        right += ok
        if v and c.get("company") and (v.company or "").lower() != c["company"].lower():
            company_off.append(f"{c['id']}: got {v.company!r}, expected {c['company']!r}")
        extra = f"company={v.company}  deadline={v.deadline}" if v else ""
        print(f"  {'ok  ' if ok else 'MISS'} {c['id']:24} expected {c['expect']:22} got {got:22} {extra}")
    print(f"Category: {right}/{len(cases)} right.  Company names off: {len(company_off)}")
    for w in company_off:
        print("  " + w)
    return 0 if right == len(cases) else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m agent")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check-config", help="validate config/*.yaml and print a summary")
    sub.add_parser("init-db", help="create data/agent.db from db/schema.sql")
    c = sub.add_parser("collect", help="run one collection now and write jobs to the database")
    c.add_argument("--sources", default="lists,boards,workday", help="comma list from: lists, boards, workday")
    sub.add_parser("enrich", help="check open jobs not checked yet: still open, JD, pay, H-1B")
    sub.add_parser("score", help="re-score all open jobs with the current config")
    r = sub.add_parser("run", help="keep running: scheduled tasks + dashboard (Ctrl+C to stop)")
    r.add_argument("--port", type=int, default=8000)
    w = sub.add_parser("web", help="only the dashboard, no scheduled tasks")
    w.add_argument("--port", type=int, default=8000)
    sub.add_parser("gmail-auth", help="connect Gmail in the browser (read + labels only)")
    mp = sub.add_parser("mail-preview", help="list candidate job emails without changing anything")
    mp.add_argument("--days", type=int, default=None, help="look back N days instead of since the last check")
    mp.add_argument("--classify", action="store_true", help="also label each email with the model (still changes nothing)")
    sub.add_parser("mail-eval", help="run the made-up test emails through the live classifier")
    sb = sub.add_parser("submit", help="submit approved applications now (pause the agent first)")
    sb.add_argument("--only", help="only these systems, e.g. greenhouse,lever")
    sb.add_argument("--limit", type=int, help="at most this many")
    sb.add_argument("--db", default=None, help="the database file (the agent passes its own)")
    sb.add_argument("--stop-when-paused", action="store_true", help="stop between applications once the agent is paused (the agent passes this)")
    sub.add_parser("mail-check", help="check new mail once now: update applications, label job mail, archive rejections")
    sg = sub.add_parser("suggest", help="recommended answers for the questions waiting for you (fills nothing)")
    sg.add_argument("--limit", type=int, default=None, help="at most this many questions")
    sg.add_argument("--db", default=None, help="another database file (for a trial on a copy)")
    sub.add_parser("resume-check", help="note changed resumes now (edits nothing)")
    cl = sub.add_parser("cover-letter", help="write a cover letter for one job into applications/")
    cl.add_argument("query", help="a job id (or its start), or words from the company and title")
    ac = sub.add_parser("app-check", help="check this process can write the database, logs and applications/ (desktop app)")
    ac.add_argument("--port", type=int, default=8000, help=argparse.SUPPRESS)
    ma = sub.add_parser("make-app", help="build the Job Agent desktop app and put a shortcut on the Desktop (Mac)")
    ma.add_argument("--no-shortcut", dest="alias", action="store_false", help="build the app only, no Desktop shortcut")
    pp = sub.add_parser("prepare", help="prepare one job's application, or the whole queue, now (never submits)")
    pp.add_argument("query", nargs="?", help="a job id (or its start), or words from the company and title; none = the queue")
    pp.add_argument("--show", action="store_true", default=None, help="watch the filling in a window")
    pp.add_argument("--background", dest="show", action="store_false", help="fill in the background")
    pp.add_argument("--db", default=None, help="the database file (the agent passes its own)")
    pp.add_argument("--stop-when-paused", action="store_true",
                    help="stop between applications once the agent is paused or something is approved (the agent passes this)")
    ho = sub.add_parser("handoff", help="open one approved application filled in, for you to click submit (the agent runs this)")
    ho.add_argument("app_id", help="the application id")
    ho.add_argument("--db", default=None, help="the database file (the agent passes its own)")
    ho.add_argument("--cancel-file", default=None, help="close the window once this file exists")
    ff = sub.add_parser("form-fill", help="fill a real form up to, never past, submit; read it back; screenshot")
    ff.add_argument("query", help="a job id (or its start), or words from the company and title")
    ff.add_argument("--show", action="store_true", help="open a window you can watch (default: in the background)")
    ff.add_argument("--keep", action="store_true", help="with --show: keep the window open until you press Enter")
    fr = sub.add_parser("form-read", help="open a job's application form and list its questions (fills nothing)")
    fr.add_argument("query", help="a job id (or its start), words from the company and title, or the job's URL")
    fr.add_argument("--show", action="store_true", help="open a window you can watch (default: in the background)")
    fr.add_argument("--json", action="store_true", help="print the whole reading as JSON")
    fr.add_argument("--answers", action="store_true", help="also show what the agent would answer (asks the model; saves nothing)")
    at = sub.add_parser("accuracy-test", help="D40: fill forms of unrelated jobs up to, never past, submit; write a report")
    at.add_argument("--count", type=int, default=60, help="how many jobs (boards: split evenly over Greenhouse, Lever, Ashby)")
    at.add_argument("--system", choices=("boards", "workday"), default="boards",
                    help="boards = Greenhouse, Lever, Ashby (phase 4); workday = one job per company, a new account each (phase 6)")
    at.add_argument("--resume-file", help="the resume PDF to upload (default: the DE resume)")
    at.add_argument("--continue", dest="cont", help="finish an earlier run (its folder name under applications/_tests/)")
    at.add_argument("--pick-only", action="store_true", help="only pick the jobs and list them")
    at.add_argument("--show", action="store_true", help="open a window you can watch (default: in the background)")
    at.add_argument("--seed", type=int, default=0)
    at.add_argument("--limit", type=int, help="fill only this many now (spread over the systems); --continue for the rest")
    ki = sub.add_parser("kb-import", help="import profile/kb_seed.yaml into the knowledge base")
    ki.add_argument("--check", action="store_true", help="only report what would be imported")
    sub.add_parser("kb-list", help="print the knowledge base")
    mt = sub.add_parser("mail-trial", help="classify recent mail and write a report of what would happen (changes nothing)")
    mt.add_argument("--days", type=int, default=30)
    args = ap.parse_args(argv)
    if args.cmd == "collect":
        return cmd_collect(args.sources)
    if args.cmd == "web":
        return cmd_web(args.port)
    if args.cmd == "run":
        return cmd_run(args.port)
    if args.cmd == "mail-preview":
        return cmd_mail_preview(args.days, args.classify)
    if args.cmd == "mail-eval":
        return cmd_mail_eval()
    if args.cmd == "resume-check":
        return cmd_resume_check()
    if args.cmd == "cover-letter":
        return cmd_cover_letter(args.query)
    if args.cmd == "app-check":
        return cmd_app_check()
    if args.cmd == "make-app":
        return cmd_make_app(args.alias)
    if args.cmd == "prepare":
        return cmd_prepare(args.query, args.show, args.db, args.stop_when_paused)
    if args.cmd == "handoff":
        return cmd_handoff(args.app_id, args.db, args.cancel_file)
    if args.cmd == "form-fill":
        return cmd_form_fill(args.query, args.show, args.keep)
    if args.cmd == "form-read":
        return cmd_form_read(args.query, args.show, args.json, args.answers)
    if args.cmd == "accuracy-test":
        return cmd_accuracy_test(args.count, args.resume_file, args.cont, args.pick_only, args.show, args.seed, args.limit,
                                 args.system)
    if args.cmd == "kb-import":
        return cmd_kb_import(args.check)
    if args.cmd == "kb-list":
        return cmd_kb_list()
    if args.cmd == "mail-trial":
        return cmd_mail_trial(args.days)
    if args.cmd == "suggest":
        return cmd_suggest(args.limit, args.db)
    if args.cmd == "submit":
        return cmd_submit(args.only, args.limit, args.db, args.stop_when_paused)
    if args.cmd == "mail-check":
        return cmd_mail_check()
    if args.cmd == "gmail-auth":
        return cmd_gmail_auth()
    return {"check-config": cmd_check_config, "init-db": cmd_init_db, "enrich": cmd_enrich, "score": cmd_score}[args.cmd]()


if __name__ == "__main__":
    sys.exit(main())
