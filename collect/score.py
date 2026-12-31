"""Rule-based scoring (DESIGN 7.1 step 7): one 0-100 score per open job, with reasons.

Components, each 0-100, combined as a weighted mean (weights in preferences.yaml `scoring`):
  fit          direction base score, key skills the JD asks for, years of experience (D22)
  sponsorship  sponsorship flag (D23, D24, D33) and the employer's H-1B record (D34)
  network      contacts at the company; left out until contacts exist (phase 8)
  location     preferred city / remote / other (preferences.yaml `location.tiers`)
  pay          percentile of the yearly pay among jobs of the same type; 50 when not posted
  freshness    days since posted

Every run re-scores all open jobs (it is cheap, and weights or rules may have changed) and
re-applies the title rules, so a direction keyword edited in config takes effect at once:
jobs that no longer pass get direction = NULL and no score, and drop out of the pages.

`skip` marks jobs that stay listed but are not prepared automatically:
citizenship / clearance required (D23) and full-time jobs that say no sponsorship (D8, D24).
"""
from __future__ import annotations

import bisect
import json
import re
import sqlite3
from datetime import datetime

from agent.config import AppConfig
from collect.filters import TitleRules, is_us
from collect.sources.workday import url_location

# Geography, not preference: suburbs counted as part of a preferred city.
METRO = {
    "chicago": ["evanston", "naperville", "schaumburg", "oak brook", "oakbrook terrace", "deerfield", "northbrook", "skokie",
                "rosemont", "downers grove", "lincolnshire", "lake forest", "itasca", "hoffman estates", "arlington heights",
                "des plaines", "elk grove village", "lisle", "warrenville", "north chicago", "riverwoods", "mettawa",
                "abbott park", "bolingbrook", "joliet", "aurora", "elgin", "glenview", "northfield", "libertyville",
                "vernon hills", "rolling meadows", "wood dale", "bannockburn", "oak park", "park ridge", "mount prospect",
                "wheeling", "buffalo grove", "lombard", "westchester", "burr ridge", "oak lawn", "waukegan", "glen ellyn",
                "wheaton", "romeoville", "plainfield", "orland park", "tinley park", "cicero", "berwyn", "niles",
                "morton grove", "lake zurich", "palatine", "barrington", "st. charles", "saint charles", "batavia", "geneva"],
}
STATE_OF = {"chicago": r"(?:il|illinois)"}
REMOTE = re.compile(r"\bremote\b", re.I)

YOE = re.compile(r"(\d{1,2})\s*\+?\s*(?:(?:-|–|to)\s*\d{1,2}\s*)?(?:years?|yrs?)\b[^.]{0,40}"
                 r"(?:experience|industry|professional|relevant|working)", re.I)
PHD_STUDENT = re.compile(r"(?:enrolled in|pursuing) (?:a |an )?ph\.?d|ph\.?d\.? (?:students?|candidates?)|doctoral (?:students?|candidates?)", re.I)
NOT_PHD_ONLY = re.compile(r"master|\bm\.?s\.?\b|bachelor|\bb\.?s\.?\b|undergrad|graduate students?", re.I)

PER_YEAR = {"hour": 2080, "week": 52, "month": 12, "year": 1}

def T(zh: str, en: str) -> dict[str, str]:
    """One reason in both dashboard languages (D41)."""
    return {"zh": zh, "en": en}


SKIP_TEXT = {"citizenship_required": T("只招美国公民或需要安全许可，不自动准备",
                                       "U.S. citizens or security clearance only: not prepared automatically"),
             "no_sponsorship": T("全职岗位写明不提供担保，不自动准备",
                                 "Full-time role says no visa sponsorship: not prepared automatically")}


# ---------------------------------------------------------------- components

def _city_rx(city: str) -> re.Pattern:
    c = city.lower()
    names = "|".join(re.escape(x) for x in [c] + METRO.get(c, []))
    state = STATE_OF.get(c)
    # the city itself matches anywhere; a suburb only with its state (or none): "Aurora, CO" is not Chicago
    tail = rf"(?=\s*(?:,\s*{state}\b|$|;|\s*-|\s*\())" if state else ""
    return re.compile(rf"\b{re.escape(c)}\b|\b(?:{names})\b{tail}", re.I)


def location_tier(location: str | None, cfg: AppConfig) -> tuple[str, dict]:
    """('preferred' | 'remote' | 'other', reason)."""
    loc = cfg.preferences.location
    parts = [p.strip() for p in (location or "").split(";") if p.strip()]
    for city in loc.preferred_cities:
        rx = _city_rx(city)
        if any(rx.search(p) for p in parts):
            return "preferred", T(f"{city} 地区（首选）", f"{city} area (first choice)")
    if loc.remote_ok and any(REMOTE.search(p) for p in parts):
        return "remote", T("可远程", "Remote")
    return "other", T("其他地点", "Other location") if parts else T("未写地点", "No location given")


