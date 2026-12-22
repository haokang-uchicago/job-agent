import shutil
from pathlib import Path

import pytest

from apply.browser import NavigationBlocked, SafePage, SubmitBlocked, allowed_url, browser

CHROME = Path("/Applications/Google Chrome.app")
pytestmark = pytest.mark.skipif(not (CHROME.exists() or shutil.which("chrome") or shutil.which("google-chrome")),
                                reason="needs Google Chrome installed")
PAGE = (Path(__file__).parent / "fixtures" / "forms" / "guard.html").read_text()
URL = "https://boards.greenhouse.io/test/jobs/1"


@pytest.fixture
def page(tmp_path):
    with browser(visible=False, profile_dir=tmp_path / "profile", banner=True) as ctx:
        pg = ctx.new_page()
        pg.route(URL, lambda route: route.fulfill(status=200, content_type="text/html", body=PAGE))
        sp = SafePage(pg, URL, shots_dir=tmp_path / "shots")
        sp.goto(URL)
        yield sp, ctx


def test_safe_click_refuses_submit_controls_but_clicks_others(page):
    sp, _ = page
    with pytest.raises(SubmitBlocked):
        sp.click(sp.page.locator("#go"))
    with pytest.raises(SubmitBlocked):
        sp.click(sp.page.locator("#apply"))
    sp.click(sp.page.locator("#next"))
    assert sp.page.inner_text("#out") == "next clicked"


def test_in_page_lock_stops_a_raw_click_enter_and_js_submit(page):
    sp, _ = page
    sp.page.locator("#go").click()                                  # bypassing SafePage on purpose
    sp.page.locator("#name").fill("x")
    sp.page.locator("#name").press("Enter")
    sp.page.evaluate("document.getElementById('f').submit(); document.getElementById('f').requestSubmit()")
    assert sp.page.url == URL and sp.blocked_submits() == 4         # still on the form, nothing sent


def test_enter_only_in_comboboxes(page):
    sp, _ = page
    with pytest.raises(SubmitBlocked):
        sp.press(sp.page.locator("#name"), "Enter")
    sp.press(sp.page.locator("#combo"), "Enter")                     # allowed: picks an option


def test_request_lock_aborts_background_submissions(page):
    sp, ctx = page
    result = sp.page.evaluate("""async () => {
        try { await fetch('https://boards.greenhouse.io/test/api/submit', {method: 'POST', body: '{}'}); return 'sent'; }
        catch (e) { return 'blocked'; } }""")
    assert result == "blocked" and any("/test/api/submit" in b for b in ctx.request_guard.blocked)


def test_navigation_only_to_the_job_and_hiring_systems(page):
    sp, _ = page
    with pytest.raises(NavigationBlocked):
        sp.goto("https://www.linkedin.com/in/someone")
    assert allowed_url("https://jobs.lever.co/acme/1/apply", URL) and allowed_url("https://jobs.ashbyhq.com/a/b", URL)
    assert not allowed_url("https://evil.example/greenhouse.io", URL)


def test_banner_and_screenshot(page):
    sp, _ = page
    assert "请不要点这个窗口" in sp.page.inner_text("#__agentBanner")
    shot = sp.screenshot("form page")
    assert shot.name == "01_form-page.png" and shot.stat().st_size > 1000


def test_screenshots_do_not_overwrite_earlier_ones(tmp_path):
    from apply.browser import SafePage
    (tmp_path / "01_filled.png").write_bytes(b"x")
    (tmp_path / "02_before_submit.png").write_bytes(b"x")

    class P:
        def screenshot(self, path, full_page=True):
            Path(path).write_bytes(b"png")
    sp = SafePage(P(), "https://jobs.ashbyhq.com/acme/1", shots_dir=tmp_path)
    assert sp.screenshot("submitted").name == "03_submitted.png"
