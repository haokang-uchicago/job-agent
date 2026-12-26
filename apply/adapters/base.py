"""What every hiring-system adapter does (DESIGN §7.2). Phase 4 step ②: open the form and read it.

    form_url(job_url)        the address of the application form itself
    open(spage, job_url)     go there, wait for the form, keep the system's own data about it
    read(spage, data)        the form as apply.form.Form: the page scan plus that data

Filling, uploading and recognising the success page come in step ④. No adapter can submit:
the guarded browser (apply/browser.py) stops every submission; only apply/submit.py may.
"""
from __future__ import annotations

import html as _html
import re

from apply.form import Field, Form, scan, to_field


class FormNotFound(Exception):
    """The page has no application form we can read (closed job, login wall, unknown layout)."""


class HumanCheck(FormNotFound):
    """The site put a human check (a captcha such as Cloudflare's) in front of the page. The job may well be
    open, so this is never read as closed; the agent never tries to get past it."""


class SiteBusy(FormNotFound):
    """The site refused our requests for now (a rate limit such as HTTP 429). Workday then draws its
    "page doesn't exist" message even for open jobs, so this is never read as closed (D88)."""


HUMAN_CHECK = re.compile(r"verify you are human|security check|checking your browser|are you a robot|"
                         r"confirm you are (a )?human|press (and|&) hold", re.I)


def human_check(page) -> bool:
    """True when the page shows a human check instead of its content."""
    try:
        if page.locator('iframe[src*="challenges.cloudflare.com"], iframe[src*="recaptcha"], iframe[src*="hcaptcha"]').count():
            body = page.inner_text("body", timeout=2000)
            if len(body) < 2000:                     # a challenge page, not a form with a captcha at the bottom
                return True
        return bool(HUMAN_CHECK.search(page.inner_text("body", timeout=2000)[:3000]))
    except Exception:
        return False


def strip_html(s: str | None, limit: int = 600) -> str:
    t = re.sub(r"<[^>]+>", " ", s or "")
    return re.sub(r"\s+", " ", _html.unescape(t)).strip()[:limit]


class Adapter:
    name = ""
    entry: str | None = None          # CSS of one question's container on the page, if the system has one
    title: str | None = None          # CSS of the question text inside it
    ready: str = "form"               # CSS that is there once the form has rendered

    def form_url(self, job_url: str) -> str:
        raise NotImplementedError

    def open(self, spage, job_url: str, timeout: int = 30000, company: str | None = None):
        """Go to the form; returns the system's own data about it (or None)."""
        spage.goto(self.form_url(job_url))
        self.wait(spage, timeout)
        return None

    def wait(self, spage, timeout: int = 30000) -> None:
        """Wait for the form. A form already on the page can still miss the "shown" check (seen on
        Palantir's Lever pages: the stop screenshot shows the whole form), so: front the window, accept
        a form that is on the page, and reload once before giving up. The reason is kept in the message."""
        page = spage.page
        try:
            page.bring_to_front()                    # a window in the background may not render
        except Exception:
            pass
        err = None
        for attempt in range(2):
            if attempt:
                try:
                    page.reload(wait_until="domcontentloaded", timeout=timeout)
                except Exception as e:
                    err = e
                    break
            try:
                page.wait_for_selector(self.ready, timeout=timeout)
                err = None
                break
            except Exception as e:                   # Playwright TimeoutError, or the page changed under us
                err = e
            try:
                page.wait_for_selector(self.ready, state="attached", timeout=3000)
                err = None
                break
            except Exception:
                pass
        if err is not None:
            if human_check(page):
                raise HumanCheck(f"the site showed a human check (captcha) on {page.url}") from err
            first = (str(err).strip().splitlines() or [""])[0][:160]
            raise FormNotFound(f"no application form on {page.url} ({type(err).__name__}: {first})") from err
        try:                                         # the page's script takes over the form after it shows:
            spage.page.wait_for_load_state("networkidle", timeout=15000)   # typing before that is wiped out
        except Exception:
            pass
        spage.wait(500)

    def read(self, spage, data=None) -> Form:
        controls, captcha = scan(spage.page, self.entry, self.title)
        fields, notes = self.merge(controls, data)
        return Form(ats=self.name, url=spage.page.url, fields=dedupe(fields), captcha=captcha, notes=notes)

    def merge(self, controls: list[dict], data) -> tuple[list[Field], list[str]]:
        return [to_field(c) for c in controls], []


def dedupe(fields: list[Field]) -> list[Field]:
    """Keys must be unique within a form; a repeated key gets #2, #3 ..."""
    seen: dict[str, int] = {}
    out = []
    for f in fields:
        n = seen.get(f.key, 0) + 1
        seen[f.key] = n
        out.append(f if n == 1 else f.model_copy(update={"key": f"{f.key}#{n}"}))
    return out
