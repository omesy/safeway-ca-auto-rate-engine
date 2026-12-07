"""Verisk ISO symbol adapter against a mock gateway (token service + Risk Analyzer + VINMASTER). Offline.

Run: .venv/bin/python tests/test_verisk.py
"""
import base64
import copy
import io
import json
import sys
import warnings
from contextlib import redirect_stdout
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
warnings.filterwarnings("ignore", category=DeprecationWarning)

import httpx  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import vendor_check  # noqa: E402
from service.app import app  # noqa: E402
from service.symbols import Decoded, SymbolLookupError, SymbolResult, default_providers  # noqa: E402
from service.verisk import RAPA_PATH, VINMASTER_PATH, VeriskConfig, VeriskSymbolProvider  # noqa: E402

PRIUS_VIN = "JTDKAMFU4M3123456"
CFG = dict(consumer_key="ck", consumer_secret="cs", org_id="ORG1", ship_id="SHIP1")
RAPA_OK = {"Body": {"Vehicle": [{"VIN": PRIUS_VIN, "ModelYear": "2021", "PhysicalDamageComprehensiveSymbol": "034",
                                 "PhysicalDamageCollisionSymbol": "038", "CompSymbolRelativity": "1.02",
                                 "InterimIndicator": ""}]}}
VINMASTER_OK = {"Body": {"VehicleInfo": {"VIN": "1HGFA16578L000001", "PhysicalDamageSymbol": "13",
                                         "PhysicalDamageSymbolDescription": "13 - ...", "LPMPSymbol": "05"}}}


class Gateway:
    """Mock gateway: records calls, issues tokens, answers symbol searches from `answers[path]`."""

    def __init__(self, answers=None, token_ttl=3600):
        self.calls, self.tokens, self.ttl = [], 0, token_ttl
        self.answers = answers or {RAPA_PATH: RAPA_OK, VINMASTER_PATH: VINMASTER_OK}

    def __call__(self, request):
        self.calls.append(request)
        if request.url.path == "/token":
            self.tokens += 1
            return httpx.Response(200, json={"token_type": "bearer", "expires_in": self.ttl,
                                             "access_token": f"tok{self.tokens}"})
        a = self.answers[request.url.path]
        if callable(a):
            return a(request)
        return a if isinstance(a, httpx.Response) else httpx.Response(200, json=a)


def provider(gw, clock=None, **cfg):
    return VeriskSymbolProvider(VeriskConfig(**{**CFG, **cfg}), client=httpx.Client(transport=httpx.MockTransport(gw)),
                                **({"clock": clock} if clock else {}))


def test_token_and_rapa_request_shape():
    gw = Gateway()
    v = provider(gw)
    r = v.lookup(PRIUS_VIN, 2021, "TOYOTA", "PRIUS", None, effective=date(2026, 12, 20))
    assert r == SymbolResult(34, 38, "Verisk ISO Risk Analyzer")
    tok, search = gw.calls
    assert str(tok.url) == "https://gatewayuat.verisk.com/token" and tok.content == b"grant_type=client_credentials"
    assert tok.headers["Authorization"] == "Basic " + base64.b64encode(b"ck:cs").decode()
    assert str(search.url) == "https://gatewayuat.verisk.com" + RAPA_PATH
    assert search.headers["Authorization"] == "Bearer tok1"
    assert json.loads(search.content) == {
        "Header": {"Authorization": {"OrgId": "ORG1", "ShipId": "SHIP1"}, "Quoteback": PRIUS_VIN},
        "Body": {"VIN": PRIUS_VIN, "ModelYear": "2021", "StateCode": "CA", "EffectiveDate": "20261220"}}


def test_older_vehicles_use_vinmaster_single_symbol():
    gw = Gateway()
    r = provider(gw, env="prod").lookup("1HGFA16578L000001", 2008, "HONDA", "CIVIC", None, effective=date(2026, 12, 20))
    assert r == SymbolResult(13, 13, "Verisk VINMASTER")
    search = gw.calls[1]
    assert str(search.url) == "https://gateway.verisk.com" + VINMASTER_PATH
    assert json.loads(search.content)["Body"] == {"VIN": "1HGFA16578L000001", "Year": "2008", "EffectiveDate": "20261220"}


def test_token_cached_then_refreshed_on_expiry_and_401():
    now = [0.0]
    gw = Gateway(token_ttl=600)
    v = provider(gw, clock=lambda: now[0])
    for _ in range(3):
        v.lookup(PRIUS_VIN, 2021, "TOYOTA", "PRIUS", None)
    assert gw.tokens == 1
    now[0] = 600
    v.lookup(PRIUS_VIN, 2021, "TOYOTA", "PRIUS", None)
    assert gw.tokens == 2
    seen = []
    gw.answers[RAPA_PATH] = lambda req: (seen.append(req.headers["Authorization"]),
                                         httpx.Response(401) if len(seen) == 1 else httpx.Response(200, json=RAPA_OK))[1]
    assert v.lookup(PRIUS_VIN, 2021, "TOYOTA", "PRIUS", None).comp == 34
    assert seen == ["Bearer tok2", "Bearer tok3"]


def test_wrap_request_and_interim_label():
    body = copy.deepcopy(RAPA_OK)
    body["Body"]["Vehicle"][0]["InterimIndicator"] = "Y"
    gw = Gateway({RAPA_PATH: body})
    r = provider(gw, wrap_request=True).lookup(PRIUS_VIN, 2022, "TOYOTA", "PRIUS", None)
    assert r.source == "Verisk ISO Risk Analyzer (interim: prior model year match)"
    assert set(json.loads(gw.calls[1].content)) == {"Request"}


