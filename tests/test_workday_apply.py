"""Workday applying (phase 6) on a saved copy of a real Workday step (Copart, email scrubbed) and small
pages that act like Workday. Nothing here goes to a real site."""
import base64
import shutil
from pathlib import Path

import pytest

from apply.adapters import workday as wd
from apply.answers import Answer, Plan
from apply.browser import SafePage, SubmitBlocked, browser
from apply.form import Field, Form

FX = Path(__file__).parent / "fixtures" / "workday"
URL = "https://copart.wd12.myworkdayjobs.com/copart/job/Dallas-TX---Headquarters/AI-Engineer-Intern_JR113247"
CHROME = Path("/Applications/Google Chrome.app")
needs_chrome = pytest.mark.skipif(not (CHROME.exists() or shutil.which("chrome") or shutil.which("google-chrome")),
                                  reason="needs Google Chrome installed")


def serve(page, html: str):
    page.route("**/*", lambda route, request: route.fulfill(status=200, content_type="text/html", body=html)
               if request.resource_type == "document" else route.abort())
    page.goto(URL)


@pytest.fixture
def ctx(tmp_path):
    with browser(visible=False, profile_dir=tmp_path / "profile") as c:
        yield c


# ------------------------------------------------------------------ no browser needed

def test_is_workday():
    assert wd.is_workday(URL) and wd.is_workday("https://x.wd1.myworkdaysite.com/recruiting/x/y")
    assert not wd.is_workday("https://boards.greenhouse.io/a/jobs/1")


def test_request_lock_on_workday_reads_the_address_only():
    from apply.browser import looks_like_submission
    api = "https://copart.wd12.myworkdayjobs.com/wday/calypso/cxs/jobapplication/copart/jobapplication/abc/"
    assert not looks_like_submission(api + "workexperiences/1", '{"description": "user-submitted forms"}')
    assert looks_like_submission(api + "submit", "{}")
    assert looks_like_submission("https://acme.example/save", '{"note": "submit"}')     # elsewhere the body still counts


def test_month_year_and_phone():
    assert wd.month_year("2026-06") == ("06", "2026")
    assert wd.month_year("6/2025") == ("06", "2025")
    assert wd.month_year("2024") == (None, "2024")
    assert wd.month_year("soon") == (None, None)
    assert wd.month_year("2027-05-17") == ("05", "2027") and wd.day_of("2027-05-17") == "17"
    assert wd.month_year("5/17/2027") == ("05", "2027") and wd.day_of("5/17/2027") == "17"
    assert wd.day_of("05/2027") is None
    assert wd.month_year("June 2027") == ("06", "2027") and wd.month_year("Sept. 2026") == ("09", "2026")
    assert wd.national_phone("+1 (217) 555-0100") == "(217) 555-0100"
    assert wd.national_phone("217.555.0100") == "(217) 555-0100"


def test_city_only_street_address_goes_to_the_user():
    form = Form(ats="workday", url=URL, fields=[
        Field(key="My Information::address--addressLine1", label="Address Line 1", kind="text", widget="input", required=True, selector="#a"),
        Field(key="My Information::address--addressLine2", label="Address Line 2", kind="text", widget="input", selector="#b"),
        Field(key="My Information::phone", label="Phone Number", kind="phone", widget="input", required=True, selector="#c")])
    plan = Plan(answers=[
        Answer(key="My Information::address--addressLine1", label="Address Line 1", kind="text", value="Chicago, IL", source="kb_semantic", kb_id=3),
        Answer(key="My Information::address--addressLine2", label="Address Line 2", kind="text", value="Chicago", source="kb_semantic"),
        Answer(key="My Information::phone", label="Phone Number", kind="phone", value="+1 (217) 555-0100", source="kb_exact")])
    wd.tidy_answers(form, plan)
    one, two, phone = plan.answers
    assert (one.status, one.value, one.kb_id) == ("ask", None, None) and "no street" in one.note
    assert two.status == "blank"
    assert phone.value == "(217) 555-0100"


