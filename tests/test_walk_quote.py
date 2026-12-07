"""POST /v1/quote/walk: raw walk risk + selections, shared conversion, input_mapping."""
from __future__ import annotations

import copy
import json
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from compare_walks import money
from engine.rating import quote as engine_quote
from service.app import app
from service.walk_adapt import apply_sweep_target, walk_to_quote_request

ROOT = Path(__file__).resolve().parent.parent
WALKS = ROOT / "input_source" / "walks"
RESULTS = json.loads((ROOT / "results.json").read_text())


@pytest.fixture
def api():
    app.state.decoder = None
    app.state.providers = []
    return TestClient(app)


def _walk(n: int) -> dict:
    return json.loads((WALKS / f"walk_{n:02d}" / "walk.json").read_text())


def test_walk_anchors_match_site_and_accuracy(api):
    for n in range(1, 11):
        w = _walk(n)
        sel = w["sweep"]["anchor"]["selections"]
        site = money(w["sweep"]["anchor"]["premium"])
        eng = engine_quote(w["risk"], sel)
        r = api.post("/v1/quote/walk", json={
            "risk": w["risk"], "selections": sel, "price_ranges": False, "allow_backdated": True,
        }, params={"include_trace": "false"})
        assert r.status_code == 200, (n, r.text)
        j = r.json()
        assert Decimal(j["summary"]["total"]) == site == Decimal(eng["total"])
        assert j["summary"]["lines"] == {k: v for k, v in eng["lines"].items() if Decimal(v) != 0}
        assert "input_mapping" in j and len(j["input_mapping"]) > 20
        assert j["api_version"] == "1.4.0"


def test_sweep_axis_target_matches_harness(api):
    """A lagged selection + axis/target reproduces the accuracy-check total."""
    hit = next(x for x in RESULTS["results"]
               if x.get("selection_lag_fixed") and x.get("exact_total") and x["status"] == "ok")
    w = json.loads((WALKS / hit["walk"] / "walk.json").read_text())
    # Find the matching sweep point in the walk file
    point = next(p for p in w["sweep"]["points"]
                 if p.get("axis") == hit["axis"] and p.get("target") == hit["target"] and not p.get("skipped"))
    assert point["selections"].get(hit["axis"]) != hit["target"]  # truly lagged
    sel_fixed, _ = apply_sweep_target(point["selections"], hit["axis"], hit["target"],
                                      anchor_selections=w["sweep"]["anchor"]["selections"])
    harness = engine_quote(w["risk"], sel_fixed)
    r = api.post("/v1/quote/walk", json={
        "risk": w["risk"], "selections": point["selections"],
        "axis": hit["axis"], "target": hit["target"],
        "price_ranges": False, "allow_backdated": True,
    }, params={"include_trace": "false"})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["selection_lag_fixed"]["target"] == hit["target"]
    assert Decimal(j["summary"]["total"]) == Decimal(harness["total"]) == money(point["premium"])


def test_unknown_risk_field_appears_as_ignored(api):
    w = _walk(9)
    risk = copy.deepcopy(w["risk"])
    risk["TotallyUnknownField"] = {"foo": 1}
    r = api.post("/v1/quote/walk", json={
        "risk": risk, "selections": w["sweep"]["anchor"]["selections"],
        "price_ranges": False, "allow_backdated": True,
    }, params={"include_trace": "false"})
    assert r.status_code == 200, r.text
    ignored = [m for m in r.json()["input_mapping"]
               if m["walk_field"] == "risk.TotallyUnknownField" and m["request_field"] is None]
    assert ignored and "ignored" in ignored[0]["note"]


def test_walk_quote_errors_use_standard_envelope(api):
    r = api.post("/v1/quote/walk", json={})
    assert r.status_code == 422
    env = r.json()
    assert set(env) >= {"error", "api_version", "engine_version", "request_id"}
    assert env["error"]["code"] == "invalid_input"
    assert env["api_version"] == "1.4.0"

    w = _walk(9)
    bad = copy.deepcopy(w["risk"])
    del bad["Auto"]["Drivers"]
    bad["Auto"]["Drivers"] = []
    r = api.post("/v1/quote/walk", json={
        "risk": bad, "selections": w["sweep"]["anchor"]["selections"], "allow_backdated": True,
    })
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "invalid_input"


def test_shared_conversion_matches_engine_quote():
    """Accuracy path and walk_to_quote_request → service to_engine stay in lockstep on anchors."""
    from service.quoting import to_engine
    from service.symbols import default_providers
    for n in range(1, 11):
        w = _walk(n)
        sel = w["sweep"]["anchor"]["selections"]
        q1 = engine_quote(w["risk"], sel)
        req, mapping = walk_to_quote_request(w["risk"], sel, price_ranges=False, allow_backdated=True)
        risk2, sel2, _ = to_engine(req, None, default_providers())
        q2 = engine_quote(risk2, sel2, term_months=req.term_months, renewal_years=req.renewal_years)
        assert q1["total"] == q2["total"]
        assert q1["lines"] == q2["lines"]
        assert any(m["walk_field"].endswith(".SR22") for m in mapping)
        assert any(m["walk_field"].startswith("risk.Prior") for m in mapping)
