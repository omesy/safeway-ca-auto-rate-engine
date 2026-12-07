"""Part 1: risks the underwriting guide declines are refused unless the caller opts in."""
from decimal import Decimal

from conftest import error_code, examples, quote


def three_bi_accidents(body):
    body["drivers"][0]["incidents"] = [{"kind": "accident_bi", "date": d, "at_fault": True}
                                       for d in ("2025-02-10", "2025-06-15", "2025-10-01")]
    return body


def test_three_at_fault_bi_accidents_refused_by_default(api, full):
    r = quote(api, three_bi_accidents(full))
    assert r.status_code == 422, r.text
    assert error_code(r) == "ineligible"
    text = r.text
    assert "bi_accidents_3y" in text and "more than one chargeable BI accident in 3 years" in text
    assert "Unacceptable Drivers" in text and "allow_ineligible" in text


def test_three_at_fault_bi_accidents_priced_when_allowed(api, full):
    r = quote(api, {**three_bi_accidents(full), "allow_ineligible": True})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["eligibility"]["eligible"] is False
    reason = j["eligibility"]["reasons"][0]
    assert reason["code"] == "bi_accidents_3y" and reason["driver_or_vehicle"] == "drivers[0]"
    assert reason["rule"] in j["summary"]["eligibility"]
    assert "p.2 'Unacceptable Drivers'" in reason["source"] and reason["page"] == 2
    assert any("Safeway may decline" in w for w in j["warnings"])
    assert Decimal(j["summary"]["total"]) > Decimal("1879.76")


def test_vehicle_reason_names_the_vehicle(api, full):
    full["vehicles"][1]["cost_new"] = 95000
    full["drivers"][0]["good_driver"] = False
    j = quote(api, {**full, "allow_ineligible": True}).json()
    assert [(x["code"], x["driver_or_vehicle"]) for x in j["eligibility"]["reasons"]] == [("cost_over_80000", "vehicles[1]")]
    assert "'Unacceptable Vehicles'" in j["eligibility"]["reasons"][0]["source"]


def test_clean_driver_is_eligible(api, full):
    j = quote(api, full).json()
    assert j["eligibility"] == {"eligible": True, "reasons": []}
    assert not any("Safeway may decline" in w for w in j["warnings"])


def test_built_in_examples_eligible_and_unchanged(api):
    for ex in examples(api):
        r = quote(api, ex["request"])
        assert r.status_code == 200, (ex["id"], r.text)
        j = r.json()
        assert j["eligibility"]["eligible"] is True, ex["id"]
        site = Decimal(ex["site_price"]["total_premium"]) + Decimal(ex["site_price"]["total_fees"])
        assert Decimal(j["summary"]["total"]) == site, ex["id"]
