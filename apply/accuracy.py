"""Fill accuracy test on jobs outside the user's directions (D40: phase 4 step ⑦; Workday in phase 6).

Unrelated = a US posting on one of the configured Greenhouse / Lever / Ashby boards whose title
matches none of the enabled directions (the collector drops it, the dashboard never shows it).
Picked spread out: at most `per_company` per company (raised only when a system has too few
companies), round-robin over job functions so more kinds of forms come up.

Each job: open the form, read it, plan the answers exactly as preparing does, fill, read back,
screenshot, and stop before submit (the guarded browser blocks it; DESIGN §9 unchanged). Nothing
goes to `applications` / `form_answers` / `kb_pending`: what the agent would ask the user is only
written in the report. No cover letter is written for these jobs: cover letter boxes are left
empty and noted. Results go to applications/_tests/<run>/ (one folder per job plus report.html).
"""
from __future__ import annotations

import hashlib
import html
import json
import random
import re
import shutil
import sqlite3
import time
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import httpx

from apply.folders import TESTS_DIR, slug, upload_copies
from kb.store import find_exact, normalize
from docs_gen.resume_source import read_resume

SYSTEMS = ("greenhouse", "lever", "ashby")
FUNCTIONS: list[tuple[str, re.Pattern]] = [(name, re.compile(rx, re.I)) for name, rx in [
    ("legal", r"legal|counsel|attorney|paralegal|compliance|privacy|regulatory"),
    ("people", r"recruit|talent|people|\bhr\b|human resources|benefits"),
    ("finance", r"financ|accountant|accounting|\btax|treasury|payroll|controller|audit|billing"),
    ("design", r"design|\bux\b|\bui\b|creative|illustrat|brand"),
    ("marketing", r"marketing|content|communications|\bpr\b|social media|growth|events?\b|copywrit"),
    ("sales", r"sales|account (executive|manager|director)|business development|\bsdr\b|\bbdr\b|partnerships?"),
    ("support", r"support|customer success|solutions|implementation|onboarding|technical account|customer experience"),
    ("engineering", r"engineer|developer|\bsre\b|devops|security|architect|hardware|firmware|mechanical|electrical"),
    ("operations", r"operations|\bops\b|program manag|project manag|facilities|workplace|office|assistant|procurement|supply"),
]]


def function_of(title: str) -> str:
    return next((name for name, rx in FUNCTIONS if rx.search(title)), "other")


@dataclass
class Candidate:
    ats: str
    slug: str
    company: str
    title: str
    url: str
    location: str
    function: str

    @property
    def id(self) -> str:
        return hashlib.md5(self.url.encode()).hexdigest()


def all_direction_rules(cfg):
    """Title rules for every direction, switched off ones too (ML): "unrelated" means none of them."""
    from collect.filters import TitleRules
    every = cfg.model_copy(deep=True)
    for d in every.directions.directions:
        d.enabled = True
    return TitleRules.from_config(every)


def candidates(postings, names: dict[tuple[str, str], str], rules, supported) -> list[Candidate]:
    """Postings outside every direction, in the US, on a system the agent can fill."""
    from collect.filters import is_us
    out: dict[str, Candidate] = {}
    for p in postings:
        title = " ".join(p.title.split())
        if not title or not p.url or rules.classify(title) or not is_us(p.locations, title) or not supported(p.url):
            continue
        if p.ats == "workday" and not p.locations:      # "3 Locations" in the list says nothing: may not be the US
            continue
        company = names.get((p.ats, p.slug)) or p.company or p.slug.replace("-", " ").title()
        c = Candidate(p.ats, p.slug, company, title, p.url, "; ".join(p.locations[:3]), function_of(title))
        out.setdefault(c.url, c)
    return list(out.values())


