"""Fill a form with a plan's answers, check what the page now shows, screenshot it, stop before
submit (DESIGN §7.2 step 6, D52). Phase 4 step ④.

How each kind of control is filled (`Field.widget`):
  input / textarea  type the text                select     pick the option by its text
  radio / checkboxes / checkbox   tick the boxes whose label is the answer
  yesno   click the Yes / No button              date       type MM/DD/YYYY (the 1st when no day is given)
  file    attach the file                        combobox   type, wait for the list, click the best match
Pickers that search a server (school, city) are typed key by key and waited for.

After filling, the page is read again: questions that only appear after an answer (Greenhouse's
Race after "Hispanic: No") are planned and filled too, up to two more rounds. Then every field is
read back from the page and compared with what was meant; required fields that are still empty
are listed. Nothing here can submit: the guarded browser (apply/browser.py) stops it, and no code
here clicks anything that looks like a submit control.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Callable

from pydantic import BaseModel, Field as PField

from apply.answers import Answer, Plan
from apply.form import Field, Form
from kb.store import normalize

OPTIONS_JS = r"""
(el) => {
  // the open list of a picker: the element it says it controls, or the list systems put next to it
  const vis = (e) => !!(e && (e.offsetWidth || e.offsetHeight || e.getClientRects().length));
  let list = null;
  for (const a of ['aria-controls', 'aria-owns']) {
    const id = el.getAttribute(a);
    if (id && document.getElementById(id)) { list = document.getElementById(id); break; }
  }
  let items = [];
  if (list) items = [...list.querySelectorAll('[role=option]')];
  if (!items.length && el.id) items = [...document.querySelectorAll(`[id^="react-select-${CSS.escape(el.id)}-option"]`)];
  if (!items.length) items = [...document.querySelectorAll('.select2-container--open .select2-results__option')];
  if (!items.length) {
    let a = el.parentElement;
    for (let n = 0; a && n < 4 && !items.length; n++, a = a.parentElement)
      items = [...a.querySelectorAll('.dropdown-results > *, [class*=resultContainer] [role=option], [class*=resultContainer] > div > div')];
  }
  if (!items.length && list) items = [...list.children];
  document.querySelectorAll('[data-agent-option]').forEach(e => e.removeAttribute('data-agent-option'));
  items = items.filter(vis).filter(e => !/loading|searching|no (results|options)|not found/i.test(e.innerText || ''));
  items.forEach((e, i) => e.setAttribute('data-agent-option', String(i)));
  return items.map(e => (e.innerText || '').trim());
}
"""

READ_JS = r"""
([sel, widget, key]) => {
  const all = [...document.querySelectorAll(sel)];
  const el = all[0];
  const txt = (e) => (e ? (e.innerText || e.textContent || '') : '').replace(/\s+/g, ' ').trim();
  if (!el && widget === 'file' && key) {
    const box = document.querySelector(`[data-agent-file="${CSS.escape(key)}"]`);
    const m = box ? txt(box).match(/[\w .()-]+\.(pdf|docx?|txt|rtf)/i) : null;
    return m ? m[0].trim() : '';
  }
  if (!el) return null;
  const labelOf = (i) => {
    const l = i.id ? document.querySelector(`label[for="${CSS.escape(i.id)}"]`) : null;
    return txt(l) || txt(i.closest('label')) || i.value;
  };
  if (widget === 'radio' || widget === 'checkboxes' || widget === 'checkbox') {
    const boxes = el.matches('input') ? all : [...el.querySelectorAll('input[type=radio], input[type=checkbox]')];
    return boxes.filter(b => b.checked).map(labelOf);
  }
  if (widget === 'yesno') {
    const on = [...el.querySelectorAll('button')].find(b => b.getAttribute('aria-pressed') === 'true' || /active|selected/i.test(b.className));
    return on ? txt(on) : '';
  }
  if (widget === 'select') return el.selectedIndex >= 0 && el.options[el.selectedIndex].value !== '' ? txt(el.options[el.selectedIndex]) : '';
  if (widget === 'file') {
    if (el.files && el.files.length) return [...el.files].map(f => f.name).join(', ');
    let a = el.parentElement;
    for (let n = 0; a && n < 5; n++, a = a.parentElement) {
      const m = txt(a).match(/[\w .()-]+\.(pdf|docx?|txt|rtf)/i);
      if (m) return m[0].trim();
    }
    return '';
  }
  if (widget === 'combobox') {
    let a = el.parentElement;
    for (let n = 0; a && n < 5; n++, a = a.parentElement) {
      if (a.querySelectorAll('[role=combobox]').length > 1) break;      // walked out of this question
      const v = a.querySelector('[class*="single-value"], [class*="multi-value__label"], .select2-selection__rendered');
      if (v && txt(v) && !/^select\b/i.test(txt(v))) return txt(v);
    }
    return el.value || (el.matches('[role=combobox]:not(input)') ? txt(el) : '');
  }
  return el.value || '';
}
"""


class Filled(BaseModel):
    key: str
    label: str
    wanted: str | list[str] | None
    got: str | list[str] | None = None
    ok: bool = False
    note: str = ""


class FillReport(BaseModel):
    filled: list[Filled] = PField(default_factory=list)
    missing_required: list[str] = PField(default_factory=list)   # labels of required questions still empty
    new_fields: list[str] = PField(default_factory=list)         # keys that appeared after an answer
    page_filled: list[str] = PField(default_factory=list)        # left blank by us, but the page put a value there
    screenshots: list[str] = PField(default_factory=list)
    blocked_submits: int = 0
    blocked_submit_log: list[str] = PField(default_factory=list)   # e.g. a LinkedIn widget's hidden form on Lever pages
    blocked_requests: list[str] = PField(default_factory=list)

    @property
    def problems(self) -> list[Filled]:
        return [f for f in self.filled if not f.ok]


# ---------------------------------------------------------------- choosing an option by its text

FILLER = {"the", "of", "at", "and", "in", "for", "&"}      # words lists add or drop in a name


def best_option(wanted: str, options: list[str]) -> int | None:
    """Index of the option that is the answer: same words, then starts with it, then contains it."""
    def norm(x: str) -> str:
        return re.sub(r"^the ", "", normalize(x))
    w = norm(wanted)
    if not w:
        return None
    first = [norm(o.split("\n")[0]) for o in options]      # Ashby: "University of Chicago\nUnited States\nuchicago.edu"
    core = lambda x: [t for t in x.split() if t not in FILLER]
    for test in (lambda o: o == w, lambda o: o.startswith(w + " ") or w.startswith(o + " ") and len(o) > 3,
                 lambda o: f" {w} " in f" {o} ",
                 lambda o: core(o) == core(w) and len(core(w)) > 1):   # "University of Illinois at Urbana-Champaign"
        hits = [i for i, o in enumerate(first) if o and test(o)]
        if hits:
            return min(hits, key=lambda i: len(first[i]))
    return None


def to_mdy(value: str) -> tuple[str, str]:
    """'2027-09' -> ('09/01/2027', note); '2027-09-15' -> ('09/15/2027', '')."""
    m = re.fullmatch(r"(\d{4})-(\d{2})(?:-(\d{2}))?", value.strip())
    if not m:
        return value, ""
    y, mo, d = m.groups()
    return f"{mo}/{d or '01'}/{y}", ("" if d else "no day in the answer: used the 1st")


# ---------------------------------------------------------------- filling one field

class FillError(Exception):
    def __init__(self, msg: str, options: list[str] | None = None):
        super().__init__(msg)
        self.options = options or []          # what the page offered, for asking the user


def search_terms(text: str) -> list[str]:
    """What to type: the answer, without a leading "The", then its first and its longest word."""
    out = [text, re.sub(r"(?i)^the\s+", "", text)]
    words = [w for w in re.findall(r"[A-Za-z0-9'&.-]+", text) if w.lower() not in ("the", "of", "and", "at", "in")]
    if len(words) > 1:
        out += [words[0], max(words, key=len)]
    seen: list[str] = []
    for t in out:
        if t and t not in seen:
            seen.append(t)
    return seen[:4]


def _combobox(sp, f: Field, text: str, chooser=None) -> tuple[str, bool]:
    """Returns the option clicked and whether the model chose it (no option had the answer's words)."""
    loc = sp.page.locator(f.selector).first
    if loc.evaluate("e => e.matches('[role=combobox]:not(input)')"):       # select2: open, then type in its own search box
        sp.click(loc)
        box = sp.page.locator(".select2-container--open .select2-search__field").first
        typed_into = box
    else:
        sp.click(loc)
        typed_into = loc
        if loc.input_value():
            loc.fill("")
    asked = 0
    for attempt in search_terms(text):
        typed_into.fill("")
        sp.type(typed_into, attempt)
        def options() -> list[str]:
            return loc.evaluate(OPTIONS_JS) if typed_into == loc else typed_into.evaluate(OPTIONS_JS)
        opts: list[str] = []
        for _ in range(16):                                                # server searches: up to ~8 s
            sp.wait(500)
            opts = options()
            if opts:
                sp.wait(400)                                               # late answers to earlier keystrokes redraw the list
                again = options()
                if again == opts:
                    break
                opts = again
        for _ in range(2):
            i = best_option(text, opts) if opts else None
            by_model = False
            if i is None and opts and chooser is not None and asked < 2:   # no option has the answer's words
                asked += 1
                i, by_model = chooser(f, text, opts), True
            if i is None:
                break
            try:
                sp.click(sp.page.locator(f'[data-agent-option="{i}"]').first, timeout=5000)
            except Exception:                                              # redrawn just now: look again
                sp.wait(500)
                opts = options()
                continue
            sp.wait(300)
            return opts[i].split("\n")[0], by_model
    typed_into.fill("")                                                    # leave no half-typed search behind
    if chooser is not None and asked < 2:                                  # nothing found by typing: the whole list
        sp.page.keyboard.press("ArrowDown")
        sp.wait(1500)
        opts = options() if "options" in locals() else []
        i = chooser(f, text, opts) if opts else None
        if i is not None:
            try:
                sp.click(sp.page.locator(f'[data-agent-option="{i}"]').first, timeout=5000)
                sp.wait(300)
                return opts[i].split("\n")[0], True
            except Exception:
                pass
    seen = []
    try:                                                                   # the whole list, for asking the user
        if not (locals().get("opts")):
            sp.page.keyboard.press("ArrowDown")
            sp.wait(1000)
        seen = [o.split("\n")[0] for o in options()] if "options" in locals() else []
    except Exception:
        pass
    sp.page.keyboard.press("Escape")
    raise FillError(f"no option matching {text!r} in the list", seen)


def _boxes(sp, f: Field, wanted: list[str]) -> None:
    group = sp.page.locator(f.selector)
    if group.count() == 1 and not group.first.evaluate("e => e.matches('input')"):
        group = group.first.locator("input[type=radio], input[type=checkbox]")
    labels = group.evaluate_all("""els => els.map(i => {
        const l = i.id ? document.querySelector(`label[for="${CSS.escape(i.id)}"]`) : null;
        return ((l && l.innerText) || (i.closest('label') && i.closest('label').innerText) || i.value || '').trim(); })""")
    if len(labels) == 1 and len(wanted) == 1 and f.widget == "checkbox":
        labels = [wanted[0]]                         # the one box: its own text may be empty (Workday)
    keep = set()
    for w in wanted:
        i = best_option(w, labels)
        if i is None:
            raise FillError(f"no box labelled {w!r}")
        keep.add(i)
        box = group.nth(i)
        if not box.is_checked():
            box.check(force=True)                                          # some systems hide the real box under a styled one
    if f.widget == "checkboxes":                     # a box ticked earlier (saved by the site) that is not the answer
        for i in range(len(labels)):
            if i not in keep and group.nth(i).is_checked():
                group.nth(i).uncheck(force=True)


def fill_field(sp, f: Field, a: Answer, files: dict[str, Path], chooser=None) -> str:
    """Fill one field; returns a note (empty when nothing to say). Raises FillError when it cannot."""
    page, note = sp.page, ""
    if f.widget == "file":
        path = files.get(a.value or "")
        if path is None or not Path(path).exists():
            raise FillError(f"no {a.value} file to attach yet")
        loc = page.locator(f.selector).first
        already = loc.evaluate("""(e, name) => { let a = e.parentElement;            // Workday lists uploaded files by name
            for (let n = 0; a && n < 5; n++, a = a.parentElement) {
              const names = [...a.querySelectorAll('[data-automation-id=file-upload-item-name]')].map(x => x.innerText.trim());
              if (names.length) return names.includes(name); }
            return false; }""", Path(path).name)
        if already:
            return note
        # some systems swap the file box for the file's name once it is attached: mark the question's box first
        loc.evaluate("""(e, key) => { let a = e.parentElement;
            for (let n = 0; n < 5 && a.parentElement && a.parentElement.querySelectorAll('input[type=file]').length <= 1; n++) a = a.parentElement;
            a.setAttribute('data-agent-file', key); }""", f.key)
        sp.upload(loc, Path(path))
        sp.wait(1500)
        return note
    if f.widget in ("radio", "checkboxes", "checkbox"):
        _boxes(sp, f, a.values or [a.value or ""])
        return note
    if f.widget == "yesno":
        btn = page.locator(f.selector).first.locator("button", has_text=re.compile(rf"^\s*{re.escape(a.value or '')}\s*$", re.I))
        if btn.count() == 0:
            raise FillError(f"no {a.value!r} button")
        if btn.first.get_attribute("aria-pressed") != "true":
            sp.click(btn.first)
        return note
    if f.widget in ("listbox", "prompt", "monthyear"):                    # Workday (phase 6)
        from apply.adapters import workday as wd
        if f.widget == "monthyear":
            return wd.fill_month_year(sp, f, a.value or "")
        ch = None if a.sensitive else chooser
        fn = wd.fill_listbox if f.widget == "listbox" else wd.fill_prompt
        wanted = a.value or (a.values[0] if a.values else "")
        try:
            chosen = fn(sp, f, wanted, None if a.alternatives else ch)
        except FillError:
            for alt in a.alternatives:               # e.g. a major the list lacks: the closest ones, in order
                try:
                    chosen = fn(sp, f, alt, None)
                except FillError:
                    continue
                a.picked = a.value = chosen
                return f"{wanted!r} is not on this list: picked {chosen!r}"
            raise
        a.picked = chosen
        return "" if normalize(chosen) == normalize(a.value or "") else f"picked {chosen!r}"
    loc = page.locator(f.selector).first
    if f.widget == "select":
        opts = loc.evaluate("e => [...e.options].map(o => o.text.trim())")
        i = best_option(a.value or "", opts)
        if i is None:
            raise FillError(f"no option {a.value!r}", [o for o in opts if o and not re.match(r"(?i)select\b", o)])
        loc.select_option(index=i)
        return note
    if f.widget == "combobox":
        ch = chooser
        if chooser is not None and a.kb_answer and normalize(a.kb_answer) != normalize(a.value or ""):
            # the saved answer may say what to pick when the list lacks it ("... if the list has no Data Science: ...")
            ch = lambda f_, text, opts: chooser(f_, f"{text} (the candidate's saved answer: {a.kb_answer})", opts)
        chosen, by_model = _combobox(sp, f, a.value or (a.values[0] if a.values else ""),
                                     None if a.sensitive else ch)         # sensitive: only the user's own words
        a.picked = chosen
        if by_model:
            return f"picked {chosen!r} (no option had your answer's words; chosen by the model)"
        return "" if normalize(chosen) == normalize(a.value or "") else f"picked {chosen!r}"
    if f.widget == "date" or "date" in (f.kind, a.kind):
        text, note = to_mdy(a.value or "")
        loc.fill("")
        sp.type(loc, text, delay=20)
        page.keyboard.press("Escape")
        return note
    sp.fill(loc, a.value or "")
    if a.digits_only and normalize(loc.input_value()) != normalize(a.value or ""):
        sp.fill(loc, a.digits_only)                  # the box dropped the words: it takes numbers only
        note = f"the box takes numbers only: filled {a.digits_only} (your answer for such salary boxes)"
        a.value = a.digits_only
    return note


def read_back(sp, f: Field):
    if f.widget in ("listbox", "prompt", "monthyear"):
        from apply.adapters import workday as wd
        return wd.read_value(sp, f)
    return sp.page.evaluate(READ_JS, [f.selector, f.widget, f.key])


def _matches(f: Field, a: Answer, got, files: dict[str, Path]) -> bool:
    if f.widget == "file":
        name = Path(files.get(a.value or "", "")).name.lower()
        return bool(got) and (not name or name in str(got).lower())
    if isinstance(got, list):
        want = a.values or ([a.value] if a.value else [])
        if f.widget == "checkbox" and len(want) == 1:
            return len(got) == 1                     # the one box is ticked (its own text may be empty)
        return len(got) == len(want) and all(best_option(w, got) is not None for w in want)
    g = normalize(str(got or ""))
    if f.widget == "monthyear":
        from apply.adapters.workday import day_of, month_year
        mm, yy = month_year(a.value or "")
        if not yy or month_year(str(got or "")) != (mm, yy):            # "6/2026" is "06/2026"
            return False
        want_day, got_day = day_of(a.value or ""), day_of(str(got or ""))
        return not want_day or not got_day or int(want_day) == int(got_day)
    if f.widget == "date" or "date" in (f.kind, a.kind):
        return g == normalize(to_mdy(a.value or "")[0])
    if f.widget in ("combobox", "listbox", "prompt") and a.picked:                           # the page may show only part of it ("+1")
        p = normalize(a.picked)
        return bool(g) and (g in p or p in g)
    if f.widget in ("combobox", "select", "yesno", "listbox", "prompt"):
        return bool(g) and best_option(a.value or "", [str(got)]) is not None or g == normalize(a.value or "")
    if f.kind == "phone":
        return re.sub(r"\D", "", str(got or "")).endswith(re.sub(r"\D", "", a.value or "")[-10:])
    return g == normalize(a.value or "")


# ---------------------------------------------------------------- the whole form

def fill_form(sp, form: Form, plan: Plan, files: dict[str, Path], reread: Callable[[], Form] | None = None,
              planner: Callable[[Form], Plan] | None = None, rounds: int = 2, shot: str | None = "filled",
              chooser: Callable[[Field, str, list[str]], int | None] | None = None,
              progress: Callable[[int, int], None] | None = None) -> tuple[Form, Plan, FillReport]:
    """Fill every answered question; plan and fill questions that appear meanwhile (`reread` reads the
    page again, `planner` answers new questions); read everything back; screenshot. Returns the final
    form and plan (with the new questions) and the report."""
    report = FillReport()
    fields = {f.key: f for f in form.fields}
    answers = {a.key: a for a in plan.answers}
    todo = [k for k in fields if k in answers]
    seen = 0
    for _ in range(rounds + 1):
        for k in todo:
            f, a = fields[k], answers[k]
            seen += 1
            if progress is not None:                                       # "question 12 of 27" on the dashboard
                progress(seen, len(fields))
            if a.status != "ok":
                continue
            try:
                note = fill_field(sp, f, a, files, chooser)
                if note:
                    a.problems.append(note)
            except FillError as e:
                a.problems.append(f"could not fill: {e}")
                if e.options and f.widget in ("combobox", "select", "listbox", "prompt") and not a.sensitive:
                    # the answer is not on this list: the user picks one (kb_pending with these options)
                    fields[k] = f.model_copy(update={"options": e.options, "searchable": False})
                    a.status, a.note = ("ask", f"your answer {a.value!r} is not on this form's list") if f.required \
                        else ("blank", f"{a.value!r} is not on this form's list")
                    a.value, a.source = None, "none"
            except Exception as e:                                         # a page that changed under us, a timeout
                try:                                                       # once more, after it settles
                    sp.wait(800)
                    note = fill_field(sp, f, a, files, chooser)
                    if note:
                        a.problems.append(note)
                except Exception:
                    a.problems.append(f"could not fill: {type(e).__name__}")
        for k in todo:                                                     # one more try for what the page dropped
            f, a = fields[k], answers[k]
            if a.status != "ok" or any(p.startswith("could not") for p in a.problems):
                continue
            try:
                if not _matches(f, a, read_back(sp, f), files):
                    fill_field(sp, f, a, files, chooser)
            except Exception:
                pass
        if reread is None or planner is None:
            break
        now = reread()
        new = [f for f in now.fields if f.key not in fields]
        if not new:
            break
        for f in new:
            fields[f.key] = f
            report.new_fields.append(f.key)
        new_plan = planner(Form(ats=form.ats, url=form.url, fields=new))
        for a in new_plan.answers:
            answers[a.key] = a
        todo = [f.key for f in new]
    final_form = Form(ats=form.ats, url=form.url, fields=list(fields.values()), captcha=form.captcha, notes=form.notes)
    final_plan = Plan(answers=[answers[k] for k in fields if k in answers])
    for f in final_form.fields:
        a = answers.get(f.key)
        try:
            got = read_back(sp, f)
        except Exception:
            got = None
        if a is None or a.status != "ok":
            if f.required and not got:
                report.missing_required.append(f.label)
            elif got and f.widget in ("select", "combobox", "input", "textarea", "date", "listbox", "prompt", "monthyear"):
                report.page_filled.append(f"{f.label}: {got}")          # e.g. Ashby sets the month once a year is picked
            continue
        wanted = a.values or a.value
        ok = _matches(f, a, got, files)
        if not ok and not got and f.widget in ("radio", "checkboxes", "checkbox", "yesno", "select"):   # planned, so wanted
            # even when the page hides that it is required (Worldpac's disability boxes draw no * the program can see)
            try:                                     # the page cleared it after it was set (Lever, 2026-12-27: Toyota's
                sp.wait(500)                         # degree radio went blank once the rest of the form was filled)
                fill_field(sp, f, a, files, chooser)
                got = read_back(sp, f)
                ok = _matches(f, a, got, files)
            except Exception:
                pass
        report.filled.append(Filled(key=f.key, label=f.label, wanted=wanted, got=got, ok=ok,
                                    note="; ".join(p for p in a.problems if p.startswith(("could not", "picked", "no day")))))
        if not ok and f.required and not got:
            report.missing_required.append(f.label)
    if shot:
        sp.page.evaluate("window.scrollTo(0, 0)")
        p = sp.screenshot(shot)
        if p:
            report.screenshots.append(str(p))
    report.blocked_submits = sp.blocked_submits()
    report.blocked_submit_log = sp.blocked_log()
    guard = getattr(sp.page.context, "request_guard", None)
    report.blocked_requests = list(guard.blocked) if guard else []
    return final_form, final_plan, report
