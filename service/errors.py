"""One error envelope for every non-2xx response: {"error": {code, message, fields, details}, api_version,
engine_version, request_id}."""
from __future__ import annotations

import hashlib
import json
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from engine.rating import ENGINE_VERSION, RATE_SETS, Tables

from .quoting import API_VERSION, Refusal

ERROR_CODES = {
    "invalid_input": "the request is malformed or a value is impossible (see fields)",
    "unsupported_option": "a coverage option, limit or term that is not filed or not offered (see fields for why)",
    "territory_not_found": "the garaging ZIP is not in the filed territory table",
    "filing_not_transcribed": "the filing in force on the effective date is known but not transcribed",
    "no_filing_in_force": "no approved filing is in force on the effective date",
    "filing_unverified": "require_current_filing=true and the filing catalog does not confirm the filing is current",
    "ineligible": "the underwriting guide would decline the risk (set allow_ineligible=true to price it)",
    "below_min_confidence": "the quote is less certain than the caller's min_confidence (fields name the inputs)",
    "invalid_vin": "not a valid 17-character VIN (check digit)",
    "vin_decode_unavailable": "the VIN could not be decoded and no year/make/model was given",
    "symbol_unavailable": "comprehensive/collision requested but no ISO symbol, observed symbol or cost is available",
    "vehicle_not_listed": "the make is not in the filed vehicle list",
    "not_found": "no such endpoint",
    "method_not_allowed": "the endpoint does not accept this HTTP method",
    "internal_error": "an unexpected error; the request_id identifies it",
}
CA_MINIMUM = (30, 60, 15)  # California minimum liability limits since 2025-01-01 (SB 1107; previously 15/30/5)
OPTION_FIELDS = {"bodily_injury_property_damage": "BIPD", "uninsured_motorist_bodily_injury": "UMBI",
                 "medical_payments": "MED", "comprehensive_deductible": "deductible",
                 "collision_deductible": "deductible", "rental_daily": "rental", "term_months": "term"}


