"""Part 4: one error envelope for every non-2xx response, one test per error code, and a contract test."""
import copy

import pytest
from fastapi.routing import APIRoute

from conftest import FULL, quote
from service.errors import ERROR_CODES, ErrorEnvelope, path_of
from service.quoting import API_VERSION
from service.symbols import VinDecodeError
from test_eligibility import three_bi_accidents

BAD_VIN = "JTDKAMFU4M3123457"  # check digit wrong
PRIUS_VIN = "JTDKAMFU4M3123456"


def body(**changes):
    b = copy.deepcopy(FULL)
    for k, v in changes.items():
        b[k] = v
    return b


def check(r, status, code):
    assert r.status_code == status, r.text
    env = ErrorEnvelope.model_validate(r.json())
    assert env.error.code == code, r.text
    assert env.api_version == API_VERSION == "1.4.0" and env.engine_version and len(env.request_id) == 16
    assert r.headers["x-request-id"] == env.request_id
    return env.error


def test_invalid_input_names_the_field(api):
    b = body()
    b["drivers"][0]["years_licensed"] = "lots"
    e = check(quote(api, b), 422, "invalid_input")
    assert e.fields[0].path == "drivers[0].years_licensed" and e.fields[0].code == "int_parsing"


def test_missing_and_unknown_fields(api):
    b = body()
    del b["drivers"][0]["date_of_birth"]
    b["vehicles"][1]["colour"] = "red"
    e = check(quote(api, b), 422, "invalid_input")
    assert {(f.path, f.code) for f in e.fields} == {("drivers[0].date_of_birth", "required"),
                                                   ("vehicles[1].colour", "unknown_field")}


def test_cross_field_error_uses_envelope(api):
    b = body()
    b["drivers"][0]["years_licensed"] = 70
    e = check(quote(api, b), 422, "invalid_input")
    assert [(f.path, f.code) for f in e.fields] == [("drivers[0].years_licensed", "years_licensed_exceeds_age")]


@pytest.mark.parametrize("limit, why", [
    ("15/30/5", "below California's minimum liability limits of 30/60/15, in force since 2025-01-01"),
    ("25/50/15", "below California's minimum liability limits of 30/60/15, in force since 2025-01-01"),
    ("40/80/20", "not a filed limit"),
])
def test_unsupported_bi_limit_says_why(api, limit, why):
    b = body()
    b["coverages"]["bodily_injury_property_damage"] = limit
    e = check(quote(api, b), 422, "unsupported_option")
    assert e.fields[0].path == "coverages.bodily_injury_property_damage" and e.fields[0].code == "unsupported_option"
    assert why in e.fields[0].message and "offered: 30/60/15" in e.fields[0].message
    if limit != "40/80/20":
        assert "the filed table still lists it" in e.fields[0].message


def test_unsupported_deductible_and_term(api):
    b = body(term_months=3)
    b["coverages"]["vehicles"][1]["collision_deductible"] = 750
    e = check(quote(api, b), 422, "unsupported_option")
    assert {f.path: f.message for f in e.fields} == {
        "term_months": "3-month term is not filed; Safeway files 6-month and 12-month terms only",
        "coverages.vehicles[1].collision_deductible": "$750 deductible is not filed; offered: $100, $200, $250, $500, "
                                                      "$1000, $2000"}


def test_territory_not_found(api):
    e = check(quote(api, body(garaging_zip="10001")), 422, "territory_not_found")
    assert e.fields[0].path == "garaging_zip"


def test_filing_not_transcribed_and_none_in_force(api):
    e = check(quote(api, body(effective_date="2025-03-01", allow_backdated=True)), 422, "filing_not_transcribed")
    assert e.fields[0].path == "effective_date" and "PERR-134207626" in e.message
    check(quote(api, body(effective_date="2024-06-01", allow_backdated=True)), 422, "no_filing_in_force")
    check(api.get("/v1/filings", params={"effective": "2025-03-01"}), 422, "filing_not_transcribed")


def test_ineligible(api):
    e = check(quote(api, three_bi_accidents(body())), 422, "ineligible")
    assert e.details["eligibility"]["eligible"] is False


def test_below_min_confidence(api):
    b = body(min_confidence="high")
    b["drivers"][0]["mvr_checked"] = False
    e = check(quote(api, b), 422, "below_min_confidence")
    assert [f.path for f in e.fields] == ["drivers[0].mvr_checked"]
    assert e.details["below"]["liability/UM/med"]["because"] == ["drivers[0].mvr_checked=false"]


def test_invalid_vin(api):
    check(api.get(f"/v1/vehicles/decode/{BAD_VIN}"), 422, "invalid_vin")
    b = body()
    b["vehicles"][0]["vin"] = BAD_VIN
    e = check(quote(api, b), 422, "invalid_vin")
    assert e.fields[0].path == "vehicles[0].vin"


def test_vin_decode_unavailable(api):
    from service.app import app

    class Down:
        def decode(self, vin):
            raise VinDecodeError("NHTSA vPIC unreachable")

    app.state.decoder = Down()
    check(api.get(f"/v1/vehicles/decode/{PRIUS_VIN}"), 502, "vin_decode_unavailable")
    b = body()
    b["vehicles"][0] = {"vin": PRIUS_VIN, "use": "commute", "annual_miles": 12000}
    e = check(quote(api, b), 422, "vin_decode_unavailable")
    assert e.fields[0].path == "vehicles[0].vin"


