"""The agent's own browser for filling application forms (DESIGN §7.2, D17, D52).

- Uses the Chrome already installed on the computer (Playwright channel "chrome"); nothing is
  downloaded. Its own profile lives in data/browser-profile/, separate from the user's Chrome.
- Visible by default (D52): a window the user can watch, with a banner asking not to click it.
  Background (headless) when the user chooses so.
- It can never submit a form (CLAUDE.md hard rule 1). Four locks, all on by default:
  1. in every page, a script cancels every form submission (submit events, form.submit(),
     form.requestSubmit()) unless window.__agentSubmitAllowed is true; only apply/submit.py
     (phase 5, after its five checks) will ever set it;
  2. `SafePage.click` refuses to click anything that looks like a submit control;
  3. `SafePage.press` refuses Enter outside comboboxes (Enter in a text field submits forms);
  4. outgoing POST / PUT requests that look like an application submission (Greenhouse job_app,
     Lever /apply, Ashby's submit action, anything with "submit" / "applications" in it) are
     aborted. Some sites submit with a background request and no <form>, which lock 1 cannot see.
- Navigation only to the job's own URL and known hiring-system domains (DESIGN §9.2).
- Never `time.sleep()` while a page is open: every request passes through lock 4 in this
  thread, so a sleeping thread stalls the page ("Loading..." forever). Use `SafePage.wait()`.
"""
from __future__ import annotations

import re
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Iterator
from urllib.parse import urlparse

from agent.paths import DATA_DIR

PROFILE_DIR = DATA_DIR / "browser-profile"
ATS_DOMAINS = ("greenhouse.io", "lever.co", "ashbyhq.com", "myworkdayjobs.com", "myworkdaysite.com", "workday.com", "myworkday.com",
               "smartrecruiters.com", "icims.com", "jobvite.com", "applytojob.com")
SUBMIT_REQUEST = re.compile(r"submit|/applications?\b|/apply\b|job_app|applyto|ApiSubmit", re.I)
# GraphQL (Ashby): one URL for everything, so judge by the operation name; reading the job or the
# organisation is fine, anything that submits or creates an application is not.
GRAPHQL_OP = re.compile(r"[?&]op=([A-Za-z0-9_]+)|\"operationName\"\s*:\s*\"([A-Za-z0-9_]+)\"")
SUBMIT_OP = re.compile(r"submit|apply|createApplication|sendApplication", re.I)
SUBMIT_WORDS = re.compile(r"\b(submit|send application|apply now|complete application|finish|confirm application)\b", re.I)

GUARD_JS = r"""
(() => {
  if (window.__agentGuard) return;
  window.__agentGuard = true;
  window.__agentSubmitAllowed = false;
  window.__agentBlockedSubmits = 0;
  window.__agentBlockedLog = [];                    // which form, to where: a page's own widgets submit too
  const note = (f, how) => { window.__agentBlockedSubmits += 1;
    try { window.__agentBlockedLog.push(how + ' ' + (f.getAttribute('action') || f.action || '') + (f.id ? ' #' + f.id : '')); } catch (e) {} };
  const block = (e) => {
    if (window.__agentSubmitAllowed) return;
    e.preventDefault(); e.stopImmediatePropagation();
    note(e.target, 'submit');
  };
  window.addEventListener('submit', block, true);
  const ps = HTMLFormElement.prototype;
  const origSubmit = ps.submit, origRequest = ps.requestSubmit;
  ps.submit = function () { if (window.__agentSubmitAllowed) return origSubmit.call(this); note(this, 'form.submit()'); };
  ps.requestSubmit = function (s) { if (window.__agentSubmitAllowed) return origRequest.call(this, s); note(this, 'requestSubmit()'); };
})();
"""

BANNER_JS = r"""
(() => {
  const add = () => {
    if (document.getElementById('__agentBanner') || !document.body) return;
    const b = document.createElement('div');
    b.id = '__agentBanner';
    b.textContent = 'job-agent 正在填写，请不要点这个窗口 · job-agent is filling this form, please do not click here';
    b.style.cssText = 'position:fixed;top:0;left:0;right:0;z-index:2147483647;background:#0f62fe;color:#fff;'
      + 'font:13px/1.6 -apple-system,sans-serif;text-align:center;padding:4px;pointer-events:none;opacity:.92';
    document.body.appendChild(b);
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', add); else add();
})();
"""


