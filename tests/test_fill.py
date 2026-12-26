"""Filling a form (phase 4 step ④) on a made-up page whose scripts copy how each system's pickers
behave. Nothing goes to a real site."""
import shutil
from pathlib import Path

import pytest

from apply.adapters.base import Adapter
from apply.answers import Answer, Plan
from apply.browser import SafePage, browser
from apply.fill import best_option, fill_form, to_mdy

FX = Path(__file__).parent / "fixtures" / "forms"
CHROME = Path("/Applications/Google Chrome.app")
needs_chrome = pytest.mark.skipif(not (CHROME.exists() or shutil.which("chrome") or shutil.which("google-chrome")),
                                  reason="needs Google Chrome installed")
URL = "https://boards.greenhouse.io/test/jobs/2"


def test_best_option():
    assert best_option("University of Chicago", ["Chicago State University", "University of Chicago", "University of Illinois Chicago"]) == 1
    assert best_option("Masters", ["Bachelor", "Masters", "PhD"]) == 1
    assert best_option("United States", ["United States +1", "United States Minor Outlying Islands +1"]) == 0
    assert best_option("University of Chicago", ["University of Chicago\nUnited States\nuchicago.edu", "The Chicago School"]) == 0
    assert best_option("Yes", ["No"]) is None
    uiuc = ["University of Illinois at Chicago", "University of Illinois at Urbana-Champaign", "Illinois State University"]
    assert best_option("University of Illinois Urbana-Champaign", uiuc) == 1    # Capital One adds "at"
    assert best_option("University of Illinois Chicago", ["University of Illinois at Urbana-Champaign"]) is None


def test_dates():
    assert to_mdy("2027-09") == ("09/01/2027", "no day in the answer: used the 1st")
    assert to_mdy("2027-09-15") == ("09/15/2027", "")


def A(key, value=None, values=(), kind="text", status="ok", source="kb_exact"):
    return Answer(key=key, label=key, kind=kind, value=value, values=list(values), status=status, source=source)


@pytest.fixture
def sp(tmp_path):
    with browser(visible=False, profile_dir=tmp_path / "profile") as ctx:
        pg = ctx.new_page()
        html = (FX / "widgets.html").read_text()
        pg.route(URL, lambda route: route.fulfill(status=200, content_type="text/html", body=html))
        s = SafePage(pg, URL, shots_dir=tmp_path / "shots")
        s.goto(URL)
        yield s


@needs_chrome
def test_fill_every_kind_of_control_and_check_it(sp, tmp_path):
    resume, letter = tmp_path / "Alex_Example_Resume.pdf", tmp_path / "Alex_Example_Cover_Letter.pdf"
    resume.write_bytes(b"%PDF-1.4 test"), letter.write_bytes(b"%PDF-1.4 test")
    a = Adapter()
    form = a.read(sp)
    keys = [f.key for f in form.fields]
    assert {"first_name", "deg", "auth", "langs[]", "terms", "q_sponsor", "school--0", "grad", "resume"} <= set(keys)
    plan = Plan(answers=[
        A("first_name", "Alex"), A("email", "alex@example.com", kind="email"), A("phone", "+1 (555) 010-0000", kind="phone"),
        A("why", "Because the work is about forecasting.", kind="long_text", source="generated"),
        A("deg", "Masters", kind="choice"), A("auth", "No", kind="choice"), A("langs[]", values=["English", "Mandarin"], kind="multi_choice"),
        A("q_sponsor", "Yes", kind="choice"), A("school--0", "University of Chicago", kind="choice"),
        A("grad", "2027-09", kind="date"), A("resume", "resume", kind="file", source="file"),
        A("cover_letter", "cover_letter", kind="file", source="file"),
        A("terms", status="blank", source="none"),
    ] + [A(f.key, status="blank", source="none") for f in form.fields if f.key not in
         {"first_name", "email", "phone", "why", "deg", "auth", "langs[]", "q_sponsor", "school--0", "grad", "resume", "cover_letter", "terms"}])
    # the yes/no question is read from the page as its hidden box; answer it as yes/no buttons
    yn = next((f for f in form.fields if f.key == "yn1"), None)
    if yn is not None:
        form.fields[form.fields.index(yn)] = yn.model_copy(update={"widget": "yesno", "kind": "choice", "selector": '[data-field-path="yn1"]',
                                                                  "options": ["Yes", "No"]})
        plan.answers = [x for x in plan.answers if x.key != "yn1"] + [A("yn1", "No", kind="choice")]

    def planner(new_form):
        return Plan(answers=[A(f.key, "On F-1 with CPT") for f in new_form.fields])

    final_form, final_plan, rep = fill_form(sp, form, plan, {"resume": resume, "cover_letter": letter},
                                            reread=lambda: a.read(sp), planner=planner)
    bad = [(f.key, f.wanted, f.got, f.note) for f in rep.problems]
    assert bad == []
    assert rep.new_fields == ["why_not"] and final_plan.get("why_not").value == "On F-1 with CPT"     # appeared after "No"
    got = {f.key: f.got for f in rep.filled}
    assert got["deg"] == "Masters" and got["auth"] == ["No"] and got["langs[]"] == ["English", "Mandarin"]
    assert got["school--0"] == "University of Chicago" and got["q_sponsor"] == "Yes" and got["grad"] == "09/01/2027"
    assert got["resume"] == "Alex_Example_Resume.pdf" and got["yn1"] == "No"
    assert any("used the 1st" in p for p in final_plan.get("grad").problems)
    assert rep.missing_required == []
    assert rep.screenshots and Path(rep.screenshots[0]).exists()
    assert rep.blocked_submits == 0 and rep.blocked_requests == [] and sp.page.url == URL      # still on the form, nothing sent
    assert sp.page.locator("#terms").is_checked() is False                                     # left blank: not ticked


