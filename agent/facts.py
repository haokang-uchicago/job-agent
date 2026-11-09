"""The fact sheet `profile/facts.yaml`: the only source of the user's experience, numbers and
contact details (DESIGN §7.5, D20). Cover letters, open answers and the knowledge base's fixed
answers may only use what is written here.

Every fact has a stable id (`<section item>.<fact>`, e.g. `acme.forecast`) so the fact check can
say where each sentence comes from. Sensitive answers (work authorization, sponsorship, salary,
EEO ...) are NOT here: they live in the knowledge base and are confirmed by the user (hard rule 6).

Format: profile/facts.example.yaml (tracked in git, no personal data).
"""
from __future__ import annotations

import re
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from agent.paths import PROFILE_DIR

FACTS_PATH = PROFILE_DIR / "facts.yaml"
_ID = re.compile(r"^[a-z][a-z0-9_]*$")
_YM = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Dates(_Strict):
    start: str
    end: str | None = None              # None = present
    expected: bool = False              # end date is expected (e.g. graduation)

    @field_validator("start", "end")
    @classmethod
    def _ym(cls, v):
        if v is not None and not _YM.match(v):
            raise ValueError(f"dates are YYYY-MM, got {v!r}")
        return v


class Fact(_Strict):
    id: str
    lead: str | None = None             # short label used on resumes ("Churn-Risk Modeling")
    text: str

    @field_validator("id")
    @classmethod
    def _id(cls, v):
        if not _ID.match(v):
            raise ValueError(f"ids are lower_snake_case, got {v!r}")
        return v


class Item(_Strict):
    """One school, job, project or leadership role."""
    id: str
    name: str                           # school / organisation / project name
    title: str | None = None            # degree, job title or role
    context: str | None = None          # e.g. "2-Person Team Project", "CS 307, UIUC"
    location: str | None = None
    dates: Dates
    private: bool = False               # e.g. coursework that may not be posted publicly
    gpa: str | None = None
    honors: list[str] = []
    facts: list[Fact] = []

    @field_validator("id")
    @classmethod
    def _id(cls, v):
        if not _ID.match(v):
            raise ValueError(f"ids are lower_snake_case, got {v!r}")
        return v


class Identity(_Strict):
    name: str
    preferred_name: str | None = None
    pronouns: str | None = None
    location: str
    email: str
    phone: str | None = None
    links: dict[str, str] = {}


class Facts(_Strict):
    updated: str                        # YYYY-MM-DD the user last checked the file
    identity: Identity
    education: list[Item]
    experience: list[Item] = []
    projects: list[Item] = []
    leadership: list[Item] = []
    skills: dict[str, list[str]] = {}
    languages: list[str] = []

    @model_validator(mode="after")
    def _unique_ids(self) -> Facts:
        seen: set[str] = set()
        for item in self.items():
            if item.id in seen:
                raise ValueError(f"duplicate id {item.id!r}")
            seen.add(item.id)
            fids = [f.id for f in item.facts]
            if len(fids) != len(set(fids)):
                raise ValueError(f"duplicate fact id in {item.id!r}")
        return self

    def items(self) -> list[Item]:
        return [*self.education, *self.experience, *self.projects, *self.leadership]

    def index(self) -> dict[str, str]:
        """{"acme.forecast": "Built a weekly demand forecast ..."} for every fact."""
        return {f"{i.id}.{f.id}": f.text for i in self.items() for f in i.facts}

    def numbers(self) -> set[str]:
        """Every number in what the candidate did or holds ("3,150", "0.98", "42", "15-20%" -> "15", "20" ...),
        normalised without thousands separators, for the cover letter fact check. Dates and contact
        details are left out on purpose: "2026-12" must not make "12%" look like a fact."""
        parts = [t for i in self.items() for t in (i.name, i.title, i.context, i.gpa, *i.honors, *(f.text for f in i.facts)) if t]
        parts += [x for xs in self.skills.values() for x in xs] + self.languages
        return {n.replace(",", "") for n in re.findall(r"\d[\d,]*(?:\.\d+)?", " ".join(parts))}


class FactsError(Exception):
    pass


def load_facts(path: Path = FACTS_PATH) -> Facts:
    if not path.exists():
        raise FactsError(f"missing {path}: copy profile/facts.example.yaml and fill it in")
    try:
        return Facts.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    except (yaml.YAMLError, ValueError) as e:
        raise FactsError(f"{path}: {e}") from e