# Workday marks every button type=submit, even "Sign In" in the header. These are its step buttons that move
# between pages or sign in; the final "Submit" on the Review page is the same footer button, so the text still
# has to pass SUBMIT_WORDS (phase 6).
# a job page for an application started earlier shows this instead of Apply
CONTINUE_APPLICATION = re.compile(r"^\s*continue application\s*$", re.I)
WORKDAY_STEP_BUTTONS = frozenset({"createAccountSubmitButton", "signInSubmitButton", "pageFooterNextButton",
                                  "pageFooterBackButton", "adventureButton", "applyManually", "utilityButtonSignIn",
                                  "signInLink", "createAccountLink", "SignInWithEmailButton", "add-button",
                                  "panel-set-delete-button"})


# The account form's own buttons: they make or open a Workday account and can never send an application, so a
# cover labelled just "Submit" on them is the account form's (lock 4 still stops any submission request).
ACCOUNT_BUTTONS = frozenset({"createAccountSubmitButton", "signInSubmitButton"})


class SubmitBlocked(Exception):
    """Something tried to submit an application outside apply/submit.py."""


# File storage the systems upload attachments to before submit (Greenhouse: S3). A file lands there;
# no application can be sent that way (D55).
FILE_STORAGE = re.compile(r"^https://[^/]*(\.s3[.-][^/]*amazonaws\.com|s3\.amazonaws\.com|storage\.googleapis\.com|\.blob\.core\.windows\.net)/", re.I)


WORKDAY_API = re.compile(r"^https://[^/]*\.(myworkdayjobs\.com|myworkdaysite\.com|myworkday\.com)/", re.I)


def looks_like_submission(url: str, body: str) -> bool:
    if FILE_STORAGE.match(url):
        return False
    if SUBMIT_REQUEST.search(url.split("?", 1)[0]):  # the address itself says submit / apply: always blocked
        return True
    if WORKDAY_API.match(url):                       # Workday saves every step as you go; the answers themselves
        return False                                 # ("user-submitted forms") must not count, only the address
    ops = [a or b for a, b in GRAPHQL_OP.findall(url + " " + body)]
    if ops:                                         # GraphQL: the operation names decide
        return any(SUBMIT_OP.search(op) for op in ops)
    return bool(SUBMIT_REQUEST.search(url) or SUBMIT_REQUEST.search(body))


class RequestGuard:
    """Lock 4: aborts submission-like requests and counts them. `allowed` stays False in phase 4."""

    def __init__(self):
        self.allowed = False
        self.blocked: list[str] = []

    def handle(self, route, request):
        body = ""
        if request.method in ("POST", "PUT", "PATCH"):
            try:
                body = (request.post_data or "")[:2000]
            except Exception:                        # binary bodies (file uploads)
                body = ""
            if not self.allowed and looks_like_submission(request.url, body):
                self.blocked.append(f"{request.method} {request.url[:200]}")
                return route.abort()
        return route.continue_()


class NavigationBlocked(Exception):
    pass