class ErrorField(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(description="dotted/indexed input path, e.g. drivers[0].years_licensed")
    code: str
    message: str


class ErrorBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(description="one of: " + ", ".join(ERROR_CODES))
    message: str
    fields: list[ErrorField] = Field(default_factory=list)
    details: dict[str, Any] = Field(default_factory=dict)


class ErrorEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid")
    error: ErrorBody
    api_version: str
    engine_version: str
    request_id: str


def _example(code, message, fields=(), details=None):
    return {"summary": code, "value": {"error": {"code": code, "message": message, "fields": list(fields),
                                                 "details": details or {}},
                                       "api_version": API_VERSION, "engine_version": ENGINE_VERSION,
                                       "request_id": "3f2a9c41d07be815"}}


EXAMPLES = {
    "invalid_input": _example("invalid_input", "drivers[0].years_licensed: 70 years licensed is impossible for age 64 "
                              "on 2026-12-20: at most 48", [{"path": "drivers[0].years_licensed",
                                                            "code": "years_licensed_exceeds_age", "message": "..."}]),
    "unsupported_option": _example("unsupported_option", "coverages.bodily_injury_property_damage: 25/50/15 is below "
                                   "California's minimum liability limits of 30/60/15 (since 2025-01-01)",
                                   [{"path": "coverages.bodily_injury_property_damage", "code": "unsupported_option",
                                     "message": "..."}]),
    "ineligible": _example("ineligible", "Safeway's underwriting guide would decline this risk: ...",
                           details={"eligibility": {"eligible": False, "reasons": [
                               {"code": "bi_accidents_3y", "driver_or_vehicle": "drivers[0]", "rule": "...",
                                "source": "Underwriting Guide (PERR-134905770, eff. 2026-07-10) p.2 'Unacceptable Drivers'"}]}}),
    "below_min_confidence": _example("below_min_confidence", "quote does not meet caller policy min_confidence=high: "
                                     "liability/UM/med is medium because drivers[0].mvr_checked=false",
                                     [{"path": "drivers[0].mvr_checked", "code": "below_min_confidence", "message": "..."}]),
    "filing_unverified": _example("filing_unverified", "Filing not verified as current: the effective date 2026-12-20 is "
                                  "after the filing catalog was last checked (2026-10-02); ... To refresh: run a SERFF "
                                  "search for Safeway (NAIC 12521), then scripts/serff_watch.py on the results.",
                                  [{"path": "effective_date", "code": "filing_unverified", "message": "..."}],
                                  details={"filing_freshness": {"status": "unverified", "catalog_checked": "2026-10-02",
                                                                "age_days": 65, "quote_after_check": True,
                                                                "message": "...", "how_to_refresh": "..."}}),
    "territory_not_found": _example("territory_not_found", "vehicle 1: garaging ZIP 10001 is not in the filed territory "
                                    "table; cannot price", [{"path": "garaging_zip", "code": "territory_not_found",
                                                             "message": "..."}]),
}


def responses(*codes, status=422):
    """OpenAPI 'responses' entry documenting the envelope with examples for the given codes."""
    ex = {c: EXAMPLES.get(c) or _example(c, ERROR_CODES[c]) for c in codes}
    return {status: {"model": ErrorEnvelope, "description": "error envelope; error.code is one of " + ", ".join(codes),
                     "content": {"application/json": {"examples": ex}}}}


def path_of(loc) -> str:
    """('body', 'drivers', 0, 'years_licensed') -> 'drivers[0].years_licensed'."""
    out = ""
    for part in loc[1:] if loc and loc[0] in ("body", "query", "path", "header") else loc:
        if isinstance(part, int):
            out += f"[{part}]"
        elif part not in ("function-after", "function-before") and not str(part).startswith(("literal[", "function-")):
            out += ("." if out else "") + str(part)
    return out or (loc[0] if loc else "body")


def _limits(s):
    return tuple(int(p) for p in str(s).split("/"))


def option_reason(field: str, value) -> str:
    """Why an option is refused: below the California minimum, filed but not offered, or not filed at all."""
    kind = OPTION_FIELDS[field]
    T = Tables(max((s for s in RATE_SETS if s["data_dir"]), key=lambda s: s["effective"])["data_dir"])
    offered = T.f["offered_limits"]
    if kind == "term":
        return f"{value}-month term is not filed; Safeway files 6-month and 12-month terms only"
    if kind in ("BIPD", "UMBI"):
        table = T.f["bipd_limits" if kind == "BIPD" else "umbi_limits"]
        try:
            lim = _limits(value)
        except ValueError:
            return f"'{value}' is not a limit; offered: {', '.join(offered[kind])}"
        floor = CA_MINIMUM if kind == "BIPD" else CA_MINIMUM[:2]
        if len(lim) == len(floor) and any(a < b for a, b in zip(lim, floor)):
            where = "the filed table still lists it (manual p.3), but " if value in table else ""
            return (f"{value} is below California's minimum liability limits of {'/'.join(map(str, floor))}, in force "
                    f"since 2025-01-01 (SB 1107); {where}it can no longer be written; offered: {', '.join(offered[kind])}")
        if value in table:
            return f"{value} is filed but not offered on Safeway's site (UW guide p.16); offered: {', '.join(offered[kind])}"
        return f"{value} is not a filed limit; offered: {', '.join(offered[kind])}"
    if kind == "MED":
        return f"${value} medical payments is not offered; offered: {', '.join('$' + v for v in offered['MED'])}"
    if kind == "deductible":
        return f"${value} deductible is not filed; offered: {', '.join('$' + v for v in offered['deductible'])}"
    rents = [k for k in T.f["rental"]["gd"] if not k.startswith("_")]
    return f"${value}/day rental is not filed; offered: {', '.join('$' + v + '/day' for v in rents)}"


def _field_code(err) -> str:
    t, name = err["type"], err["loc"][-1] if err["loc"] else ""
    if name in OPTION_FIELDS and t not in ("missing", "int_type", "int_parsing", "string_type"):
        return "unsupported_option"
    if name == "vin" and t == "value_error":
        return "invalid_vin"
    return {"missing": "required", "extra_forbidden": "unknown_field", "json_invalid": "invalid_json"}.get(t, t)


def _field_message(err, code) -> str:
    if code == "unsupported_option":
        return option_reason(err["loc"][-1], err.get("input"))
    msg = err["msg"]
    return msg[len("Value error, "):] if msg.startswith("Value error, ") else msg


def request_id_for(request: Request, body: bytes | None) -> str:
    raw = f"{API_VERSION}|{ENGINE_VERSION}|{request.method}|{request.url.path}|{request.url.query}|".encode() + (body or b"")
    return hashlib.sha256(raw).hexdigest()[:16]


def envelope(status, code, message, request_id, fields=None, details=None, headers=None):
    body = ErrorEnvelope(error=ErrorBody(code=code, message=message, fields=fields or [], details=details or {}),
                         api_version=API_VERSION, engine_version=ENGINE_VERSION, request_id=request_id)
    h = {"X-API-Version": API_VERSION, "X-Engine-Version": ENGINE_VERSION, "X-Request-Id": request_id, **(headers or {})}
    return JSONResponse(status_code=status, content=json.loads(body.model_dump_json()), headers=h)


async def _body(request: Request) -> bytes:
    try:
        return await request.body()
    except Exception:
        return b""


def install(app: FastAPI):
    @app.exception_handler(Refusal)
    async def refusal(request: Request, e: Refusal):
        rid = getattr(request.state, "request_id", None) or request_id_for(request, await _body(request))
        return envelope(e.status, e.code, str(e), rid, e.fields, e.details)

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, e: RequestValidationError):
        fields = []
        for err in e.errors():
            code = _field_code(err)
            fields.append({"path": path_of(err["loc"]), "code": code, "message": _field_message(err, code)})
        codes = {f["code"] for f in fields}
        top = next((c for c in ("unsupported_option", "invalid_vin") if codes == {c}), "invalid_input")
        msg = "; ".join(f"{f['path']}: {f['message']}" for f in fields) or "invalid request"
        return envelope(422, top, msg, request_id_for(request, await _body(request)), fields)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, e: StarletteHTTPException):
        code = {404: "not_found", 405: "method_not_allowed"}.get(e.status_code, "invalid_input")
        detail = e.detail if isinstance(e.detail, str) else ERROR_CODES[code]
        return envelope(e.status_code, code, detail, request_id_for(request, await _body(request)),
                        headers=dict(e.headers or {}))

    @app.exception_handler(Exception)
    async def crash(request: Request, e: Exception):
        return envelope(500, "internal_error", f"unexpected {type(e).__name__}; nothing was priced",
                        request_id_for(request, await _body(request)))
