"""HTTP service: summary plus trace, versioned by engine release and filing.

Run: .venv/bin/uvicorn service.app:app --port 8000      (docs at /docs)
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from fastapi import FastAPI, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from pydantic import ValidationError

from engine.rating import CLASS_PLANS, ENGINE_VERSION, RATE_SETS, RatingRefusal, catalog_status, engine_info, resolve_rate_set

from . import errors, validation
from .errors import responses
from .quoting import API_VERSION, FIELD_POLICY, Refusal, price, request_id
from .schema import QuoteRequest, VIN_RE, vin_check_digit_ok
from .symbols import NhtsaDecoder, SymbolLookupError, VinDecodeError, default_providers
from .walk_adapt import WalkQuoteBody, apply_sweep_target, walk_to_quote_request

ROOT = Path(__file__).resolve().parent.parent
GAP_REPORT = ROOT / "reports" / "gap_report.json"

app = FastAPI(title="Safeway CA personal auto rate engine", version=API_VERSION,
              description="Quotes from Safeway Insurance Company's filed California rating manual and underwriting "
                          "guide. Every number carries a trace to table, page and filing. Every non-2xx response "
                          "uses one envelope: {error: {code, message, fields: [{path, code, message}], details}, "
                          "api_version, engine_version, request_id}.")
errors.install(app)
app.state.decoder = NhtsaDecoder()
app.state.providers = default_providers()


def _headers(rate_filing: str | None = None, class_plan: str | None = None) -> dict:
    h = {"X-API-Version": API_VERSION, "X-Engine-Version": ENGINE_VERSION}
    if rate_filing:
        h["X-Rate-Filing"] = rate_filing
    if class_plan:
        h["X-Class-Plan"] = class_plan
    return h


@app.get("/v1/health", responses=responses("internal_error", status=500))
def health():
    return {"status": "ok", "engine": ENGINE_VERSION, "api": API_VERSION}


@app.get("/v1/version", responses=responses("internal_error", status=500))
def version(response: Response):
    response.headers.update(_headers())
    live = ROOT / "analysis" / "live_walk11_results.json"
    info = {"api_version": API_VERSION, "engine": engine_info(),
            "rate_sets": [{**s, "effective": str(s["effective"]), "transcribed": s["data_dir"] is not None} for s in RATE_SETS],
            "class_plans": [{**c, "effective": str(c["effective"])} for c in CLASS_PLANS],
            "symbol_vendor_configured": any(getattr(p, "configured", False) for p in app.state.providers),
            "filing_catalog": catalog_status(validation.today()),
            "quote_date_window": {"max_backdate_days": validation.MAX_BACKDATE_DAYS,
                                  "max_advance_months": validation.MAX_ADVANCE_MONTHS},
            "field_policy": FIELD_POLICY}
    if info["filing_catalog"]["stale"]:
        info["filing_catalog"]["message"] = (
            f"the filing catalog was last checked against SERFF {info['filing_catalog']['age_days']} days ago "
            f"({info['filing_catalog']['refreshed']}); run scripts/serff_watch.py on a fresh search")
    if live.exists():
        r = json.loads(live.read_text())
        obs = r.get("observations", r) if isinstance(r, dict) else r
        if isinstance(obs, list):
            info["engine"]["live_site_match"] = f"{sum(1 for x in obs if x.get('ok'))}/{len(obs)}"
    if GAP_REPORT.exists():
        gap = json.loads(GAP_REPORT.read_text())
        info["gap_classes"] = gap.get("summary", {}).get("by_class", {})
        info["gap_report"] = "reports/gap_report.md"
    return info


@app.get("/v1/filings", responses=responses("invalid_input", "filing_not_transcribed", "no_filing_in_force"))
def filings(response: Response, effective: date = Query(..., description="quote effective date")):
    try:
        rs = resolve_rate_set(effective)
    except RatingRefusal as e:
        raise Refusal(str(e), code=e.code, fields=[{"path": "effective", "code": e.code, "message": str(e)}]) from e
    response.headers.update(_headers(rs["rate_filing"], rs["class_plan"]))
    return {**rs, "effective": str(rs["effective"])}


@app.get("/v1/vehicles/decode/{vin}", responses={**responses("invalid_vin"), **responses("vin_decode_unavailable", status=502)})
def decode(vin: str, effective: date | None = Query(None, description="symbols in force on this date (default today)")):
    vin = vin.upper()
    if not VIN_RE.match(vin) or not vin_check_digit_ok(vin):
        msg = "not a valid 17-character VIN (check digit)"
        raise Refusal(msg, code="invalid_vin", fields=[{"path": "vin", "code": "invalid_vin", "message": msg}])
    try:
        d = app.state.decoder.decode(vin)
    except VinDecodeError as e:
        raise Refusal(str(e), code="vin_decode_unavailable", status=502) from e
    syms, errors = None, []
    for p in app.state.providers:
        try:
            r = p.lookup(vin, d.year, d.make, d.model, d.trim, effective=effective)
        except SymbolLookupError as e:
            errors.append(str(e))
            continue
        if r:
            syms = {"comp": r.comp, "coll": r.coll, "source": r.source}
            break
    return {"vin": vin, "year": d.year, "make": d.make, "model": d.model, "trim": d.trim, "body": d.body,
            "source": d.source, "iso_symbol": syms, "symbol_errors": errors}


@app.get("/v1/examples", responses=responses("internal_error", status=500))
def examples():
    """Ready-made requests: the walk 11 example and the canary scenarios, with the price the live site showed.
    They replay quotes observed on a fixed date, so they carry allow_backdated=true."""
    out = [{"id": "walk11-full", "title": "Insured, two vehicles, full coverage (walk 11)",
            "request": {**json.loads((ROOT / "examples" / "canonical_walk11_full.json").read_text()), "allow_backdated": True},
            "site_price": {"total_premium": "1846.00", "total_fees": "33.76", "observed": "2026-12-05"}}]
    scen = ROOT / "canary" / "scenarios.json"
    if scen.exists():
        for s in json.loads(scen.read_text())["scenarios"]:
            if s["id"] == "insured-two-vehicles-full-coverage":
                continue
            out.append({"id": s["id"], "title": s.get("title", s["id"]), "request": {**s["request"], "allow_backdated": True},
                        "site_price": {**s["last_site"], "observed": s["observed"]}})
    return out


@app.get("/", include_in_schema=False)
def ui():
    return FileResponse(ROOT / "service" / "ui" / "index.html")


@app.post("/v1/quote", responses=responses("invalid_input", "unsupported_option", "territory_not_found",
                                            "filing_not_transcribed", "no_filing_in_force", "ineligible",
                                            "below_min_confidence", "filing_unverified", "invalid_vin", "vin_decode_unavailable",
                                            "symbol_unavailable", "vehicle_not_listed"))
def post_quote(req: QuoteRequest, request: Request,
               include_trace: bool = Query(True, description="include the full calculation trace")):
    request.state.request_id = request_id(req)
    out = price(req, app.state.decoder, app.state.providers, include_trace=include_trace)
    return JSONResponse(content=out, headers=_headers(out["engine"]["rate_filing"], out["engine"]["class_plan"]))


def _walk_example():
    w = json.loads((ROOT / "input_source" / "walks" / "walk_09" / "walk.json").read_text())
    return {
        "summary": "walk_09 anchor (raw risk + selections)",
        "value": {
            "risk": w["risk"],
            "selections": w["sweep"]["anchor"]["selections"],
            "price_ranges": False,
            "allow_backdated": True,
        },
    }


@app.post("/v1/quote/walk", responses=responses("invalid_input", "unsupported_option", "territory_not_found",
                                                 "filing_not_transcribed", "no_filing_in_force", "ineligible",
                                                 "below_min_confidence", "filing_unverified", "invalid_vin",
                                                 "vin_decode_unavailable", "symbol_unavailable", "vehicle_not_listed"),
          openapi_extra={"requestBody": {"content": {"application/json": {"examples": {
              "walk_09_anchor": _walk_example()}}}}})
def post_quote_walk(body: WalkQuoteBody, request: Request,
                    include_trace: bool = Query(True, description="include the full calculation trace")):
    """Price from a raw walk.json risk object plus a sweep point's selections (brief minimum input)."""
    try:
        sel, lag = apply_sweep_target(body.selections, body.axis, body.target)
        req, mapping = walk_to_quote_request(
            body.risk, sel,
            price_ranges=body.price_ranges,
            min_confidence=body.min_confidence,
            allow_ineligible=body.allow_ineligible,
            require_current_filing=body.require_current_filing,
            allow_backdated=body.allow_backdated,
        )
    except (ValueError, KeyError, TypeError, ValidationError) as e:
        raise Refusal(str(e), code="invalid_input",
                      fields=[{"path": "risk", "code": "invalid_input", "message": str(e)}]) from e
    request.state.request_id = request_id(req)
    out = price(req, app.state.decoder, app.state.providers, include_trace=include_trace)
    out["input_mapping"] = mapping
    if lag:
        out["selection_lag_fixed"] = lag
    if body.axis is not None:
        out["sweep"] = {"axis": body.axis, "target": body.target}
    return JSONResponse(content=out, headers=_headers(out["engine"]["rate_filing"], out["engine"]["class_plan"]))