def test_disability_form_is_in_english_and_dated_today():
    from datetime import date
    k1, k2 = "Self Identify::selfIdentifiedDisabilityData--disabilityForm", "Self Identify::selfIdentifiedDisabilityData--dateSignedOn"
    form = Form(ats="workday", url=URL, fields=[
        Field(key=k1, label="Language", kind="choice", widget="listbox", required=True, selector="#l", options=["English", "Spanish"]),
        Field(key=k2, label="Date", kind="date", widget="monthyear", required=True, selector="#d")])
    plan = Plan(answers=[Answer(key=k1, label="Language", kind="choice", status="ask"),
                         Answer(key=k2, label="Date", kind="date", status="ask")])
    wd.tidy_answers(form, plan, today=date(2026, 12, 24))
    lang, signed = plan.answers
    assert (lang.status, lang.value, lang.source) == ("ok", "English", "rule")
    assert (signed.status, signed.value) == ("ok", "12/24/2026")


def _msg(sender: str, html: str) -> dict:
    data = base64.urlsafe_b64encode(html.encode()).decode()
    return {"internalDate": "0", "payload": {"headers": [{"name": "From", "value": sender}], "mimeType": "text/html",
                                              "body": {"data": data}}}


def test_verify_link_only_from_workday_to_workday():
    good = 'Hi <a href="https://wd5.myworkday.com/acme/login.htmld?verifyEmail=abc&amp;x=1">Verify Account</a>'
    assert wd.verify_link_in(_msg("Acme <acme@myworkday.com>", good)) == "https://wd5.myworkday.com/acme/login.htmld?verifyEmail=abc&x=1"
    assert wd.verify_link_in(_msg("Someone <hr@acme.com>", good)) is None                     # not Workday's email
    other = '<a href="https://evil.example/verify?x=1">Verify</a> <a href="https://wd5.myworkday.com/acme/home">Home</a>'
    assert wd.verify_link_in(_msg("acme@myworkday.com", other)) is None                       # no Workday verify link



def test_verify_link_from_workday_com_and_only_for_this_company():
    link = "https://capitalone.wd12.myworkdayjobs.com/Capital_One/activate/abc123/?redirect=%2Fen-US"
    body = f"Click this link to confirm your email address {link} The link will expire after 24 hours."
    sender = "CapitalOneHRWorkday <capitalone@otp.workday.com>"
    assert wd.verify_link_in(_msg(sender, body)) == link                                     # workday.com counts
    assert wd.verify_link_in(_msg(sender, body), "capitalone.wd12.myworkdayjobs.com") == link
    assert wd.verify_link_in(_msg(sender, body), "copart.wd12.myworkdayjobs.com") is None    # another company's
    assert wd.verify_link_in(_msg("x <hr@notworkday.com>", body)) is None                    # look-alike sender
    old = '<a href="https://wd5.myworkday.com/acme/login.htmld?verifyEmail=abc">Verify</a>'
    assert wd.verify_link_in(_msg("acme@myworkday.com", old), "acme.wd5.myworkdayjobs.com") is not None
    assert wd.verify_link_in(_msg("acme@myworkday.com", old), "other.wd5.myworkdayjobs.com") is None


class _FakeGmail:
    def __init__(self, messages):
        self.messages, self.queries = messages, []

    def list_ids(self, query, max_pages=1):
        self.queries.append(query)
        return list(self.messages)

    def get(self, i):
        return self.messages[i]


def test_find_verify_link_uses_an_earlier_email_for_the_same_company():
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo
    tz = ZoneInfo("America/Chicago")
    now = datetime(2026, 12, 26, 1, 0, tzinfo=tz)
    link = "https://capitalone.wd12.myworkdayjobs.com/Capital_One/activate/abc123/"
    m = _msg("capitalone@otp.workday.com", f"confirm {link}")
    m["internalDate"] = str(int((now - timedelta(minutes=20)).timestamp() * 1000))     # from the first try
    g = _FakeGmail({"1": m})
    assert wd.find_verify_link(g, now, tz, lambda ms: None, site="capitalone.wd12.myworkdayjobs.com") == link
    assert "from:workday.com" in g.queries[0] and "from:myworkday.com" in g.queries[0]
    assert wd.find_verify_link(g, now, tz, lambda ms: None, site="copart.wd12.myworkdayjobs.com", wait_s=0) is None
    assert wd.find_verify_link(g, now, tz, lambda ms: None, wait_s=0) is None              # no site: only new mail

# ------------------------------------------------------------------ in the browser

