"""Part 5: the web page in a real browser (Playwright, Chromium): sticky total equals the API total for every
example at mobile and desktop widths, no horizontal overflow, labels, decline banner, inline field errors."""
import json
import socket
import subprocess
import sys
import time
import urllib.request
from decimal import Decimal

import pytest

from conftest import ROOT

sync_api = pytest.importorskip("playwright.sync_api")
WIDTHS = {"mobile": (375, 812), "tablet": (768, 1024), "laptop": (1024, 768), "desktop": (1280, 900)}


def money(x):
    return f"${Decimal(x):,.2f}"


@pytest.fixture(scope="module")
def server():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "service.app:app", "--port", str(port), "--log-level", "warning"],
                            cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            urllib.request.urlopen(base + "/v1/health", timeout=1)
            break
        except OSError:
            time.sleep(0.1)
    yield base
    proc.terminate()
    proc.wait(10)


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


def api(base, path, body=None):
    req = urllib.request.Request(base + path, data=json.dumps(body).encode() if body else None,
                                 headers={"content-type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        return json.loads(e.read())


def no_overflow(page):
    w = page.evaluate("[document.documentElement.scrollWidth, document.documentElement.clientWidth]")
    assert w[0] == w[1], f"page is {w[0]}px wide in a {w[1]}px viewport"


def open_page(browser, base, width):
    page = browser.new_page(viewport={"width": WIDTHS[width][0], "height": WIDTHS[width][1]})
    page.goto(base + "/")
    page.wait_for_selector("#example option:nth-child(2)", state="attached")
    return page


def quote_example(page, ex_id):
    page.select_option("#example", ex_id)
    page.click("#go")
    page.wait_for_selector("#sticky-total")


EXAMPLE_IDS = ["walk11-full", "student-good-student-med", "insured-daughter-three-vehicles"]


@pytest.mark.parametrize("width", ["mobile", "desktop"])
@pytest.mark.parametrize("ex_id", EXAMPLE_IDS)
def test_example_sticky_total_matches_api(browser, server, width, ex_id):
    ex = next(x for x in api(server, "/v1/examples") if x["id"] == ex_id)
    want = api(server, "/v1/quote?include_trace=false", ex["request"])["summary"]["total"]
    page = open_page(browser, server, width)
    no_overflow(page)
    quote_example(page, ex_id)
    assert page.text_content("#sticky-total") == money(want)
    assert "Matches Safeway's site on" in page.text_content("#sticky-site")
    assert page.is_visible("#sticky-total")
    no_overflow(page)
    page.close()


@pytest.mark.parametrize("width", list(WIDTHS))
def test_no_horizontal_overflow(browser, server, width):
    page = open_page(browser, server, width)
    no_overflow(page)
    quote_example(page, "insured-daughter-three-vehicles")
    no_overflow(page)
    for el in page.query_selector_all("details"):
        el.evaluate("d => d.open = true")
    no_overflow(page)
    page.close()


def test_sticky_summary_stays_in_view(browser, server):
    page = open_page(browser, server, "desktop")
    quote_example(page, "walk11-full")
    page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    box = page.query_selector("#summary").bounding_box()
    assert box["y"] <= 1 and page.is_visible("#sticky-total")
    page.close()


def test_example_keeps_years_with_safeway(browser, server):
    page = open_page(browser, server, "desktop")
    page.select_option("#example", "walk11-full")
    assert page.input_value('[data-path="renewal_years"]') == "0"
    page.close()


def test_footer_and_labels(browser, server):
    page = open_page(browser, server, "mobile")
    assert page.text_content("#privacy") == ("Prices are computed locally. VIN decoding sends only the VIN to NHTSA "
                                             "(vPIC); nothing is sent to Safeway.")
    unlabeled = page.evaluate("""[...document.querySelectorAll('input, select')]
        .filter(e => !(e.labels && e.labels.length) && !e.getAttribute('aria-label')).map(e => e.outerHTML)""")
    assert unlabeled == []
    page.close()


def test_decline_banner_and_allow_option(browser, server):
    page = open_page(browser, server, "desktop")
    page.select_option("#example", "walk11-full")
    page.click("text=+ Add violation or accident")
    page.select_option('[data-path="drivers[0].incidents[0].kind"]', "accident_bi")
    page.fill('[data-path="drivers[0].incidents[0].date"]', "2025-02-10")
    page.click("text=+ Add violation or accident")
    page.select_option('[data-path="drivers[0].incidents[1].kind"]', "accident_bi")
    page.fill('[data-path="drivers[0].incidents[1].date"]', "2025-06-15")
    page.click("#go")
    banner = page.wait_for_selector(".decline[role=alert]")
    assert "would decline this risk" in banner.text_content() and "p.2 'Unacceptable Drivers'" in banner.text_content()
    assert not page.is_visible("#sticky-total")
    page.check('[data-path="allow_ineligible"]')
    page.click("#go")
    page.wait_for_selector("#sticky-total")
    assert "Would be declined" in page.text_content("#sticky-eligibility")
    assert page.query_selector("#summary .decline[role=alert]")
    page.close()


def test_field_error_shown_next_to_input(browser, server):
    page = open_page(browser, server, "mobile")
    page.select_option("#example", "walk11-full")
    page.fill('[data-path="drivers[0].years_licensed"]', "70")
    page.click("#go")
    page.wait_for_selector(".ferr")
    el = page.query_selector('[data-path="drivers[0].years_licensed"]')
    assert el.get_attribute("aria-invalid") == "true"
    msg = page.query_selector("#" + el.get_attribute("aria-describedby"))
    assert "impossible for age 64" in msg.text_content() and msg.get_attribute("role") == "alert"
    no_overflow(page)
    page.close()


def test_visible_focus_state(browser, server):
    page = open_page(browser, server, "desktop")
    page.keyboard.press("Tab")
    page.keyboard.press("Tab")
    focused = page.evaluate("""(() => { const e = document.activeElement, s = getComputedStyle(e);
        return [e.tagName, e.textContent, s.outlineStyle, s.outlineWidth]; })()""")
    assert focused == ["BUTTON", "Blank form", "solid", "3px"]
    page.close()


def test_banner_names_vehicle_coverage_and_rule(browser, server):
    page = open_page(browser, server, "desktop")
    quote_example(page, "insured-daughter-three-vehicles")
    items = page.query_selector_all("#rvp-banner li")
    assert len(items) == 1
    text = items[0].text_content()
    assert text.startswith("Vehicle 3: UMPD added - UW guide p.15 rule 7: if any vehicle has CDW or UMPD, all must"), text
    assert items[0].query_selector("b").text_content() == "added"
    assert "requested: none" in text and "$3,500 limit" in text, text
    assert "(requested: none · priced: $3,500 limit)" in text, text
    assert " NO" not in text and "3500" not in text, text
    # API keeps the raw machine values
    rvp = next(x for x in api(server, "/v1/quote", next(
        e for e in api(server, "/v1/examples") if e["id"] == "insured-daughter-three-vehicles")["request"])
               ["requested_vs_priced"] if isinstance(x, dict) and x.get("coverage") == "UMPD")
    assert (rvp["requested"], rvp["priced"]) == ("NO", "3500")
    page.close()


@pytest.mark.parametrize("width", list(WIDTHS))
@pytest.mark.parametrize("ex_id", EXAMPLE_IDS)
def test_sticky_summary_compact(browser, server, width, ex_id):
    page = open_page(browser, server, width)
    quote_example(page, ex_id)
    vw, vh = WIDTHS[width]
    m = page.evaluate("""(() => {
        const b = document.getElementById('summary');
        const skip = new Set(['sticky-cause']);
        const overflow = [...b.querySelectorAll('*')].filter(el => el.id !== 'sticky-cause'
            && ![...el.querySelectorAll('#sticky-cause')].length
            && el.scrollWidth > el.clientWidth + 1)
            .map(el => [el.id || el.className || el.tagName, el.scrollWidth, el.clientWidth, (el.textContent || '').slice(0, 40)]);
        return [b.getBoundingClientRect().height, b.scrollHeight, overflow,
                (document.getElementById('sticky-eligibility') || {}).textContent,
                (document.getElementById('sticky-filing') || {}).textContent,
                (document.getElementById('sticky-site') || {}).textContent];
    })()""")
    assert m[0] <= 0.3 * vh and m[1] <= 0.3 * vh, f"summary {m[0]}px / content {m[1]}px in a {vh}px viewport at {vw}px"
    assert m[2] == [], f"truncated inside sticky summary at {vw}px: {m[2]}"
    assert (("Eligible" in (m[3] or "") or "declined" in (m[3] or "")) and "…" not in (m[3] or "")), m[3]
    assert m[4] == "Filing unverified - catalog checked 2026-10-02"
    if m[5]:
        assert "…" not in m[5] and ("Matches Safeway" in m[5] or "Differs from Safeway" in m[5]), m[5]
    conf = page.text_content("#sticky-confidence")
    assert "catalog" not in conf
    if conf == "All coverages: high confidence":
        assert page.query_selector("#sticky-why") is None
    else:
        cause_el = page.query_selector("#sticky-cause")
        cause = cause_el.text_content() if cause_el else ""
        assert conf.startswith("Lowest confidence: ") and len(cause) <= 60
    no_overflow(page)
    page.close()


def test_why_link_scrolls_to_step_7(browser, server):
    page = open_page(browser, server, "desktop")
    quote_example(page, "walk11-full")
    page.uncheck('[data-path="drivers[0].mvr_checked"]') if page.is_checked('[data-path="drivers[0].mvr_checked"]') else None
    # force medium confidence so the why link appears
    page.evaluate("""() => { const e = document.querySelector('[data-path="drivers[0].mvr_checked"]');
        if (e && e.checked) { e.checked = false; e.dispatchEvent(new Event('change', {bubbles:true})); } }""")
    page.click("#go")
    page.wait_for_selector("#sticky-why")
    page.click("#sticky-why")
    page.wait_for_timeout(300)
    top = page.evaluate("document.getElementById('step-uncertain').getBoundingClientRect().top")
    bottom = page.evaluate("document.getElementById('summary').getBoundingClientRect().bottom")
    assert bottom <= top < WIDTHS["desktop"][1]
    page.close()


@pytest.mark.parametrize("width", ["mobile", "desktop"])
def test_confidence_level_cells_do_not_wrap(browser, server, width):
    page = open_page(browser, server, width)
    quote_example(page, "walk11-full")
    lines = page.evaluate("""[...document.querySelectorAll('table.conf td.lvl')].map(td => {
        const r = document.createRange(); r.selectNodeContents(td);
        return new Set([...r.getClientRects()].map(x => Math.round(x.top))).size; })""")
    assert lines and all(n == 1 for n in lines), lines
    no_overflow(page)
    page.close()


def test_sticky_all_high_vs_medium(browser, server):
    page = open_page(browser, server, "desktop")
    quote_example(page, "walk11-full")
    assert page.text_content("#sticky-confidence") == "All coverages: high confidence"
    page.evaluate("""() => { const e = document.querySelector('[data-path="drivers[0].mvr_checked"]');
        e.checked = false; e.dispatchEvent(new Event('change', {bubbles:true})); }""")
    page.click("#go")
    page.wait_for_selector("#sticky-cause")
    conf = page.text_content("#sticky-confidence")
    assert conf.startswith("Lowest confidence: medium")
    assert "drivers[0].mvr_checked" in conf
    page.close()


def test_sr22_form_visible_only_when_yes(browser, server):
    page = open_page(browser, server, "desktop")
    quote_example(page, "walk11-full")
    assert page.query_selector('[data-path="drivers[0].sr22_form"]') is None
    page.select_option('[data-path="drivers[0].sr22"]', "yes")
    page.wait_for_selector('[data-path="drivers[0].sr22_form"]')
    assert page.query_selector('[data-path="drivers[0].sr22_form"]')
    page.select_option('[data-path="drivers[0].sr22"]', "no")
    page.wait_for_timeout(100)
    assert page.query_selector('[data-path="drivers[0].sr22_form"]') is None
    page.close()