def allowed_url(url: str, job_url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    job_host = (urlparse(job_url).hostname or "").lower()
    if url.startswith(("about:", "data:")):
        return True
    return host == job_host or any(host == d or host.endswith("." + d) for d in ATS_DOMAINS)


class SafePage:
    """A Playwright page that cannot submit, navigates only where it may, and saves screenshots."""

    def __init__(self, page, job_url: str, shots_dir: Path | None = None):
        self.page, self.job_url, self.shots_dir = page, job_url, shots_dir
        self._shot = 0                                   # numbering goes on after the folder's last screenshot
        if shots_dir is not None and Path(shots_dir).is_dir():
            nums = [int(m.group(1)) for f in Path(shots_dir).glob("*.png") if (m := re.match(r"(\d+)_", f.name))]
            self._shot = max(nums, default=0)

    # ------------------------------------------------ navigation
    def goto(self, url: str, **kw):
        if not allowed_url(url, self.job_url):
            raise NavigationBlocked(f"not the job's site or a known hiring system: {url}")
        return self.page.goto(url, wait_until=kw.pop("wait_until", "domcontentloaded"), **kw)

    # ------------------------------------------------ input
    def _looks_like_submit(self, locator, timeout: float | None = None) -> bool:
        info = locator.evaluate("""el => ({tag: el.tagName, type: (el.getAttribute('type') || '').toLowerCase(),
            text: (el.innerText || el.value || el.getAttribute('aria-label') || '').trim().slice(0, 80),
            inForm: !!el.closest('form'), role: el.getAttribute('role') || ''})""", timeout=timeout)
        if info["type"] == "submit" or (info["tag"] == "BUTTON" and info["inForm"] and info["type"] in ("", "submit")
                                        and SUBMIT_WORDS.search(info["text"])):
            return True
        return bool(SUBMIT_WORDS.search(info["text"])) and info["tag"] in ("BUTTON", "INPUT", "A")

    def click(self, locator, **kw):
        if self._looks_like_submit(locator, kw.get("timeout")):
            raise SubmitBlocked("refusing to click a submit control (only apply/submit.py may submit)")
        return locator.click(**kw)

    def click_step(self, locator, **kw):
        """Workday's own step buttons (create account, sign in, Save and Continue). Anything else, or a step
        button whose text reads like submitting, is refused."""
        info = locator.evaluate("""el => ({aid: el.getAttribute('data-automation-id') || '',
            text: (el.innerText || el.value || el.getAttribute('aria-label') || '').trim().slice(0, 80)})""",
                                timeout=kw.get("timeout"))
        known = info["aid"] in WORKDAY_STEP_BUTTONS or CONTINUE_APPLICATION.match(info["text"])
        if not known or SUBMIT_WORDS.search(info["text"]):
            raise SubmitBlocked(f"not a Workday step button: {info['aid']} {info['text']!r}")
        # Some Workday buttons sit under a transparent "click_filter" div that takes the click; same rule for its label.
        cover = locator.locator("xpath=../*[@data-automation-id='click_filter']")      # a sibling, not anything nearby
        if cover.count():
            label = (cover.first.get_attribute("aria-label") or "").strip()
            account_form = info["aid"] in ACCOUNT_BUTTONS and label.lower() == "submit"   # Intermountain's sign-up
            if SUBMIT_WORDS.search(label) and not account_form:
                raise SubmitBlocked(f"Workday button cover reads like submitting: {label!r}")
            target = cover.first
        else:
            target = locator
        # Workday moves between steps through the form's own submit event, which lock 1 cancels; let only this
        # one click through and close it again at once. Lock 4 (submission requests) stays on throughout.
        self.page.evaluate("window.__agentSubmitAllowed = true")
        try:
            return target.click(**kw)
        finally:
            self.page.evaluate("window.__agentSubmitAllowed = false")

    def press(self, locator, key: str):
        if key.lower() == "enter":
            role = locator.evaluate("el => el.getAttribute('role') || el.getAttribute('aria-autocomplete') "
                                    "|| (el.getAttribute('data-uxi-widget-type') === 'selectinput' ? 'search' : '')")
            if not role:
                raise SubmitBlocked("refusing to press Enter in a field (it can submit the form)")
        return locator.press(key)

    def fill(self, locator, value: str):
        return locator.fill(value)

    def type(self, locator, text: str, delay: int = 40):
        """Key by key, for search boxes that react to typing."""
        return locator.press_sequentially(text, delay=delay)

    def wait(self, ms: int):
        self.page.wait_for_timeout(ms)

    def upload(self, locator, path: Path):
        return locator.set_input_files(str(path))

    # ------------------------------------------------ evidence
    def screenshot(self, name: str) -> Path | None:
        if self.shots_dir is None:
            return None
        self.shots_dir.mkdir(parents=True, exist_ok=True)
        self._shot += 1
        path = self.shots_dir / f"{self._shot:02d}_{re.sub(r'[^A-Za-z0-9_-]+', '-', name)}.png"
        self.page.screenshot(path=str(path), full_page=True)
        return path

    def blocked_submits(self) -> int:
        return self.page.evaluate("window.__agentBlockedSubmits || 0")

    def blocked_log(self) -> list[str]:
        return self.page.evaluate("window.__agentBlockedLog || []")


@contextmanager
def browser(visible: bool = True, profile_dir: Path = PROFILE_DIR, slow_mo: int | None = None,
            banner: bool | None = None) -> Iterator:
    """A Chrome context with the guard (and, if visible, the banner) in every page."""
    from playwright.sync_api import sync_playwright

    profile_dir.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            str(profile_dir), channel="chrome", headless=not visible,
            slow_mo=slow_mo if slow_mo is not None else (120 if visible else 0),   # visible: slow enough to watch
            viewport={"width": 1280, "height": 900}, accept_downloads=False,
            locale="en-US",                                  # forms and date pickers in English, whatever the computer's language
            args=["--disable-features=Translate", "--no-first-run", "--no-default-browser-check"])
        ctx.add_init_script(GUARD_JS)
        if visible if banner is None else banner:
            ctx.add_init_script(BANNER_JS)
        ctx.request_guard = RequestGuard()
        ctx.route("**/*", ctx.request_guard.handle)
        try:
            yield ctx
        finally:
            ctx.close()


def stamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")