@needs_chrome
def test_read_the_my_information_step(ctx):
    pg = ctx.new_page()
    serve(pg, (FX / "my_information.html").read_text())
    form = wd.read_step(SafePage(pg, URL), URL)
    by = {f.key: f for f in form.fields}
    assert len(form.fields) == 16 and len(by) == 16
    assert wd.current_step(pg) == "My Information"
    src = by["source--source"]
    assert (src.widget, src.kind, src.required, src.searchable) == ("prompt", "choice", True, True)
    prev = by["previousWorker--candidateIsPreviousWorker"]
    assert (prev.widget, prev.options) == ("radio", ["Yes", "No"])
    assert by["country--country"].widget == "listbox" and by["address--countryRegion"].section == "Address"
    assert by["phoneNumber--phoneNumber"].kind == "phone" and by["phoneNumber--phoneNumber"].section == "Phone"
    assert by["name--preferredCheck"].widget == "checkbox" and not by["name--preferredCheck"].required
    assert not by["address--addressLine2"].required and by["address--addressLine1"].required


STEP_PAGE = """<html><body><form>
<div data-automation-id="progressBar"><div data-automation-id="progressBarActiveStep">current step 2 of 7 My Experience</div></div>
<button type="submit" id="next" data-automation-id="pageFooterNextButton">Save and Continue</button>
<button type="submit" id="final" data-automation-id="pageFooterNextButton">Submit</button>
<button type="submit" id="other" data-automation-id="somethingElse">Continue</button>
<div><button type="submit" id="covered" data-automation-id="createAccountSubmitButton">Create Account</button>
     <div id="cover" role="button" aria-label="Submit" data-automation-id="click_filter"></div></div>
</form>
<script>window.clicked = []; document.querySelectorAll('button,[role=button]').forEach(b => b.addEventListener('click', () => window.clicked.push(b.id)));
document.querySelector('form').addEventListener('submit', e => { window.clicked.push('form-submit'); e.preventDefault(); });</script>
</body></html>"""


@needs_chrome
def test_step_buttons_only_and_never_submit(ctx):
    pg = ctx.new_page()
    serve(pg, STEP_PAGE)
    sp = SafePage(pg, URL)
    sp.click_step(pg.locator("#next"))                                  # Save and Continue: allowed, form event too
    assert pg.evaluate("window.clicked") == ["next", "form-submit"]
    assert pg.evaluate("window.__agentSubmitAllowed") is False          # closed again at once
    for sel in ("#final", "#other", "#covered"):                         # Submit text, unknown button, cover reads Submit
        with pytest.raises(SubmitBlocked):
            sp.click_step(pg.locator(sel))
    with pytest.raises(SubmitBlocked):
        sp.click(pg.locator("#next"))                                    # the ordinary click still refuses type=submit
    assert pg.evaluate("window.clicked") == ["next", "form-submit"]


ACCOUNT_PAGE = """<html><body>
<div id="box">
  <input data-automation-id="email"><input type="password" data-automation-id="password">
  <input type="password" data-automation-id="verifyPassword"><input type="checkbox" data-automation-id="createAccountCheckbox">
  <input type="text" data-automation-id="beecatcher">
  <div><button type="submit" data-automation-id="createAccountSubmitButton">Create Account</button></div>
  <button type="submit" data-automation-id="signInLink">Sign In</button>
</div>
<script>
const EXISTS = %s;
const signedIn = () => { document.getElementById('box').innerHTML =
  '<div data-automation-id="progressBar"><div data-automation-id="progressBarActiveStep">current step 1 of 7 My Information</div></div>'; };
const signInForm = () => { document.getElementById('box').innerHTML =
  '<input data-automation-id="email"><input type="password" data-automation-id="password">' +
  '<button type="submit" data-automation-id="signInSubmitButton">Sign In</button>';
  document.querySelector('[data-automation-id=signInSubmitButton]').addEventListener('click', () => {
    window.signedInWith = document.querySelector('[data-automation-id=password]').value; signedIn(); }); };
document.querySelector('[data-automation-id=createAccountSubmitButton]').addEventListener('click', () => {
  window.created = document.querySelector('[data-automation-id=createAccountCheckbox]').checked;
  window.honeypot = document.querySelector('[data-automation-id=beecatcher]').value;
  EXISTS ? signInForm() : signedIn(); });
</script></body></html>"""


