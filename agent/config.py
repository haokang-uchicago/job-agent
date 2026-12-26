"""Load and validate the YAML files in config/.

Every file is parsed into a pydantic model so that typos and bad values fail loudly at startup
instead of silently changing what the agent collects or applies to.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from agent.paths import CONFIG_DIR


class ConfigError(Exception):
    """Raised when a config file is missing or invalid."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _check_regexes(patterns: list[str]) -> list[str]:
    for p in patterns:
        try:
            re.compile(p, re.I)
        except re.error as e:
            raise ValueError(f"invalid regex {p!r}: {e}") from e
    return patterns


# ---------- directions.yaml ----------

class Direction(_Strict):
    short: str
    name: str
    label: str | None = None          # display label; defaults to `short`
    enabled: bool
    base_score: float = Field(ge=0, le=100)
    title_include: list[str] = Field(min_length=1)   # regex fragments, matched case-insensitively
    title_exclude: list[str] = []
    title_core: list[str] = []        # optional: titles without one of these score lower (broad directions like DA)
    search_queries: list[str] = []
    key_skills: list[str] = []
    resume: str | None = None

    @field_validator("title_include", "title_exclude", "title_core")
    @classmethod
    def _rx(cls, v: list[str]) -> list[str]:
        return _check_regexes(v)

    @property
    def display(self) -> str:
        return self.label or self.short


class DirectionsConfig(_Strict):
    match_order: list[str]
    directions: list[Direction]

    @model_validator(mode="after")
    def _consistent(self) -> DirectionsConfig:
        shorts = [d.short for d in self.directions]
        if len(shorts) != len(set(shorts)):
            raise ValueError(f"duplicate direction short names: {shorts}")
        if sorted(self.match_order) != sorted(shorts):
            raise ValueError(f"match_order {self.match_order} must list every direction exactly once: {shorts}")
        return self

    def enabled(self) -> list[Direction]:
        """Enabled directions in match order (first match wins when classifying a title)."""
        by_short = {d.short: d for d in self.directions}
        return [by_short[s] for s in self.match_order if by_short[s].enabled]

    def get(self, short: str) -> Direction:
        for d in self.directions:
            if d.short == short:
                return d
        raise KeyError(short)


# ---------- preferences.yaml ----------

class InternPrefs(_Strict):
    enabled: bool
    terms: list[str]
    title_keywords: list[str] = ["intern", "internship"]

    @field_validator("title_keywords")
    @classmethod
    def _rx(cls, v: list[str]) -> list[str]:
        return _check_regexes(v)


class NewGradPrefs(_Strict):
    enabled: bool
    max_posting_age_days: int = Field(gt=0)
    title_keywords: list[str] = ["new grad"]

    @field_validator("title_keywords")
    @classmethod
    def _rx(cls, v: list[str]) -> list[str]:
        return _check_regexes(v)


class JobTypes(_Strict):
    intern: InternPrefs
    new_grad: NewGradPrefs


class LocationTiers(_Strict):
    """Location score (0-100); a job with several locations takes its best tier."""
    preferred: float = Field(default=100, ge=0, le=100)   # a preferred city or its metro area
    remote: float = Field(default=75, ge=0, le=100)       # remote within the US
    other: float = Field(default=50, ge=0, le=100)        # any other US location, or none listed


class LocationPrefs(_Strict):
    country: str
    preferred_cities: list[str] = []
    remote_ok: bool = True
    tiers: LocationTiers = LocationTiers()


class WorkAuth(_Strict):
    status: str
    needs_sponsorship: bool
    skip_explicit_no_sponsorship: bool   # D8 / D24: full-time only


class ExcludePrefs(_Strict):
    seniority_regex: str
    phd_only_regex: str
    annotation_regex: str
    field_regex: str | None = None      # titles outside the target fields
    staffing_agencies: list[str] = []

    @field_validator("seniority_regex", "phd_only_regex", "annotation_regex", "field_regex")
    @classmethod
    def _rx(cls, v: str | None) -> str | None:
        if v:
            _check_regexes([v])
        return v


class NetworkingPrefs(_Strict):
    schools: list[str] = []
    program: str | None = None


class ApplicationPrefs(_Strict):
    attach_optional_cover_letter: bool = True          # decided 2026-11-09 (DESIGN section 12)
    follow_up_after_days: int | None = None            # pending (DESIGN section 12)
    auto_prepare_min_score: float | None = Field(default=None, ge=0, le=100)   # D56: none = every eligible new job
    daily_prepare_limit: int | None = Field(default=None, gt=0)               # D56: none = no daily limit; else the best N a day
    auto_prepare_directions: list[str] | None = None   # D63: none = every direction; else only these (e.g. [AI_E])
    auto_prepare_old_jobs: bool = False                # D63: also jobs from before the baseline (D4 is new jobs only)
    fill_visible: bool = True                          # D52: a window you can watch; false = in the background
    auto_submit_ats: list[str] | None = None           # D71: approved ones the agent submits by itself; none = every system
    cover_letter_needs_look: bool = True               # §7.2 step 7: a written cover letter makes the review "look"


class ScoreWeights(_Strict):
    """Relative weights of the score components (any scale; the total is a weighted mean)."""
    fit: float = Field(ge=0)
    sponsorship: float = Field(ge=0)
    network: float = Field(ge=0)        # counts only once contacts are imported (phase 8)
    location: float = Field(ge=0)
    pay: float = Field(ge=0)
    freshness: float = Field(ge=0)


