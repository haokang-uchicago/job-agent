"""Workday (phase 6): open the job, Apply Manually, create the account or sign in (D9, D83, D84).

Workday is a multi-page flow (My Information, My Experience, Application Questions, Voluntary Disclosures,
Self Identify, sometimes Take Assessment, Review). Every Workday button is type=submit, so steps go through
SafePage.click_step, which only knows Workday's own step buttons and refuses anything that reads like
submitting. The honeypot field ("beecatcher", "for robots only") is never touched.

Passwords come from apply/accounts.py and never reach a log, a screenshot name, an exception or the model.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlparse

WORKDAY_HOSTS = ("myworkdayjobs.com", "myworkdaysite.com")


class AccountProblem(Exception):
    """Sign-in or sign-up did not work; the user takes over (D84)."""


@dataclass
class SignIn:
    how: str                 # created / signed_in / verify_email
    site: str


def is_workday(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return any(host == h or host.endswith("." + h) for h in WORKDAY_HOSTS)


def _aid(page, aid: str):
    return page.locator(f"[data-automation-id={aid}]")


def _visible(loc) -> bool:
    try:
        return loc.count() > 0 and loc.first.is_visible()
    except Exception:
        return False


def _errors(page) -> str:
    """Workday's error banners and inline messages on the current step."""
    texts = page.evaluate("""() => [...document.querySelectorAll('[data-automation-id*="rror"], [role=alert]')]
        .filter(e => e.offsetParent && !/page is loaded|success/i.test(e.innerText))   // "...: Successfully Uploaded!" is news, not an error
        .filter(e => !e.parentElement.closest('[data-automation-id*="rror"]'))      // the outermost box only
        .map(e => e.innerText.replace(/\\s+/g, ' ').trim()).filter(Boolean)""")
    return " | ".join(texts)[:400]


def decline_cookies(sp) -> None:
    btn = _aid(sp.page, "legalNoticeDeclineButton")
    if _visible(btn):
        btn.first.click()
        sp.wait(600)


GONE = {404, 410}                                   # only these mean the job is gone (D88)
CLOSED_TEXT = re.compile(r"no longer (available|accepting)|doesn.t exist|page you are looking for|job (has been )?(closed|filled)", re.I)


def _body_text(page) -> str:
    try:
        return page.inner_text("body", timeout=2000)
    except Exception:
        return ""


def start(sp, job_url: str) -> None:
    """Job page → Apply → Apply Manually (never "Use My Last Application": it skips our answers)."""
    from apply.adapters.base import HumanCheck, SiteBusy, human_check
    refused: list[int] = []                         # the page and its job-data calls that the site turned down

    def _seen(resp):
        try:
            if resp.status >= 400 and resp.status not in GONE and (resp.request.resource_type == "document"
                                                                   or "/wday/cxs/" in resp.url):
                refused.append(resp.status)
        except Exception:
            pass
    sp.page.on("response", _seen)
    sp.goto(job_url)
    from apply.browser import CONTINUE_APPLICATION
    apply_btn = _aid(sp.page, "adventureButton")
    again = sp.page.get_by_role("link", name=CONTINUE_APPLICATION).or_(sp.page.get_by_role("button", name=CONTINUE_APPLICATION))
    # Workday draws the page with JavaScript; a slow load is a blank page for a while,
    # which is not the same as a closed job.
    # A human check ("Verifying...") often clears by itself within seconds: wait for it, never touch it (D88).
    for _ in range(25):
        sp.wait(1000)
        if _visible(apply_btn) or _visible(again) or (CLOSED_TEXT.search(_body_text(sp.page)) and not human_check(sp.page)):
            break
    sp.page.remove_listener("response", _seen)
    if not (_visible(apply_btn) or _visible(again)) and human_check(sp.page):
        raise HumanCheck("the Workday site showed a human check (captcha) before the job page")
    if not (_visible(apply_btn) or _visible(again)) and refused:
        # Rate-limited: Workday shows "doesn't exist" when its job data is refused, so that text means nothing here.
        raise SiteBusy(f"the Workday site refused our requests (HTTP {refused[0]}); the job may still be open")
    decline_cookies(sp)
    if not _visible(apply_btn) and _visible(again):
        apply_btn = again                           # an application started on an earlier visit
    if not _visible(apply_btn):
        from apply.adapters.base import FormNotFound
        raise FormNotFound("no Apply button on the Workday job page (closed?)")
    sp.click_step(apply_btn.first)
    sp.wait(3000)
    manual = _aid(sp.page, "applyManually")
    if _visible(manual):
        sp.click_step(manual.first)
        sp.wait(4000)
    decline_cookies(sp)


def on_account_step(page) -> bool:
    # not the step's name alone: right after signing in, the bar still says "Create Account/Sign In" while loading
    return (_visible(_aid(page, "email")) and _visible(_aid(page, "password"))) or _visible(_aid(page, EMAIL_CHOICE))


EMAIL_CHOICE = "SignInWithEmailButton"   # some sites first offer Apple / Google / email: only email is ever used
EMAIL_FORM = ", ".join(f"[data-automation-id={a}]" for a in ("createAccountLink", "verifyPassword", "signInSubmitButton"))


def _signed_in(page) -> bool:
    return not on_account_step(page) and _visible(_aid(page, "progressBar"))


VERIFY_TEXT = re.compile(r"verif(y|ication)[^.]{0,60}e-?mail|e-?mail[^.]{0,60}verif", re.I)
EXISTS_TEXT = re.compile(r"already (exists|in use|registered|have an account)|account with this e-?mail", re.I)


