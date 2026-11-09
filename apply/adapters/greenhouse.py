"""Greenhouse (ats-playbook.md: proven with Stripe in v1).

The form: https://job-boards.greenhouse.io/embed/job_app?for=<board>&token=<job id> (works for every
board, and for company pages that only embed it: their iframe points there). The system's data:
the public job API https://boards-api.greenhouse.io/v1/boards/<board>/jobs/<id>?questions=true,
which has every question with its exact text, required flag and options (the page's pickers only
show options after a click). The page adds what the API leaves out: phone country, education.
"""
from __future__ import annotations

import re
from typing import Callable
from urllib.parse import parse_qs, urlparse

from apply.adapters.base import Adapter, FormNotFound, strip_html
from apply.form import Field, clean, to_field
from collect.urls import normalize_url

API = "https://boards-api{eu}.greenhouse.io/v1/boards/{board}/jobs/{id}?questions=true"
EMBED = "https://job-boards{eu}.greenhouse.io/embed/job_app?for={board}&token={id}"
ALIASES = {"location": "candidate-location"}      # API name -> id on the page
KINDS = {"input_text": None, "input_file": ("file", "file"), "textarea": ("long_text", "textarea"),
         "multi_value_single_select": ("choice", None), "multi_value_multi_select": ("multi_choice", None),
         "input_hidden": None}


def board_and_id(url: str) -> tuple[str, str, bool] | None:
    """(board, job id, EU?) from any Greenhouse address, or None (e.g. a company page with gh_jid only)."""
    u = normalize_url(url)
    m = re.match(r"https://boards(\.eu)?\.greenhouse\.io/([^/]+)/jobs/(\d+)", u)
    return (m.group(2), m.group(3), bool(m.group(1))) if m else None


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


def _http_get_json(url: str) -> dict:
    from collect.http import make_client
    with make_client() as c:
        r = c.get(url)
        r.raise_for_status()
        return r.json()


class Greenhouse(Adapter):
    name = "greenhouse"
    ready = "#first_name, #application-form, form"

    def __init__(self, fetch: Callable[[str], dict] = _http_get_json):
        self.fetch = fetch

    def form_url(self, job_url: str) -> str:
        b = board_and_id(job_url)
        if b is None:
            raise FormNotFound(f"not a Greenhouse board address: {job_url}")
        board, jid, eu = b
        return EMBED.format(eu=".eu" if eu else "", board=board, id=jid)

    def open(self, spage, job_url: str, timeout: int = 30000, company: str | None = None):
        b, data = board_and_id(job_url), None
        if b is None:                                 # company page with ?gh_jid=: which board is it?
            b, data = self.resolve(job_url, company)
        if b is None:                                 # not found by name: the page may embed the form
            spage.goto(job_url)
            try:
                frame = spage.page.wait_for_selector('iframe[src*="greenhouse.io/embed/job_app"]', timeout=min(timeout, 15000),
                                                     state="attached")
            except Exception as e:                    # Playwright TimeoutError
                raise FormNotFound(f"no Greenhouse form found from {job_url}") from e
            src = frame.get_attribute("src") or ""
            q = parse_qs(urlparse(src).query)
            if not (q.get("for") and q.get("token")):
                raise FormNotFound(f"the page embeds Greenhouse but without a board: {src}")
            b = (q["for"][0], q["token"][0], ".eu." in src)
        board, jid, eu = b
        spage.goto(EMBED.format(eu=".eu" if eu else "", board=board, id=jid))
        self.wait(spage, timeout)
        if data is None:
            try:
                data = self.fetch(API.format(eu=".eu" if eu else "", board=board, id=jid))
            except Exception:                         # the page alone is still a usable reading
                data = None
        return data

    def resolve(self, job_url: str, company: str | None = None):
        """A company page's Greenhouse board, found by asking the public API under likely board names."""
        jid = (parse_qs(urlparse(job_url).query).get("gh_jid") or [""])[0]
        if not jid.isdigit():
            return None, None
        for slug in board_guesses(job_url, company):
            try:
                return (slug, jid, False), self.fetch(API.format(eu="", board=slug, id=jid))
            except Exception:
                continue
        return None, None

    def merge(self, controls, data):
        known: dict[str, tuple[dict, dict, str | None]] = {}      # page key -> (question, field, section)
        if data:
            for q in data.get("questions") or []:
                fs = q.get("fields") or []
                main = next((f for f in fs if f["type"] == "input_file"), None) or (fs[0] if fs else None)
                if main:
                    known[main["name"]] = (q, main, None)
            for q in (data.get("location_questions") or []):
                for f in q.get("fields") or []:
                    known[f["name"]] = (q, f, None)
            for name, page_id in ALIASES.items():
                if name in known:
                    known[page_id] = known[name]
            demo = data.get("demographic_questions") or {}
            for q in demo.get("questions") or []:
                vals = [{"label": o["label"]} for o in q.get("answer_options") or []]
                known[str(q["id"])] = ({"label": q["label"], "required": q.get("required", False), "description": q.get("description")},
                                       {"name": str(q["id"]), "type": q.get("type", ""), "values": vals}, strip_html(demo.get("header"), 80) or "Demographics")
            for block in data.get("compliance") or []:                  # older boards: EEOC block
                for q in block.get("questions") or []:
                    for f in q.get("fields") or []:
                        known[f["name"]] = (q, f, "EEO")
        fields, used = [], set()
        for c in controls:
            f = to_field(c)
            hit = known.get(f.key) or known.get(c["id"]) or known.get(c["name"])
            if hit:
                q, af, section = hit
                used.add(af["name"])
                upd: dict = {"label": clean(q["label"]), "required": bool(q.get("required")), "source": "ats",
                             "description": strip_html(q.get("description")), "section": section}
                k = KINDS.get(af["type"])
                if k:
                    upd["kind"] = k[0]
                    if k[1]:
                        upd["widget"] = k[1]
                opts = [clean(v["label"]) for v in af.get("values") or [] if clean(v["label"])]
                if opts:
                    upd["options"], upd["searchable"] = opts, False
                f = f.model_copy(update=upd)
            elif re.search(r"--\d+$", f.key):                             # school--0, degree--0, end-year--0
                f = f.model_copy(update={"section": "Education"})
            fields.append(f)
        notes = []
        for name, (q, af, _) in known.items():
            if name in ALIASES.values():
                continue
            if name not in used and af["type"] not in ("input_hidden",):
                notes.append(f"in Greenhouse's data but not on the page (it may appear after another answer): {clean(q['label'])!r} ({name})")
        return fields, notes
