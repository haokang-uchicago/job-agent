"""Ashby (ats-playbook.md: expected).

The form: https://jobs.ashbyhq.com/<company>/<posting id>/application, drawn by the page's own
script. While it loads, the page asks Ashby for the posting (GraphQL `ApiJobPosting`); that
answer has every question with its exact text, type, required flag and options. We only listen
to it (no extra request). On the page each question sits in `[data-field-path=<path>]`.
Yes / no questions are two buttons, not inputs. The page's "Autofill from resume" box is not a
question and is left out.
"""
from __future__ import annotations

import re

from apply.browser import NavigationBlocked, allowed_url
from apply.adapters.base import Adapter, FormNotFound, strip_html
from apply.form import Field, clean, to_field
from collect.urls import normalize_url

KINDS = {"String": ("text", None), "Email": ("email", None), "Phone": ("phone", None), "LongText": ("long_text", "textarea"),
         "Number": ("number", None), "File": ("file", "file"), "Boolean": ("choice", "yesno"), "Date": ("date", "date"),
         "ValueSelect": ("choice", None), "MultiValueSelect": ("multi_choice", None), "Location": ("text", "combobox"),
         "Url": ("url", None)}
CONSENTS = {"smsConsent": "Consent to receive SMS text messages", "whatsAppConsent": "Consent to receive WhatsApp messages",
            "communicationConsent": "Consent to receive text messages"}


def consent_label(name: str) -> str:
    return CONSENTS.get(name) or f"Consent: {name}"


def entries(posting: dict | None) -> list[tuple[dict, str | None]]:
    """(field entry, section title) for the application form and every survey (EEO), in order."""
    if not posting:
        return []
    jp = posting.get("data", {}).get("jobPosting") or posting.get("jobPosting") or posting
    forms = [(jp.get("applicationForm") or {}, None)] + [(s, clean(s.get("title") or "") or "Survey") for s in jp.get("surveyForms") or []]
    out = []
    for form, default in forms:
        for sec in form.get("sections") or []:
            title = clean(sec.get("title") or "") or default
            for fe in sec.get("fieldEntries") or []:
                if not fe.get("isHidden"):
                    out.append((fe, title))
    return out


class Ashby(Adapter):
    name = "ashby"
    entry = "[data-field-path]"                     # some boards drop the ashby-* class names; the path is always there
    title = ".ashby-application-form-question-title, label"
    ready = "[data-field-path]"

    def form_url(self, job_url: str) -> str:
        u = normalize_url(job_url)
        if not u.startswith("https://jobs.ashbyhq.com/"):
            raise FormNotFound(f"not an Ashby posting address: {job_url}")
        return u + "/application"

    def open(self, spage, job_url: str, timeout: int = 30000, company: str | None = None):
        url = self.form_url(job_url)
        if not allowed_url(url, job_url):
            raise NavigationBlocked(url)
        try:
            with spage.page.expect_response(lambda r: "op=ApiJobPosting" in r.url, timeout=timeout) as info:
                spage.goto(url)
            posting = info.value.json()
        except Exception:                              # not seen: the page alone is still a usable reading
            posting = None
        self.wait(spage, timeout)
        return posting

    def merge(self, controls, data):
        by_path: dict[str, list[dict]] = {}
        loose: list[dict] = []
        for c in controls:
            (by_path.setdefault(c["entry"], []) if c["entry"] else loose).append(c)
        fields: list[Field] = []
        notes: list[str] = []
        seen_paths = set()
        for fe, section in entries(data):
            fd = fe.get("field") or {}
            path, typ = fd.get("path", ""), fd.get("type", "")
            seen_paths.add(path)
            cs = by_path.get(path, [])
            consents = [c for c in cs if "consent" in c["name"].lower()]      # added to the phone question, not part of it
            main = [c for c in cs if c not in consents]
            if not main:
                notes.append(f"in Ashby's data but not on the page (it may appear after another answer): {clean(fd.get('title', ''))!r} ({path})")
            elif typ == "EducationHistory":                          # school, degree, field, dates: one field each
                for c in main:
                    f = to_field(c)
                    sub = c["id"].rsplit("-", 1)[-1] if c["id"].startswith(path + "-") else re.sub(r"[^a-z0-9]+", "_", f.label.lower()).strip("_")
                    fields.append(f.model_copy(update={"key": f"{path}:{sub}" if sub else f.key, "section": "Education",
                                                       "required": bool(fe.get("isRequired")) and f.label == "School" or c["req_own"]}))
            else:
                f = to_field(main[0], key=path)
                kind, widget = KINDS.get(typ, (f.kind, None))
                opts = [clean(v.get("label", "")) for v in fd.get("selectableValues") or [] if clean(v.get("label", ""))]
                upd = {"label": clean(fd.get("title") or f.label), "kind": kind, "required": bool(fe.get("isRequired")),
                       "description": strip_html(fe.get("descriptionHtml") or fd.get("descriptionHtml")), "section": section,
                       "source": "ats"}
                if widget:
                    upd["widget"] = widget
                if typ == "Boolean":
                    upd.update(options=["Yes", "No"], selector=f'[data-field-path="{path}"]', searchable=False)
                elif len(main) > 1 and all(c["type"] in ("checkbox", "radio") for c in main):
                    # one box per option: the question is the whole group, not its first box
                    upd.update(selector=f'[data-field-path="{path}"]',
                               widget="checkboxes" if main[0]["type"] == "checkbox" else "radio")
                elif opts:
                    upd.update(options=opts, searchable=False)
                if kind == "date":
                    upd["searchable"] = False
                fields.append(f.model_copy(update=upd))
            for c in consents:
                fields.append(to_field(c).model_copy(update={"label": consent_label(c["name"]), "required": c["req_own"],
                                                             "section": "Consent"}))
        for path, cs in by_path.items():                               # on the page but not in the data
            if path not in seen_paths:
                for c in cs:
                    f = to_field(c)
                    fields.append(f.model_copy(update={"label": consent_label(c["name"]) if "consent" in c["name"].lower() else f.label, "required": c["req_own"]}))
        for c in loose:
            if c["type"] == "file":                                    # "Autofill from resume": not a question
                continue
            fields.append(to_field(c))
        if not data:
            notes.append("Ashby's own data about the form was not seen; read from the page only")
        return fields, notes
