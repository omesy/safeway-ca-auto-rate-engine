"""Part 3: impossible inputs are refused field by field; stale filings and irrelevant warnings are handled."""
import json
import sys
import tempfile
from pathlib import Path

import pytest

from conftest import ROOT, error_code, examples, quote
from test_confidence import RIVIAN


def fields(r):
    e = r.json()["error"]
    return {f["path"]: f["code"] for f in (e["fields"] if isinstance(e, dict) else r.json()["fields"])}


def test_years_licensed_beyond_age_refused(api, full):
    full["drivers"][0]["years_licensed"] = 70  # born 1962-03-10: age 64 on 2026-12-20
    r = quote(api, full)
    assert r.status_code == 422 and error_code(r) == "invalid_input"
    assert fields(r) == {"drivers[0].years_licensed": "years_licensed_exceeds_age"}
    assert "at most 48" in r.text


def test_years_licensed_boundary(api, full):
    full["drivers"][0]["years_licensed"] = 48  # exactly age - 16
    assert quote(api, full).status_code == 200
    full["drivers"][0]["years_licensed"] = 49
    assert fields(quote(api, full)) == {"drivers[0].years_licensed": "years_licensed_exceeds_age"}


def test_birthday_on_effective_date_counts(api, full):
    full["drivers"][0].update(date_of_birth="1962-12-20", years_licensed=48)  # turns 64 that day
    assert quote(api, full).status_code == 200
    full["drivers"][0].update(date_of_birth="1962-12-21")  # still 63
    assert fields(quote(api, full)) == {"drivers[0].years_licensed": "years_licensed_exceeds_age"}


def test_date_of_birth_and_minimum_age(api, full):
    full["drivers"][0].update(date_of_birth="2026-12-20", years_licensed=0)
    assert fields(quote(api, full)) == {"drivers[0].date_of_birth": "date_of_birth_not_before_effective"}
    full["drivers"][0].update(date_of_birth="2011-12-21")  # 14 on the effective date
    assert fields(quote(api, full)) == {"drivers[0].date_of_birth": "driver_too_young"}
    full["drivers"][0].update(date_of_birth="2011-12-20")  # 15
    assert quote(api, full).status_code == 200


def test_incident_after_effective_refused_and_on_effective_valid(api, full):
    full["drivers"][0]["incidents"] = [{"kind": "minor", "date": "2027-06-01"}]
    r = quote(api, full)
    assert fields(r) == {"drivers[0].incidents[0].date": "incident_after_effective"}
    full["drivers"][0]["incidents"] = [{"kind": "minor", "date": "2026-12-20"}]
    assert quote(api, full).status_code == 200


def test_effective_date_window(api, full):
    full["effective_date"] = "2031-01-01"
    assert fields(quote(api, full)) == {"effective_date": "effective_date_too_far_ahead"}
    full["effective_date"] = "2027-12-06"  # exactly 12 months after the pinned today
    assert quote(api, full).status_code == 200
    full["effective_date"] = "2027-12-07"
    assert fields(quote(api, full)) == {"effective_date": "effective_date_too_far_ahead"}


def test_backdated_needs_opt_in(api, full, monkeypatch):
    from conftest import TODAY
    from service import validation
    monkeypatch.setattr(validation, "today", lambda: TODAY.replace(year=2027, month=3, day=1))
    full["effective_date"] = "2026-12-31"  # exactly 60 days before 2027-03-01
    assert quote(api, full).status_code == 200
    full["effective_date"] = "2026-12-30"
    assert fields(quote(api, full)) == {"effective_date": "effective_date_backdated"}
    assert quote(api, {**full, "allow_backdated": True}).status_code == 200


def test_examples_survive_the_date_window(api, monkeypatch):
    from service import validation
    from conftest import TODAY
    monkeypatch.setattr(validation, "today", lambda: TODAY.replace(year=2028))
    for ex in examples(api):
        assert quote(api, ex["request"]).status_code == 200, ex["id"]


