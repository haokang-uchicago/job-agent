"""Reading application forms (phase 4 step ②) on saved copies of real Greenhouse, Lever and Ashby
forms (job descriptions cut out). Nothing here goes to a real site: every request is answered by
the test or aborted."""
import json
import shutil
from pathlib import Path

import pytest

from apply.adapters import Ashby, FormNotFound, Greenhouse, Lever, adapter_for, read_form
from apply.adapters.greenhouse import board_and_id
from apply.browser import SafePage, browser, looks_like_submission

FX = Path(__file__).parent / "fixtures" / "forms"
CHROME = Path("/Applications/Google Chrome.app")
needs_chrome = pytest.mark.skipif(not (CHROME.exists() or shutil.which("chrome") or shutil.which("google-chrome")),
                                  reason="needs Google Chrome installed")

GH_URL = "https://boards.greenhouse.io/point72/jobs/8885299002"
LEVER_URL = "https://jobs.lever.co/matchgroup/573621f6-9931-4e39-840a-1d04171be2ff"
ASHBY_URL = "https://jobs.ashbyhq.com/ramp/b39ceb08-a0a7-4f8b-a760-2fb88e209956"


# ------------------------------------------------------------------ no browser needed

def test_adapter_by_address():
    assert isinstance(adapter_for(GH_URL), Greenhouse)
    assert isinstance(adapter_for("https://careers.upstart.com/jobs?gh_jid=8213476"), Greenhouse)
    assert isinstance(adapter_for(LEVER_URL), Lever) and isinstance(adapter_for(ASHBY_URL), Ashby)
    assert adapter_for("https://acme.wd5.myworkdayjobs.com/en-US/Ext/job/x") is None        # phase 6


def test_form_addresses():
    assert board_and_id("https://job-boards.greenhouse.io/embed/job_app?for=point72&token=8885299002") == ("point72", "8885299002", False)
    assert board_and_id("https://job-boards.eu.greenhouse.io/acme/jobs/12") == ("acme", "12", True)
    assert board_and_id("https://careers.upstart.com/jobs?gh_jid=8213476") is None
    assert Greenhouse().form_url(GH_URL) == "https://job-boards.greenhouse.io/embed/job_app?for=point72&token=8885299002"
    assert Lever().form_url(LEVER_URL + "/apply") == LEVER_URL + "/apply"
    assert Ashby().form_url(ASHBY_URL) == ASHBY_URL + "/application"
    with pytest.raises(FormNotFound):
        Lever().form_url(ASHBY_URL)


def test_request_lock_reads_graphql_by_operation():
    g = "https://jobs.ashbyhq.com/api/non-user-graphql?op="
    assert not looks_like_submission(g + "ApiJobPosting", '{"operationName":"ApiJobPosting","query":"... submit ..."}')
    assert not looks_like_submission(g + "ApiOrganizationFromHostedJobsPageName", '{"query":"allowApplicationSubmissions"}')
    assert looks_like_submission(g + "ApiSubmitSingleApplicationFormAction", "{}")
    assert looks_like_submission("https://x.example/api/graphql", '{"operationName":"SubmitApplication"}')
    assert looks_like_submission("https://boards.greenhouse.io/embed/job_app?for=a&token=1", "")
    assert looks_like_submission("https://acme.example/careers/submit?op=view", "")          # the address alone decides
    assert looks_like_submission("https://jobs.lever.co/acme/1/apply", "")


# ------------------------------------------------------------------ in the browser, on saved forms

def serve(page, html: str, extra=None):
    def handle(route, request):
        if extra and (resp := extra(request)) is not None:
            return route.fulfill(**resp)
        if request.resource_type == "document":
            return route.fulfill(status=200, content_type="text/html", body=html)
        return route.abort()
    page.route("**/*", handle)


@pytest.fixture
def ctx(tmp_path):
    with browser(visible=False, profile_dir=tmp_path / "profile") as c:
        yield c