@needs_chrome
@pytest.mark.parametrize("exists,how", [(False, "created"), (True, "signed_in")])
def test_create_account_or_fall_back_to_sign_in(ctx, exists, how):
    pg = ctx.new_page()
    serve(pg, ACCOUNT_PAGE % ("true" if exists else "false"))
    sp = SafePage(pg, URL)
    sp.wait = lambda ms: pg.wait_for_timeout(min(ms, 200))
    assert wd.sign_in_or_create(sp, "someone@example.com", "Shared1!x") == how
    assert pg.evaluate("window.created") is True and pg.evaluate("window.honeypot") == ""
    if exists:
        assert pg.evaluate("window.signedInWith") == "Shared1!x"


DATE_PAGE = """<html><body>
<div data-automation-id="formField-startDate"><div id="w1--startDate" role="group" data-automation-id="dateInputWrapper" style="position:relative">
  <input role="spinbutton" data-automation-id="dateSectionMonth-input" style="width:30px">
  <input role="spinbutton" data-automation-id="dateSectionYear-input" style="width:50px">
  <div style="position:absolute;inset:0;background:#fff" aria-hidden="true">MM/YYYY</div></div></div>
<div data-automation-id="formField-startDate"><div id="w2--startDate" role="group" data-automation-id="dateInputWrapper">
  <input role="spinbutton" data-automation-id="dateSectionMonth-input"><input role="spinbutton" data-automation-id="dateSectionYear-input"></div></div>
<script>document.querySelectorAll('[data-automation-id=dateSectionMonth-input]').forEach(m => m.addEventListener('input', () => {
  if (m.value.length >= 2) { m.value = m.value.slice(0, 2); m.parentElement.querySelector('[data-automation-id=dateSectionYear-input]').focus(); } }));</script>
<div data-automation-id="formField-firstYearAttended"><div id="e1--first" role="group" data-automation-id="dateInputWrapper">
  <input role="spinbutton" data-automation-id="dateSectionYear-input"></div></div>
</body></html>"""


@needs_chrome
def test_month_year_boxes_under_a_cover(ctx):
    pg = ctx.new_page()
    serve(pg, DATE_PAGE)
    sp = SafePage(pg, URL)
    second = Field(key="b", label="From", kind="date", widget="monthyear", selector="#w2--startDate")
    first = Field(key="a", label="From", kind="date", widget="monthyear", selector="#w1--startDate")
    year = Field(key="c", label="From", kind="date", widget="monthyear", selector="#e1--first")
    wd.fill_month_year(sp, second, "05/2025")
    wd.fill_month_year(sp, first, "2026-06")
    wd.fill_month_year(sp, year, "2022")
    assert wd.read_value(sp, first) == "06/2026" and wd.read_value(sp, second) == "05/2025"
    assert wd.read_value(sp, year) == "2022"


TERMS_PAGE = """<html><body>
<div data-automation-id="progressBar"><div data-automation-id="progressBarActiveStep">current step 4 of 7 Voluntary Disclosures</div></div>
<div data-automation-id="formField-acceptTermsAndAgreements" data-fkit-id="termsAndConditions--acceptTermsAndAgreements">
  <label for="tc">I willingly accept the Terms and Conditions for submitting an application with Copart.<abbr title="required">*</abbr></label>
  <div><input type="checkbox" id="tc" aria-required="true"></div></div>
</body></html>"""


@needs_chrome
def test_a_lone_terms_box_is_agreed_to_and_ticked(ctx):
    from apply.answers import consent_option
    from apply.fill import fill_field, read_back, _matches
    pg = ctx.new_page()
    serve(pg, TERMS_PAGE)
    sp = SafePage(pg, URL)
    f = wd.read_step(sp, URL).fields[0]
    assert (f.widget, f.kind, f.required) == ("checkbox", "checkbox", True) and f.options
    opt = consent_option(f)
    assert opt
    a = Answer(key=f.key, label=f.label, kind="checkbox", value=opt, values=[opt])
    fill_field(sp, f, a, {})
    assert pg.locator("#tc").is_checked() and _matches(f, a, read_back(sp, f), {})


ASSESS_PAGE = """<html><body>
<div data-automation-id="progressBar"><div data-automation-id="progressBarActiveStep">current step 6 of 7 Take Assessment</div></div>
<button type="button">Take Assessment</button>
<button type="submit" data-automation-id="pageFooterNextButton">Save and Continue</button>
</body></html>"""