@needs_chrome
def test_missing_and_impossible_answers_are_reported(sp, tmp_path):
    form = Adapter().read(sp)
    sp.page.evaluate("document.getElementById('why').value = 'set by the page'")     # a page that fills a box by itself
    plan = Plan(answers=[A("first_name", "Alex"), A("deg", "Associate", kind="choice"), A("why", status="blank", source="none"),
                         A("school--0", "Nowhere College", kind="choice"), A("resume", "resume", kind="file", source="file"),
                         A("auth", status="ask", source="none")])
    final_form, final_plan, rep = fill_form(sp, form, plan, {}, shot=None)
    notes = {f.key: f.note for f in rep.problems}
    assert "no resume file to attach yet" in notes["resume"]
    for key, options in (("deg", ["Bachelor", "Masters", "PhD"]), ("school--0", [])):
        a = final_plan.get(key)                         # not on the list: the user picks (kb_pending, step ⑤)
        assert a.status == "ask" and "not on this form's list" in a.note and a.value is None
        if options:
            assert final_form.get(key).options == options
    missing = set(rep.missing_required)
    assert {"Are you authorized to work in the US?", "Email", "Degree level", "School", "Resume/CV"} <= missing
    assert "First Name" not in missing
    assert rep.page_filled == ["Why us?: set by the page"]


def test_a_field_that_fails_once_is_tried_again(monkeypatch):
    """A page that redraws while a box is checked (a survey shown just now): one more try after it settles."""
    import apply.fill as FILL
    from apply.answers import Answer, Plan
    from apply.form import Field, Form
    calls = {"n": 0}

    def flaky(sp, f, a, files, chooser=None):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("element was detached")
        return ""
    monkeypatch.setattr(FILL, "fill_field", flaky)
    monkeypatch.setattr(FILL, "read_back", lambda sp, f: ["No"])

    class Page:
        context = None

    class SP:
        page = Page()

        def wait(self, ms):
            pass

        def blocked_submits(self):
            return 0

        def blocked_log(self):
            return []
    f = Field(key="vet", label="Veteran?", kind="choice", widget="radio", options=["Yes", "No"], selector="#v")
    plan = Plan(answers=[Answer(key="vet", label="Veteran?", kind="choice", value="No", source="kb_exact")])
    _, plan, rep = FILL.fill_form(SP(), Form(ats="lever", url="u", fields=[f]), plan, {}, shot=None)
    assert calls["n"] == 2 and plan.answers[0].problems == [] and rep.filled[0].ok