def _settle(sp, least_ms: int = 5000, most_s: int = 30) -> None:
    """After Create Account / Sign In: wait until the page shows where it went (the next step, the email choice,
    a form, an error, a "verify your email" note), not a fixed 8 seconds. Postman, 2026-12-27, still showed only
    a spinner after 8 seconds and was read as "did not create the account"."""
    page = sp.page
    sp.wait(least_ms)
    for _ in range(most_s - least_ms // 1000):
        try:
            if (_signed_in(page) or _visible(_aid(page, EMAIL_CHOICE)) or _visible(_aid(page, "signInSubmitButton"))
                    or _visible(_aid(page, "verifyPassword")) or _errors(page)
                    or VERIFY_TEXT.search(page.locator("body").inner_text())):
                return
        except Exception:
            pass
        sp.wait(1000)


def sign_in_or_create(sp, user: str, password: str, have_account: bool = False, _retried: bool = False) -> str:
    """On the Create Account / Sign In step: create the account (or sign in when we made one here before).
    An email that already has an account makes Workday switch to its Sign In form without a message, so that
    is the fallback. Returns created / signed_in / verify_email; raises AccountProblem when neither works.
    A recorded account that the site does not know (wrong email or password) gets one sign-up try: an earlier
    run could record one by mistake (Finastra, 2026-12-26); if the site then says it exists, the user takes over."""
    page = sp.page
    if ACCOUNT_STEP.search(current_step(page)):         # the step is showing: wait for its form, not a guess
        # (Finastra, 2026-12-26: the form drew itself seconds after its progress bar, which read as signed in)
        try:
            page.locator(f"{EMAIL_FORM}, [data-automation-id={EMAIL_CHOICE}]").first.wait_for(state="visible", timeout=15000)
        except Exception:
            pass
    if _visible(_aid(page, EMAIL_CHOICE)):
        sp.click_step(_aid(page, EMAIL_CHOICE).first)
        try:                                            # the email form can take a few seconds: wait for it, not a guess
            page.locator(EMAIL_FORM).first.wait_for(state="visible", timeout=15000)
        except Exception:
            pass
        sp.wait(1000)
    if _signed_in(page):
        return "signed_in"
    if not have_account and _visible(_aid(page, "createAccountLink")) and not _visible(_aid(page, "verifyPassword")):
        sp.click_step(_aid(page, "createAccountLink").first)     # the email choice opens on Sign In: sign up first
        sp.wait(2500)
    if have_account and _visible(_aid(page, "signInLink")) and not _visible(_aid(page, "signInSubmitButton")):
        sp.click_step(_aid(page, "signInLink").first)
        sp.wait(2500)
    elif _visible(_aid(page, "verifyPassword")):        # the Create Account form
        _aid(page, "email").first.fill(user)
        _aid(page, "password").first.fill(password)
        _aid(page, "verifyPassword").first.fill(password)
        box = _aid(page, "createAccountCheckbox")
        if _visible(box) and not box.first.is_checked():
            box.first.check()                           # accepting the site's terms to apply (user's standing rule)
        sp.click_step(_aid(page, "createAccountSubmitButton").first)
        _settle(sp)
        if _signed_in(page):
            return "created"
        body = page.locator("body").inner_text()
        if VERIFY_TEXT.search(body) and not EXISTS_TEXT.search(body):
            return "verify_email"
        if _visible(_aid(page, EMAIL_CHOICE)) and not _errors(page):
            return "verify_email"         # back on the Apple / Google / email choice: the new account waits for its
                                          # email check (Relativity, NVIDIA, Postman, 2026-12-26: "Verify your candidate account")
        if not _visible(_aid(page, "signInSubmitButton")):
            link = _aid(page, "signInLink")
            if EXISTS_TEXT.search(body + " " + _errors(page)) and _visible(link):
                sp.click_step(link.first)
                sp.wait(2500)
            else:
                raise AccountProblem(f"Workday did not create the account: {_errors(page) or 'no message'}")
    elif _visible(_aid(page, "signInLink")) and not _visible(_aid(page, "signInSubmitButton")):
        sp.click_step(_aid(page, "signInLink").first)
        sp.wait(2500)
    if not _visible(_aid(page, "signInSubmitButton")):
        from apply.adapters.base import HumanCheck, human_check
        if human_check(page):                           # Cloudflare can step in on the sign-in step too (D88)
            raise HumanCheck("the Workday site showed a human check (captcha) on the sign-in step")
        raise AccountProblem("Workday showed neither a sign-up nor a sign-in form")
    _aid(page, "email").first.fill(user)
    _aid(page, "password").first.fill(password)
    sp.click_step(_aid(page, "signInSubmitButton").first)
    _settle(sp)
    if _signed_in(page):
        return "signed_in"
    body = page.locator("body").inner_text()
    if VERIFY_TEXT.search(body):
        return "verify_email"
    if have_account and not _retried and _visible(_aid(page, "createAccountLink")):
        return sign_in_or_create(sp, user, password, have_account=False, _retried=True)
    raise AccountProblem(f"Workday sign-in failed: {_errors(page) or 'wrong password or locked account?'}")


RESEND_VERIFY = re.compile(r"resend (account )?verification|request (a )?(new )?verification e-?mail", re.I)


def resend_verification(sp) -> bool:
    """On the sign-in step of an account still waiting for its email check: ask the site to send a new
    verification email (an old link can expire; signing in again does not send one). False if there is no
    such link. Only the site's own link is clicked; the email itself is read in Gmail, never answered."""
    page = sp.page
    loc = page.get_by_role("link", name=RESEND_VERIFY).or_(page.get_by_role("button", name=RESEND_VERIFY))
    if not _visible(loc):
        return False
    sp.click(loc.first)
    sp.wait(3000)
    return True


def current_step(page) -> str:
    """The active step's name from the progress bar, e.g. "My Information"."""
    loc = _aid(page, "progressBarActiveStep")
    if not loc.count():
        return ""
    text = re.sub(r"\s+", " ", loc.first.inner_text()).strip()
    return re.sub(r"^current step \d+ of \d+\s*", "", text, flags=re.I).strip()


# ---------------------------------------------------------------- reading one step

STEP_JS = r"""
() => {
  const vis = e => !!(e && (e.offsetWidth || e.offsetHeight || e.getClientRects().length));
  const txt = e => (e ? (e.innerText || e.textContent || '') : '').replace(/\s+/g, ' ').trim();
  const out = [];
  const seen = {};
  document.querySelectorAll('[data-automation-id^="formField-"]').forEach(f => {
    if (!vis(f) || f.closest('#__agentBanner')) return;
    if (f.querySelector('[data-automation-id^="formField-"]')) return;        // a wrapper around other questions
    if (f.querySelector('input[name=website], [data-automation-id=beecatcher]')) return;   // honeypot
    const aid = f.getAttribute('data-automation-id').slice('formField-'.length);
    const fkit = f.getAttribute('data-fkit-id') || aid;
    // repeated groups (Work Experience 1, 2 ...) reuse the same names: key them by their group heading
    const group = f.closest('[role=group][aria-labelledby]');
    const gname = group ? txt(document.getElementById(group.getAttribute('aria-labelledby'))) : '';
    let key = fkit || aid;
    if (seen[key]) key = key + '#' + (++seen[key]); else seen[key] = 1;
    const lab = f.querySelector('legend') || f.querySelector('label');
    let label = lab ? txt(lab).replace(/\*\s*$/, '').trim() : '';
    if (!label) {                                   // a question written as rich text (an upload box, a long notice)
      const by = f.querySelector('[aria-labelledby]');
      const rich = (by && document.getElementById(by.getAttribute('aria-labelledby'))) ||
                   f.querySelector('[id^=rich-label], [data-automation-id=richText]');
      label = rich ? txt(rich).replace(/\*\s*$/, '').trim() : '';
    }
    // some tenants draw the red * with CSS only (Worldpac's disability boxes: aria-required="false")
    const star = lab && ['::after', '::before'].some(ps => /\*/.test(getComputedStyle(lab, ps).content || '') ||
                                                         /\*/.test(getComputedStyle(lab.querySelector('label') || lab, ps).content || ''));
    const required = !!f.querySelector('abbr') || !!f.querySelector('[aria-required=true]') || !!star;
    const id = (el) => el.id ? `#${CSS.escape(el.id)}` : null;
    const base = `[data-automation-id="formField-${aid}"]`;
    let widget = 'input', kind = 'text', selector = null, options = [], multi = false;
    const prompt = f.querySelector('input[data-uxi-widget-type=selectinput]');
    const listbox = f.querySelector('button[aria-haspopup=listbox]');
    const radios = [...f.querySelectorAll('input[type=radio]')];
    const boxes = [...f.querySelectorAll('input[type=checkbox]')];
    const month = f.querySelector('[data-automation-id=dateSectionMonth-input]');
    const year = f.querySelector('[data-automation-id=dateSectionYear-input]');
    const file = f.querySelector('input[type=file]');
    const area = f.querySelector('textarea');
    const input = f.querySelector('input[type=text], input[type=email], input[type=tel], input[type=url], input:not([type])');
    if (prompt) {
      widget = 'prompt'; kind = 'choice'; selector = id(prompt) || `${base} input[data-uxi-widget-type=selectinput]`;
      multi = !!f.querySelector('[data-uxi-widget-type=multiselect]');
    } else if (listbox) {
      widget = 'listbox'; kind = 'choice'; selector = id(listbox) || `${base} button[aria-haspopup=listbox]`;
    } else if (radios.length) {
      widget = 'radio'; kind = 'choice'; selector = `${base} input[type=radio]`;
      const lbl = r => txt(document.querySelector(`label[for="${CSS.escape(r.id)}"]`)) || r.value;
      options = radios.map(lbl);
    } else if (boxes.length > 1) {
      widget = 'checkboxes'; kind = 'multi_choice'; selector = `${base} input[type=checkbox]`;
      options = boxes.map(b => txt(document.querySelector(`label[for="${CSS.escape(b.id)}"]`)) || b.value);
    } else if (boxes.length === 1) {
      widget = 'checkbox'; kind = 'checkbox'; selector = id(boxes[0]) || `${base} input[type=checkbox]`;
      if (!label) label = txt(document.querySelector(`label[for="${CSS.escape(boxes[0].id)}"]`));
      // one box with no text of its own ("I accept the Terms ..." above it): ticking it is the one option
      options = [txt(document.querySelector(`label[for="${CSS.escape(boxes[0].id)}"]`)) || label];
    } else if (month || year) {
      const wrap = f.querySelector('[data-automation-id=dateInputWrapper]');
      widget = 'monthyear'; kind = 'date'; selector = (wrap && id(wrap)) || base;
    } else if (file) {
      widget = 'file'; kind = 'file'; selector = `${base} input[type=file]`;
    } else if (area) {
      widget = 'textarea'; kind = 'long_text'; selector = id(area) || `${base} textarea`;
    } else if (input) {
      selector = id(input) || `${base} input`;
      const k = (aid + ' ' + label).toLowerCase();
      kind = /phonenumber|phone number/.test(k) ? 'phone' : /email/.test(k) ? 'email'
           : /\burl\b|website|linkedin|github/.test(k) ? 'url' : 'text';     // \b: "hourly rate" has "url" in it
    } else return;
    // the section heading above it (Legal Name, Address, Phone, Work Experience 1 ...)
    let section = gname;
    if (!section) {
      let a = f;
      for (let n = 0; a && n < 8 && !section; n++, a = a.parentElement) {
        let s = a.previousElementSibling;
        for (let m = 0; s && m < 6 && !section; m++, s = s.previousElementSibling)
          if (/^H[2-5]$/.test(s.tagName)) section = txt(s);
      }
    }
    out.push({key, label, widget, kind, multi, required, selector, options, section: section || null});
  });
  // the resume box sits outside Workday's usual question wrapper
  [...document.querySelectorAll('input[type=file][data-automation-id=file-upload-input-ref]')].slice(0, 1).forEach((inp, i) => {
    if (inp.closest('[data-automation-id^="formField-"]')) return;
    const zone = inp.closest('[data-automation-id=attachments-FileUpload]') || inp.parentElement;
    let head = '', a = zone;
    for (let n = 0; a && n < 6 && !head; n++, a = a.parentElement) {
      const h = a.querySelector && a.querySelector('h3, h4');
      if (h && !zone.contains(h)) head = txt(h);
    }
    const label = (head || 'Resume/CV').replace(/\*\s*$/, '').trim();
    out.push({key: i ? `resume#${i + 1}` : 'resume', label, widget: 'file', kind: 'file', multi: false,
              required: /resume|cv/i.test(label), selector: 'input[type=file][data-automation-id=file-upload-input-ref]',
              options: [], section: label});
  });
  return out;
}
"""

LISTBOX_OPTIONS_JS = r"""
() => {
  const vis = e => !!(e && (e.offsetWidth || e.offsetHeight || e.getClientRects().length));
  document.querySelectorAll('[data-agent-option]').forEach(e => e.removeAttribute('data-agent-option'));
  // the open popup only: chosen items of other pickers (selectedItemList) are listboxes too
  const items = [...document.querySelectorAll('[role=listbox] [role=option], [data-automation-id=promptOption]')]
    .filter(vis).filter(e => !e.closest('[data-automation-id=selectedItemList]'));
  items.forEach((e, i) => e.setAttribute('data-agent-option', String(i)));
  return items.map(e => (e.innerText || e.getAttribute('data-automation-label') || '').replace(/\s+/g, ' ').trim());
}
"""

PLACEHOLDER = re.compile(r"^\s*(select one|select|search|choose|--)\s*$", re.I)


def listbox_options(sp, selector: str) -> list[str]:
    """Open a Workday dropdown just long enough to read its options."""
    btn = sp.page.locator(selector).first
    opts = [o for o in open_listbox(sp, btn) if o and not PLACEHOLDER.match(o)]
    close_listbox(sp, btn)
    return opts


def open_listbox(sp, btn) -> list[str]:
    """Click the dropdown and read its options; a click that only closed another popup (a search list left
    open by the question before) gets another try. Worldpac, 2026-12-27: Education 2's degree list never opened."""
    for _ in range(3):
        sp.click(btn)
        sp.wait(700)
        opts = sp.page.evaluate(LISTBOX_OPTIONS_JS)
        if opts:
            return opts
        sp.page.keyboard.press("Escape")
        sp.wait(400)
    return []


OPEN_POPUP_JS = "() => [...document.querySelectorAll('[role=listbox] [role=option]')].some(e => e.offsetWidth || e.offsetHeight)"


def close_listbox(sp, btn) -> None:
    """Escape, and if Workday leaves the list open, a second click on its button. A list left open keeps the
    keyboard: Worldpac, 2026-12-26, took later typing as type-ahead and set Education 1's degree to A.A.S."""
    sp.page.keyboard.press("Escape")
    sp.wait(300)
    if sp.page.evaluate(OPEN_POPUP_JS):
        sp.click(btn)
        sp.wait(300)


def read_step(sp, url: str):
    """The current step's questions as a Form (no filling). Dropdown options are read by opening each one."""
    from apply.form import Field, Form
    fields = []
    for r in sp.page.evaluate(STEP_JS):
        opts = r["options"]
        if r["widget"] == "listbox":
            try:
                opts = listbox_options(sp, r["selector"])
            except Exception:
                opts = []
        if r["widget"] == "file" and re.search(r"resume|\bcv\b", f"{r['key']} {r['section'] or ''}", re.I):
            r["label"] = "Resume/CV"                     # Workday labels the box "Upload a file (5MB max)"
        fields.append(Field(key=r["key"], label=r["label"] or r["key"], kind=r["kind"], widget=r["widget"],
                            required=r["required"], options=opts, searchable=r["widget"] == "prompt",
                            section=r["section"], selector=r["selector"], source="page"))
    return Form(ats="workday", url=url, fields=fields)


# ---------------------------------------------------------------- filling Workday's own controls

PROMPT_SELECTED_JS = r"""
(el) => {
  const box = el.closest('[data-automation-id=multiSelectContainer]') || el.parentElement;
  return [...box.querySelectorAll('[data-automation-id=selectedItemList] [data-automation-id=promptOption], [data-automation-id=selectedItemList] li')]
    .map(e => (e.innerText || e.getAttribute('data-automation-label') || '').replace(/\s+/g, ' ').trim()).filter(Boolean)
    .filter((v, i, a) => a.indexOf(v) === i);
}
"""


def _same_code(chosen: str, wanted: str) -> bool:
    """Phone country codes written two ways: "+1 (United States)" is "United States of America (+1)"."""
    a, b = re.findall(r"\+\d{1,3}\b", chosen or ""), re.findall(r"\+\d{1,3}\b", wanted or "")
    return bool(a) and a == b


NO_ITEMS = re.compile(r"^\s*(no items|no results|no matches)\b", re.I)


def _pick(sp, opts: list[str], wanted: str, f, chooser, asked: list[int], skip=()) -> int | None:
    """The option that is the answer, else the chooser's (at most 4 times per question), never one in `skip`
    (a category already opened that had nothing to pick)."""
    from apply.fill import best_option
    i = best_option(wanted, opts) if opts else None
    left = [j for j, o in enumerate(opts or []) if not NO_ITEMS.match(o) and o not in skip]
    if i is None and left and chooser is not None and asked[0] < 4:   # "No Items." is not a list to pick from
        asked[0] += 1
        k = chooser(f, wanted, [opts[j] for j in left])
        i = left[k] if k is not None and 0 <= k < len(left) else None
    return i


def fill_listbox(sp, f, wanted: str, chooser=None) -> str:
    """Open the dropdown, click the option that matches. Returns the option clicked."""
    from apply.fill import FillError
    btn = sp.page.locator(f.selector).first
    if not PLACEHOLDER.match(btn.inner_text() or "") and _pick(sp, [btn.inner_text()], wanted, f, None, [9]) is not None:
        return btn.inner_text().strip()                  # already shows it (Workday's defaults: Country, Mobile)
    opts = open_listbox(sp, btn)
    i = _pick(sp, opts, wanted, f, chooser, [0])
    if i is None:
        close_listbox(sp, btn)
        raise FillError(f"no option matching {wanted!r}", [o for o in opts if o and not PLACEHOLDER.match(o)])
    sp.click(sp.page.locator(f'[data-agent-option="{i}"]').first)
    sp.wait(500)
    return opts[i]


def fill_prompt(sp, f, wanted: str, chooser=None) -> str:
    """Workday's search picker: type, Enter, click the match; categories ("Job Board" → "LinkedIn") get a
    second click. Returns what ended up chosen."""
    from apply.fill import FillError
    loc = sp.page.locator(f.selector).first
    chosen = loc.evaluate(PROMPT_SELECTED_JS)
    if chosen and (_pick(sp, chosen, wanted, f, None, [9]) is not None or _same_code(chosen[0], wanted)):
        return chosen[0]                                 # already there (Country Phone Code: +1)
    if chosen and f.kind != "multi_choice":              # a different choice is there: take it off first
        field = loc.locator("xpath=ancestor::*[starts-with(@data-automation-id,'formField-')][1]")
        for _ in range(len(chosen)):
            x = field.locator("[data-automation-id=DELETE_charm]")
            if not x.count():
                break
            x.first.click(force=True)
            sp.wait(500)
    asked = [0]
    seen: list[str] = []
    from apply.fill import search_terms
    tries = list(dict.fromkeys([wanted, *search_terms(wanted)])) + ["", ""]    # shorter words, then the whole list
    dead: set[str] = set()                               # categories opened that had nothing to pick
    for attempt in tries:
        sp.click(loc, force=True)                        # the chosen item's pill lies over the search box
        loc.fill("")
        if attempt:
            sp.type(loc, attempt, delay=30)
            sp.press(loc, "Enter")
        sp.wait(1500)
        now = loc.evaluate(PROMPT_SELECTED_JS)          # one hit: Workday picks it by itself on Enter
        if now and _pick(sp, [now[-1]], wanted, f, None, [9]) is not None:
            sp.page.keyboard.press("Escape")
            return now[-1]
        category = None
        for _ in range(3):                               # a category opens its own list: pick again inside it
            opts = sp.page.evaluate(LISTBOX_OPTIONS_JS)
            seen = opts or seen
            i = _pick(sp, opts, wanted, f, chooser, asked, dead)
            if i is None:
                if category:
                    dead.add(category)                   # "Social Media" had nothing for "LinkedIn": try another
                break
            category = opts[i]
            sp.click(sp.page.locator(f'[data-agent-option="{i}"]').first)
            for _ in range(3):                           # the pill can take a moment to show up
                sp.wait(1000)
                now = loc.evaluate(PROMPT_SELECTED_JS)
                if now:
                    break
            if now:
                sp.page.keyboard.press("Escape")
                return now[-1]
        sp.page.keyboard.press("Escape")
        sp.wait(300)
    sp.page.keyboard.press("Tab")                        # Escape leaves Workday's popup open over the next question
    sp.wait(500)
    raise FillError(f"no option matching {wanted!r}", seen)


MONTH_YEAR = re.compile(r"(?:(\d{4})[-/](\d{1,2}))|(?:(\d{1,2})[-/](\d{4}))|^(\d{4})$")


FULL_DATE = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})|(\d{1,2})/(\d{1,2})/(\d{4})")


