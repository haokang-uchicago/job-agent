"""The unified job record every source produces."""
from __future__ import annotations

from dataclasses import dataclass, field

from collect.urls import ats_of, job_id, normalize_url


@dataclass
class Job:
    source: str                 # e.g. simplify_intern, greenhouse, workday, manual
    company: str
    title: str
    url: str                    # canonical (normalize_url applied in __post_init__)
    job_type: str               # intern | new_grad
    direction: str              # short name from directions.yaml
    locations: list[str] = field(default_factory=list)
    posted_at: str | None = None            # ISO 8601
    sponsorship_flag: str = "none_stated"   # offers | none_stated | explicitly_no | citizenship_required

    def __post_init__(self) -> None:
        self.url = normalize_url(self.url)
        self.company = self.company.strip()
        self.title = " ".join(self.title.split())

    @property
    def id(self) -> str:
        return job_id(self.url)

    @property
    def ats(self) -> str:
        return ats_of(self.url)

    @property
    def location(self) -> str:
        return "; ".join(self.locations)