def test_the_option_chooser_sees_the_saved_answer_with_its_notes(monkeypatch):
    """A saved answer may say what to pick when the list lacks it ("if the list has no Data Science:
    Physical Sciences"); the model choosing from the list sees it, not only the short text typed."""
    import apply.fill as FILL
    from apply.answers import Answer
    from apply.form import Field
    seen = {}

    def combobox(sp, f, text, chooser=None):
        seen["typed"] = text
        seen["asked"] = chooser(f, text, ["Physical Sciences", "Physics"]) if chooser else None
        return "Physical Sciences", True
    monkeypatch.setattr(FILL, "_combobox", combobox)
    f = Field(key="d", label="Discipline", kind="choice", widget="combobox", selector="#d", searchable=True, section="Education")
    a = Answer(key="d", label="Discipline", kind="choice", value="Data Science", source="kb_semantic",
               kb_answer="Data Science (if the list has no Data Science: Physical Sciences)")
    got = []
    page = type("Page", (), {"locator": lambda self, sel: type("L", (), {"first": None})()})()
    sp = type("SP", (), {"page": page})()
    FILL.fill_field(sp, f, a, {}, chooser=lambda f_, text, opts: got.append(text) or 0)
    assert seen["typed"] == "Data Science"
    assert got == ["Data Science (the candidate's saved answer: Data Science (if the list has no Data Science: Physical Sciences))"]
    a.sensitive, got[:] = True, []
    FILL.fill_field(sp, f, a, {}, chooser=lambda f_, text, opts: got.append(text) or 0)
    assert got == []                                       # sensitive: no model choosing at all


def test_salary_answers_carry_the_number_for_number_only_boxes():
    from apply.answers import _salary_numbers
    from kb.store import Entry
    e = Entry(id=1, category="standard", company=None, question="Desired compensation (box takes numbers only)",
              answer="45", sensitive=True, use_count=0)
    words = Answer(key="c", label="What is your desired compensation?", kind="text", value="Negotiable")
    already = Answer(key="d", label="Desired salary", kind="text", value="$45/h")
    other = Answer(key="e", label="Why us?", kind="text", value="Negotiable")
    _salary_numbers([words, already, other], [e])
    assert words.digits_only == "45" and already.digits_only is None and other.digits_only is None


@needs_chrome
def test_a_box_that_keeps_digits_only_gets_the_number(tmp_path):
    from apply.form import Field
    from apply.fill import fill_field
    html = """<html><body><input type="text" id="comp"
      oninput="this.value = this.value.replace(/[^0-9]/g, '')"></body></html>"""
    with browser(visible=False, profile_dir=tmp_path / "profile") as ctx:
        pg = ctx.new_page()
        pg.route(URL, lambda route: route.fulfill(status=200, content_type="text/html", body=html))
        s = SafePage(pg, URL, shots_dir=tmp_path / "shots")
        s.goto(URL)
        f = Field(key="comp", label="What is your desired compensation?", kind="text", widget="input",
                  selector="#comp", required=True)
        a = Answer(key="comp", label=f.label, kind="text", value="Negotiable", digits_only="45")
        note = fill_field(s, f, a, {})
        assert pg.locator("#comp").input_value() == "45" and a.value == "45" and "numbers only" in note
        b = Answer(key="comp", label=f.label, kind="text", value="50", digits_only="45")
        fill_field(s, f, b, {})
        assert pg.locator("#comp").input_value() == "50"


@needs_chrome
def test_a_box_ticked_earlier_that_is_not_the_answer_is_unticked(sp):
    from apply.fill import fill_field
    form = Adapter().read(sp)
    f = form.get("langs[]")
    sp.page.locator("input[name='langs[]'][value=fr]").check()          # e.g. saved by the site from an earlier try
    a = Answer(key=f.key, label=f.label, kind="multi_choice", values=["English"])
    fill_field(sp, f, a, {})
    assert sp.page.locator("input[name='langs[]'][value=en]").is_checked()
    assert not sp.page.locator("input[name='langs[]'][value=fr]").is_checked()
