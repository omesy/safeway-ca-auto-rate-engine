"""Phase 3 service: canonical schema, refusals, ranges, symbol providers, HTTP contract. Offline (fake decoder).

Run: .venv/bin/python tests/test_service.py
"""
import copy
import json
import sys
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
warnings.filterwarnings("ignore", category=DeprecationWarning)

import httpx  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from pydantic import ValidationError  # noqa: E402

from service.app import app  # noqa: E402
from service.schema import QuoteRequest, vin_check_digit_ok  # noqa: E402
from service.symbols import (Decoded, NhtsaDecoder, SymbolLookupError, SymbolResult, VendorConfig,  # noqa: E402
                             VendorSymbolProvider, VinDecodeError)

PRIUS_VIN = "JTDKAMFU4M3123456"
FULL = json.loads((ROOT / "examples/canonical_walk11_full.json").read_text())
DAUGHTER = {"effective_date": "2026-12-20", "garaging_zip": "90034",
            "drivers": [{"first_name": "Testb", "last_name": "Walkeleven", "date_of_birth": "2007-05-01",
                         "relation": "self", "marital_status": "single", "years_licensed": 2, "sr22": "no"}],
            "vehicles": [{"vin": PRIUS_VIN, "use": "commute", "annual_miles": 12000}],
            "coverages": {"bodily_injury_property_damage": "30/60/15"}}


class FakeDecoder:
    def __init__(self, fail=False):
        self.fail = fail

    def decode(self, vin):
        if self.fail:
            raise VinDecodeError("offline")
        return Decoded(2021, "TOYOTA", "PRIUS", None, "Hatchback", "fake decoder")


class FakeVendor:
    name, configured = "vendor", True

    def lookup(self, vin, year, make, model, trim, effective=None):
        return SymbolResult(34, 38, "fake vendor") if vin else None


client = TestClient(app)


def post(body, **params):
    return client.post("/v1/quote", json=body, params={"include_trace": "false", **params})


def setup(decoder=None, providers=None):
    app.state.decoder = decoder or FakeDecoder()
    app.state.providers = providers if providers is not None else []


def test_full_coverage_matches_live_site():
    setup()
    r = post(FULL)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["summary"]["total_premium"] == "1846.00" and j["summary"]["total_fees"] == "33.76"
    assert r.headers["x-engine-version"] == j["engine"]["version"]
    assert r.headers["x-rate-filing"] == "PERR-134856483" and r.headers["x-class-plan"] == "PERR-134905770"
    assert "trace" not in j and j["price_range"] is None


def test_trace_included_by_default():
    setup()
    j = client.post("/v1/quote", json=FULL).json()
    assert len(j["trace"]) > 50 and all("source" in s for s in j["trace"])


def test_vin_decode_fills_identity_and_ranges_price_missing_fields():
    setup()
    j = post(DAUGHTER).json()
    assert j["summary"]["total_premium"] == "2457.00"  # live site, walk 11 second quote
    assert j["vehicle_sources"][0]["identity"] == "fake decoder"
    by = {x["field"]: x for x in j["ranges"]}
    assert by["drivers[0].gpa"]["scenarios"][1]["total"] == "2289.88"  # site 2249.00 + 40.88 fees
    assert by["drivers[0].incidents"]["scenarios"][1]["label"].startswith("one minor violation")
    assert j["price_range"] == {"low": "2289.88", "high": by["drivers[0].incidents"]["scenarios"][1]["total"]}


def test_ranges_off_and_mvr_checked_removes_scenarios():
    setup()
    b = copy.deepcopy(DAUGHTER)
    b["drivers"][0].update(gpa=3.5, mvr_checked=True)
    j = post(b).json()
    assert j["ranges"] == [] and j["summary"]["total_premium"] == "2249.00"
    assert post({**DAUGHTER, "price_ranges": False}).json()["ranges"] == []


def test_vendor_symbol_used_when_configured():
    setup(providers=[FakeVendor()])
    b = copy.deepcopy(DAUGHTER)
    b["coverages"]["vehicles"] = [{"comprehensive_deductible": 500, "collision_deductible": 500}]
    b["drivers"][0].update(gpa=3.5, mvr_checked=True)
    j = post(b).json()
    assert j["vehicle_sources"][0]["symbol"] == "fake vendor"
    assert j["summary"]["confidence"]["vehicle 1 physical damage"] == {"level": "high", "because": []}


def test_unconfigured_vendor_is_skipped():
    v = VendorSymbolProvider(url="")
    assert not v.configured and v.lookup(PRIUS_VIN, 2021, "TOYOTA", "PRIUS", None) is None