def values_untouched(page) -> bool:
    return page.evaluate("""() => [...document.querySelectorAll('input:not([type=hidden]):not([type=checkbox]):not([type=radio]), textarea')]
        .every(e => !e.value) && ![...document.querySelectorAll('input[type=checkbox], input[type=radio]')].some(e => e.checked)""")


@needs_chrome
def test_greenhouse_page_plus_api(ctx):
    pg = ctx.new_page()
    serve(pg, (FX / "greenhouse.html").read_text())
    api = json.loads((FX / "greenhouse_api.json").read_text())
    seen = []
    a = Greenhouse(fetch=lambda url: seen.append(url) or api)
    form = read_form(SafePage(pg, GH_URL), GH_URL, a)
    assert seen == ["https://boards-api.greenhouse.io/v1/boards/point72/jobs/8885299002?questions=true"]
    assert form.ats == "greenhouse" and form.captcha == "recaptcha" and form.notes == []
    keys = [f.key for f in form.fields]
    assert len(keys) == len(set(keys)) == 26
    phone, resume, cover = form.get("phone"), form.get("resume"), form.get("cover_letter")
    assert phone.kind == "phone" and phone.required and phone.source == "ats"
    assert (resume.kind, resume.label, resume.required) == ("file", "Resume/CV", True)
    assert (cover.label, cover.required) == ("Cover Letter", False)
    auth = form.get("question_38775375002")
    assert auth.label == "Are you legally authorized to work in the United States?"
    assert (auth.kind, auth.widget, auth.options, auth.searchable) == ("choice", "combobox", ["Yes", "No"], False)
    certs = form.get("question_38775384002[]")
    assert certs.kind == "multi_choice" and "CFA" in certs.options and not certs.required
    school = form.get("school--0")
    assert school.section == "Education" and school.searchable and school.required      # from the page: not in the API
    gender = form.get("4001077002")
    assert gender.section == "Diversity" and "Decline to self-identify" in gender.options and not gender.required
    country = form.get("country")
    assert country.searchable and country.source == "page"
    assert values_untouched(pg) and SafePage(pg, GH_URL).blocked_submits() == 0 and ctx.request_guard.blocked == []


@needs_chrome
def test_greenhouse_without_the_api_still_reads_the_page(ctx):
    pg = ctx.new_page()
    serve(pg, (FX / "greenhouse.html").read_text())

    def down(url):
        raise OSError("API down")
    form = read_form(SafePage(pg, GH_URL), GH_URL, Greenhouse(fetch=down))
    assert len(form.fields) == 26 and all(f.source == "page" for f in form.fields)
    assert form.get("question_38775375002").label.startswith("Are you legally authorized")


def test_board_guesses_for_company_pages():
    from apply.adapters.greenhouse import board_guesses
    assert board_guesses("https://careers.aqr.com/jobs?gh_jid=1", "AQR Capital Management")[:2] == ["aqr", "aqrcapitalmanagement"]
    assert "waymo" in board_guesses("https://careers.withwaymo.com/jobs?gh_jid=1")
    assert board_guesses("https://www.redventures.com/careers/positions/open?gh_jid=1", "Red Ventures")[0] == "redventures"


def company_page(pg, iframe_board: str):
    outer = (f'<html><body><h1>Careers</h1><iframe src="https://job-boards.greenhouse.io/embed/job_app?for={iframe_board}'
             f'&token=8888"></iframe></body></html>')
    gh = (FX / "greenhouse.html").read_text()

    def pages(req):
        if req.url.startswith("https://careers.upstart.com"):
            return {"status": 200, "content_type": "text/html", "body": outer}
        if req.url.startswith("https://job-boards.greenhouse.io"):
            return {"status": 200, "content_type": "text/html", "body": gh}
        return None
    serve(pg, gh, extra=pages)


