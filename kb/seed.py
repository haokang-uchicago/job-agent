"""Import reviewed answers from a YAML file into the knowledge base (DESIGN §7.2; kb/README: the
old answers.md is imported only after the user has checked it).

File format (profile/kb_seed.yaml, not in git):

    entries:
      - {q: "First name", a: "Hao", cat: fixed}
      - {q: "Will you require visa sponsorship?", a: "Yes", cat: standard, sensitive: true, confirmed: true}
      - {q: "First location preference", a: "San Francisco", cat: company, company: Stripe}
    ask:                       # questions the user has not answered yet (not imported)
      - "Desired salary"

Rules: a sensitive entry (marked, or recognised by kb.store.looks_sensitive) is only imported with
`confirmed: true`. Answers that are empty or "ASK" are never imported.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, model_validator

from kb.store import looks_sensitive, upsert


class SeedEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    q: str
    a: str
    cat: Literal["fixed", "standard", "company"]
    company: str | None = None
    sensitive: bool = False
    confirmed: bool = False

    @model_validator(mode="after")
    def _company(self) -> SeedEntry:
        if (self.cat == "company") != bool(self.company):
            raise ValueError(f"{self.q!r}: company entries need `company`, and only they may have one")
        return self

    @property
    def is_sensitive(self) -> bool:
        return self.sensitive or looks_sensitive(self.q)


class Seed(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entries: list[SeedEntry]
    ask: list[str] = []


def load_seed(path: Path) -> Seed:
    return Seed.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def import_seed(conn: sqlite3.Connection, seed: Seed, now: datetime, commit: bool = True) -> dict:
    """Returns {"imported": n, "sensitive": n, "skipped_unconfirmed": [questions], "skipped_no_answer": [questions]}."""
    out = {"imported": 0, "sensitive": 0, "skipped_unconfirmed": [], "skipped_no_answer": []}
    for e in seed.entries:
        if not e.a.strip() or e.a.strip().upper().startswith("ASK"):
            out["skipped_no_answer"].append(e.q)
            continue
        if e.is_sensitive and not e.confirmed:
            out["skipped_unconfirmed"].append(e.q)
            continue
        upsert(conn, e.cat, e.q, e.a.strip(), now, company=e.company, sensitive=e.is_sensitive)
        out["imported"] += 1
        out["sensitive"] += e.is_sensitive
    if commit:
        conn.commit()
    else:
        conn.rollback()                              # a check: report only, write nothing
    return out
