import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest

from agent.config import load_config
from collect.filters import JobTypeRules
from collect.sources import boards

FIX = Path(__file__).parent / "fixtures" / "boards"
NOW = datetime.fromtimestamp(1794100000, ZoneInfo("America/Chicago"))   # 2026-11-07


@pytest.fixture(scope="module")
def cfg():
    return load_config()


@pytest.mark.parametrize("title,expected", [
    ("Data Engineer Intern", ("intern", None)),
    ("Data Engineer Intern, Summer 2027", ("intern", None)),
    ("Data Analyst Intern (Fall 2026)", (None, "drop_term")),
    ("Data Science Intern - Summer 2026", (None, "drop_term")),
    ("Data Science Co-op", ("intern", None)),
    ("Data Scientist, New Grad", ("new_grad", None)),
    ("Associate Product Manager", ("new_grad", None)),
    ("Data Engineer I", ("new_grad", None)),
    ("Data Analyst, Class of 2027", ("new_grad", None)),
    ("Data Scientist", (None, "drop_not_entry_level")),
    ("2027 Operations Summer Analyst Program", ("intern", None)),
    ("Internal Tools Data Engineer", (None, "drop_not_entry_level")),   # "internal" is not "intern"
])
def test_job_type_from_title(cfg, title, expected):
    assert JobTypeRules.from_config(cfg).job_type(title) == expected


def _client(routes: dict[str, str | None]):
    """routes: URL substring -> fixture file name (None = 404)."""
    def handler(req: httpx.Request) -> httpx.Response:
        for key, fname in routes.items():
            if key in str(req.url):
                return httpx.Response(404) if fname is None else httpx.Response(200, content=(FIX / fname).read_bytes())
        return httpx.Response(404)
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_parse_each_system():
    gh = boards._parse("greenhouse", "acme", json.loads((FIX / "greenhouse_acme.json").read_text()))
    lv = boards._parse("lever", "beta", json.loads((FIX / "lever_beta.json").read_text()))
    ab = boards._parse("ashby", "gamma", json.loads((FIX / "ashby_gamma.json").read_text()))
    assert len(gh) == 6 and gh[0].company == "Acme Corp" and gh[0].locations == ["Chicago, IL"]
    assert lv[0].locations == ["San Francisco, CA", "New York, NY"] and lv[0].company is None
    assert len(ab) == 2                                     # unlisted posting skipped
    assert ab[1].locations == ["Toronto", "Remote (US)"]


def test_fetch_board_missing_returns_none():
    client = _client({})
    assert boards.fetch_board(client, "greenhouse", "nope") is None


def _small_cfg(cfg, gh=("acme",), lever=("beta",), ashby=("gamma",), unresolved=()):
    cb = cfg.sources.company_boards.model_copy(update={"greenhouse": list(gh), "lever": list(lever),
                                                       "ashby": list(ashby), "unresolved": list(unresolved)})
    return cfg.model_copy(update={"sources": cfg.sources.model_copy(update={"company_boards": cb})})


def test_collect_filters_and_names(cfg):
    client = _client({"boards/acme/": "greenhouse_acme.json", "postings/beta": "lever_beta.json",
                      "job-board/gamma": "ashby_gamma.json"})
    names = {("lever", "beta"): "Beta Labs"}
    jobs, rep = boards.collect(_small_cfg(cfg), client, NOW, names, include_unresolved=False)
    got = {(j.company, j.title) for j in jobs}
    assert got == {
        ("Acme Corp", "Data Engineer Intern, Summer 2027"),
        ("Beta Labs", "AI Engineer Intern"),          # name from the lists, not the slug
        ("Gamma", "Product Manager Intern"),           # no name known: slug title-cased
        ("Gamma", "Data Analyst Intern"),              # one US location is enough
    }
    assert rep["drop_term"] == 1                       # Fall 2026
    assert rep["drop_not_entry_level"] == 2            # Data Scientist, Account Executive
    assert rep["drop_non_us"] == 1                     # Berlin new grad
    assert rep["drop_too_old"] == 1                    # APM posted in January (> 120 days)
    assert rep["drop_no_direction"] == 1               # ML Engineer new grad: ML is off
    assert rep["boards_answered"] == 3 and rep["boards_no_answer"] == []
    acme = next(j for j in jobs if j.company == "Acme Corp")
    assert acme.source == "greenhouse" and acme.url == "https://boards.greenhouse.io/acme/jobs/101"
    assert acme.posted_at.startswith("2026-11-01")


def test_unresolved_tried_on_all_systems_only_when_due(cfg):
    client = _client({"postings/mystery": "lever_beta.json"})
    small = _small_cfg(cfg, gh=(), lever=(), ashby=(), unresolved=("mystery",))
    jobs, rep = boards.collect(small, client, NOW, {}, include_unresolved=True)
    assert rep["unresolved_found"] == ["lever:mystery"] and len(jobs) == 1
    jobs, rep = boards.collect(small, client, NOW, {}, include_unresolved=False)
    assert jobs == [] and rep["unresolved_found"] == []


def test_configured_board_down_is_reported(cfg):
    jobs, rep = boards.collect(_small_cfg(cfg, lever=(), ashby=()), _client({}), NOW, {}, include_unresolved=False)
    assert jobs == [] and rep["boards_no_answer"] == ["greenhouse:acme"]
