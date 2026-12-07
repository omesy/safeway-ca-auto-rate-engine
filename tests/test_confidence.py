"""Part 2: confidence reflects what is unknown or inferred, names its cause, and does not depend on price_ranges."""
import pytest

from conftest import error_code, examples, quote

RIVIAN = {"effective_date": "2026-12-20", "garaging_zip": "90034",
          "drivers": [{"first_name": "Testa", "last_name": "Walkeleven", "date_of_birth": "1962-03-10",
                       "relation": "self", "marital_status": "single", "years_licensed": 40, "mvr_checked": True, "sr22": "no"}],
          "vehicles": [{"year": 2024, "make": "Rivian", "model": "R1S", "use": "commute", "annual_miles": 12000}],
          "coverages": {"bodily_injury_property_damage": "30/60/15"}}

# Levels before this change, for the keys that existed then (fees and UMPD entries are new).
EXAMPLE_LEVELS = {
    "walk11-full": {"vehicle 1 physical damage": "high", "vehicle 2 physical damage": "high",
                    "liability/UM/med": "high", "CDW": "high"},
    "student-good-student-med": {"liability/UM/med": "high"},
    "insured-daughter-three-vehicles": {"vehicle 1 physical damage": "high", "vehicle 2 physical damage": "high",
                                        "vehicle 3 physical damage": "high", "liability/UM/med": "high", "CDW": "high"},
}


@pytest.mark.parametrize("ranges", [True, False])
def test_no_mvr_refused_at_high_naming_mvr_checked(api, full, ranges):
    full["drivers"][0]["mvr_checked"] = False
    r = quote(api, {**full, "price_ranges": ranges, "min_confidence": "high"})
    assert r.status_code == 422, r.text
    assert error_code(r) == "below_min_confidence"
    assert "drivers[0].mvr_checked" in r.text


@pytest.mark.parametrize("ranges", [True, False])
def test_no_mvr_lowers_every_coverage_and_fees(api, full, ranges):
    full["drivers"][0]["mvr_checked"] = False
    c = quote(api, {**full, "price_ranges": ranges}).json()["summary"]["confidence"]
    for key in ("liability/UM/med", "vehicle 1 physical damage", "vehicle 2 physical damage", "fees"):
        assert c[key] == {"level": "medium", "because": ["drivers[0].mvr_checked=false"]}, key


def test_mvr_checked_stays_high(api, full):
    r = quote(api, {**full, "min_confidence": "medium"})
    assert r.status_code == 200
    assert r.json()["summary"]["confidence"]["liability/UM/med"] == {"level": "high", "because": []}


def test_liability_only_rivian_cites_group_fallback(api):
    j = quote(api, RIVIAN).json()
    liab = j["summary"]["confidence"]["liability/UM/med"]
    assert liab["level"] == "medium"
    assert any("make-level group" in b and "vehicles[0]" in b for b in liab["because"])
    assert not any(k.endswith("physical damage") for k in j["summary"]["confidence"])


def test_unrated_driver_gpa_reaches_every_vehicle(api, full):
    full["drivers"].append({"first_name": "Testb", "last_name": "Walkeleven", "date_of_birth": "2007-05-01",
                            "relation": "child", "marital_status": "single", "years_licensed": 2, "mvr_checked": True, "sr22": "no"})
    full["drivers"].append({"first_name": "Testc", "last_name": "Walkeleven", "date_of_birth": "1964-01-01",
                            "relation": "spouse", "marital_status": "married", "years_licensed": 40, "mvr_checked": True, "sr22": "no"})
    j = quote(api, full).json()
    c = j["summary"]["confidence"]
    assert c["liability/UM/med"]["level"] == "medium"
    assert c["fees"]["level"] == "high"


def test_missing_inputs_list_the_coverages_they_affect(api, full):
    full["drivers"][0]["mvr_checked"] = False
    missing = quote(api, full).json()["missing_inputs_that_could_change_price"]
    mvr = next(m for m in missing if m["input"].startswith("MVR"))
    assert set(mvr["affects"]) == {"liability/UM/med", "vehicle 1 physical damage", "vehicle 2 physical damage",
                                   "CDW", "fees"}
    assert all(m["affects"] for m in missing)


def test_examples_keep_their_confidence(api):
    for ex in examples(api):
        c = quote(api, ex["request"]).json()["summary"]["confidence"]
        assert {k: c[k]["level"] for k in EXAMPLE_LEVELS[ex["id"]]} == EXAMPLE_LEVELS[ex["id"]], ex["id"]
        assert all(e["level"] == "high" for k, e in c.items() if k not in EXAMPLE_LEVELS[ex["id"]]), ex["id"]


SITE = {"walk11-full": "1879.76", "student-good-student-med": "2348.88", "insured-daughter-three-vehicles": "5195.64"}
CDW_BASIS = "filed worksheet (manual p.123); live site matched at every deductible in walk 11"
CDW_WARN = "the filed rating examples show CDW as $0"


def test_walk11_meets_min_confidence_high(api):
    ex = next(x for x in examples(api) if x["id"] == "walk11-full")
    r = quote(api, {**ex["request"], "min_confidence": "high", "price_ranges": False})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["summary"]["total"] == SITE["walk11-full"]
    assert all(e["level"] == "high" for e in j["summary"]["confidence"].values())
    assert j["summary"]["confidence"]["CDW"]["because"] == [CDW_BASIS]
    assert any(CDW_WARN in w for w in j["warnings"])


def test_three_vehicle_meets_min_confidence_high(api):
    ex = next(x for x in examples(api) if x["id"] == "insured-daughter-three-vehicles")
    r = quote(api, {**ex["request"], "min_confidence": "high", "price_ranges": False})
    assert r.status_code == 200, r.text
    assert r.json()["summary"]["total"] == SITE["insured-daughter-three-vehicles"]
    assert all(e["level"] == "high" for e in r.json()["summary"]["confidence"].values())


def test_no_mvr_still_refused_at_high_after_cdw_raise(api, full):
    full["drivers"][0]["mvr_checked"] = False
    r = quote(api, {**full, "price_ranges": False, "min_confidence": "high"})
    assert r.status_code == 422 and error_code(r) == "below_min_confidence"
    assert [f["path"] for f in r.json()["error"]["fields"]] == ["drivers[0].mvr_checked"]


def test_example_prices_unchanged(api):
    for ex in examples(api):
        assert quote(api, ex["request"]).json()["summary"]["total"] == SITE[ex["id"]], ex["id"]