def pick(cands: list[Candidate], per_ats: int, per_company: int = 2, seed: int = 0,
         skip: set[str] = frozenset(), systems: tuple[str, ...] = SYSTEMS) -> list[Candidate]:
    """`per_ats` from each system, spread over functions and companies (same seed, same pick)."""
    rng = random.Random(seed)
    chosen: list[Candidate] = []
    for ats in systems:
        pool = [c for c in cands if c.ats == ats and c.url not in skip]
        by_fn: dict[str, list[Candidate]] = defaultdict(list)
        for c in sorted(pool, key=lambda c: (c.company, c.title, c.url)):
            by_fn[c.function].append(c)
        for lst in by_fn.values():
            rng.shuffle(lst)
        order = sorted(by_fn)
        rng.shuffle(order)
        taken: list[Candidate] = []
        per_co: Counter = Counter()
        cap = per_company
        while len(taken) < per_ats and any(by_fn.values()):
            progress = False
            for fn in order:
                if len(taken) >= per_ats:
                    break
                lst = by_fn[fn]
                i = next((i for i, c in enumerate(lst) if per_co[c.company] < cap), None)
                if i is None:
                    continue
                c = lst.pop(i)
                taken.append(c)
                per_co[c.company] += 1
                progress = True
            if not progress:                       # too few companies on this system: allow one more each
                cap += 1
        chosen += taken
    return chosen


def workday_postings(client: httpx.Client, sites: list[tuple[str, str]], enough, pacer=None,
                     say=lambda m: None) -> list:
    """Each site's newest postings (no search words), site by site, until `enough(postings)` says stop.
    A server that does not answer (rate limited, a human check) is skipped from then on (D88)."""
    from collect.sources.boards import Posting
    from collect.sources.workday import server_of, site_key
    bad: set[str] = set()
    out: list = []
    for host, site in sites:
        server = server_of(host)
        if server in bad:
            continue
        if pacer:
            pacer.wait(host)
        r = None
        try:
            r = client.post(f"https://{host}/wday/cxs/{host.split('.')[0]}/{site}/jobs",
                            json={"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": ""},
                            headers={"Accept": "application/json"})
            rows = (r.json().get("jobPostings") or []) if r.status_code == 200 else None
        except (httpx.HTTPError, ValueError):
            rows = None
        if rows is None:
            if r is None or r.status_code not in (404, 410):
                bad.add(server)
                say(f"  server {server} does not answer ({r.status_code if r is not None else 'no connection'}): skipped")
            continue
        for x in rows:
            loc = x.get("locationsText") or ""
            if x.get("externalPath"):
                out.append(Posting(ats="workday", slug=site_key(host, site), company=None, title=x.get("title", ""),
                                   url=f"https://{host}/{site}{x['externalPath']}",
                                   locations=[loc] if loc and "locations" not in loc.lower() else [], posted=None))
        if enough(out):
            break
    return out


# ---------------------------------------------------------------- one job

GH_ID = re.compile(r"(?:gh_jid=|/jobs/)(\d+)")


def fetch_jd(client: httpx.Client, fetcher, c: Candidate) -> str:
    from collect.enrich import parse_greenhouse
    try:
        if c.ats == "greenhouse":
            m = GH_ID.search(c.url)
            if not m:
                return ""
            r = client.get(f"https://boards-api.greenhouse.io/v1/boards/{c.slug}/jobs/{m[1]}")
            return parse_greenhouse(r.json()).text if r.status_code == 200 else ""
        return fetcher.fetch(c.url).text
    except (httpx.HTTPError, ValueError, KeyError):
        return ""


def no_letter(plan, files: dict) -> None:
    """These jobs get no cover letter: leave its box empty instead of failing on a missing file."""
    if "cover_letter" in files:
        return
    for a in plan.answers:
        if a.source == "file" and a.value == "cover_letter":
            a.status, a.source, a.value, a.note = "blank", "none", None, "test run: no cover letter is written for these jobs"


BLOCKED = ("human check", "limiting requests")     # the site kept us out: not a result about filling (D88)


def blocked(res: dict) -> bool:
    """The form never opened because the site was blocking us: try again in a later --continue."""
    return res.get("status") == "could_not_open" and any(w in (res.get("reason") or "") for w in BLOCKED)


def done(folder: Path) -> bool:
    f = folder / "result.json"
    return f.exists() and not blocked(json.loads(f.read_text(encoding="utf-8")))


