import pytest

from agent.config import load_config
from collect.filters import TitleRules, is_us


@pytest.fixture(scope="module")
def rules() -> TitleRules:
    return TitleRules.from_config(load_config())


@pytest.mark.parametrize("title,direction", [
    ("Data Scientist Intern", "DS"),          # fragments match from a word start: "data scien" -> "scientist"
    ("Statistician Intern", "DS"),
    ("Data Engineering Intern", "DE"),
    ("Analytics Engineer, New Grad", "DE"),   # DE before DA in match_order
    ("AI Engineer Intern", "AI_E"),
    ("Generative AI Data Scientist", "AI_E"),  # AI_E first in match_order
    ("Associate Product Manager", "PM"),
    ("Business Intelligence Intern", "DA"),
    ("BI Developer Intern", "DA"),
    ("Machine Learning Engineer Intern", None),  # ML direction is off
    ("Frontend Engineer Intern", None),
])
def test_classify(rules, title, direction):
    assert rules.classify(title) == direction


@pytest.mark.parametrize("title,company,reason", [
    ("Senior Data Engineer", "Acme", "senior"),
    ("Sr. Data Analyst", "Acme", "senior"),
    ("Data Engineer II", "Acme", "senior"),
    ("Analytics Manager", "Acme", "senior"),
    ("PhD Research Intern", "Acme", "phd_only"),
    ("Data Annotation Specialist", "Acme", "annotation"),
    ("Tax Data Analyst Intern", "Acme", "other_field"),
    ("Data Analyst Intern", "Robert Half", "staffing_agency"),
    ("Product Manager Intern", "Acme", None),
    ("Associate Product Manager", "Acme", None),
    ("Technical Program Manager, New Grad", "Acme", None),
    ("Data Analyst, Rotational Leadership Program", "Acme", None),   # "lead" must not hit "leadership"
    ("Data Engineer Intern", "Staffing Solutions Inc", None),        # "staff" must not hit "staffing"
])
def test_exclusion(rules, title, company, reason):
    assert rules.exclusion(title, company) == reason


@pytest.mark.parametrize("locs,ok", [
    ([], True),
    (["Chicago, IL"], True),
    (["Remote in USA"], True),
    (["Toronto, ON, Canada"], False),
    (["London, UK"], False),
    (["London, UK", "New York, NY"], True),
    (["Suzhou, Jiangsu"], False),
    (["Remote in Finland", "Remote in Czechia", "Remote in Monaco", "Remote in Jersey"], False),
    (["Jersey City, NJ"], True),
    (["Brno, Czechia"], False),
    (["SGP - Woodlands"], False),
    (["POL-Gdynia-3T Office Park"], False),
    (["Montréal"], False),
    (["Panama City, FL"], True),       # US state code wins over a foreign name
    (["Dublin, OH"], True),
    (["Moscow, ID"], True),
])
def test_is_us(locs, ok):
    assert is_us(locs) is ok


@pytest.mark.parametrize("title,locs,ok", [
    ("Product Manager Intern (2027) - Lisbon, PT", ["In-Office"], False),
    ("Product Management Intern (2027) - Belgrade", ["Belgrade, Serbia"], False),
    ("Data Analyst Intern - London or New York, US", [], True),
    ("Data Analyst Intern", ["In-Office"], True),
])
def test_is_us_checks_title(title, locs, ok):
    assert is_us(locs, title) is ok
