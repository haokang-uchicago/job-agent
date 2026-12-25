"""Read an application form into one common shape (DESIGN §7.2 step 4).

Every hiring system is read the same way: first the page itself (`scan`, from the DOM, never
from screenshots), then the adapter adds what the system's own data says about each question
(the exact wording, required or not, the full option list; apply/adapters/). Anything the page
has that the system's data does not explain stays in the list as read from the page, so no
question is silently dropped; anything the data has that the page does not show goes to
`Form.notes`.

A `Field` says what answer is wanted (`kind`) and how the page takes it (`widget`):

  kind    text | long_text | email | phone | url | number | date | choice | multi_choice |
          file | checkbox          (a single tick box: consent, "I confirm ...")
  widget  input | textarea | select | combobox (react-select & co: type, then pick) |
          radio | checkboxes | checkbox | yesno (two buttons) | file | date
  searchable  the options are not all on the page: type to find them (school, city, country)

Nothing here fills anything in.
"""
from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field as PField

Kind = Literal["text", "long_text", "email", "phone", "url", "number", "date", "choice", "multi_choice", "file", "checkbox"]
Widget = Literal["input", "textarea", "select", "combobox", "radio", "checkboxes", "checkbox", "yesno", "file", "date",
                 "listbox", "prompt", "monthyear"]          # the last three: Workday (phase 6)


class Field(BaseModel):
    key: str                                   # the system's own name for it (stable within the form)
    label: str
    kind: Kind
    widget: Widget
    required: bool = False
    options: list[str] = PField(default_factory=list)
    searchable: bool = False
    section: str | None = None
    description: str = ""
    selector: str                              # where it is on the page (CSS)
    max_length: int | None = None
    accept: str | None = None                  # files: allowed types
    source: Literal["page", "ats"] = "page"    # "ats": wording / options confirmed by the system's data


class Form(BaseModel):
    ats: str
    url: str
    fields: list[Field]
    captcha: str | None = None                 # recaptcha | hcaptcha (handled in phase 5, by the user if it asks)
    notes: list[str] = PField(default_factory=list)

    def get(self, key: str) -> Field | None:
        return next((f for f in self.fields if f.key == key), None)

    def required(self) -> list[Field]:
        return [f for f in self.fields if f.required]


# ---------------------------------------------------------------- page scan

