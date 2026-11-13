"""Lever (ats-playbook.md: expected).

The form: https://jobs.lever.co/<company>/<posting id>/apply, rendered on the server, so every
question and option is on the page. Each block of custom questions ("card") and each survey
also carries its own definition in a hidden field (`...[baseTemplate]`): the question text,
help text, type, required flag and options. That definition is used for the wording; the page
for everything else.
"""
from __future__ import annotations

import json

from apply.adapters.base import Adapter, FormNotFound
from apply.form import clean, to_field
from collect.urls import normalize_url

TEMPLATES_JS = """() => [...document.querySelectorAll('input[type=hidden][name$="[baseTemplate]"]')]
    .map(i => ({name: i.name, value: i.value}))"""
# a question not shown right now: another country's survey (Spotify has four; picking the country
# removes their definitions but leaves their boxes, hidden), or one shown only after another answer
HIDDEN_JS = """(sels) => sels.map(s => { const e = document.querySelector(s); if (!e) return true;
    const q = e.closest('li.application-question') || e.closest('div.section') || e.parentElement;
    return !q.checkVisibility(); })"""
KINDS = {"multiple-choice": ("choice", "radio"), "multiple-select": ("multi_choice", "checkboxes"), "dropdown": ("choice", "select"),
         "text": ("text", "input"), "textarea": ("long_text", "textarea"), "university": ("choice", "combobox")}


class Lever(Adapter):
    name = "lever"
    entry = "li.application-question"
    title = ".application-label"
    ready = "#application-form, form[action*='apply'], li.application-question"

    def form_url(self, job_url: str) -> str:
        u = normalize_url(job_url)
        if not u.startswith("https://jobs.lever.co/"):
            raise FormNotFound(f"not a Lever posting address: {job_url}")
        return u + "/apply"

    def open(self, spage, job_url: str, timeout: int = 30000, company: str | None = None):
        spage.goto(self.form_url(job_url))
        self.wait(spage, timeout)
        return spage.page.evaluate(TEMPLATES_JS)

    def read(self, spage, data=None):
        """Questions not shown on the page are left out: filling them fails. One that shows up later
        (after the location or another answer) is found when fill_form reads the page again."""
        form = super().read(spage, data)
        hidden = spage.page.evaluate(HIDDEN_JS, [f.selector for f in form.fields])
        if not any(hidden):
            return form
        fields = [f for f, h in zip(form.fields, hidden) if not h]
        note = f"{sum(hidden)} question(s) not shown on the page for now (another country's survey, or after another answer): left out"
        return form.model_copy(update={"fields": fields, "notes": form.notes + [note]})

    def merge(self, controls, data):
        known: dict[str, tuple[dict, str]] = {}                   # field name -> (definition, section)
        for t in data or []:
            try:
                d = json.loads(t["value"])
            except (ValueError, TypeError):
                continue
            prefix = t["name"][: -len("[baseTemplate]")]
            for n, fd in enumerate(d.get("fields") or []):
                name = f"{prefix}[responses][field{n}]" if prefix.startswith("surveysResponses") else f"{prefix}[field{n}]"
                known[name] = (fd, clean(d.get("text") or "") or None)
        fields, used = [], set()
        for c in controls:
            f = to_field(c)
            hit = known.get(f.key)
            if hit:
                fd, section = hit
                used.add(f.key)
                upd = {"label": clean(fd.get("text") or f.label), "required": bool(fd.get("required")), "source": "ats",
                       "description": clean(fd.get("description") or ""), "section": section}
                kind = KINDS.get(fd.get("type"))
                if kind:
                    upd["kind"] = kind[0]
                opts = [clean(o.get("text", "")) for o in fd.get("options") or [] if clean(o.get("text", ""))]
                if opts:
                    upd["options"] = opts
                f = f.model_copy(update=upd)
            elif f.key == "location":                  # type, then pick from Lever's list ("Chicago, IL, USA"); typed text alone is cleared
                f = f.model_copy(update={"widget": "combobox", "searchable": True})
            elif f.key == "consent[marketing]":
                f = f.model_copy(update={"section": "Consent"})
            fields.append(f)
        # "Custom" pronouns is one more way to answer the pronouns question, not a question of its own
        fields = [f for f in fields if "customPronouns" not in f.selector]
        notes = [f"in Lever's data but not on the page (it may appear after another answer): {clean(fd.get('text') or '')!r} ({name})"
                 for name, (fd, _) in known.items() if name not in used]
        return fields, notes