def test_multiple_records_same_vs_different_symbols():
    same = copy.deepcopy(RAPA_OK)
    same["Body"]["Vehicle"].append({**same["Body"]["Vehicle"][0], "FourWheelDriveIndicator": "Y"})
    assert provider(Gateway({RAPA_PATH: same})).lookup(PRIUS_VIN, 2021, "T", "P", None).coll == 38
    diff = copy.deepcopy(same)
    diff["Body"]["Vehicle"][1]["PhysicalDamageCollisionSymbol"] = "041"
    try:
        provider(Gateway({RAPA_PATH: diff})).lookup(PRIUS_VIN, 2021, "T", "P", None)
        raise AssertionError("expected ambiguity error")
    except SymbolLookupError as e:
        assert "(34, 38), (34, 41)" in str(e)


def test_field_overrides_and_ambiguous_fields():
    body = {"Body": {"V": {"CompA": "30", "CompB": "31", "CollX": "20"}}}
    try:
        provider(Gateway({RAPA_PATH: {"Body": {"V": {"CompSymbol": "30", "CaCompSymbol": "31", "CollSymbol": "20"}}}})) \
            .lookup(PRIUS_VIN, 2021, "T", "P", None)
        raise AssertionError("expected candidate-field error")
    except SymbolLookupError as e:
        assert "VERISK_COMP_FIELD" in str(e)
    r = provider(Gateway({RAPA_PATH: body}), comp_field="CompB", coll_field="CollX").lookup(PRIUS_VIN, 2021, "T", "P", None)
    assert (r.comp, r.coll) == (31, 20)


def test_not_found_errors_and_outage():
    assert provider(Gateway({RAPA_PATH: httpx.Response(404)})).lookup(PRIUS_VIN, 2021, "T", "P", None) is None
    assert provider(Gateway({RAPA_PATH: {"Body": {"Message": "No vehicle found"}}})) \
        .lookup(PRIUS_VIN, 2021, "T", "P", None) is None
    for resp, text in ((httpx.Response(400, json={"error": "bad"}), "HTTP 400"),
                       (httpx.Response(503), "unavailable (HTTP 503)"),
                       (httpx.Response(200, json={"Body": {"CompSymbol": "N/A", "CollSymbol": "1"}}), "non-numeric")):
        try:
            provider(Gateway({RAPA_PATH: resp})).lookup(PRIUS_VIN, 2021, "T", "P", None)
            raise AssertionError(f"expected error for {resp}")
        except SymbolLookupError as e:
            assert text in str(e), str(e)

    def bad_token(req):
        return httpx.Response(401)
    v = VeriskSymbolProvider(VeriskConfig(**CFG), client=httpx.Client(transport=httpx.MockTransport(bad_token)))
    try:
        v.lookup(PRIUS_VIN, 2021, "T", "P", None)
        raise AssertionError("expected token error")
    except SymbolLookupError as e:
        assert "refused the credentials (HTTP 401)" in str(e)


def test_config_from_env_and_unconfigured():
    c = VeriskConfig.from_env({"VERISK_CONSUMER_KEY": "a", "VERISK_CONSUMER_SECRET": "b", "VERISK_ORG_ID": "o",
                               "VERISK_SHIP_ID": "s", "VERISK_ENV": "PROD", "VERISK_WRAP_REQUEST": "1"})
    assert (c.base, c.wrap_request, c.state) == ("https://gateway.verisk.com", True, "CA")
    v = VeriskSymbolProvider(VeriskConfig.from_env({}))
    assert not v.configured and v.lookup(PRIUS_VIN, 2021, "T", "P", None) is None
    assert [p.name for p in default_providers()][0] == "verisk"


class FakeDecoder:
    def decode(self, vin):
        return Decoded(2021, "TOYOTA", "PRIUS", None, "Hatchback", "fake decoder")


def test_quote_uses_verisk_and_passes_effective_date():
    gw = Gateway()
    app.state.decoder, app.state.providers = FakeDecoder(), [provider(gw)]
    body = {"effective_date": "2026-12-20", "garaging_zip": "90034",
            "drivers": [{"first_name": "Testb", "last_name": "Walkeleven", "date_of_birth": "2007-05-01",
                         "relation": "self", "marital_status": "single", "years_licensed": 2, "gpa": 3.5,
                         "mvr_checked": True, "sr22": "no"}],
            "vehicles": [{"vin": PRIUS_VIN, "use": "commute", "annual_miles": 12000, "one_way_miles": 9}],
            "coverages": {"bodily_injury_property_damage": "30/60/15", "medical_payments": 1000}}
    j = TestClient(app).post("/v1/quote", json=body, params={"include_trace": "false"}).json()
    assert j["vehicle_sources"][0]["symbol"] == "not needed (no comprehensive or collision)" and gw.calls == []
    assert (j["summary"]["total_premium"], j["summary"]["total_fees"]) == ("2308.00", "40.88")
    body["coverages"]["vehicles"] = [{"comprehensive_deductible": 500, "collision_deductible": 500}]
    j = TestClient(app).post("/v1/quote", json=body, params={"include_trace": "false"}).json()
    assert j["vehicle_sources"][0]["symbol"] == "Verisk ISO Risk Analyzer"
    assert json.loads(gw.calls[1].content)["Body"]["EffectiveDate"] == "20261220"


def test_vendor_check_script():
    gw = Gateway()
    out = io.StringIO()
    with redirect_stdout(out):
        code = vendor_check.main(["x", PRIUS_VIN, "--effective", "2026-12-20", "--raw"], provider(gw), FakeDecoder())
    text = out.getvalue()
    assert code == 0 and "symbols comp 34 / coll 38" in text and "1 / 1 VINs" in text
    assert '"OrgId": "OR***"' in text and "SHIP1" not in text and "PhysicalDamageCollisionSymbol" in text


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
