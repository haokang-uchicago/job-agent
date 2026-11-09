"""Hiring-system adapters: pick one by the job's address."""
from __future__ import annotations

from apply.adapters.ashby import Ashby
from apply.adapters.base import Adapter, FormNotFound
from apply.adapters.greenhouse import Greenhouse
from apply.adapters.lever import Lever
from collect.urls import ats_of

ADAPTERS = {"greenhouse": Greenhouse, "lever": Lever, "ashby": Ashby}


def adapter_for(url: str) -> Adapter | None:
    cls = ADAPTERS.get(ats_of(url))
    return cls() if cls else None


def read_form(spage, job_url: str, adapter: Adapter | None = None, company: str | None = None):
    """Open the job's application form in a guarded page and read it. Fills nothing."""
    a = adapter or adapter_for(job_url)
    if a is None:
        raise FormNotFound(f"no adapter for {job_url} (phase 4: Greenhouse, Lever, Ashby)")
    data = a.open(spage, job_url, company=company)
    return a.read(spage, data)


__all__ = ["ADAPTERS", "Adapter", "FormNotFound", "adapter_for", "read_form"]