def test_refusals_are_422_with_reason():
    setup()
    bad_zip = copy.deepcopy(FULL)
    bad_zip["garaging_zip"] = "10001"
    r = post(bad_zip)
    e = r.json()["error"]
    assert r.status_code == 422 and e["code"] == "territory_not_found" and "territory" in e["message"]
    assert e["fields"][0]["path"] == "garaging_zip"
    no_sym = copy.deepcopy(FULL)
    no_sym["vehicles"][0].pop("iso_symbol")
    no_sym["vehicles"][0].update(year=2015, make="Kia", model="Soul")
    r = post(no_sym)
    assert r.status_code == 422 and r.json()["error"]["code"] == "symbol_unavailable"
    assert "cannot rate comprehensive or collision" in r.json()["error"]["message"]
    setup(decoder=FakeDecoder(fail=True))
    r = post(DAUGHTER)
    assert r.status_code == 422 and r.json()["error"]["code"] == "vin_decode_unavailable"
    assert "supply year, make and model" in r.json()["error"]["message"]


def test_liability_only_needs_no_symbol():
    setup()
    b = copy.deepcopy(FULL)
    b["vehicles"][0].pop("iso_symbol")
    b["vehicles"][0].update(year=2015, make="Kia", model="Soul")
    b["coverages"] = {"bodily_injury_property_damage": "30/60/15"}
    assert post(b).status_code == 200


def test_decoder_failure_falls_back_to_caller_identity():
    setup(decoder=FakeDecoder(fail=True))
    b = copy.deepcopy(DAUGHTER)
    b["vehicles"][0].update(year=2021, make="Toyota", model="Prius")
    j = post(b).json()
    assert j["summary"]["total_premium"] == "2457.00" and any("offline" in w for w in j["warnings"])


def test_schema_validation():
    def invalid(mut):
        b = copy.deepcopy(FULL)
        mut(b)
        try:
            QuoteRequest.model_validate(b)
        except ValidationError:
            return True
        return False
    assert invalid(lambda b: b["coverages"].update(bodily_injury_property_damage="15/30/5"))
    assert invalid(lambda b: b["coverages"].update(medical_payments=750))
    assert invalid(lambda b: b["coverages"]["vehicles"][0].update(collision_deductible=750))
    assert invalid(lambda b: b["drivers"][0].update(relation="spouse"))
    assert invalid(lambda b: b["drivers"][0].pop("years_licensed"))
    assert invalid(lambda b: b["vehicles"][0].update(year=None, make=None))
    assert invalid(lambda b: b["vehicles"][0].update(vin="JTDKAMFU5M3123456"))  # wrong check digit
    assert invalid(lambda b: b.update(surprise=1))
    assert post({**FULL, "term_months": 3}).status_code == 422
    assert vin_check_digit_ok(PRIUS_VIN) and vin_check_digit_ok("11111111111111111")


def test_min_confidence_refuses():
    setup()
    b = copy.deepcopy(FULL)
    b["drivers"][0]["mvr_checked"] = False
    r = post({**b, "min_confidence": "high", "price_ranges": False})
    assert r.status_code == 422 and r.json()["error"]["code"] == "below_min_confidence"
    assert [f["path"] for f in r.json()["error"]["fields"]] == ["drivers[0].mvr_checked"]


def test_version_filings_health():
    setup()
    v = client.get("/v1/version").json()
    assert v["engine"]["version"] and set(v["field_policy"]) == {"refuse", "assume", "range"}
    f = client.get("/v1/filings", params={"effective": "2026-12-20"})
    assert f.status_code == 200 and f.json()["rate_filing"] == "PERR-134856483"
    assert client.get("/v1/filings", params={"effective": "2025-03-01"}).status_code == 422
    assert client.get("/v1/health").json()["status"] == "ok"


def test_nhtsa_decoder_parses_and_caches(tmp=Path("/tmp/vin_cache_test")):
    row = {"ModelYear": "2021", "Make": "TOYOTA", "Model": "Prius", "Trim": "LE", "Series": "ZVW51L",
           "BodyClass": "Hatchback"}
    calls = []

    def handler(request):
        calls.append(request.url)
        return httpx.Response(200, json={"Results": [row]})
    for p in tmp.glob("*.json") if tmp.exists() else []:
        p.unlink()
    d = NhtsaDecoder(cache_dir=tmp, client=httpx.Client(transport=httpx.MockTransport(handler)))
    a, b = d.decode(PRIUS_VIN), d.decode(PRIUS_VIN)
    assert (a.year, a.make, a.model, a.trim) == (2021, "TOYOTA", "PRIUS", "LE") and a == b and len(calls) == 1


def test_ui_and_examples():
    setup()
    r = client.get("/")
    assert r.status_code == 200 and "Safeway CA Auto Rate Engine" in r.text and "/v1/quote" in r.text
    ex = client.get("/v1/examples").json()
    assert [x["id"] for x in ex][0] == "walk11-full" and len(ex) >= 3
    for x in ex:
        j = post(x["request"]).json()
        assert (j["summary"]["total_premium"], j["summary"]["total_fees"]) == \
            (x["site_price"]["total_premium"], x["site_price"]["total_fees"]), x["id"]


def _vendor(handler, **cfg):
    calls = []

    def h(request):
        calls.append(request)
        return handler(request)
    return VendorSymbolProvider(config=VendorConfig(**cfg), client=httpx.Client(transport=httpx.MockTransport(h))), calls