@needs_chrome
def test_greenhouse_company_page_found_by_board_name(ctx):
    company = "https://careers.upstart.com/jobs?gh_jid=8888"
    pg = ctx.new_page()
    company_page(pg, "unused")
    seen = []
    form = read_form(SafePage(pg, company), company, Greenhouse(fetch=lambda url: seen.append(url) or {}), company="Upstart")
    assert seen == ["https://boards-api.greenhouse.io/v1/boards/upstart/jobs/8888?questions=true"]       # first guess, once
    assert pg.url == "https://job-boards.greenhouse.io/embed/job_app?for=upstart&token=8888"
    assert form.get("first_name") is not None


@needs_chrome
def test_greenhouse_company_page_with_embedded_form(ctx):
    company = "https://careers.upstart.com/jobs?gh_jid=8888"
    pg = ctx.new_page()
    company_page(pg, "upstartnetwork")
    seen = []

    def fetch(url):
        seen.append(url)
        if "/boards/upstartnetwork/" not in url:
            raise OSError("404")
        return {}
    form = read_form(SafePage(pg, company), company, Greenhouse(fetch=fetch), company="Upstart")
    assert pg.url == "https://job-boards.greenhouse.io/embed/job_app?for=upstartnetwork&token=8888"
    assert seen[-1] == "https://boards-api.greenhouse.io/v1/boards/upstartnetwork/jobs/8888?questions=true"
    assert form.get("first_name") is not None


@needs_chrome
def test_lever_with_its_question_definitions(ctx):
    pg = ctx.new_page()
    serve(pg, (FX / "lever.html").read_text())
    form = read_form(SafePage(pg, LEVER_URL), LEVER_URL)
    assert pg.url == LEVER_URL + "/apply"
    assert form.ats == "lever" and form.captcha == "hcaptcha" and form.notes == []
    keys = [f.key for f in form.fields]
    assert len(keys) == len(set(keys)) == 30
    assert form.get("name").label == "Full name" and form.get("name").required
    assert form.get("location").widget == "combobox" and form.get("location").searchable     # type, then pick from Lever's list
    assert form.get("resume").kind == "file" and form.get("resume").required
    pron = form.get("pronouns")
    assert pron.kind == "multi_choice" and "They/them" in pron.options and not any(k.startswith("pronouns#") for k in keys)
    visa = [f for f in form.fields if f.section == "Visa - US"]
    assert [f.widget for f in visa] == ["radio", "select"] and all(f.required and f.source == "ats" for f in visa)
    assert visa[1].label.startswith("Will you now or in the future require our company to file a petition")
    uni = next(f for f in form.fields if f.label.startswith("Please provide the college"))
    assert uni.widget == "combobox" and uni.searchable and uni.key.endswith("[field5]") and uni.required
    eth = next(f for f in form.fields if f.label == "I identify my ethnicity as")
    assert eth.section == "Demographic Survey" and eth.description == "Select all that apply" and not eth.required
    consent = form.get("consent[marketing]")
    assert consent.kind == "checkbox" and consent.section == "Consent" and consent.label.startswith("I consent to the retention")
    assert values_untouched(pg) and ctx.request_guard.blocked == []


@needs_chrome
def test_lever_leaves_out_a_hidden_survey_until_it_is_shown(ctx):
    pg = ctx.new_page()
    serve(pg, (FX / "lever.html").read_text())
    adapter = Lever()
    sp = SafePage(pg, LEVER_URL)
    data = adapter.open(sp, LEVER_URL)
    hide = """on => { const i = document.querySelector('input[name^="surveysResponses"][name$="[baseTemplate]"]');
                     i.closest('div.section').style.display = on ? 'none' : ''; }"""
    pg.evaluate(hide, True)
    form = adapter.read(sp, data)
    assert not any(f.key.startswith("surveysResponses") for f in form.fields) and len(form.fields) < 30
    assert any("not shown" in n for n in form.notes)
    pg.evaluate(hide, False)                     # the location picked it: read again, it is there
    form = adapter.read(sp, data)
    assert any(f.label == "I identify my ethnicity as" for f in form.fields) and len(form.fields) == 30 and form.notes == []


