"""SR-22 filing fee (UW guide p.8) and prior_insurance informational notes (docs/rules_sr22_prior_insurance.md)."""
import copy

import pytest

from conftest import error_code, examples, quote

SITE = {"walk11-full": "1879.76", "student-good-student-med": "2348.88", "insured-daughter-three-vehicles": "5195.64"}
PRIOR_INFO = "contain no prior-insurance factor and observed walk prices match the filed rate"


def test_sr22_missing_is_invalid_input(api, full):
    del full["drivers"][0]["sr22"]
    r = quote(api, full)
    assert r.status_code == 422 and error_code(r) == "invalid_input"
    assert any(f["path"] == "drivers[0].sr22" for f in r.json()["error"]["fields"]), r.text


def test_sr22_yes_without_form_is_422(api, full):
    full["drivers"][0]["sr22"] = "yes"
    full["drivers"][0].pop("sr22_form", None)
    full["prior_insurance"] = {"status": "continuous", "proof_available": True}
    r = quote(api, full)
    assert r.status_code == 422 and error_code(r) == "invalid_input"
    f = next(x for x in r.json()["error"]["fields"] if x["path"] == "drivers[0].sr22_form")
    assert "owner or operator: $30" in f["message"] and "broad: $60" in f["message"] and "UW guide p.8" in f["message"]


@pytest.mark.parametrize("form,amt,total", [("owner", "30", "1909.76"), ("operator", "30", "1909.76"),
                                            ("broad", "60", "1939.76")])
def test_sr22_yes_with_form_adds_named_fee(api, full, form, amt, total):
    full["prior_insurance"] = {"status": "continuous", "proof_available": True}
    full["drivers"][0]["sr22"] = "yes"
    full["drivers"][0]["sr22_form"] = form
    j = quote(api, {**full, "price_ranges": False}, include_trace="true").json()
    assert j["summary"]["total"] == total
    assert abs(float(j["summary"]["total_fees"]) - (33.76 + float(amt))) < 0.005
    lines = j["summary"]["fee_lines"]
    sr = next(x for x in lines if "SR-22 filing fee" in x["name"])
    assert amt in sr["amount"] or float(sr["amount"]) == float(amt)
    assert "Financial Responsibility" in (sr["source"] or "") or "p.8" in (sr["source"] or "")
    assert any("SR-22 filing fee" in (t.get("step") or "") for t in j["trace"])


@pytest.mark.parametrize("sr22", ["no", "unknown"])
def test_sr22_form_without_yes_is_422(api, full, sr22):
    full["drivers"][0]["sr22"] = sr22
    full["drivers"][0]["sr22_form"] = "owner"
    r = quote(api, full)
    assert r.status_code == 422 and error_code(r) == "invalid_input"
    f = next(x for x in r.json()["error"]["fields"] if x["path"] == "drivers[0].sr22_form")
    assert f["message"] == "sr22_form is only valid when sr22 is yes"


def test_sr22_no_same_price(api, full):
    full["drivers"][0]["sr22"] = "no"
    full["drivers"][0].pop("sr22_form", None)
    full["prior_insurance"] = {"status": "continuous", "proof_available": True}
    j = quote(api, {**full, "price_ranges": False}).json()
    assert j["summary"]["total"] == SITE["walk11-full"]
    assert not any("SR-22" in x["name"] for x in j["summary"]["fee_lines"])


def test_sr22_unknown_unchanged(api, full):
    full["drivers"][0]["sr22"] = "unknown"
    full["drivers"][0].pop("sr22_form", None)
    full["prior_insurance"] = {"status": "continuous", "proof_available": True}
    j = quote(api, {**full, "price_ranges": True}).json()
    assert j["summary"]["total"] == SITE["walk11-full"]
    assert j["summary"]["confidence"]["fees"]["level"] == "medium"
    assert any("sr22" in m["input"] for m in j["missing_inputs_that_could_change_price"])
    sr_ranges = [r for r in j["ranges"] if r["field"] == "drivers[0].sr22"]
    assert len(sr_ranges) >= 2
    totals = {sc["total"] for r in sr_ranges for sc in r["scenarios"] if sc.get("label") != "as priced"}
    assert any(abs(float(t) - (float(SITE["walk11-full"]) + 30)) < 0.005 for t in totals)
    assert any(abs(float(t) - (float(SITE["walk11-full"]) + 60)) < 0.005 for t in totals)


def test_prior_omitted_is_informational_not_missing(api, full):
    full.pop("prior_insurance", None)
    j = quote(api, {**full, "price_ranges": False}).json()
    assert j["summary"]["total"] == SITE["walk11-full"]
    assert not any("prior" in m["input"].lower() for m in j["missing_inputs_that_could_change_price"])
    assert any(PRIOR_INFO in w for w in j["warnings"])
    assert all(e["level"] == "high" for e in j["summary"]["confidence"].values())


def test_prior_unknown_is_informational_not_missing(api, full):
    full["prior_insurance"] = {"status": "unknown"}
    j = quote(api, {**full, "price_ranges": False}).json()
    assert j["summary"]["total"] == SITE["walk11-full"]
    assert not any("prior" in m["input"].lower() for m in j["missing_inputs_that_could_change_price"])
    assert any(PRIOR_INFO in w for w in j["warnings"])
    assert all(e["level"] == "high" for e in j["summary"]["confidence"].values())


def test_prior_continuous_no_caveat_entry(api, full):
    full["prior_insurance"] = {"status": "continuous", "proof_available": True}
    j = quote(api, {**full, "price_ranges": False}).json()
    assert j["summary"]["total"] == SITE["walk11-full"]
    assert not any("prior" in m["input"].lower() for m in j["missing_inputs_that_could_change_price"])
    assert any("file no prior-insurance" in w for w in j["warnings"])


def test_examples_prices_and_no_prior_missing(api):
    for ex in examples(api):
        j = quote(api, {**ex["request"], "price_ranges": False}).json()
        assert j["summary"]["total"] == SITE[ex["id"]], ex["id"]
        assert not any("prior" in m["input"].lower() for m in j["missing_inputs_that_could_change_price"])
        assert all(d.get("sr22") == "no" for d in ex["request"]["drivers"])