SCAN_JS = r"""
(cfg) => {
  const SKIP_TYPES = new Set(['hidden', 'submit', 'button', 'image', 'reset', 'search']);
  const txt = (el) => (el ? (el.innerText || el.textContent || '') : '').replace(/\s+/g, ' ').trim();
  const own = (el) => {                       // the text of a label without the text of controls inside it
    if (!el) return '';
    const c = el.cloneNode(true);
    c.querySelectorAll('input,select,textarea,button,option,[role=listbox]').forEach(x => x.remove());
    return txt(c);
  };
  const skip = (el) => {
    if (el.closest('[aria-hidden="true"],[role=listbox],#__agentBanner,[class*="iti__dropdown"],[class*="iti__country"]')) return true;
    if (el.tagName === 'INPUT' && SKIP_TYPES.has((el.type || '').toLowerCase())) return true;
    if (/captcha/i.test(el.name || el.id || '')) return true;
    if (el.disabled) return true;
    return false;
  };
  const sel = (el) => {                       // a stable CSS selector for the element
    if (el.id) return `[id="${el.id}"]`;
    if (el.name && document.querySelectorAll(`[name="${el.name}"]`).length === 1) return `${el.tagName.toLowerCase()}[name="${el.name}"]`;
    const parts = [];
    let e = el;
    while (e && e !== document.body) {
      if (e !== el && (e.id || e.dataset.fieldPath)) {
        parts.unshift(e.id ? `[id="${e.id}"]` : `[data-field-path="${e.dataset.fieldPath}"]`);
        break;
      }
      let i = 1, s = e;
      while ((s = s.previousElementSibling)) if (s.tagName === e.tagName) i++;
      parts.unshift(`${e.tagName.toLowerCase()}:nth-of-type(${i})`);
      e = e.parentElement;
    }
    return parts.join(' > ');
  };
  const labelFor = (el, entry) => {
    if (el.id) {
      const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (l && own(l)) return own(l);
    }
    const by = el.getAttribute('aria-labelledby');
    if (by) {
      const t = by.split(/\s+/).map(id => own(document.getElementById(id))).filter(Boolean).join(' ');
      if (t) return t;
    }
    // a label / legend / title right next to it, walking up but not out of its question
    let a = el.parentElement;
    for (let n = 0; a && n < 5; n++, a = a.parentElement) {
      const l = a.querySelector(':scope > label, :scope > legend, :scope > .label, :scope > .application-label');
      if (l && own(l) && !l.contains(el)) return own(l);
      if (entry && a === entry) break;
    }
    if (entry && cfg.title) {
      const t = entry.querySelector(cfg.title);
      if (t && own(t)) return own(t);
    }
    const wrap = el.closest('label');
    if (wrap && own(wrap)) return own(wrap);
    return el.getAttribute('aria-label') || el.getAttribute('placeholder') || '';
  };
  const optLabel = (el) => {
    if (el.id) {
      const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (l && own(l)) return own(l);
    }
    const wrap = el.closest('label');
    return (wrap && own(wrap)) || el.value || '';
  };
  const isReq = (el, entry, label) => {
    if (el.required || el.getAttribute('aria-required') === 'true') return true;
    if (/[*✱]\s*$/.test(label)) return true;
    const t = entry && cfg.title ? entry.querySelector(cfg.title) : null;
    if (t && (/[*✱]/.test(txt(t)) || /required/i.test(t.className || ''))) return true;
    return false;
  };

  const out = [], groups = {};
  const els = document.querySelectorAll('input, select, textarea, [role=combobox]:not(input)');
  for (const el of els) {
    if (skip(el)) continue;
    const entry = cfg.entry ? el.closest(cfg.entry) : null;
    const type = (el.getAttribute('type') || el.tagName).toLowerCase();
    const base = {
      tag: el.tagName.toLowerCase(), type, id: el.id || '', name: el.getAttribute('name') || '',
      role: el.getAttribute('role') || '', autocomplete: el.getAttribute('aria-autocomplete') || '',
      entry: entry ? (entry.dataset.fieldPath || entry.id || '') : '', placeholder: el.getAttribute('placeholder') || '',
      maxlength: el.maxLength > 0 ? el.maxLength : null, accept: el.getAttribute('accept') || '',
      req_own: !!(el.required || el.getAttribute('aria-required') === 'true'),
      // a typed picker without a name of its own (select2 & co) stands for the hidden <select> next to it
      near_name: nearName(el),
    };
    if (type === 'radio' || type === 'checkbox') {
      const gname = el.getAttribute('name') || el.id;
      const key = type + ':' + base.entry + ':' + gname;   // two questions may reuse a name ("Yes")
      if (!groups[key]) {
        const fs = el.closest('fieldset');
        let label = fs && fs.querySelector('legend') ? own(fs.querySelector('legend')) : '';
        if (!label) {
          const all = document.querySelectorAll(`input[name="${gname}"]`);
          // the question is the label of the group, not of one option
          const container = all.length > 1 ? (entry || el.closest('li.application-question, .field-wrapper, fieldset') || el.parentElement) : null;
          label = container && cfg.title && container.querySelector(cfg.title) ? own(container.querySelector(cfg.title)) : '';
          if (!label) label = all.length > 1 && container ? labelFor(container, entry) : labelFor(el, entry);
        }
        groups[key] = Object.assign({}, base, {
          label, options: [], required: false,
          selector: fs && fs.id ? `[id="${fs.id}"]`
            : !el.getAttribute('name') ? sel(el)
            : entry && entry.dataset.fieldPath ? `[data-field-path="${entry.dataset.fieldPath}"] input[name="${gname}"]`
            : `input[name="${gname}"]`,
          single_box: false, hidden: el.tabIndex === -1,
        });
        out.push(groups[key]);
      }
      const g = groups[key];
      g.options.push(optLabel(el));
      g.required = g.required || isReq(el, entry, g.label) || fs_req(el);
      g.req_own = g.req_own || base.req_own || fs_req(el);
      continue;
    }
    const label = labelFor(el, entry);
    let options = [];
    let hint = '';
    if (el.tagName === 'SELECT') {
      for (const o of el.options) {
        if (o.value === '') { if (!hint && o.disabled) hint = txt(o); continue; }   // "Month...", "Select ..."
        options.push(txt(o));
      }
    }
    out.push(Object.assign({}, base, {
      label, hint, options, required: isReq(el, entry, label), selector: sel(el),
    }));
  }
  function nearName(el) {
    if (el.getAttribute('name')) return '';
    const box = el.closest('li, .field-wrapper, [data-field-path]');
    const s = box ? box.querySelector('select[name]') : null;
    return s ? s.name : '';
  }
  function fs_req(el) { const fs = el.closest('fieldset'); return !!(fs && fs.getAttribute('aria-required') === 'true'); }
  for (const g of out) if (g.type === 'checkbox' && g.options.length === 1) g.single_box = true;
  const captcha = document.querySelector('[name="g-recaptcha-response"], .g-recaptcha, iframe[src*="recaptcha"]') ? 'recaptcha'
    : document.querySelector('[name="h-captcha-response"], .h-captcha, iframe[src*="hcaptcha"]') ? 'hcaptcha' : null;
  return {controls: out, captcha};
}
"""