def test_symbol_unavailable(api):
    b = body()
    b["vehicles"][0] = {"year": 2015, "make": "Kia", "model": "Soul", "use": "commute", "annual_miles": 12000}
    e = check(quote(api, b), 422, "symbol_unavailable")
    assert e.fields[0].path == "vehicles[0].iso_symbol"


def test_vehicle_not_listed(api):
    b = body()
    b["vehicles"][0] = {"year": 2024, "make": "Zzyzx", "model": "One", "use": "commute", "annual_miles": 12000}
    b["coverages"] = {"bodily_injury_property_damage": "30/60/15"}
    e = check(quote(api, b), 422, "vehicle_not_listed")
    assert e.fields[0].path == "vehicles[0].make"


def test_not_found_method_not_allowed_and_internal_error(api):
    check(api.get("/v1/nope"), 404, "not_found")
    check(api.get("/v1/quote"), 405, "method_not_allowed")
    from service.app import app

    class Broken:
        def decode(self, vin):
            raise RuntimeError("boom")

    app.state.decoder = Broken()
    e = check(api.get(f"/v1/vehicles/decode/{PRIUS_VIN}"), 500, "internal_error")
    assert "boom" not in e.message


def test_quote_error_request_id_matches_quote_request_id(api):
    from service.quoting import request_id
    from service.schema import QuoteRequest
    b = three_bi_accidents(body())
    r = quote(api, b)
    assert r.json()["request_id"] == request_id(QuoteRequest.model_validate(b))


def test_pydantic_locs_become_paths():
    assert path_of(("body", "drivers", 0, "incidents", 2, "date")) == "drivers[0].incidents[2].date"
    assert path_of(("body", "coverages", "vehicles", 1, "collision_deductible")) == "coverages.vehicles[1].collision_deductible"
    assert path_of(("query", "effective")) == "effective"
    assert path_of(("body",)) == "body"


def test_openapi_documents_the_envelope(api):
    spec = api.get("/openapi.json").json()
    assert spec["info"]["version"] == "1.4.0" and "ErrorEnvelope" in spec["components"]["schemas"]
    for path, ops in spec["paths"].items():
        for method, op in ops.items():
            errs = {s: r for s, r in op["responses"].items() if not s.startswith("2")}
            assert errs, (method, path)
            for status, r in errs.items():
                assert r["content"]["application/json"]["schema"]["$ref"].endswith("/ErrorEnvelope"), (method, path, status)
    examples = spec["paths"]["/v1/quote"]["post"]["responses"]["422"]["content"]["application/json"]["examples"]
    assert {"ineligible", "below_min_confidence", "unsupported_option", "invalid_input"} <= set(examples)


def bad_requests():
    """At least one failing request for every route, plus generic failures."""
    b = body()
    b["drivers"][0]["years_licensed"] = 70
    return {
        ("POST", "/v1/quote"): [("post", "/v1/quote", {"json": b}), ("post", "/v1/quote", {"json": {}}),
                                ("post", "/v1/quote", {"content": b"{not json", "headers": {"content-type": "application/json"}}),
                                ("post", "/v1/quote", {"json": FULL, "params": {"include_trace": "maybe"}}),
                                ("post", "/v1/quote", {"json": body(garaging_zip="10001")}),
                                ("post", "/v1/quote", {"json": three_bi_accidents(body())})],
        ("POST", "/v1/quote/walk"): [("post", "/v1/quote/walk", {"json": {}}),
                                     ("post", "/v1/quote/walk", {"json": {"risk": {}, "selections": {}}})],
        ("GET", "/v1/filings"): [("get", "/v1/filings", {}), ("get", "/v1/filings", {"params": {"effective": "soon"}}),
                                 ("get", "/v1/filings", {"params": {"effective": "2024-01-01"}})],
        ("GET", "/v1/vehicles/decode/{vin}"): [("get", f"/v1/vehicles/decode/{BAD_VIN}", {}),
                                               ("get", "/v1/vehicles/decode/SHORT", {}),
                                               ("get", f"/v1/vehicles/decode/{PRIUS_VIN}", {"params": {"effective": "x"}})],
        ("GET", "/v1/health"): [("post", "/v1/health", {})],
        ("GET", "/v1/version"): [("delete", "/v1/version", {})],
        ("GET", "/v1/examples"): [("put", "/v1/examples", {})],
        ("GET", "/"): [("post", "/", {})],
        ("ANY", "unknown"): [("get", "/v2/quote", {}), ("get", "/favicon.ico", {})],
    }


def test_every_error_from_every_endpoint_matches_the_envelope(api):
    from service.app import app
    cases = bad_requests()
    routes = {(m, r.path) for r in app.routes if isinstance(r, APIRoute) for m in r.methods}
    assert routes <= set(cases), routes - set(cases)
    seen = set()
    for reqs in cases.values():
        for method, url, kw in reqs:
            r = getattr(api, method)(url, **kw) if method != "delete" else api.delete(url)
            assert r.status_code >= 400, (method, url, r.status_code)
            env = ErrorEnvelope.model_validate(r.json())
            assert env.error.code in ERROR_CODES, (method, url, env.error.code)
            assert set(r.json()) == {"error", "api_version", "engine_version", "request_id"}
            seen.add(env.error.code)
    assert {"invalid_input", "territory_not_found", "ineligible", "no_filing_in_force", "invalid_vin",
            "not_found", "method_not_allowed"} <= seen
