import pytest

from collect.urls import ats_of, job_id, normalize_url

SAME = [
    # greenhouse: hosts, tracking params, embed form
    ("https://job-boards.greenhouse.io/tempus/jobs/123?utm_source=Simplify&ref=Simplify",
     "https://boards.greenhouse.io/tempus/jobs/123"),
    ("https://boards.greenhouse.io/embed/job_app?for=tempus&token=123", "https://boards.greenhouse.io/tempus/jobs/123"),
    # lever / ashby suffixes and flags
    ("https://jobs.lever.co/Palantir/0b2c6a41-5a6c-4a0b-9c47-0d4f1e5e2a11/apply",
     "https://jobs.lever.co/palantir/0b2c6a41-5a6c-4a0b-9c47-0d4f1e5e2a11"),
    ("https://jobs.ashbyhq.com/circleback/2bb6be67-d1a8-42f7-bb1b-64ee36bf613f/application?embed=true",
     "https://jobs.ashbyhq.com/circleback/2bb6be67-d1a8-42f7-bb1b-64ee36bf613f"),
    # workday locale + query
    ("https://morningstar.wd5.myworkdayjobs.com/en-US/Americas/job/Chicago/DE-Intern_R1?source=x",
     "https://morningstar.wd5.myworkdayjobs.com/Americas/job/Chicago/DE-Intern_R1"),
    # icims variants
    ("https://careers-x.icims.com/jobs/3458/meter-services-data-analytics-intern/job",
     "https://careers-x.icims.com/jobs/3458/job?mobile=true&needsRedirect=false"),
    # repeated params, trailing slash, host case
    ("https://Careers.AQR.com/jobs/?gh_jid=8122378&gh_jid=8122378", "https://careers.aqr.com/jobs?gh_jid=8122378"),
]


@pytest.mark.parametrize("a,b", SAME)
def test_same_posting_same_id(a, b):
    assert normalize_url(a) == normalize_url(b)
    assert job_id(a) == job_id(b)


def test_meaningful_params_kept():
    assert normalize_url("https://x.taleo.net/jobdetail.ftl?job=342650&lang=en") == "https://x.taleo.net/jobdetail.ftl?job=342650"
    assert job_id("https://x.com/apply?gh_jid=1") != job_id("https://x.com/apply?gh_jid=2")


def test_eu_greenhouse_distinct():
    assert normalize_url("https://job-boards.eu.greenhouse.io/acme/jobs/9") == "https://boards.eu.greenhouse.io/acme/jobs/9"


@pytest.mark.parametrize("url,ats", [
    ("https://boards.greenhouse.io/a/jobs/1", "greenhouse"),
    ("https://www.databricks.com/careers?gh_jid=1", "greenhouse"),
    ("https://jobs.lever.co/a/0b2c6a41-5a6c-4a0b-9c47-0d4f1e5e2a11", "lever"),
    ("https://jobs.ashbyhq.com/a/2bb6be67-d1a8-42f7-bb1b-64ee36bf613f", "ashby"),
    ("https://a.wd1.myworkdayjobs.com/site/job/x", "workday"),
    ("https://www.tesla.com/careers/search/job/1", "other"),
])
def test_ats_of(url, ats):
    assert ats_of(url) == ats