def clean(label: str) -> str:
    """Question text without the trailing required mark."""
    return re.sub(r"\s*[*✱]\s*$", "", re.sub(r"\s+", " ", label or "")).strip()


def _kind(c: dict) -> tuple[str, str]:
    t, tag = c["type"], c["tag"]
    if t == "file":
        return "file", "file"
    if t == "radio":
        return "choice", "radio"
    if t == "checkbox":
        return ("checkbox", "checkbox") if c.get("single_box") else ("multi_choice", "checkboxes")
    if tag == "select":
        return "choice", "select"
    if tag == "textarea":
        return "long_text", "textarea"
    if c["role"] == "combobox" or c["autocomplete"] == "list":
        return "choice", "combobox"
    return {"email": ("email", "input"), "tel": ("phone", "input"), "url": ("url", "input"), "number": ("number", "input"),
            "date": ("date", "date")}.get(t, ("text", "input"))


def to_field(c: dict, key: str | None = None) -> Field:
    kind, widget = _kind(c)
    label = clean(c["label"]) or clean(c.get("placeholder", "")) or c["name"] or c["id"]
    if kind == "checkbox" and c.get("options") and label in (c["name"], c["id"], ""):   # the box's own text is the question
        label = clean(c["options"][0])
    if c.get("hint") and widget == "select":                 # "Start Date" twice: say which part
        h = clean(c["hint"]).rstrip(".…")
        if h and h.lower() not in label.lower():
            label = f"{label} ({h})"
    return Field(key=key or c["name"] or c.get("near_name") or c["id"] or c["selector"], label=label, kind=kind, widget=widget,
                 required=bool(c["required"]), options=[clean(o) for o in c.get("options", []) if clean(o)],
                 searchable=widget == "combobox", selector=c["selector"], max_length=c.get("maxlength"),
                 accept=c.get("accept") or None)


def scan(page, entry: str | None = None, title: str | None = None) -> tuple[list[dict], str | None]:
    """The page's controls as plain dicts (radio / checkbox groups as one), and the captcha kind."""
    res = page.evaluate(SCAN_JS, {"entry": entry, "title": title})
    return res["controls"], res["captcha"]