def ashby_page(pg, with_data: bool):
    html = (FX / "ashby.html").read_text()
    posting = (FX / "ashby_posting.json").read_text()
    if with_data:      # the real page asks for the posting while it loads; so does this copy
        html = html.replace("</body>", """<script>fetch('/api/non-user-graphql?op=ApiJobPosting', {method: 'POST',
            headers: {'content-type': 'application/json'}, body: JSON.stringify({operationName: 'ApiJobPosting'})})</script></body>""")

    def api(req):
        if "non-user-graphql" in req.url:
            return {"status": 200, "content_type": "application/json", "body": posting}
        return None
    serve(pg, html, extra=api)


@needs_chrome
def test_ashby_with_the_posting_data(ctx):
    pg = ctx.new_page()
    ashby_page(pg, with_data=True)
    form = read_form(SafePage(pg, ASHBY_URL), ASHBY_URL, Ashby())
    assert pg.url == ASHBY_URL + "/application" and form.notes == [] and ctx.request_guard.blocked == []
    keys = [f.key for f in form.fields]
    assert len(keys) == len(set(keys)) == 23
    assert all(f.widget != "file" or f.key == "_systemfield_resume" for f in form.fields)      # no "autofill from resume"
    spons = next(f for f in form.fields if f.label.startswith("Will you now or in the future require sponsorship"))
    assert (spons.kind, spons.widget, spons.options, spons.required) == ("choice", "yesno", ["Yes", "No"], True)
    assert spons.selector == f'[data-field-path="{spons.key}"]'
    grad = next(f for f in form.fields if f.label == "What is your graduation date?")
    assert grad.kind == "date" and grad.required
    edu = [f for f in form.fields if f.section == "Education"]
    assert [f.label for f in edu][:3] == ["School", "Degree", "Field of Study"] and edu[0].required and not edu[1].required
    assert "_systemfield_education_history:degree" in keys and "Start Date (Month)" in [f.label for f in edu]
    sms = form.get("smsConsent")
    assert sms.section == "Consent" and sms.label == "Consent to receive SMS text messages" and not sms.required
    assert form.get("_systemfield_resume").required and form.get("_systemfield_name").label == "Legal Name"
    assert values_untouched(pg)


@needs_chrome
def test_ashby_page_only_says_so(ctx):
    pg = ctx.new_page()
    ashby_page(pg, with_data=False)
    a = Ashby()
    sp = SafePage(pg, ASHBY_URL)
    sp.goto(a.form_url(ASHBY_URL))
    form = a.read(sp, None)
    assert any("not seen" in n for n in form.notes)
    assert form.get("_systemfield_name").label == "Legal Name" and form.get("_systemfield_email").kind == "email"


@needs_chrome
def test_ashby_shared_box_names_and_consents_stay_apart(ctx):
    """Seen on a real board: two questions whose boxes are both named "Yes", and a consent added to the phone question."""
    html = """<html><body><form>
      <div data-field-path="p1"><label for="p1">Phone</label><input id="p1" name="p1" type="tel">
        <label><input type="radio" name="communicationConsent" value="given">Yes - I consent</label>
        <label><input type="radio" name="communicationConsent" value="no">No</label></div>
      <div data-field-path="c1"><label>I certify the information is true</label><label><input type="checkbox" name="Yes">Yes</label></div>
      <div data-field-path="c2"><label>I understand the privacy policy</label><label><input type="checkbox" name="Yes">Yes</label></div>
    </form></body></html>"""
    posting = {"data": {"jobPosting": {"applicationForm": {"sections": [{"title": "Questions", "fieldEntries": [
        {"field": {"path": "p1", "title": "Phone", "type": "Phone"}, "isRequired": True},
        {"field": {"path": "c1", "title": "I certify the information is true", "type": "MultiValueSelect",
                   "selectableValues": [{"label": "Yes"}]}, "isRequired": True},
        {"field": {"path": "c2", "title": "I understand the privacy policy", "type": "MultiValueSelect",
                   "selectableValues": [{"label": "Yes"}]}, "isRequired": True}]}]}, "surveyForms": []}}}
    pg = ctx.new_page()
    serve(pg, html)
    sp = SafePage(pg, ASHBY_URL)
    sp.goto(ASHBY_URL + "/application")
    form = Ashby().read(sp, posting)
    assert [f.key for f in form.fields] == ["p1", "communicationConsent", "c1", "c2"]
    assert form.get("communicationConsent").label == "Consent to receive text messages" and form.get("p1").kind == "phone"
    assert form.get("c1").selector == '[data-field-path="c1"] input[name="Yes"]' and form.get("c2").options == ["Yes"]



