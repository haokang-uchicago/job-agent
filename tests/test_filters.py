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
    ("Software Engineer Intern, AI Agent Platform", "AI_E"),
    ("Software Engineer New Grad - Agent Harnessing", "AI_E"),
    ("Consumer Services Inbound Call Agent I", None),          # an "agent" that is not about AI agents
    ("Associate Gateway Agent - Ocean Export", None),
    ("Entry Level Procurement Agent", None),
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
    # Workday career sites, 2026-12-26
    (["Basel"], False),
    (["Petah-Tikva"], False),
    (["CRI-Sabana"], False),
    (["DUNDEE, GBR"], False),
    (["IT-FI-FLORENCE-VIA FELICE MATTEUCCI 2"], False),
    (["Jeddah, SAU"], False),
    (["US-CA-San Jose"], True),
    (["CA - Diamond Bar"], True),
    (["TX, Coppell"], True),
    (["Atlanta_30360"], True),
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


def test_a_workday_job_with_no_location_uses_the_place_in_its_address():
    """NVIDIA, 2026-12-27: two "AI Agent Platform" interns in Vietnam had an empty location and counted as US."""
    from collect.sources.workday import url_location
    assert url_location("https://nvidia.wd5.myworkdayjobs.com/NVIDIAExternalCareerSite/job/Vietnam-Hanoi/KHAI_JR1") == "Vietnam Hanoi"
    assert not is_us([url_location("https://nvidia.wd5.myworkdayjobs.com/Site/job/Vietnam-Ho-Chi-Minh-City/X_JR2")])
    assert is_us([url_location("https://kcura.wd1.myworkdayjobs.com/External_Career_Site/job/Illinois/Advanced-AI_26")])
    assert url_location("https://boards.greenhouse.io/acme/jobs/1") == ""