def job_folder(run_dir: Path, n: int, c: Candidate) -> Path:
    return run_dir / f"{n:02d}_{c.ats}_{slug(c.company, 24)}_{slug(c.title, 40)}"


def run_one(ctx, c: Candidate, folder: Path, resume: Path, conn: sqlite3.Connection, llm, jd: str) -> dict:
    """Fill one form up to (never past) submit; write job.md, answers.md, result.json. Returns the result."""
    from apply.adapters import FormNotFound, adapter_for
    from apply.answers import option_chooser, plan_answers
    from apply.browser import SafePage
    from apply.fill import fill_form

    folder.mkdir(parents=True, exist_ok=True)
    (folder / "job.md").write_text(
        f"# {c.company} - {c.title}\n\n- Link: {c.url}\n- System: {c.ats}\n- Location: {c.location or 'not stated'}\n"
        f"- Function: {c.function}\n\n## Job description\n\n{jd or '(no JD text could be fetched)'}\n", encoding="utf-8")
    name = find_exact(conn, "Full name")
    files = upload_copies(folder, name.answer if name else None, {"resume": resume})
    job = {"company": c.company, "title": c.title, "job_type": None, "jd_text": jd or None}
    res = {"job": asdict(c), "folder": folder.name, "started": datetime.now().isoformat(timespec="seconds")}
    t = time.time()
    if c.ats == "workday":
        return _run_workday(ctx, c, folder, resume, conn, llm, jd, files, res, t)
    adapter = adapter_for(c.url)
    page = ctx.new_page()
    sp = SafePage(page, c.url, shots_dir=folder / "screenshots")

    def shot() -> list[str]:
        try:
            p = sp.screenshot("stopped")
            return [str(p)] if p else []
        except Exception:
            return []

    def planner(form):
        plan = plan_answers(form, conn, llm, job, read_resume(resume))
        no_letter(plan, files)
        return plan

    try:
        try:
            data = adapter.open(sp, c.url, company=c.company)
            form = adapter.read(sp, data)
        except FormNotFound as e:
            res.update(status="could_not_open", reason=str(e)[:300], screenshots=shot())
            return _finish(folder, res, t)
        plan = planner(form)
        conn.commit()                                  # model calls log usage on their own connection
        form, plan, rep = fill_form(sp, form, plan, files, reread=lambda: adapter.read(sp, data),
                                    planner=planner, chooser=option_chooser(llm, job=job))
        res.update(status="filled", form=form.model_dump(), plan=plan.model_dump(), report=rep.model_dump(),
                   screenshots=rep.screenshots, still_on=sp.page.url)
    except Exception as e:                             # a page that broke under us
        res.update(status="stopped", reason=f"{type(e).__name__}: {str(e)[:300]}", screenshots=shot())
    finally:
        try:
            conn.commit()
        except sqlite3.Error:
            pass
        page.close()
    return _finish(folder, res, t)


def _run_workday(ctx, c: Candidate, folder: Path, resume: Path, conn, llm, jd: str, files: dict, res: dict,
                 t: float) -> dict:
    """Workday: sign in or create the account, fill step by step, stop at Review (never submits).
    A run that stopped on a later step still counts what it filled before; why it stopped is kept."""
    from zoneinfo import ZoneInfo
    from agent.config import load_config
    from apply.answers import transcript_path
    from apply.prepare import WorkdayStop, fill_workday
    cfg = load_config()
    now = datetime.now(ZoneInfo(cfg.schedule.timezone))
    if (tr := transcript_path()) is not None:
        name = find_exact(conn, "Full name")
        files = {**files, **upload_copies(folder, name.answer if name else None, {"transcript": tr})}
    job = {"company": c.company, "title": c.title, "location": c.location, "job_type": None, "jd_text": jd or None}
    try:
        got = fill_workday(conn, ctx, llm, cfg, now, c.url, job, files, resume, folder)
    except Exception as e:
        got = WorkdayStop(f"{type(e).__name__}: {str(e)[:300]}")
    if isinstance(got, WorkdayStop):
        shots = [str(got.shot)] if got.shot else []
        if got.partial and got.partial[1].answers:
            form, plan, rep = got.partial
            res.update(status="filled", form=form.model_dump(), plan=plan.model_dump(), report=rep.model_dump(),
                       screenshots=rep.screenshots + shots, reached_review=False, stop_reason=got.reason)
        else:
            unopened = got.reason.startswith(("the form could not be opened", "the site "))
            res.update(status="could_not_open" if unopened else "stopped", reason=got.reason[:300], screenshots=shots)
    else:
        form, plan, rep, review = got
        reason = None if review else "stopped before Review: questions the user would answer first"
        res.update(status="filled", form=form.model_dump(), plan=plan.model_dump(), report=rep.model_dump(),
                   screenshots=rep.screenshots, reached_review=review, stop_reason=reason)
    try:
        conn.commit()
    except sqlite3.Error:
        pass
    return _finish(folder, res, t)


