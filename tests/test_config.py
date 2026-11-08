import re
import shutil
from pathlib import Path

import pytest
import yaml

from agent.config import ConfigError, load_config
from agent.paths import CONFIG_DIR


@pytest.fixture
def cfg_dir(tmp_path: Path) -> Path:
    """A writable copy of the real config/ so tests can break one file at a time."""
    d = tmp_path / "config"
    shutil.copytree(CONFIG_DIR, d)
    return d


def _edit(cfg_dir: Path, name: str, fn) -> None:
    p = cfg_dir / f"{name}.yaml"
    data = yaml.safe_load(p.read_text(encoding="utf-8"))
    fn(data)
    p.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")


# ---------- the real config files ----------

def test_real_config_loads():
    cfg = load_config()
    assert [d.short for d in cfg.directions.enabled()] == ["AI_E", "DS", "DE", "PM", "DA"]  # ML is off
    b = cfg.sources.company_boards
    assert (len(b.greenhouse), len(b.lever), len(b.ashby), len(b.unresolved)) == (76, 7, 38, 108)
    assert len(cfg.sources.github_lists) == 3


def test_direction_display_label():
    cfg = load_config()
    assert cfg.directions.get("AI_E").display == "AI E"
    assert cfg.directions.get("DE").display == "DE"


def test_direction_patterns_match_expected_titles():
    d = load_config().directions
    rx = lambda s: re.compile("|".join(d.get(s).title_include), re.I)  # noqa: E731
    assert rx("DE").search("Data Engineering Intern")
    assert rx("DA").search("Business Intelligence Intern")
    assert not rx("DA").search("Bibliography assistant")   # \bbi\b is a word boundary, not a substring


def test_models_for_task():
    m = load_config().models
    assert m.for_task("cover_letter") == ("deepseek-flash", True)
    assert m.for_task("email_classify") == ("deepseek-flash", False)
    assert m.for_task("unknown_task") == ("deepseek-flash", False)


def test_exclusion_regexes():
    ex = load_config().preferences.exclude
    assert re.search(ex.seniority_regex, "Senior Data Engineer", re.I)
    assert not re.search(ex.seniority_regex, "Product Manager Intern", re.I)
    assert re.search(ex.phd_only_regex, "PhD Research Intern", re.I)


# ---------- invalid config is rejected with the file name ----------

def test_missing_file(cfg_dir):
    (cfg_dir / "models.yaml").unlink()
    with pytest.raises(ConfigError, match="models.yaml"):
        load_config(cfg_dir)


def test_unknown_key_rejected(cfg_dir):
    _edit(cfg_dir, "preferences", lambda d: d.update(typo_key=1))
    with pytest.raises(ConfigError, match="preferences.yaml"):
        load_config(cfg_dir)


def test_bad_regex_rejected(cfg_dir):
    _edit(cfg_dir, "directions", lambda d: d["directions"][0]["title_include"].append("data (engineer"))
    with pytest.raises(ConfigError, match="invalid regex"):
        load_config(cfg_dir)


def test_match_order_must_cover_all_directions(cfg_dir):
    _edit(cfg_dir, "directions", lambda d: d["match_order"].remove("DA"))
    with pytest.raises(ConfigError, match="match_order"):
        load_config(cfg_dir)


def test_duplicate_slug_rejected(cfg_dir):
    _edit(cfg_dir, "sources", lambda d: d["company_boards"]["lever"].append("stripe"))
    with pytest.raises(ConfigError, match="stripe"):
        load_config(cfg_dir)


@pytest.mark.parametrize("field,value", [("collect", ["7:00"]), ("collect", ["25:00"]), ("timezone", "Mars/Base")])
def test_bad_schedule_rejected(cfg_dir, field, value):
    _edit(cfg_dir, "schedule", lambda d: d.update({field: value}))
    with pytest.raises(ConfigError, match="schedule.yaml"):
        load_config(cfg_dir)