class ScoringPrefs(_Strict):
    weights: ScoreWeights


class PreferencesConfig(_Strict):
    job_types: JobTypes
    location: LocationPrefs
    work_authorization: WorkAuth
    exclude: ExcludePrefs
    networking: NetworkingPrefs
    application: ApplicationPrefs
    scoring: ScoringPrefs


# ---------- sources.yaml ----------

class GithubList(_Strict):
    name: str
    repo: str
    job_type: Literal["intern", "new_grad"]

    @field_validator("repo")
    @classmethod
    def _repo(cls, v: str) -> str:
        if not re.fullmatch(r"[\w.-]+/[\w.-]+", v):
            raise ValueError(f"repo must look like owner/name, got {v!r}")
        return v


class CompanyBoards(_Strict):
    greenhouse: list[str] = []
    lever: list[str] = []
    ashby: list[str] = []
    unresolved: list[str] = []      # retried weekly on all three systems

    @model_validator(mode="after")
    def _no_dupes(self) -> CompanyBoards:
        seen: dict[str, str] = {}
        for system in ("greenhouse", "lever", "ashby", "unresolved"):
            for slug in getattr(self, system):
                if slug in seen:
                    raise ValueError(f"slug {slug!r} listed under both {seen[slug]} and {system}")
                seen[slug] = system
        return self


class WorkdaySite(_Strict):
    tenant: str
    host: str
    site: str


class WorkdayConfig(_Strict):
    discover_from_github_lists: bool = True
    extra_sites: list[WorkdaySite] = []
    queries_from_directions: bool = True
    max_requests_per_minute: int = Field(gt=0, le=120)   # per site (D29)
    max_requests_per_minute_per_server: int = Field(default=20, gt=0, le=120)   # per Workday server: wd1, wd5 ... (D88)
    max_parallel_servers: int = Field(default=4, gt=0, le=16)                   # servers searched at once (D88)


class SourcesConfig(_Strict):
    close_after_missed_runs: int = Field(default=3, ge=1)   # D31
    github_lists: list[GithubList]
    company_boards: CompanyBoards
    workday: WorkdayConfig


# ---------- models.yaml ----------

class ModelChoice(_Strict):
    model: str | None = None
    thinking: bool | None = None


class ModelsConfig(_Strict):
    provider: str
    base_url: str
    default: ModelChoice
    tasks: dict[str, ModelChoice] = {}

    @model_validator(mode="after")
    def _default_complete(self) -> ModelsConfig:
        if self.default.model is None or self.default.thinking is None:
            raise ValueError("default must set both model and thinking")
        return self

    def for_task(self, task: str) -> tuple[str, bool]:
        """Return (model, thinking) for a task, falling back to the default."""
        t = self.tasks.get(task, ModelChoice())
        return (t.model or self.default.model, self.default.thinking if t.thinking is None else t.thinking)


# ---------- schedule.yaml ----------

_HHMM = re.compile(r"([01]\d|2[0-3]):[0-5]\d")


def _check_times(v: list[str]) -> list[str]:
    for t in v:
        if not _HHMM.fullmatch(t):
            raise ValueError(f"time must be HH:MM (24h), got {t!r}")
    return v


class ScheduleConfig(_Strict):
    timezone: str
    collect: list[str] = Field(min_length=1)
    email_check: list[str] = []
    daily_summary: str
    contacts_reminder_days: int = Field(gt=0)
    catch_up_on_start: bool = True

    @field_validator("timezone")
    @classmethod
    def _tz(cls, v: str) -> str:
        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, ValueError) as e:
            raise ValueError(f"unknown timezone {v!r}") from e
        return v

    @field_validator("collect", "email_check")
    @classmethod
    def _times(cls, v: list[str]) -> list[str]:
        return _check_times(v)

    @field_validator("daily_summary")
    @classmethod
    def _summary(cls, v: str) -> str:
        _check_times([v])
        return v


# ---------- all together ----------

class AppConfig(BaseModel):
    directions: DirectionsConfig
    preferences: PreferencesConfig
    sources: SourcesConfig
    models: ModelsConfig
    schedule: ScheduleConfig


_FILES = {
    "directions": DirectionsConfig,
    "preferences": PreferencesConfig,
    "sources": SourcesConfig,
    "models": ModelsConfig,
    "schedule": ScheduleConfig,
}


def _read_yaml(path: Path) -> dict:
    if not path.exists():
        raise ConfigError(f"missing config file: {path}")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        raise ConfigError(f"{path.name}: not valid YAML: {e}") from e
    if not isinstance(data, dict):
        raise ConfigError(f"{path.name}: top level must be a mapping")
    return data


def load_config(config_dir: Path = CONFIG_DIR) -> AppConfig:
    """Load all config files; raise ConfigError naming the file and field on any problem."""
    parts = {}
    for name, model in _FILES.items():
        path = config_dir / f"{name}.yaml"
        try:
            parts[name] = model.model_validate(_read_yaml(path))
        except ConfigError:
            raise
        except ValueError as e:   # pydantic.ValidationError is a ValueError
            raise ConfigError(f"{path.name}: {e}") from e
    return AppConfig(**parts)