@needs_chrome
def test_an_assessment_step_goes_to_the_user(ctx, tmp_path):
    pg = ctx.new_page()
    serve(pg, ASSESS_PAGE)
    sp = SafePage(pg, URL, shots_dir=tmp_path)
    def never(*_):
        raise AssertionError("nothing to plan or fill on a test step")
    fields, answers, reports, review, why = wd.run_steps(sp, URL, never, never)
    assert not review and why == wd.ASSESSMENT_REASON and not fields


RICH_UPLOAD = """<html><body>
<div data-automation-id="progressBar"><div data-automation-id="progressBarActiveStep">current step 3 of 5 Application Questions</div></div>
<div data-automation-id="formField-" data-fkit-id="primaryQuestionnaire--b3b2"><div id="rich-label195"><div data-automation-id="richText">
<p>Please upload a copy of your transcript here.<abbr title="required">*</abbr></p></div></div>
<div data-automation-id="b3b2-FileUpload" aria-labelledby="rich-label195"><div data-automation-id="file-upload-drop-zone">Drop files here
<button type="button" data-automation-id="select-files">Select files</button></div>
<input data-automation-id="file-upload-input-ref" type="file" multiple=""></div></div>
</body></html>"""


@needs_chrome
def test_an_upload_question_written_as_rich_text_keeps_its_words(ctx):
    pg = ctx.new_page()
    serve(pg, RICH_UPLOAD)
    f = wd.read_step(SafePage(pg, URL), URL).fields[0]
    assert (f.widget, f.label, f.required) == ("file", "Please upload a copy of your transcript here.", True)


@needs_chrome
def test_an_upload_success_notice_is_not_an_error(ctx):
    pg = ctx.new_page()
    serve(pg, """<html><body><div role="alert">Hao_Kang_Unofficial_Transcript.pdf: Successfully Uploaded!</div>
      <div data-automation-id="errorMessage">Error-The field Phone is required and must have a value.</div></body></html>""")
    assert wd._errors(pg) == "Error-The field Phone is required and must have a value."


def test_a_major_missing_from_the_list_gets_the_closest_one(monkeypatch):
    from apply.fill import FillError, fill_field
    listed = ["Economics", "Data Science", "Statistics"]
    def fake(sp, f, wanted, chooser=None):
        if wanted not in listed:
            raise FillError(f"no option matching {wanted!r}", listed)
        return wanted
    monkeypatch.setattr(wd, "fill_prompt", fake)
    f = Field(key="My Experience::education-1--fieldOfStudy", label="Field of Study", kind="choice", widget="prompt", selector="#x")
    a = Answer(key=f.key, label=f.label, kind="choice", value="Applied Data Science", source="rule",
               alternatives=["Data Analytics", "Data Science", "Statistics"])
    class _SP:
        page = None
    note = fill_field(_SP(), f, a, {})
    assert (a.value, a.picked) == ("Data Science", "Data Science") and "not on this list" in note
    b = Answer(key=f.key, label=f.label, kind="choice", value="Applied Data Science", alternatives=["Physics"])
    with pytest.raises(FillError):
        fill_field(_SP(), f, b, {})


def test_experience_answers_carry_the_nearby_majors():
    form = Form(ats="workday", url=URL, fields=[
        Field(key="My Experience::education-1--fieldOfStudy", label="Field of Study", kind="choice", widget="prompt",
              selector="#x", section="Education 1")])
    exp = {"education": [{"school": "U", "field": "Applied Data Science", "field_if_missing": ["Data Science", "Statistics"]}]}
    out = wd.experience_answers(form, exp, [], {"Education 1": 0})
    a = out["My Experience::education-1--fieldOfStudy"]
    assert a.value == "Applied Data Science" and a.alternatives == ["Data Science", "Statistics"]



def test_degrees_get_the_names_lists_use_for_their_level():
    form = Form(ats="workday", url=URL, fields=[
        Field(key="My Experience::education-2--degree", label="Degree", kind="choice", widget="listbox",
              selector="#d", section="Education 2")])
    exp = {"education": [{"school": "U"}, {"school": "UIUC", "degree": "Bachelor of Arts (B.A.)"}]}
    a = wd.experience_answers(form, exp, [], {"Education 2": 1})["My Experience::education-2--degree"]
    assert a.value == "Bachelor of Arts (B.A.)" and a.alternatives[0] == "Bachelors"
    from apply.fill import best_option
    capone = ["Juris Doctor (JD)", "High School/GED/Equivalent", "Associates", "Bachelors", "Masters", "Doctoral"]
    assert best_option(wd.degree_alternatives("Master of Science (M.S.)")[0], capone) == 4
    assert wd.degree_alternatives("PhD in Statistics")[0] == "Doctoral"
    assert wd.degree_alternatives("High School Diploma") == []