@needs_chrome
def test_ashby_checkbox_group_is_the_whole_group(ctx):
    """Seen on Collaborative Robotics: "Pronouns" has one box per option; the question must point at all of them,
    not at the first box (else only "She/Her" can be ticked)."""
    html = """<html><body><form>
      <div data-field-path="pr"><label>Pronouns</label>
        <label><input type="checkbox" name="She/Her">She/Her</label><label><input type="checkbox" name="He/Him">He/Him</label>
        <label><input type="checkbox" name="They/Them">They/Them</label></div>
    </form></body></html>"""
    posting = {"data": {"jobPosting": {"applicationForm": {"sections": [{"title": "Personal", "fieldEntries": [
        {"field": {"path": "pr", "title": "Pronouns", "type": "MultiValueSelect",
                   "selectableValues": [{"label": "She/Her"}, {"label": "He/Him"}, {"label": "They/Them"}]}, "isRequired": False}]}]},
        "surveyForms": []}}}
    pg = ctx.new_page()
    serve(pg, html)
    sp = SafePage(pg, ASHBY_URL)
    sp.goto(ASHBY_URL + "/application")
    f = Ashby().read(sp, posting).get("pr")
    assert (f.kind, f.widget, f.selector) == ("multi_choice", "checkboxes", '[data-field-path="pr"]')
    from apply.answers import Answer
    from apply.fill import fill_field, read_back
    fill_field(sp, f, Answer(key="pr", label="Pronouns", kind="multi_choice", values=["He/Him"]), {})
    assert read_back(sp, f) == ["He/Him"]

class _FakePage:
    """Only what Adapter.wait touches: the shown check fails `fail_visible` times; the form is on the page or not."""
    url = "https://jobs.lever.co/acme/1/apply"

    def __init__(self, fail_visible: int, attached: bool):
        self.fail_visible, self.attached, self.calls = fail_visible, attached, []

    def bring_to_front(self):
        self.calls.append("front")

    def reload(self, **kw):
        self.calls.append("reload")

    def wait_for_selector(self, sel, state="visible", timeout=0):
        self.calls.append(state)
        if state == "attached":
            if not self.attached:
                raise TimeoutError("Timeout 3000ms exceeded.")
            return object()
        if self.fail_visible:
            self.fail_visible -= 1
            raise TimeoutError("Timeout 30000ms exceeded.\nmore lines")
        return object()

    def wait_for_load_state(self, *a, **kw):
        pass


class _FakeSpage:
    def __init__(self, page):
        self.page = page

    def wait(self, ms):
        pass


def test_wait_accepts_a_form_on_the_page_that_missed_the_shown_check():
    p = _FakePage(fail_visible=5, attached=True)
    Lever().wait(_FakeSpage(p))
    assert p.calls == ["front", "visible", "attached"]


def test_wait_reloads_once_then_reads():
    p = _FakePage(fail_visible=1, attached=False)
    Lever().wait(_FakeSpage(p))
    assert p.calls == ["front", "visible", "attached", "reload", "visible"]


def test_wait_gives_up_with_the_reason():
    p = _FakePage(fail_visible=5, attached=False)
    with pytest.raises(FormNotFound) as e:
        Lever().wait(_FakeSpage(p))
    assert "TimeoutError: Timeout 30000ms exceeded." in str(e.value) and "more lines" not in str(e.value)
    assert p.calls.count("reload") == 1