def location_score(location: str | None, cfg: AppConfig) -> tuple[float, dict]:
    tier, reason = location_tier(location, cfg)
    return getattr(cfg.preferences.location.tiers, tier), reason


def _skill_rx(skill: str) -> re.Pattern:
    """'A/B testing' matches 'A/B tests', 'statistics' 'statistical', 'LLM' 'LLMs', 'APIs' 'API'."""
    s = skill.lower().strip()
    if len(s) > 4:                                   # long: a prefix match, so endings may vary
        s, tail = re.sub(r"(ing|s)$", "", s), ""
    else:                                            # short ('SQL', 'LLM', 'APIs', 'AWS'): whole word, optional plural
        s, tail = (s[:-1] if len(s) > 3 and s.endswith("s") else s), r"s?(?![a-z0-9])"
    body = r"[\s-]+".join(re.escape(w) for w in s.split())
    return re.compile(rf"(?<![a-z0-9]){body}{tail}", re.I)


def years_required(text: str) -> int | None:
    ys = [int(m) for m in YOE.findall(text) if int(m) < 20]
    return min(ys) if ys else None


def fit_score(direction, text: str, title: str = "") -> tuple[float, list[str], list[dict], list[dict]]:
    """Return (fit, matched skills, pros, cons)."""
    fit, pros, cons = direction.base_score, [], []
    matched: list[str] = []
    if direction.key_skills:
        if len(text) > 300:
            matched = [s for s in direction.key_skills if _skill_rx(s).search(text)]
            share = len(matched) / len(direction.key_skills)
        else:
            share = 0.5                                         # no JD: neither reward nor punish
        fit = fit * 0.8 + 20 * share
        if matched:
            n = f"{len(matched)}/{len(direction.key_skills)}"
            pros.append(T(f"JD 提到 {n} 项 {direction.display} 核心技能：" + "、".join(matched[:5]),
                          f"JD mentions {n} {direction.display} core skills: " + ", ".join(matched[:5])))
    if direction.title_core and not re.search(r"\b(?:" + "|".join(direction.title_core) + ")", title, re.I):
        fit -= 10
        cons.append(T("职位名称和数据关系不大", "Job title has little to do with data"))
    y = years_required(text)
    if y:                                                       # D22: experience required -> lower, not excluded
        fit -= {1: 5, 2: 10, 3: 20, 4: 25}.get(y, 30)
        cons.append(T(f"要求 {y} 年以上工作经验", f"Asks for {y}+ years of experience"))
    if PHD_STUDENT.search(text) and not NOT_PHD_ONLY.search(text):
        fit -= 15
        cons.append(T("JD 写的是招博士生", "JD is written for PhD students"))
    return max(0.0, min(100.0, fit)), matched, pros, cons


def sponsorship_score(flag: str | None, job_type: str, h1b: dict | None, skip_no: bool) -> tuple[float, str | None, dict, bool]:
    """Return (score, skip, reason, reason_is_good)."""
    if flag == "citizenship_required":
        return 0, "citizenship_required", T("只招美国公民或需要安全许可", "U.S. citizens or security clearance only"), False
    if flag == "explicitly_no":
        if job_type == "intern":                                # D24: CPT still works for internships
            return 40, None, T("JD 写明不担保（实习可用 CPT，但转正没有 H-1B）",
                               "JD says no sponsorship (CPT works for the internship, but no H-1B for a return offer)"), False
        return 0, ("no_sponsorship" if skip_no else None), T("JD 写明不提供担保", "JD says no visa sponsorship"), False
    if flag == "offers":
        return 100, None, T("JD 写明提供签证担保", "JD says it sponsors visas"), True
    if not h1b:
        return 50, None, T("JD 没写担保；H-1B 记录还没查到", "JD says nothing about sponsorship; H-1B records not looked up yet"), False
    f, t = h1b.get("filings", 0), h1b.get("total", 0)
    if f >= 1:
        good = T(f"近两年给类似职位办过 {f} 份 H-1B", f"Filed {f} H-1Bs for similar roles in the last two years")
        return (90 if f >= 20 else 80 if f >= 3 else 70), None, good, True
    if t:
        return 60, None, T(f"办过 H-1B（{t} 份），但没有类似职位", f"Filed H-1Bs ({t}), but none for similar roles"), False
    return 35, None, T("近两年没查到 H-1B 记录（公司法定名称可能不同）",
                       "No H-1B records found for the last two years (the legal name may differ)"), False