def day_of(value: str) -> str | None:
    m = FULL_DATE.search(value or "")
    if not m:
        return None
    return f"{int(m.group(3) or m.group(5)):02d}"


MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
NAMED = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{4})\b", re.I)


def month_year(value: str) -> tuple[str | None, str | None]:
    n = NAMED.search(value or "")                     # "June 2027"
    if n:
        return f"{MONTHS[n.group(1).lower()]:02d}", n.group(2)
    m = FULL_DATE.search(value or "")
    if m:
        return (f"{int(m.group(2)):02d}", m.group(1)) if m.group(1) else (f"{int(m.group(4)):02d}", m.group(6))
    m = MONTH_YEAR.search(value or "")
    if not m:
        return None, None
    if m.group(1):
        return f"{int(m.group(2)):02d}", m.group(1)
    if m.group(3):
        return f"{int(m.group(3)):02d}", m.group(4)
    return None, m.group(5)


def fill_month_year(sp, f, value: str) -> str:
    from apply.fill import FillError
    mm, yyyy = month_year(value)
    if not yyyy:
        raise FillError(f"not a month and year: {value!r}")
    box = sp.page.locator(f.selector).first
    month = box.locator("[data-automation-id=dateSectionMonth-input]")
    day = box.locator("[data-automation-id=dateSectionDay-input]")
    year = box.locator("[data-automation-id=dateSectionYear-input]")
    dd = (day_of(value) or "01") if day.count() else None
    if day.count() and not mm:
        raise FillError(f"this box wants a date (MM/DD/YYYY): {value!r}")
    want = "/".join(x for x in (mm if month.count() else None, dd, yyyy) if x)
    if read_value(sp, f) == want:
        return ""                                     # saved there already (a step filled before)
    for b in (year, day, month):                      # clear what is there: typing would add to it
        if b.count() and b.first.input_value():
            b.first.evaluate("e => e.focus()")
            for _ in range(5):
                sp.page.keyboard.press("Backspace")
    # A display layer covers the spin buttons, so no click: typing focuses the box itself. After two month
    # digits Workday moves to the year box on its own; focusing the year again puts the caret first and the
    # year comes out backwards, so month and year are typed in one go.
    if mm and month.count():
        sp.type(month.first, mm + (dd or "") + yyyy, delay=60)
        sp.wait(300)
        if year.count() and year.first.input_value() != yyyy:      # it did not move on by itself
            year.first.evaluate("e => { e.focus(); e.select && e.select(); }")
            sp.page.keyboard.press("Backspace")
            sp.page.keyboard.type(yyyy, delay=60)
    elif year.count():
        sp.type(year.first, yyyy, delay=60)
    sp.wait(200)
    if day.count() and not day_of(value):
        return "no day in the answer: used the 1st"
    return "" if mm or not month.count() else "no month given"


