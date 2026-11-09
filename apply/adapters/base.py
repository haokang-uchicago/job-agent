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
        try:
            spage.page.wait_for_selector(self.ready, timeout=timeout)
        except Exception as e:                       # Playwright TimeoutError
            raise FormNotFound(f"no application form on {spage.page.url}") from e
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