def _finish(folder: Path, res: dict, t: float) -> dict:
    res["seconds"] = round(time.time() - t)
    res["summary"] = summarize(res)
    (folder / "result.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    (folder / "answers.md").write_text(answers_md(res), encoding="utf-8")
    return res


# ---------------------------------------------------------------- judging

LETTER_NOTE = "test run: no cover letter"


def rows(res: dict) -> list[dict]:
    """One row per question: the answer, where it came from, what the page shows afterwards."""
    if res.get("status") != "filled":
        return []
    fields = {f["key"]: f for f in res["form"]["fields"]}
    filled = {x["key"]: x for x in res["report"]["filled"]}
    out = []
    for a in res["plan"]["answers"]:
        f = fields.get(a["key"], {})
        fl = filled.get(a["key"])
        value = " / ".join(a["values"]) if a["values"] else (a["value"] or "")
        by_model = any("chosen by the model" in p for p in a["problems"])
        out.append({
            "key": a["key"], "label": a["label"], "required": f.get("required", False), "kind": a["kind"],
            "sensitive": a["sensitive"], "status": a["status"], "source": a["source"], "value": value,
            "confidence": a["confidence"], "picked": a.get("picked"), "by_model": by_model,
            "read_ok": fl["ok"] if fl else None, "got": fl["got"] if fl else None,
            "problems": a["problems"], "note": a["note"], "options": f.get("options", []),
            "letter": a["note"].startswith(LETTER_NOTE),
        })
    return out


def summarize(res: dict) -> dict:
    rs = rows(res)
    if res.get("status") != "filled":
        return {"status": res.get("status")}
    rep = res["report"]
    letters = {r["label"] for r in rs if r["letter"]}
    stuck = [x for x in rep["missing_required"] if x not in letters and
             not any(r["label"] == x and r["status"] == "ask" for r in rs)]
    filled = [r for r in rs if r["read_ok"] is not None]
    mismatch = [r for r in filled if not r["read_ok"]]
    return {
        "status": "filled",
        "questions": len(rs),
        "answered": sum(r["status"] == "ok" for r in rs),
        "ask": sum(r["status"] == "ask" for r in rs),
        "blank": sum(r["status"] == "blank" and not r["letter"] for r in rs),
        "letter_required": any(r["letter"] and r["required"] for r in rs),
        "filled": len(filled), "read_ok": len(filled) - len(mismatch),
        "mismatch": [r["label"] for r in mismatch],
        "stuck": stuck,                                 # required, meant to be filled, still empty
        "page_filled": rep["page_filled"],
        "sources": dict(Counter(r["source"] for r in rs if r["status"] == "ok")),
        "blocked_submits": rep["blocked_submits"],
    }


SRC_ZH = {"kb_exact": "知识库原话", "kb_semantic": "知识库（模型对上的）", "generated": "模型写的", "guessed": "agent 自己选的小问题（D89）", "file": "文件",
          "rule": "固定规则（简历、地址、Workday 账号页等）", "none": ""}
STATUS_ZH = {"ok": "已填", "ask": "会问你", "blank": "留空"}


def answers_md(res: dict) -> str:
    c = res["job"]
    lines = [f"# {c['company']} - {c['title']}", "", f"- Link: {c['url']}", f"- Result: {res['status']}"
             + (f" ({res.get('reason')})" if res.get("reason") else ""), f"- Time: {res.get('seconds')} s", ""]
    for r in rows(res):
        mark = {"ok": "✓" if r["read_ok"] else "✗", "ask": "?", "blank": "-"}[r["status"]]
        lines.append(f"{mark} {'*' if r['required'] else ' '} {r['label']}")
        lines.append(f"    -> {r['value'] or '(' + r['note'] + ')'}   [{r['source']}"
                     + (f" {r['confidence']:.2f}" if r["confidence"] is not None and r["source"] == "kb_semantic" else "") + "]")
        if r["status"] == "ok" and not r["read_ok"]:
            lines.append(f"    page shows: {r['got']!r}")
        for p in r["problems"]:
            lines.append(f"    look: {p}")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- the report

def load_results(run_dir: Path) -> list[dict]:
    out = []
    for p in sorted(run_dir.glob("*/result.json")):
        try:
            out.append(json.loads(p.read_text(encoding="utf-8")))
        except ValueError:
            continue
    return out


def _rel(run_dir: Path, p: str) -> str:
    try:
        return Path(p).resolve().relative_to(run_dir.resolve()).as_posix()
    except ValueError:
        return p


def render(run_dir: Path, results: list[dict], planned: int, now: datetime) -> str:
    e = html.escape
    filled = [r for r in results if r["status"] == "filled"]
    s = [r["summary"] for r in filled]
    tot = lambda k: sum(x[k] for x in s)                                 # noqa: E731
    src = Counter()
    for x in s:
        src.update(x["sources"])
    pct = lambda a, b: f"{100 * a / b:.0f}%" if b else "-"              # noqa: E731
    by_ats = Counter((r["job"]["ats"], r["status"]) for r in results)

    # what to spot-check: one line per distinct (question, answer), most frequent first
    check: dict[tuple, dict] = {}
    asks: dict[str, dict] = {}
    for r in filled:
        for q in rows(r):
            if q["status"] == "ok" and (q["source"] in ("kb_semantic", "generated", "guessed") or q["by_model"]):
                why = "模型挑的选项" if q["by_model"] else SRC_ZH.get(q["source"], q["source"])
                k = (normalize(q["label"]), q["value"] if q["source"] != "generated" else r["folder"], why)
                d = check.setdefault(k, {"label": q["label"], "value": q["picked"] or q["value"], "why": why,
                                         "sensitive": q["sensitive"], "conf": q["confidence"], "jobs": []})
                d["jobs"].append(r)
            if q["status"] == "ask":
                d = asks.setdefault(normalize(q["label"]), {"label": q["label"], "jobs": [], "options": q["options"],
                                                            "sensitive": q["sensitive"], "note": q["note"]})
                d["jobs"].append(r)

    def link(r: dict) -> str:
        return f'<a href="{e(r["folder"])}/answers.md">{e(r["job"]["company"])}</a>'

    def jobs_of(lst: list[dict]) -> str:
        return "、".join(link(r) for r in lst[:6]) + (f" 等 {len(lst)} 个" if len(lst) > 6 else "")

    def conf(d: dict) -> str:
        return f" {d['conf']:.2f}" if d["conf"] is not None and d["why"] == SRC_ZH["kb_semantic"] else ""

    check_rows = "".join(
        f"<tr><td>{e(d['label'])}{' <span class=tag>敏感</span>' if d['sensitive'] else ''}</td>"
        f"<td>{e((d['value'] or '')[:300])}</td><td>{e(d['why'])}{conf(d)}</td>"
        f"<td>{len(d['jobs'])}</td><td>{jobs_of(d['jobs'])}</td></tr>"
        for d in sorted(check.values(), key=lambda d: (not d["sensitive"], -len(d["jobs"]), d["label"])))
    ask_rows = "".join(
        f"<tr><td>{e(d['label'])}{' <span class=tag>敏感</span>' if d['sensitive'] else ''}</td><td>{len(d['jobs'])}</td>"
        f"<td class=s>{e(' / '.join(d['options'][:8]) + (' …' if len(d['options']) > 8 else ''))}</td>"
        f"<td class=s>{e(d['note'])}</td><td>{jobs_of(d['jobs'])}</td></tr>"
        for d in sorted(asks.values(), key=lambda d: (-len(d["jobs"]), d["label"])))
    problems = []
    for r in filled:
        x = r["summary"]
        for m in x["mismatch"]:
            problems.append((r, "填了但页面上读回来不一致", m))
        for m in x["stuck"]:
            problems.append((r, "必填题没填上", m))
        for m in x["page_filled"]:
            problems.append((r, "本该留空、页面自己填了", m))
    for r in results:
        if r["status"] == "filled" and r.get("stop_reason"):
            problems.append((r, "没填到最后一页（Review）", r["stop_reason"]))
        if r["status"] != "filled":
            problems.append((r, "表打不开" if r["status"] == "could_not_open" else "填到一半停了", r.get("reason", "")))
    prob_rows = "".join(f"<tr><td>{link(r)} · {e(r['job']['title'])}</td><td>{e(kind)}</td><td>{e(str(what))}</td></tr>"
                        for r, kind, what in problems)

    def shots(r: dict) -> str:
        return " ".join(f'<a href="{e(_rel(run_dir, p))}">截图{i + 1 if len(r["screenshots"]) > 1 else ""}</a>'
                        for i, p in enumerate(r.get("screenshots") or []))

    job_rows = "".join(
        f"<tr><td>{e(r['job']['ats'])}</td><td>{link(r)}</td><td><a href=\"{e(r['job']['url'])}\">{e(r['job']['title'])}</a>"
        f"<div class=s>{e(r['job']['function'])} · {e(r['job']['location'])}</div></td>"
        + (f"<td>{r['summary']['questions']}</td><td>{r['summary']['answered']}</td><td>{r['summary']['ask']}</td>"
           f"<td>{r['summary']['blank']}</td><td>{r['summary']['read_ok']}/{r['summary']['filled']}</td>"
           f"<td>{len(r['summary']['stuck']) or ''}</td>"
           if r["status"] == "filled" else f"<td colspan=6 class=s>{e(r['status'])}: {e(r.get('reason', ''))}</td>")
        + f"<td>{r.get('seconds', '')} 秒</td><td>{shots(r)}</td></tr>"
        for r in results)
    n_ask_jobs = sum(1 for x in s if x["ask"])
    targets = Counter(urlparse(x.split(" ", 1)[-1]).hostname or x[:40] for r in filled for x in r["report"]["blocked_submit_log"])
    blocked_to = ("，发往：" + "、".join(f"{h} {n} 次" for h, n in targets.most_common())) if targets else ""
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>填表准确度测试 {now:%Y-%m-%d}</title>
<style>
:root{{--bg:#fff;--fg:#161616;--mute:#525252;--line:#e0e0e0;--head:#f4f4f4;--warn:#da1e28}}
@media (prefers-color-scheme:dark){{:root{{--bg:#161616;--fg:#f4f4f4;--mute:#c6c6c6;--line:#393939;--head:#262626;--warn:#ff8389}}}}
body{{background:var(--bg);color:var(--fg);font:14px/1.5 -apple-system,"PingFang SC","Microsoft YaHei",sans-serif;margin:32px}}
a{{color:inherit}} p,.s{{color:var(--mute)}} .s{{font-size:12px}} table{{border-collapse:collapse;width:100%;margin-bottom:28px}}
th,td{{border-bottom:1px solid var(--line);padding:6px 8px;text-align:left;vertical-align:top}} th{{background:var(--head)}}
.tag{{color:var(--warn);font-size:12px}} h3{{margin-top:32px}}
</style></head><body>
<h2>填表准确度测试（D40）：和你方向无关的岗位</h2>
<p>{now:%Y-%m-%d %H:%M} 更新。每份只填到提交前一步，没有提交（拦下的提交动作 {tot('blocked_submits')} 次{blocked_to}）。
这些岗位不进“我的申请”，会问你的题也没有进“等你回答”，只记在这里。没有为这些岗位写 cover letter，cover letter 的框留空。</p>
<p>计划 {planned} 个，已跑 {len(results)} 个：填完 {len(filled)} 个，表打不开 {sum(r['status'] == 'could_not_open' for r in results)} 个，
中途停下 {sum(r['status'] == 'stopped' for r in results)} 个。按系统：{'、'.join(f'{a} {by_ats[(a, "filled")]}/{sum(v for (x, _), v in by_ats.items() if x == a)}' for a in dict.fromkeys(r['job']['ats'] for r in results))}。</p>
<p>填完的 {len(filled)} 份共 {tot('questions')} 道题：agent 填了 {tot('answered')} 道，会问你 {tot('ask')} 道（{n_ask_jobs} 份里有），选填留空 {tot('blank')} 道。
填了的题读回来和要填的一致：{tot('read_ok')}/{tot('filled')}（{pct(tot('read_ok'), tot('filled'))}）；必填题该填却没填上的 {sum(len(x['stuck']) for x in s)} 道。
答案来源：{'、'.join(f'{SRC_ZH.get(k, k)} {v}' for k, v in src.most_common())}。</p>

<h3>1. 请你抽查：模型对上的、模型写的、模型挑的选项（{len(check)} 种）</h3>
<p>同一道题、同一个答案合并成一行。敏感题排在最前。点公司名看那份表的全部答案。</p>
<table><tr><th>问题</th><th>填的答案</th><th>来源</th><th>次数</th><th>岗位</th></tr>{check_rows}</table>

<h3>2. 正式申请时会问你的题（{len(asks)} 种）</h3>
<p>同一道题合并。这些题在知识库里还没有你的答案；正式申请时你回答一次，以后同样的题就自动填。</p>
<table><tr><th>问题</th><th>次数</th><th>表上的选项</th><th>为什么问你</th><th>岗位</th></tr>{ask_rows}</table>

<h3>3. 出问题的地方（{len(problems)} 处）</h3>
<table><tr><th>岗位</th><th>问题</th><th>哪一题 / 原因</th></tr>{prob_rows}</table>

<h3>4. 每个岗位</h3>
<table><tr><th>系统</th><th>公司</th><th>岗位</th><th>题数</th><th>已填</th><th>会问你</th><th>留空</th><th>读回一致</th><th>没填上</th><th>用时</th><th>截图</th></tr>{job_rows}</table>
</body></html>"""


def write_report(run_dir: Path, planned: int, now: datetime) -> Path:
    p = run_dir / "report.html"
    p.write_text(render(run_dir, load_results(run_dir), planned, now), encoding="utf-8")
    return p


# ---------------------------------------------------------------- the whole run

def new_run(now: datetime, root: Path = TESTS_DIR, suffix: str = "phase4") -> Path:
    run_dir = root / f"{now:%Y-%m-%d_%H%M}_{suffix}"
    run_dir.mkdir(parents=True, exist_ok=False)
    return run_dir


def save_picks(run_dir: Path, picks: list[Candidate], resume: Path) -> None:
    shutil.copy2(resume, run_dir / "resume.pdf")
    (run_dir / "picks.json").write_text(json.dumps([asdict(c) for c in picks], ensure_ascii=False, indent=1), encoding="utf-8")


def load_picks(run_dir: Path) -> list[Candidate]:
    return [Candidate(**x) for x in json.loads((run_dir / "picks.json").read_text(encoding="utf-8"))]


def log(conn: sqlite3.Connection, now: datetime, action: str, detail: dict) -> None:
    conn.execute("INSERT INTO action_log (ts, actor, action, application_id, detail) VALUES (?, 'agent', ?, NULL, ?)",
                 (now.isoformat(timespec="seconds"), action, json.dumps(detail, ensure_ascii=False)))
    conn.commit()