def yearly_pay(lo: float | None, hi: float | None, unit: str | None) -> float | None:
    if not (lo or hi) or unit not in PER_YEAR:
        return None
    lo, hi = lo or hi, hi or lo
    return (lo + hi) / 2 * PER_YEAR[unit]


def freshness_score(posted: str | None, now: datetime) -> tuple[float, int | None]:
    if not posted:
        return 50, None
    try:
        d = datetime.fromisoformat(posted)
    except ValueError:
        return 50, None
    if d.tzinfo is None:
        d = d.replace(tzinfo=now.tzinfo)
    days = max(0, (now - d).days)
    return max(30.0, 100 - max(0, days - 7) * 1.5), days       # full marks for a week, then -1.5 a day, floor 30


# ---------------------------------------------------------------- whole step

def score_jobs(conn: sqlite3.Connection, cfg: AppConfig, now: datetime) -> dict:
    rules = TitleRules.from_config(cfg)
    dirs = {d.short: d for d in cfg.directions.enabled()}
    w = cfg.preferences.scoring.weights
    skip_no = cfg.preferences.work_authorization.skip_explicit_no_sponsorship
    rows = conn.execute("""SELECT id, company, title, location, url, job_type, posted_at, first_seen, jd_text,
                                  pay_min, pay_max, pay_unit, sponsorship_flag, h1b_summary
                           FROM jobs WHERE is_open = 1 AND source != 'manual'""").fetchall()   # manual: added from email (D42)

    pays: dict[str, list[float]] = {}
    for r in rows:
        if (v := yearly_pay(r["pay_min"], r["pay_max"], r["pay_unit"])) is not None:
            pays.setdefault(r["job_type"], []).append(v)
    for v in pays.values():
        v.sort()

    updates, hidden = [], 0
    for r in rows:
        title, company = r["title"], r["company"]
        direction = rules.classify(title)
        places = [p for p in (r["location"] or "").split("; ") if p] or [x for x in [url_location(r["url"])] if x]
        if (direction is None or rules.exclusion(title, company) or not is_us(places, title)):
            updates.append((None, None, None, r["id"]))
            hidden += 1
            continue
        d = dirs[direction]
        text = r["jd_text"] or ""
        fit, skills, pros, cons = fit_score(d, text, title)
        h1b = json.loads(r["h1b_summary"]) if r["h1b_summary"] else None
        sp, skip, sp_reason, sp_good = sponsorship_score(r["sponsorship_flag"], r["job_type"], h1b, skip_no)
        if not skip:                                            # a skip reason says it already
            (pros if sp_good else cons).append(sp_reason)
        loc, loc_reason = location_score(r["location"], cfg)
        (pros if loc >= cfg.preferences.location.tiers.remote else cons).append(loc_reason)
        yp = yearly_pay(r["pay_min"], r["pay_max"], r["pay_unit"])
        peer = pays.get(r["job_type"], [])
        pay = round(100 * bisect.bisect_left(peer, yp) / len(peer)) if yp is not None and peer else 50
        if yp is not None and pay >= 75:
            pros.append(T("薪资在同类岗位里排前 25%", "Pay is in the top 25% of similar jobs"))
        fresh, days = freshness_score(r["posted_at"] or r["first_seen"], now)
        if days is not None and days > 45:
            cons.append(T(f"{days} 天前发布，可能已经招到人", f"Posted {days} days ago, may already be filled"))

        comps = {"fit": fit, "sponsorship": sp, "network": None, "location": loc, "pay": pay, "freshness": fresh}
        used = {k: v for k, v in comps.items() if v is not None and getattr(w, k) > 0}
        total_w = sum(getattr(w, k) for k in used) or 1
        score = round(sum(getattr(w, k) * v for k, v in used.items()) / total_w, 1)
        if skip:
            cons.insert(0, SKIP_TEXT[skip])
        reasons = {"pros": pros, "cons": cons, "skills": skills, "skip": skip,
                   "components": {k: (round(v) if v is not None else None) for k, v in comps.items()}}
        updates.append((direction, score, json.dumps(reasons, ensure_ascii=False), r["id"]))

    conn.executemany("UPDATE jobs SET direction = ?, score = ?, score_reasons = ? WHERE id = ?", updates)
    conn.commit()
    scored = [u for u in updates if u[1] is not None]
    return {"scored": len(scored), "hidden": hidden,
            "skip": sum(1 for u in scored if json.loads(u[2])["skip"]),
            "score_70_plus": sum(1 for u in scored if u[1] >= 70)}
