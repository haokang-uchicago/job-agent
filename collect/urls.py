"""URL normalisation and stable job ids (D25).

The same posting reaches us through different sources with different decorations
(tracking params, `/apply` suffixes, locale prefixes, iframe flags). We reduce each URL
to a canonical form so that `job_id(url)` is identical no matter which source found it.
"""
from __future__ import annotations

import hashlib
import re
from urllib.parse import parse_qsl, urlencode, urlparse, urlsplit, urlunsplit

# query params that never identify a posting
_DROP_PARAMS = {
    "ref", "refs", "source", "src", "gh_src", "lever-origin", "lever-source", "embed", "mobile", "needsredirect",
    "in_iframe", "iframe", "lang", "locale", "icims", "nl", "fr", "ats", "iis", "iisn", "codes", "hub", "t", "s",
}
_UUID = r"[0-9a-fA-F-]{36}"


def _clean_query(query: str) -> str:
    kept = {}
    for k, v in parse_qsl(query, keep_blank_values=True):
        kl = k.lower()
        if kl.startswith("utm_") or kl in _DROP_PARAMS:
            continue
        kept.setdefault(k, v)            # drop repeated params (gh_jid=1&gh_jid=1)
    return urlencode(sorted(kept.items()))


def normalize_url(url: str) -> str:
    url = (url or "").strip()
    if not url:
        return ""
    p = urlsplit(url)
    host = p.netloc.lower()
    path = re.sub(r"/{2,}", "/", p.path)
    query = p.query

    # Greenhouse: several hosts and an embed form all point at boards/<slug>/jobs/<id>
    if host.endswith("greenhouse.io"):
        eu = ".eu." in host
        m = re.match(r"^/([^/]+)/jobs/(\d+)", path)
        q = dict(parse_qsl(query))
        if m:
            slug, jid = m.groups()
        elif path.startswith("/embed/job_app") and q.get("for") and q.get("token"):
            slug, jid = q["for"], q["token"]
        else:
            slug = jid = None
        if slug:
            return f"https://boards{'.eu' if eu else ''}.greenhouse.io/{slug.lower()}/jobs/{jid}"

    # Lever / Ashby: drop /apply and /application suffixes
    m = re.match(rf"^/([^/]+)/({_UUID})", path)
    if m and host == "jobs.lever.co":
        return f"https://jobs.lever.co/{m.group(1).lower()}/{m.group(2).lower()}"
    if m and host == "jobs.ashbyhq.com":
        return f"https://jobs.ashbyhq.com/{m.group(1).lower()}/{m.group(2).lower()}"

    # iCIMS: /jobs/<id>/<slug>/job and /jobs/<id>/job?mobile=... are the same posting
    if host.endswith("icims.com"):
        m = re.match(r"^/jobs/(\d+)", path)
        if m:
            return f"https://{host}/jobs/{m.group(1)}/job"

    # Workday: drop the optional locale segment (/en-US/) and all query params
    if host.endswith("myworkdayjobs.com") or host.endswith("myworkdaysite.com"):
        path = re.sub(r"^/[a-z]{2}-[A-Z]{2}(?=/)", "", path)
        query = ""

    if path != "/":
        path = path.rstrip("/")
    return urlunsplit(("https", host, path, _clean_query(query), ""))


def job_id(url: str) -> str:
    """Stable id from the canonical URL only (no source), so cross-source duplicates collide."""
    return hashlib.md5(normalize_url(url).encode("utf-8")).hexdigest()[:16]


def board_key(url: str) -> tuple[str, str] | None:
    """(ats, board) for postings on a known board: greenhouse/lever/ashby slug, or workday 'host/site'."""
    u = normalize_url(url)
    m = re.match(r"https://boards(?:\.eu)?\.greenhouse\.io/([^/]+)/jobs/", u) \
        or re.match(r"https://jobs\.(lever)\.co/([^/]+)/", u) or re.match(r"https://jobs\.(ashbyhq)\.com/([^/]+)/", u)
    if m and len(m.groups()) == 1:
        return "greenhouse", m.group(1)
    if m:
        return ("lever" if m.group(1) == "lever" else "ashby"), m.group(2)
    m = re.match(r"https://([^/]+\.myworkdayjobs\.com)/([^/?#]+)/job/", u)   # myworkdaysite.com uses another layout
    if m:
        return "workday", f"{m.group(1)}/{m.group(2)}"
    return None


def ats_of(url: str) -> str:
    host = urlsplit(url).netloc.lower()
    if host.endswith("greenhouse.io") or "gh_jid=" in url:
        return "greenhouse"
    if host == "jobs.lever.co":
        return "lever"
    if host == "jobs.ashbyhq.com":
        return "ashby"
    if "myworkdayjobs.com" in host or "myworkdaysite.com" in host:
        return "workday"
    if "smartrecruiters.com" in host:
        return "smartrecruiters"
    if "icims.com" in host:
        return "icims"
    return "other"


def board_guesses(job_url: str, company: str | None = None) -> list[str]:
    """careers.aqr.com -> aqr; Red Ventures -> redventures, red; at most a handful."""
    out: list[str] = []
    host = (urlparse(job_url).hostname or "").lower().split(".")
    for part in host[:-1]:
        if part not in ("www", "careers", "jobs", "job", "boards", "apply", "work", "co", "com"):
            out += [part, re.sub(r"^(with|join|careers?|jobs?)", "", part)]
    if company:
        words = re.findall(r"[a-z0-9]+", company.lower())
        out += ["".join(words), words[0] if words else ""]
    seen: list[str] = []
    for g in out:
        if g and len(g) > 1 and g not in seen:
            seen.append(g)
    return seen[:6]