def test_far_future_allowed_by_config_is_flagged_unverified(api, full, monkeypatch):
    from engine import rating
    from service import validation
    monkeypatch.setattr(validation, "MAX_ADVANCE_MONTHS", 60)
    monkeypatch.setitem(rating.CATALOG, "refreshed", "2026-10-02")
    full["effective_date"] = "2031-01-01"
    j = quote(api, full).json()
    assert any("newer approved Safeway filing may exist" in w for w in j["warnings"])
    assert j["filing_freshness"]["status"] == "unverified" and j["filing_freshness"]["quote_after_check"] is True
    assert not any("catalog" in b for e in j["summary"]["confidence"].values() for b in e["because"])
    assert j["filing"]["rate_filing"] == "PERR-134856483" and j["filing"]["catalog_refreshed"] == "2026-10-02"


def test_version_reports_stale_catalog(api, monkeypatch):
    from engine import rating
    monkeypatch.setitem(rating.CATALOG, "refreshed", "2026-10-02")
    c = api.get("/v1/version").json()["filing_catalog"]
    assert c["stale"] is True and c["age_days"] == 65 and "65 days ago" in c["message"]
    monkeypatch.setitem(rating.CATALOG, "refreshed", "2026-11-06")  # 30 days: not stale yet
    c = api.get("/v1/version").json()["filing_catalog"]
    assert c["stale"] is False and "message" not in c


def test_serff_watch_marks_catalog_checked_only_when_quiet(monkeypatch):
    sys.path.insert(0, str(ROOT / "scripts"))
    import serff_watch
    tmp = Path(tempfile.mkdtemp())
    cat = tmp / "catalog.json"
    cat.write_text(json.dumps({"refreshed": "2026-10-02", "how": "x"}))
    monkeypatch.setattr(serff_watch, "CATALOG", cat)
    monkeypatch.setattr(serff_watch, "OUT", tmp / "last.json")
    manifest = json.loads(serff_watch.MANIFEST.read_text())
    noisy = tmp / "new.txt"
    noisy.write_text("PERR-139999999  Rate  Approved\n" + "\n".join(f"{f['tracking']}  {f['filing_type']}  {f['disposition']}"
                                                                    for f in manifest))
    assert serff_watch.main(["x", str(noisy)]) == 1
    assert json.loads(cat.read_text())["refreshed"] == "2026-10-02"
    quiet = tmp / "quiet.txt"
    quiet.write_text("\n".join(f"{f['tracking']}  {f['filing_type']}  {f['disposition']}" for f in manifest))
    assert serff_watch.main(["x", str(quiet)]) == 0
    assert json.loads(cat.read_text())["refreshed"] != "2026-10-02"


def test_liability_only_has_no_symbol_warnings(api):
    j = quote(api, RIVIAN).json()
    assert not any("comp/coll" in w or "ISO symbol" in w for w in j["warnings"])
    assert not any(a["field"].endswith(".symbol") for a in j["assumptions"])
    assert not any("vin" in m["input"].lower() for m in j["missing_inputs_that_could_change_price"])
    assert j["vehicle_sources"][0]["symbol"] == "not needed (no comprehensive or collision)"


def test_comp_coll_still_gets_symbol_warning(api):
    body = json.loads(json.dumps(RIVIAN))
    body["vehicles"][0]["cost_new"] = 70000
    body["coverages"]["vehicles"] = [{"comprehensive_deductible": 500, "collision_deductible": 500}]
    j = quote(api, body).json()
    assert any("cost-based symbol table" in w for w in j["warnings"])
    assert j["summary"]["confidence"]["vehicle 1 physical damage"]["level"] == "low"


def test_symbol_provider_not_called_without_comp(api):
    from service.app import app
    calls = []

    class Spy:
        def lookup(self, *a, **k):
            calls.append(a)

    app.state.providers = [Spy()]
    assert quote(api, RIVIAN).status_code == 200 and calls == []


@pytest.mark.parametrize("liability_only", [True, False])
def test_excess_vehicle_warning_only_when_relevant(api, full, liability_only):
    full["vehicles"].append({"year": 2008, "make": "Honda", "model": "Civic", "use": "commute", "annual_miles": 7000,
                             "iso_symbol": {"comp": 13, "coll": 13}})
    if liability_only:
        full["coverages"] = {"bodily_injury_property_damage": "30/60/15"}
    else:
        full["coverages"]["vehicles"].append({"comprehensive_deductible": 500})
    j = quote(api, full).json()
    assert any("'Excess' experience row" in w for w in j["warnings"]) is (not liability_only)