def read_value(sp, f):
    """What a Workday control shows now."""
    el = sp.page.locator(f.selector).first
    if not el.count():
        return None
    if f.widget == "listbox":
        t = (el.inner_text() or "").strip()
        return "" if PLACEHOLDER.match(t) else t
    if f.widget == "prompt":
        got = el.evaluate(PROMPT_SELECTED_JS)
        return got if len(got) > 1 else (got[0] if got else "")
    if f.widget == "monthyear":
        parts = []
        for sec in ("Month", "Day", "Year"):
            b = el.locator(f"[data-automation-id=dateSection{sec}-input]")
            if b.count() and b.first.input_value():
                parts.append(b.first.input_value())
        return "/".join(parts)
    return None


# ---------------------------------------------------------------- the verification email (D83)

LINK_RE = re.compile(r"""https://[^\s"'<>)\]]+""")
VERIFY_WORDS = re.compile(r"verif|activat|confirm", re.I)


def _workday_host(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return any(host == d or host.endswith("." + d) for d in ("myworkday.com", "myworkdayjobs.com", "myworkdaysite.com"))


VERIFY_SENDERS = ("myworkday.com", "workday.com")     # e.g. acme@myworkday.com, capitalone@otp.workday.com
SCHOOL_SENDERS = ("uchicago.edu",)                     # rule 4 / D45: school mail is never acted on
VERIFY_SUBJECTS = ("verify", "verification", "activate", "activation", "confirm")


def _from_domain(sender: str, domains) -> bool:
    return any(sender.endswith("@" + d) or sender.endswith("." + d) for d in domains)


def _for_site(url: str, site: str | None) -> bool:
    """The link leads to this company's own Workday site: its tenant host (acme.wd5.myworkdayjobs.com), or a
    myworkday.com address whose path starts with the tenant (wd5.myworkday.com/acme/...)."""
    if not site:
        return True
    u, site = urlparse(url), site.lower()
    host, tenant = (u.hostname or "").lower(), site.split(".", 1)[0]
    if host == site:
        return True
    first = (u.path.strip("/").split("/") or [""])[0].lower()
    return (host == "myworkday.com" or host.endswith(".myworkday.com")) and first == tenant


def verify_link_in(message: dict, site: str | None = None) -> str | None:
    """The account-verification link in a Workday email, or None (D83). With `site`, any sender will do (some
    companies send it from their own domain, e.g. workday@nc.gov) as long as the link is on that company's own
    Workday site; without it, only Workday's own senders (myworkday.com, workday.com) count. Never school mail;
    every other email's links stay untouched."""
    from email.utils import parseaddr
    from mail.fetch import _b64
    headers = {h["name"].lower(): h["value"] for h in (message.get("payload") or {}).get("headers", [])}
    sender = parseaddr(headers.get("from", ""))[1].lower()
    if _from_domain(sender, SCHOOL_SENDERS):
        return None
    if not site and not _from_domain(sender, VERIFY_SENDERS):
        return None
    raw: list[str] = []

    def walk(part: dict) -> None:
        data = (part.get("body") or {}).get("data")
        if data and part.get("mimeType", "").startswith("text/"):
            raw.append(_b64(data))
        for p in part.get("parts") or []:
            walk(p)

    walk(message.get("payload") or {})
    import html as _html
    for url in LINK_RE.findall(_html.unescape("\n".join(raw))):
        url = url.rstrip(".,;")
        if _workday_host(url) and VERIFY_WORDS.search(url) and _for_site(url, site):
            return url
    return None


def find_verify_link(gmail, since, tz, wait, site: str | None = None, wait_s: int = 180,
                     poll_s: int = 10, fresh: bool = False, exclude: set | None = None) -> str | None:
    """Look in Gmail for Workday's verification email (read-only). With `site`, only a link to that company's
    Workday site counts, so an email from an earlier try in the last 7 days is used too (Workday does not
    send a new one when an unverified account signs in again; a link that no longer works just leaves the
    account asking to be verified, and the caller stops); without it, only one that arrived after `since`."""
    from datetime import datetime, timedelta
    cutoff, waited = since - (timedelta(days=7) if site and not fresh else timedelta(seconds=60)), 0
    exclude = exclude or set()      # `fresh`: only one sent after `since` (after asking for a new one)
    terms = [f"from:{d}" for d in VERIFY_SENDERS]
    if site:                       # a company that sends it from its own domain: found by the subject
        terms += [f"subject:{w}" for w in VERIFY_SUBJECTS]
    query = ("newer_than:7d (" if site else "newer_than:1d (") + " OR ".join(terms) + ")"
    while True:
        try:
            ids = gmail.list_ids(query, max_pages=1)
        except Exception:
            return None
        for i in ids[:20]:
            try:
                m = gmail.get(i)
            except Exception:
                continue
            if datetime.fromtimestamp(int(m.get("internalDate", "0")) / 1000, tz) < cutoff:
                continue
            link = verify_link_in(m, site)
            if link and link not in exclude:
                return link
        if waited >= wait_s:
            return None
        wait(poll_s * 1000)
        waited += poll_s


# ---------------------------------------------------------------- the whole flow, step by step

STOP_STEPS = re.compile(r"^review$", re.I)


def national_phone(value: str) -> str:
    """Workday asks for the country code separately: the number without +1."""
    digits = re.sub(r"\D", "", value or "")
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    return f"({digits[:3]}) {digits[3:6]}-{digits[6:]}" if len(digits) == 10 else (value or "")


STREET = re.compile(r"address line [12]|street address|^address$", re.I)


# Workday's own disability form (CC-305): which language to show it in, and the date it is signed on.
FORM_LANGUAGE = re.compile(r"--disabilityForm$")
SIGNED_ON = re.compile(r"--dateSignedOn$")


def tidy_answers(form, plan, today=None) -> None:
    """Workday-shaped answers: the phone without +1 (the country code is its own field); a street address
    needs a house number, so a city-only answer ("Chicago, IL") goes to the user instead. The disability
    form is shown in English and dated today."""
    from datetime import date
    for a in plan.answers:
        f = form.get(a.key)
        if f is not None and (FORM_LANGUAGE.search(f.key) or SIGNED_ON.search(f.key)):
            if FORM_LANGUAGE.search(f.key):
                a.value, a.values = "English", []
            else:
                a.value = (today or date.today()).strftime("%m/%d/%Y")
            a.status, a.source, a.kb_id, a.confidence, a.problems = "ok", "rule", None, 1.0, []
            a.note = "Workday's disability form: shown in English, dated the day it is filled"
            continue
        if f is None or a.status != "ok" or not a.value:
            continue
        if f.kind == "phone":
            a.value = national_phone(a.value)
        elif f.widget == "input" and STREET.search(f.label) and not re.search(r"\d", a.value):
            note = f"{a.value!r} has no street and number"
            if f.required:
                a.status, a.note = "ask", note
            else:
                a.status, a.note = "blank", note
            a.value, a.source, a.kb_id = None, "none", None


def next_step(sp) -> str:
    """Save and Continue; returns '' when the page moved on, else Workday's error text."""
    before = current_step(sp.page)
    btn = _aid(sp.page, "pageFooterNextButton")
    if not _visible(btn):
        return "no Save and Continue button"
    sp.click_step(btn.first)
    for _ in range(20):
        sp.wait(700)
        if current_step(sp.page) != before:
            sp.wait(3000)                             # the new step draws its questions after the bar moves
            return ""
        err = _errors(sp.page)
        if err:
            return err
    return "the page did not move on"


# ---------------------------------------------------------------- My Experience from the resume (D85)

SECTIONS = {"work": "Work-Experience", "education": "Education", "websites": "Websites"}
PANEL = re.compile(r"^(Work Experience|Education|Websites) (\d+)$")


def load_experience(path=None) -> dict | None:
    import yaml
    from agent.paths import PROFILE_DIR
    path = path or PROFILE_DIR / "experience.yaml"
    if not path.is_file():
        return None
    return yaml.safe_load(path.read_text(encoding="utf-8")) or None


PANELS_JS = r"""
(name) => {
  const sec = document.querySelector(`[role=group][aria-labelledby="${name}-section"]`);
  if (!sec) return null;
  const val = (g, aid) => { const i = g.querySelector(`[data-automation-id="formField-${aid}"] input`); return i ? i.value.trim() : ''; };
  return [...sec.querySelectorAll(`[role=group][aria-labelledby^="${name}-"][aria-labelledby$="-panel"]`)].map(g => ({
    label: (document.getElementById(g.getAttribute('aria-labelledby')) || {}).innerText || '',
    id: name === 'Work-Experience' ? (val(g, 'jobTitle') + '|' + val(g, 'companyName'))
      : name === 'Education' ? (val(g, 'schoolName') || val(g, 'school')) : val(g, 'url')}));
}
"""


def _ident(part: str, item) -> str:
    from kb.store import normalize
    if part == "work":
        return normalize(f"{item.get('title') or ''}|{item.get('company') or ''}")
    if part == "education":
        return normalize(item.get("school") or "")
    return normalize(str(item).rstrip("/"))


def _same(part: str, a: str, b: str) -> bool:
    if not a or not b:
        return False
    if part == "work":                                # same title; company equal or cut short by the page
        ta, _, ca = a.partition("|")
        tb, _, cb = b.partition("|")
        return ta == tb and (ca == cb or ca.startswith(cb) or cb.startswith(ca))
    return a == b


def add_entries(sp, experience: dict, links: list[str]) -> dict[str, int]:
    """Make each section hold the resume's entries: what Workday saved from an earlier try is matched by
    content (title and company, school, URL) and updated in place, copies of the same entry are deleted,
    missing ones are added. Returns {"Work Experience 2": index into the resume list, ...}."""
    from kb.store import normalize
    page = sp.page
    items = {"work": experience.get("work") or [], "education": experience.get("education") or [],
             "websites": [x for x in links if x]}
    mapping: dict[str, int] = {}
    for part, name in SECTIONS.items():
        if page.evaluate(PANELS_JS, name) is None:
            continue
        wanted = [_ident(part, x) for x in items[part]]
        # copies of one entry (an earlier try that half-saved): keep the first, delete the rest
        for _ in range(6):
            panels = page.evaluate(PANELS_JS, name)
            ids = [normalize(p["id"].rstrip("/")) if part == "websites" else normalize(p["id"]) for p in panels]
            dup = next((i for i, x in enumerate(ids) if x.strip("|") and any(_same(part, x, y) for y in ids[:i])), None)
            if dup is None:
                break
            box = page.locator(f'[role=group][aria-labelledby="{name}-{dup + 1}-panel"]').first
            sp.click(box.locator("button", has_text=re.compile(r"^\s*Delete\s*$")).first)
            sp.wait(1200)
        panels = page.evaluate(PANELS_JS, name)
        ids = [normalize(p["id"].rstrip("/")) if part == "websites" else normalize(p["id"]) for p in panels]
        taken: set[int] = set()
        for pi, x in enumerate(ids):                  # saved ones, by content
            j = next((j for j, w in enumerate(wanted) if j not in taken and _same(part, x, w)), None)
            if j is not None:
                mapping[panels[pi]["label"].strip()] = j
                taken.add(j)
        rest = [j for j in range(len(wanted)) if j not in taken]
        for pi, x in enumerate(ids):                  # blank ones get the rest
            if rest and not x.strip("|") and panels[pi]["label"].strip() not in mapping:
                mapping[panels[pi]["label"].strip()] = rest.pop(0)
        sec = page.locator(f'[role=group][aria-labelledby="{name}-section"]').first
        for j in list(rest):                          # still missing: add an entry for each
            add = sec.locator("[data-automation-id=add-button]")
            if not add.count():
                break
            sp.click_step(add.last)
            sp.wait(1200)
            now = page.evaluate(PANELS_JS, name)
            if len(now) > len(panels):
                mapping[now[-1]["label"].strip()] = j
                panels = now
    return mapping


DEGREE_LEVELS = {        # how degree lists name each level ("Bachelor of Arts (B.A.)" is "Bachelors" on Capital One's)
    "bachelor": ["Bachelors", "Bachelor's Degree", "Bachelor's", "Bachelor", "Bachelor Degree"],
    "master": ["Masters", "Master's Degree", "Master's", "Master", "Master Degree"],
    "doctor": ["Doctoral", "Doctorate", "PhD", "Ph.D."],
    "associate": ["Associates", "Associate's Degree", "Associate's", "Associate"],
}


def degree_alternatives(degree: str) -> list[str]:
    """Other names for the same degree, tried in order when the list lacks the resume's wording: its short
    form first ("Master of Science (M.S.)" is "MS" on SPS Commerce's list), then the level's names."""
    short = re.search(r"\(([A-Za-z]\.?(?:[A-Za-z]\.?){1,3})\)", degree or "")
    out = [short.group(1).replace(".", ""), short.group(1)] if short else []
    m = re.match(r"\s*(bachelor|master|doctor|associate)", degree or "", re.I)
    if not m and re.match(r"\s*ph\.?\s?d", degree or "", re.I):
        out += DEGREE_LEVELS["doctor"]
    elif m:
        out += DEGREE_LEVELS[m.group(1).lower()]
    return list(dict.fromkeys(out))


def experience_answers(form, experience: dict, links: list[str], mapping: dict[str, int] | None = None) -> dict:
    """Answers for the entry fields (Work Experience 1, Education 2, Websites 1 ...), straight from
    profile/experience.yaml and the knowledge-base links; everything else on the step is planned as usual.
    `mapping` says which resume entry each panel holds (add_entries); without it, panel N gets entry N."""
    from apply.answers import Answer
    work, edu = experience.get("work") or [], experience.get("education") or []
    urls = [x for x in links if x]
    out = {}
    for f in form.fields:
        m = PANEL.match(f.section or "")
        if not m:
            continue
        part = m.group(1)
        if mapping is not None:
            if f.section not in mapping:
                continue                              # not one of ours: the usual plan
            i = mapping[f.section]
        else:
            i = int(m.group(2)) - 1
        name = f.key.split("--")[-1]
        val = None
        if part == "Work Experience" and i < len(work):
            w = work[i]
            val = {"jobTitle": w.get("title"), "companyName": w.get("company"), "location": w.get("location"),
                   "startDate": w.get("from"), "endDate": None if w.get("current") else w.get("to"),
                   "roleDescription": w.get("description"),
                   "currentlyWorkHere": f.label if w.get("current") else None}.get(name)
        elif part == "Education" and i < len(edu):
            e = edu[i]
            val = {"schoolName": e.get("school"), "school": e.get("school"), "degree": e.get("degree"),
                   "fieldOfStudy": e.get("field"), "gradeAverage": e.get("gpa"),
                   "firstYearAttended": e.get("from"), "lastYearAttended": e.get("to")}.get(name)
        elif part == "Websites" and i < len(urls):
            val = urls[i] if name == "url" else None
        else:
            continue                                  # an entry beyond the resume's: leave it to the usual plan
        a = Answer(key=f.key, label=f.label, kind=f.kind)
        if val:
            a.value, a.source, a.note = str(val), "rule", "from the resume (profile/experience.yaml)"
            if part == "Education" and name == "fieldOfStudy":
                a.alternatives = [str(x) for x in (e.get("field_if_missing") or [])]
            if part == "Education" and name == "degree":
                a.alternatives = degree_alternatives(str(val))
        else:
            a.status, a.note = "blank", "not on the resume"
        out[f.key] = a
    return out


def dedupe_files(sp) -> None:
    """The same file uploaded twice (an earlier try saved it): delete the extra copies."""
    for _ in range(6):
        names = sp.page.evaluate("() => [...document.querySelectorAll('[data-automation-id=file-upload-item-name]')].map(e => e.innerText.trim())")
        dup = next((i for i, n in enumerate(names) if n in names[:i]), None)
        if dup is None:
            return
        sp.click(sp.page.locator("[data-automation-id=file-upload-item]").nth(dup).locator("[data-automation-id=delete-file]").first)
        sp.wait(1500)


def untick_preferred_name(sp) -> None:
    """"I have a preferred name": the legal name is the name; a box ticked on an earlier try is taken back."""
    box = sp.page.locator('[data-automation-id="formField-preferredCheck"] input[type=checkbox]')
    for _ in range(2):                               # a real click: Workday's styled box ignores a quiet uncheck
        if not (box.count() and box.first.is_checked()):
            return
        box.first.click(force=True)
        sp.wait(800)


# An online test the company requires before Review: the agent never takes it; the user does, then
# lets the agent go on (D86).
ASSESSMENT_STEP = re.compile(r"assessment", re.I)
ASSESSMENT_REASON = "this application has an online assessment (test) you need to take yourself on the Workday site"


ACCOUNT_STEP = re.compile(r"create account|sign in", re.I)


def leave_account_step(sp, url: str, wait_s: int = 30) -> str:
    """Signed in, yet the bar still shows Create Account/Sign In with only a loading bar (Capital One,
    2026-12-26, signing in to an account made earlier): wait for Workday to move on; if it does not, open the
    job again, which leads to the application through Apply / Continue Application. Returns the step then."""
    for _ in range(2):
        for _ in range(wait_s):
            step = current_step(sp.page)
            if not ACCOUNT_STEP.search(step) or on_account_step(sp.page):
                return step
            sp.wait(1000)
        start(sp, url)
        sp.wait(3000)
    return current_step(sp.page)


LOADED_JS = """() => [...document.querySelectorAll('[data-automation-id^="formField-"], [data-automation-id=pageFooterNextButton]')]
  .some(e => e.offsetWidth || e.offsetHeight) && ![...document.querySelectorAll('[data-automation-id*=oading], [aria-busy=true]')]
  .some(e => (e.offsetWidth || e.offsetHeight) && !e.closest('[data-automation-id^="formField-"]'))"""


def wait_for_questions(sp, wait_s: int = 20) -> None:
    """A step can show its title and a spinner for seconds before its questions (Trafigura, 2026-12-26: read
    while loading, nothing was filled and Next brought back four "required" errors). Wait, then read."""
    for _ in range(wait_s * 2):
        try:
            if sp.page.evaluate(LOADED_JS) and sp.page.locator('[data-automation-id^="formField-"]').count():
                sp.wait(500)                          # the rest of the step settles
                return
        except Exception:
            pass
        sp.wait(500)


def run_steps(sp, url: str, plan_for, fill, shot_prefix: str = "workday", max_steps: int = 9,
              experience: dict | None = None, links: list[str] | None = None):
    """Read, plan and fill each step, then Save and Continue, until the Review step (never submits).
    `plan_for(form) -> Plan`, `fill(form, plan, shot) -> (form, plan, report)`. Stops early when a step
    still has questions for the user or Workday refuses to move on.
    Returns (fields, answers, reports, reached_review, stop_reason)."""
    from apply.answers import Plan
    from apply.form import Form
    fields, answers, reports = [], [], []
    for n in range(max_steps):
        step = current_step(sp.page)
        if ACCOUNT_STEP.search(step) and not on_account_step(sp.page):
            step = leave_account_step(sp, url)
        if STOP_STEPS.match(step):
            sp.screenshot("workday-review")
            return fields, answers, reports, True, None
        if ASSESSMENT_STEP.search(step) and _visible(sp.page.get_by_role("button", name=ASSESSMENT_STEP)):
            sp.screenshot("workday-assessment")      # a test only the user may take (D86)
            return fields, answers, reports, False, ASSESSMENT_REASON
        wait_for_questions(sp)
        if step == "My Information":
            untick_preferred_name(sp)
        mapping = None
        if experience and step == "My Experience":
            dedupe_files(sp)
            mapping = add_entries(sp, experience, links or [])
        form = read_step(sp, url)
        for f in form.fields:                         # steps reuse names (phone on two steps): key by step
            f.key = f"{step}::{f.key}"
            f.section = f.section if f.section and f.section != step else step
        given = experience_answers(form, experience, links or [], mapping) if experience and mapping is not None else {}
        rest = Form(ats=form.ats, url=form.url, fields=[f for f in form.fields if f.key not in given])
        planned = {a.key: a for a in plan_for(rest).answers} if rest.fields else {}
        plan = Plan(answers=[given.get(f.key) or planned[f.key] for f in form.fields if f.key in given or f.key in planned])
        tidy_answers(form, plan)
        shot = f"{shot_prefix}-{n + 1}-{re.sub(r'[^A-Za-z]+', '-', step)}"
        if experience and mapping is not None:        # entry fields the page shows again after a change keep the resume's answers
            form, plan, rep = fill(form, plan, shot, lambda nf, m=mapping: experience_answers(nf, experience, links or [], m))
        else:
            form, plan, rep = fill(form, plan, shot)
        fields += form.fields
        answers += plan.answers
        reports.append(rep)
        waiting = [a.label for a in plan.answers if a.status == "ask"]
        if waiting or rep.missing_required:
            return fields, answers, reports, False, None    # the user answers first; next time it picks up here
        err = next_step(sp)
        if err:
            return fields, answers, reports, False, f"Workday did not accept the {step} step: {err}"
    return fields, answers, reports, False, "too many Workday steps"
