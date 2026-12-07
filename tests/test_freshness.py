"""Filing freshness is its own signal: it never lowers coverage confidence, and only require_current_filing refuses."""
import json
import logging
from datetime import date

import pytest

from conftest import ROOT, error_code, examples, quote

REAL = json.loads((ROOT / "data/filing_catalog.json").read_text())["refreshed"]
EXAMPLE_CONFIDENCE = {
    "walk11-full": {"vehicle 1 physical damage": "high", "vehicle 2 physical damage": "high",
                    "liability/UM/med": "high", "CDW": "high", "fees": "high"},
    "student-good-student-med": {"liability/UM/med": "high", "fees": "high"},
    "insured-daughter-three-vehicles": {"vehicle 1 physical damage": "high", "vehicle 2 physical damage": "high",
                                        "vehicle 3 physical damage": "high", "liability/UM/med": "high",
                                        "CDW": "high", "UMPD": "high", "fees": "high"},
}


@pytest.fixture
def real_catalog(monkeypatch):
    from engine import rating
    monkeypatch.setitem(rating.CATALOG, "refreshed", REAL)


def on(monkeypatch, today, checked):
    from engine import rating
    from service import validation
    monkeypatch.setattr(validation, "today", lambda: date.fromisoformat(today))
    monkeypatch.setitem(rating.CATALOG, "refreshed", checked)


def test_examples_keep_input_confidence_against_real_catalog(api, real_catalog):
    for ex in examples(api):
        j = quote(api, ex["request"]).json()
        conf = j["summary"]["confidence"]
        assert {k: e["level"] for k, e in conf.items()} == EXAMPLE_CONFIDENCE[ex["id"]], ex["id"]
        assert not any("catalog" in b for e in conf.values() for b in e["because"]), ex["id"]
        if "CDW" in conf:
            assert conf["CDW"] == {"level": "high", "because": [
                "filed worksheet (manual p.123); live site matched at every deductible in walk 11"]}
        f = j["filing_freshness"]
        assert f["status"] == "unverified" and f["catalog_checked"] == REAL and f["quote_after_check"] is True
        assert f["how_to_refresh"] == ("run a SERFF search for Safeway (NAIC 12521), then scripts/serff_watch.py on "
                                       "the results")
        assert any("newer approved Safeway filing may exist" in w for w in j["warnings"])


def test_min_confidence_high_not_affected_by_freshness(api, real_catalog):
    ex = next(x for x in examples(api) if x["id"] == "student-good-student-med")
    r = quote(api, {**ex["request"], "min_confidence": "high"})
    assert r.status_code == 200, r.text
    assert r.json()["filing_freshness"]["status"] == "unverified"


def test_no_mvr_refusal_cites_only_mvr(api, full, real_catalog):
    full["drivers"][0]["mvr_checked"] = False
    r = quote(api, {**full, "price_ranges": False, "min_confidence": "high"})
    assert r.status_code == 422 and error_code(r) == "below_min_confidence"
    e = r.json()["error"]
    assert [f["path"] for f in e["fields"]] == ["drivers[0].mvr_checked"]
    assert "catalog" not in r.text and "effective_date" not in json.dumps(e["details"])


def test_require_current_filing_refused_against_real_catalog(api, full, real_catalog):
    r = quote(api, {**full, "require_current_filing": True})
    assert r.status_code == 422 and error_code(r) == "filing_unverified"
    e = r.json()["error"]
    assert e["details"]["filing_freshness"]["status"] == "unverified"
    assert "scripts/serff_watch.py" in e["details"]["filing_freshness"]["how_to_refresh"]
    assert "scripts/serff_watch.py" in e["message"] and e["fields"][0]["path"] == "effective_date"


def test_require_current_filing_priced_with_catalog_checked_today(api, full, monkeypatch):
    on(monkeypatch, "2026-12-20", "2026-12-20")
    r = quote(api, {**full, "require_current_filing": True})
    assert r.status_code == 200, r.text
    assert r.json()["filing_freshness"]["status"] == "current"


def test_fresh_catalog_is_current_without_warning(api, full, monkeypatch):
    on(monkeypatch, "2026-12-20", "2026-12-20")
    j = quote(api, full).json()
    f = j["filing_freshness"]
    assert (f["status"], f["quote_after_check"], f["age_days"]) == ("current", False, 0)
    assert not any("filing" in w.lower() and "catalog" in w.lower() for w in j["warnings"])


def test_old_catalog_unverified_even_for_earlier_quote(api, full, monkeypatch):
    on(monkeypatch, "2027-02-01", "2026-12-20")
    j = quote(api, full).json()
    f = j["filing_freshness"]
    assert (f["status"], f["quote_after_check"], f["age_days"]) == ("unverified", False, 43)
    assert "43 days ago" in f["message"] and any("43 days ago" in w for w in j["warnings"])


def test_catalog_30_days_old_is_still_current(api, full, monkeypatch):
    on(monkeypatch, "2027-01-19", "2026-12-20")
    assert quote(api, full).json()["filing_freshness"]["status"] == "current"


def test_future_dated_catalog_is_a_data_error(api, full, monkeypatch, caplog):
    on(monkeypatch, "2026-12-06", "2026-12-31")
    full["effective_date"] = "2026-12-20"
    with caplog.at_level(logging.ERROR, logger="engine.rating"):
        j = quote(api, full).json()
    f = j["filing_freshness"]
    assert f["status"] == "unverified" and "in the future (data error)" in f["message"]
    assert any("is after today" in r.message for r in caplog.records)
    assert quote(api, {**full, "require_current_filing": True}).status_code == 422
    c = api.get("/v1/version").json()["filing_catalog"]
    assert c["stale"] is True and c["future_dated"] is True


def test_pinned_fixture_is_not_future_dated():
    from engine import rating
    from service import validation
    assert date.fromisoformat(rating.CATALOG["refreshed"]) <= validation.today()