PREFERRED = """<html><body>
<div data-automation-id="formField-preferredCheck"><label for="pc">I have a preferred name</label><input type="checkbox" id="pc" checked></div>
</body></html>"""


@needs_chrome
def test_a_preferred_name_box_ticked_earlier_is_unticked(ctx):
    pg = ctx.new_page()
    serve(pg, PREFERRED)
    wd.untick_preferred_name(SafePage(pg, URL))
    assert not pg.locator("#pc").is_checked()


CONTINUE_PAGE = """<html><body><a href="#" id="cont" data-automation-id="continueButton">Continue Application</a>
<script>window.clicked = []; document.getElementById('cont').addEventListener('click', e => { e.preventDefault(); window.clicked.push('cont'); });</script>
</body></html>"""


@needs_chrome
def test_a_job_page_with_continue_application_is_opened(ctx):
    pg = ctx.new_page()
    serve(pg, CONTINUE_PAGE)
    sp = SafePage(pg, URL)
    wd.start(sp, URL)
    assert pg.evaluate("window.clicked") == ["cont"]


def test_questions_found_on_a_second_read_get_the_phone_tidy_up():
    from apply.prepare import _tidied
    form = Form(ats="workday", url=URL, fields=[
        Field(key="My Information::phoneNumber--phoneNumber#2", label="Phone Number", kind="phone", widget="input", required=True, selector="#p")])
    plan = _tidied(form, Plan(answers=[Answer(key="My Information::phoneNumber--phoneNumber#2", label="Phone Number", kind="phone",
                                              value="+1 (217) 555-0100", source="kb_exact")]))
    assert plan.answers[0].value == "(217) 555-0100"


def test_phone_codes_written_two_ways_are_the_same():
    assert wd._same_code("United States of America (+1)", "+1 (United States)")
    assert not wd._same_code("Canada (+1)", "United Kingdom (+44)") and not wd._same_code("United States", "US")


def test_month_and_year_read_back_without_leading_zero_match():
    from apply.fill import _matches
    f = Field(key="s", label="From", kind="date", widget="monthyear", selector="#d")
    assert _matches(f, Answer(key="s", label="From", kind="date", value="06/2026"), "6/2026", {})
    assert _matches(f, Answer(key="s", label="From", kind="date", value="06/01/2027"), "6/1/2027", {})
    assert not _matches(f, Answer(key="s", label="From", kind="date", value="06/2026"), "7/2026", {})
    assert _matches(f, Answer(key="s", label="From", kind="date", value="2026"), "2026", {})


HUMAN_CHECK_PAGE = """<html><body><h1>Security Check</h1><div><label><input type="checkbox"> Verify you are human</label></div>
<p>Support ID: x</p></body></html>"""
GONE_PAGE = """<html><body><h1>The page you are looking for doesn't exist.</h1></body></html>"""


@needs_chrome
def test_a_human_check_is_not_read_as_a_closed_job(ctx):
    from apply.adapters.base import FormNotFound, HumanCheck
    pg = ctx.new_page()
    serve(pg, HUMAN_CHECK_PAGE)
    with pytest.raises(HumanCheck):
        wd.start(SafePage(pg, URL), URL)
    pg2 = ctx.new_page()
    serve(pg2, GONE_PAGE)
    with pytest.raises(FormNotFound) as e:
        wd.start(SafePage(pg2, URL), URL)
    assert not isinstance(e.value, HumanCheck)


def test_a_human_check_stays_in_take_over_and_is_not_skipped():
    from apply.adapters.base import FormNotFound, HumanCheck
    from apply.prepare import SKIP_REASONS, _not_opened
    assert not _not_opened(HumanCheck("x")).startswith(SKIP_REASONS)
    assert _not_opened(FormNotFound("closed")).startswith(SKIP_REASONS)


CLEARS_PAGE = """<html><body><h1>Security Check</h1><p>Verifying...</p>
<script>setTimeout(() => { document.body.innerHTML = '<a href="#" data-automation-id="adventureButton">Apply</a>';
document.querySelector('a').addEventListener('click', e => { e.preventDefault(); window.applied = true; }); }, 3000);</script>
</body></html>"""