def test_vendor_post_contract():
    v, calls = _vendor(lambda r: httpx.Response(200, json={"comp_symbol": "34", "coll_symbol": 38}),
                       url="https://vendor.test/iso", api_key="k1")
    assert v.lookup(PRIUS_VIN, 2021, "TOYOTA", "PRIUS", None) == SymbolResult(34, 38, "licensed vendor")
    req = calls[0]
    assert req.method == "POST" and req.headers["Authorization"] == "Bearer k1"
    assert json.loads(req.content) == {"vin": PRIUS_VIN, "year": 2021, "make": "TOYOTA", "model": "PRIUS", "trim": None}


def test_vendor_get_template_paths_and_single_symbol():
    body = {"results": [{"iso": {"single": 13}}]}
    v, calls = _vendor(lambda r: httpx.Response(200, json=body), url="https://vendor.test/v/{vin}?make={make}",
                       method="GET", api_key="k2", auth_header="X-Api-Key", auth_scheme="",
                       comp_field="results.0.iso.comp", coll_field="results.0.iso.coll",
                       symbol_field="results.0.iso.single", label="Acme ISO")
    assert v.lookup(PRIUS_VIN, 2008, "HONDA", "CIVIC LX", None) == SymbolResult(13, 13, "Acme ISO")
    assert str(calls[0].url) == f"https://vendor.test/v/{PRIUS_VIN}?make=HONDA" and calls[0].headers["X-Api-Key"] == "k2"


def test_vendor_not_found_retry_and_errors():
    v, _ = _vendor(lambda r: httpx.Response(404), url="https://vendor.test/iso")
    assert v.lookup(PRIUS_VIN, 2021, "TOYOTA", "PRIUS", None) is None
    v, calls = _vendor(lambda r: httpx.Response(503), url="https://vendor.test/iso", retries=1)
    try:
        v.lookup(PRIUS_VIN, 2021, "TOYOTA", "PRIUS", None)
        raise AssertionError("expected SymbolLookupError")
    except SymbolLookupError as e:
        assert "HTTP 503" in str(e) and len(calls) == 2
    for resp in (httpx.Response(401), httpx.Response(200, text="<html>"), httpx.Response(200, json={"symbol": "n/a"})):
        v, _ = _vendor(lambda r, resp=resp: resp, url="https://vendor.test/iso", retries=0)
        try:
            v.lookup(PRIUS_VIN, 2021, "TOYOTA", "PRIUS", None)
            raise AssertionError(f"expected SymbolLookupError for {resp}")
        except SymbolLookupError:
            pass


def test_vendor_cache_only_when_enabled(tmp=Path("/tmp/vendor_cache_test")):
    for p in tmp.glob("*.json") if tmp.exists() else []:
        p.unlink()
    v, calls = _vendor(lambda r: httpx.Response(200, json={"comp_symbol": 34, "coll_symbol": 38}),
                       url="https://vendor.test/iso", cache_dir=tmp)
    v.lookup(PRIUS_VIN, 2021, "TOYOTA", "PRIUS", None)
    assert v.lookup(PRIUS_VIN, 2021, "TOYOTA", "PRIUS", None).comp == 34 and len(calls) == 1
    v, calls = _vendor(lambda r: httpx.Response(200, json={"comp_symbol": 34, "coll_symbol": 38}),
                       url="https://vendor.test/iso")
    v.lookup(PRIUS_VIN, 2021, "TOYOTA", "PRIUS", None)
    v.lookup(PRIUS_VIN, 2021, "TOYOTA", "PRIUS", None)
    assert len(calls) == 2


def test_vendor_config_from_env():
    c = VendorConfig.from_env({"SYMBOL_VENDOR_URL": "https://v.test/{vin}", "SYMBOL_VENDOR_METHOD": "get",
                               "SYMBOL_VENDOR_COMP_FIELD": "a.b", "SYMBOL_VENDOR_RETRIES": "3"})
    assert (c.url, c.method, c.comp_field, c.retries, c.cache_dir) == ("https://v.test/{vin}", "GET", "a.b", 3, None)
    assert not VendorSymbolProvider(config=VendorConfig.from_env({})).configured


def test_vendor_outage_falls_back_with_warning():
    v, _ = _vendor(lambda r: httpx.Response(500), url="https://vendor.test/iso", retries=0)
    setup(providers=[v])
    b = copy.deepcopy(DAUGHTER)
    b["coverages"]["vehicles"] = [{"comprehensive_deductible": 500, "collision_deductible": 500}]
    r = post(b)
    assert r.status_code == 200, r.text
    j = r.json()
    assert any("licensed vendor unavailable (HTTP 500)" in w for w in j["warnings"])
    assert j["vehicle_sources"][0]["symbol"].startswith("engine fallback")
    d = client.get(f"/v1/vehicles/decode/{PRIUS_VIN}").json()
    assert d["iso_symbol"] is None and d["symbol_errors"] == ["licensed vendor unavailable (HTTP 500)"]


if __name__ == "__main__":
    failed = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            try:
                fn()
                print(f"{name} PASS")
            except Exception as e:  # noqa: BLE001
                failed += 1
                print(f"{name} FAIL: {type(e).__name__}: {e}")
    sys.exit(1 if failed else 0)