@needs_chrome
def test_a_human_check_that_clears_by_itself_is_waited_for(ctx):
    pg = ctx.new_page()
    serve(pg, CLEARS_PAGE)
    wd.start(SafePage(pg, URL), URL)
    assert pg.evaluate("window.applied") is True


def serve_with_job_data(page, html: str, status: int):
    """The page loads, but the site answers the job-data call (Workday's /wday/cxs/ API) with `status`."""
    def handle(route, request):
        if request.resource_type == "document":
            route.fulfill(status=200, content_type="text/html", body=html)
        elif "/wday/cxs/" in request.url:
            route.fulfill(status=status, content_type="application/json", body="{}")
        else:
            route.abort()
    page.route("**/*", handle)


GONE_AFTER_FETCH = """<html><body><p>Loading</p>
<script>fetch('/wday/cxs/copart/copart/job/x/AI-Engineer-Intern_JR113247').finally(() => {
document.body.innerHTML = "<h1>The page you are looking for doesn't exist.</h1>"; });</script></body></html>"""


@needs_chrome
def test_a_rate_limited_job_page_is_not_read_as_closed(ctx):
    from apply.adapters.base import FormNotFound, SiteBusy
    pg = ctx.new_page()
    serve_with_job_data(pg, GONE_AFTER_FETCH, 429)
    with pytest.raises(SiteBusy):
        wd.start(SafePage(pg, URL), URL)
    pg2 = ctx.new_page()                            # the job data says 404: the job really is gone
    serve_with_job_data(pg2, GONE_AFTER_FETCH, 404)
    with pytest.raises(FormNotFound) as e:
        wd.start(SafePage(pg2, URL), URL)
    assert not isinstance(e.value, SiteBusy)


def test_a_rate_limited_site_stays_in_take_over_and_is_not_skipped():
    from apply.adapters.base import SiteBusy
    from apply.prepare import SKIP_REASONS, _not_opened
    assert not _not_opened(SiteBusy("HTTP 429")).startswith(SKIP_REASONS)


STUCK_AFTER_SIGN_IN = """<html><body>
<div data-automation-id="progressBar"><div id="s" data-automation-id="progressBarActiveStep">current step 1 of 7 Create Account/Sign In</div></div>
<div class="loading"></div>
<script>setTimeout(() => { document.getElementById('s').innerText = 'current step 2 of 7 My Information'; }, 2500);</script>
</body></html>"""


@needs_chrome
def test_a_page_still_loading_on_the_account_step_after_sign_in_is_waited_for(ctx):
    pg = ctx.new_page()
    serve(pg, STUCK_AFTER_SIGN_IN)
    sp = SafePage(pg, URL)
    assert wd.current_step(pg) == "Create Account/Sign In" and not wd.on_account_step(pg)
    assert wd.leave_account_step(sp, URL, wait_s=10) == "My Information"


AUTO_PICK = """<html><body>
<div data-automation-id="formField-school"><label for="sch">School or University</label>
 <div data-automation-id="multiSelectContainer"><ul data-automation-id="selectedItemList" id="sel"></ul>
  <input id="sch" data-automation-id="searchBox" data-uxi-widget-type="selectinput"></div></div>
<script>document.getElementById('sch').addEventListener('keydown', e => {
  if (e.key !== 'Enter') return;
  const v = e.target.value; e.target.value = '';
  if (/urbana/i.test(v)) document.getElementById('sel').innerHTML =
    '<li data-automation-id="promptOption">University of Illinois at Urbana-Champaign</li>';
  else document.body.insertAdjacentHTML('beforeend', '<div role="listbox"><div role="option">No Items.</div></div>');
});</script></body></html>"""


@needs_chrome
def test_a_search_that_workday_picks_by_itself_is_taken(ctx):
    """Capital One, 2026-12-26: the only hit for "Urbana-Champaign" was chosen on Enter, with no list to click."""
    pg = ctx.new_page()
    serve(pg, AUTO_PICK)
    f = Field(key="school", label="School or University", kind="choice", widget="prompt", selector="#sch")
    got = wd.fill_prompt(SafePage(pg, URL), f, "University of Illinois Urbana-Champaign")
    assert got == "University of Illinois at Urbana-Champaign"
