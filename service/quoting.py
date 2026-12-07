"""Canonical request -> engine inputs -> quote, with refuse / assume / range handling for missing fields."""
from __future__ import annotations

import copy
import hashlib
import json
import re
from datetime import timedelta
from decimal import Decimal

from engine.rating import ENGINE_VERSION, ConfidenceRefusal, RatingRefusal, quote as engine_quote

from .schema import Driver, QuoteRequest, Relation
from .symbols import SymbolLookupError, SymbolProvider, VinDecodeError, VinDecoder
from . import validation
from .validation import field_errors

API_VERSION = "1.4.0"

# What happens when an input is missing. Refusals surface as HTTP 422 with the reason.
FIELD_POLICY = {
    "refuse": [
        "effective_date, garaging_zip, at least one driver and one vehicle, BI/PD limit (schema)",
        "driver years_licensed (the experience row moves the price too much to assume)",
        "vehicle identity: VIN or year + make + model; a VIN that does not decode and has no year/make/model",
        "garaging ZIP not in the filed territory table; limits or deductibles not filed or no longer offered",
        "comprehensive/collision on a vehicle with no ISO symbol, no observed symbol and no cost",
        "quotes below the caller's min_confidence",
    ],
    "assume": [
        "marital status other than married rates as single (manual has only married/single rows)",
        "no VIN symbol: symbol observed on the Safeway site for that year/make/model (medium confidence)",
        "renewal_years 0: new business (renewal factor 1.000, new-business policy fee)",
        "one_way_miles, gender, contact details: not rating variables",
    ],
    "range": [
        "GPA missing for a driver licensed under 8 years: priced not-good-student, plus a good-student scenario",
        "no MVR (mvr_checked false, no incidents, no points): priced clean, plus a one-minor-violation scenario",
    ],
}

_REL = {Relation.self_: "Self", Relation.spouse: "Spouse", Relation.child: "Child", Relation.parent: "Parent",
        Relation.other_relative: "Other Relative", Relation.other: "Other"}
_ANTI = {"none": "None", "alarm_only": "ALARM ONLY", "active": "ACTIVE", "passive": "PASSIVE", "lojack": "LOJACK",
         "tele_trac": "TELE TRAC", "other": "OTHER"}


class Refusal(ValueError):
    """A request the service will not price. code is the machine-readable error code."""

    def __init__(self, message: str, code: str = "invalid_input", fields: list | None = None,
                 details: dict | None = None, status: int = 422):
        super().__init__(message)
        self.code, self.fields, self.details, self.status = code, fields or [], details or {}, status


def _money(n: int) -> str:
    return f"${n:,}"


def _limit(s: str) -> str:
    return "/".join(_money(int(p) * 1000) for p in s.split("/"))


def _driver(d: Driver, eff) -> dict:
    out = {"First": d.first_name, "Last": d.last_name, "DOB": d.date_of_birth.isoformat(), "Relation": _REL[d.relation],
           "Marital": d.marital_status.value.replace("_", " ").title(), "YearsLicensed": d.years_licensed,
           "Status": "Licensed", "LicState": "CA", "MVRChecked": d.mvr_checked,
           "SR22": {"yes": "Yes", "no": "No", "unknown": "Unknown"}[d.sr22]}
    if d.sr22_form:
        out["SR22Form"] = d.sr22_form
    if d.gpa is not None:
        out["GPA"] = d.gpa
    elif d.good_student is not None:
        out["GoodStudent"] = d.good_student
    if d.good_driver is not None:
        out["GoodDriver"] = d.good_driver
    if d.surcharge_points is not None:
        out["Points"] = d.surcharge_points
    if d.mature_course_date:
        out["DefensiveCourse"], out["DefensiveCourseDate"] = "Yes", d.mature_course_date.isoformat()
    viol, loss = [], []
    for x in d.incidents:
        e = {"Type": x.kind.value, "Date": x.date.isoformat()}
        if x.description:
            e["Description"] = x.description
        if x.dui:
            e["Dui"] = True
        if x.at_fault is not None:
            e["AtFault"] = x.at_fault
        if x.amount_paid is not None:
            e["Amount"] = x.amount_paid
        if x.rated_points is not None:
            e["Points"] = x.rated_points
        if x.dmv_points is not None:
            e["DMVPoints"] = x.dmv_points
        (loss if x.kind.value.startswith("accident") else viol).append(e)
    out["Violations"], out["Losses"] = viol or None, loss or None
    if d.mvr_checked and not d.incidents and d.surcharge_points is None:
        out["Points"] = 0
    return out


def to_engine(req: QuoteRequest, decoder: VinDecoder | None, providers: list[SymbolProvider]):
    """Returns (risk, selections, notes). notes: service-level assumptions/warnings in engine format."""
    notes = {"assumptions": [], "warnings": [], "vehicle_sources": []}
    vehicles = []
    for i, v in enumerate(req.vehicles):
        label = f"vehicle {i + 1}"
        year, make, model, trim = v.year, v.make, v.model, v.trim
        src = {"vehicle": label, "identity": "caller"}
        if v.vin and decoder is not None:
            try:
                dec = decoder.decode(v.vin)
                if year and make and model and (year != dec.year or make.upper() != dec.make):
                    notes["warnings"].append(f"{label}: caller year/make {year} {make} differs from VIN decode "
                                             f"{dec.year} {dec.make}; using the caller's values")
                else:
                    year, make, model = year or dec.year, make or dec.make, model or dec.model
                    trim = trim or dec.trim
                    src["identity"] = dec.source
            except VinDecodeError as e:
                if not (year and make and model):
                    msg = f"{label}: {e}; supply year, make and model"
                    raise Refusal(msg, code="vin_decode_unavailable",
                                  fields=[{"path": f"vehicles[{i}].vin", "code": "vin_decode_unavailable", "message": msg}]) from e
                notes["warnings"].append(f"{label}: {e}; used the caller's year/make/model")
        elif v.vin and not (year and make and model):
            msg = f"{label}: no VIN decoder available; supply year, make and model"
            raise Refusal(msg, code="vin_decode_unavailable",
                          fields=[{"path": f"vehicles[{i}].vin", "code": "vin_decode_unavailable", "message": msg}])
        ev = {"Year": year, "Make": make, "Model": model, "Trim": trim, "Use": v.use.value,
              "Mileage": v.annual_miles, "OneWayMiles": v.one_way_miles,
              "Garaged": {"ZIP": v.garaging_zip or req.garaging_zip, "State": "CA"},
              "AntiTheft": _ANTI[v.anti_theft.value], "Salvaged": v.salvaged, "Modified": v.modified}
        if v.vin:
            ev["VIN"] = v.vin
        if v.cost_new is not None:
            ev["Cost"] = v.cost_new
        vc = req.coverages.vehicles[i] if i < len(req.coverages.vehicles) else None
        if v.iso_symbol:
            ev["ISOSymbol"] = {"COMP": v.iso_symbol.comp, "COLL": v.iso_symbol.coll}
            src["symbol"] = "caller ISO symbol"
        elif not (vc and vc.comprehensive_deductible):
            src["symbol"] = "not needed (no comprehensive or collision)"
        else:
            for p in providers:
                try:
                    r = p.lookup(v.vin, year, make, model, trim, effective=req.effective_date)
                except SymbolLookupError as e:
                    notes["warnings"].append(f"{label}: {e}; symbol taken from the next source")
                    continue
                if r:
                    ev["ISOSymbol"] = {"COMP": r.comp, "COLL": r.coll}
                    src["symbol"] = r.source
                    break
            else:
                src["symbol"] = "engine fallback (observed site symbol, else cost table)"
        notes["vehicle_sources"].append(src)
        vehicles.append(ev)

    named = next(d for d in req.drivers if d.relation == Relation.self_)
    risk = {"State": "CA", "Effective": req.effective_date.isoformat(), "RenewalYears": req.renewal_years,
            "Applicant": {"First": named.first_name, "Last": named.last_name, "DOB": named.date_of_birth.isoformat(),
                          "Marital": named.marital_status.value.title(), "Mailing": {"ZIP": req.garaging_zip, "State": "CA"}},
            "Auto": {"Drivers": [_driver(d, req.effective_date) for d in req.drivers], "Vehicles": vehicles}}
    if req.prior_insurance is not None:
        risk["PriorInsurance"] = {"status": req.prior_insurance.status,
                                  "proof_available": req.prior_insurance.proof_available}

    c = req.coverages
    sel = {"bodily injury / property damage": _limit(c.bodily_injury_property_damage),
           "uninsured motorist bodily injury": _limit(c.uninsured_motorist_bodily_injury) if c.uninsured_motorist_bodily_injury else "NONE",
           "medical payments": _money(c.medical_payments) if c.medical_payments else "NONE"}
    for i in range(len(vehicles)):
        vc = c.vehicles[i] if i < len(c.vehicles) else None
        pre = "" if i == 0 else f"vehicle {i + 1}'s "
        sel[pre + "comprehensive deductible"] = f"{_money(vc.comprehensive_deductible)} Deductible" if vc and vc.comprehensive_deductible else "NONE"
        sel[pre + "collision deductible"] = f"{_money(vc.collision_deductible)} Deductible" if vc and vc.collision_deductible else "NONE"
        sel[pre + "collision deductible waiver"] = "YES" if vc and vc.cdw else "NO"
        sel[pre + "uninsured motorist property damage"] = "YES" if vc and vc.umpd else "NO"
        sel[pre + "rental"] = f"${vc.rental_daily}/30 DAYS" if vc and vc.rental_daily else "NONE"
    return risk, sel, notes


def _price(req: QuoteRequest, decoder, providers):
    risk, sel, notes = to_engine(req, decoder, providers)
    try:
        q = engine_quote(risk, sel, term_months=req.term_months, renewal_years=req.renewal_years,
                         min_confidence=req.min_confidence, today=validation.today())
    except ConfidenceRefusal as e:
        raise Refusal(str(e), code="below_min_confidence",
                      fields=[{"path": p, "code": "below_min_confidence",
                               "message": f"unknown or inferred; keeps the quote below min_confidence={e.minimum}"}
                              for p in e.inputs],
                      details={"min_confidence": e.minimum, "below": e.below}) from e
    except RatingRefusal as e:
        path = e.path
        m = re.fullmatch(r"vehicles\[(\d+)\]\.garaging_zip", path or "")
        if m and not req.vehicles[int(m[1])].garaging_zip:
            path = "garaging_zip"
        raise Refusal(str(e), code=e.code,
                      fields=[{"path": path, "code": e.code, "message": str(e)}] if path else []) from e
    except (ValueError, KeyError) as e:
        raise Refusal(str(e)) from e
    return q, notes


def range_scenarios(req: QuoteRequest):
    """(field, why, label, modified request) for each missing field priced as a range."""
    out = []
    for i, d in enumerate(req.drivers):
        who = f"{d.first_name} {d.last_name}"
        if d.years_licensed < 8 and d.gpa is None and d.good_student is None:
            r = req.model_copy(deep=True)
            r.drivers[i].gpa = 3.0
            out.append((f"drivers[{i}].gpa", f"{who} is licensed under 8 years and no GPA was given",
                        "good student (GPA 3.0+)", r))
        if not d.mvr_checked and not d.incidents and d.surcharge_points is None:
            r = req.model_copy(deep=True)
            r.drivers[i].incidents = [{"kind": "minor", "date": req.effective_date - timedelta(days=365),
                                       "description": "range scenario: one minor violation in the last 3 years"}]
            r = QuoteRequest.model_validate(r.model_dump())
            out.append((f"drivers[{i}].incidents", f"no MVR for {who}; priced as a clean record",
                        "one minor violation (1 point)", r))
        # SR-22 fee ranges (UW guide p.8): $30 Owner's/Operator's vs $60 Broad Form.
        if d.sr22 == "unknown":
            for form, label, amt in (("owner", "driver needs an SR-22 · Owner's Filing ($30)", 30),
                                     ("broad", "driver needs an SR-22 · Broad Form ($60)", 60)):
                r = req.model_copy(deep=True)
                r.drivers[i].sr22 = "yes"
                r.drivers[i].sr22_form = form
                out.append((f"drivers[{i}].sr22", f"SR-22 unknown for {who}; filed fee is $30 or $60 (UW guide p.8)",
                            label, r))
    return out


def request_id(req: QuoteRequest) -> str:
    body = json.dumps(req.model_dump(mode="json"), sort_keys=True)
    return hashlib.sha256(f"{API_VERSION}|{ENGINE_VERSION}|{body}".encode()).hexdigest()[:16]


def fee_lines(q: dict) -> list[dict]:
    """Named fee rows (policy fee, fraud, SR-22, …) with filing citations, always present even without the trace."""
    return [{"name": t["step"], "amount": t["value"], "source": t.get("source")}
            for t in q.get("trace") or [] if t.get("coverage") == "FEES"]


def summarise(q: dict) -> dict:
    return {"total": q["total"], "total_premium": q["total_premium"], "total_fees": q["total_fees"],
            "fee_lines": fee_lines(q),
            "term_months": q["term_months"], "lines": {k: v for k, v in q["lines"].items() if Decimal(v) != 0},
            "driver_assignment": q["driver_assignment"], "unrated_drivers": q["unrated_drivers"],
            "eligibility": q["eligibility"], "confidence": q["confidence"]}


def price(req: QuoteRequest, decoder: VinDecoder | None, providers: list[SymbolProvider], include_trace=True) -> dict:
    errors = field_errors(req)
    if errors:
        raise Refusal("; ".join(f"{e['path']}: {e['message']}" for e in errors), code="invalid_input", fields=errors)
    q, notes = _price(req, decoder, providers)
    fresh = q["filing_freshness"]
    if req.require_current_filing and fresh["status"] != "current":
        raise Refusal(f"{fresh['message']} require_current_filing=true, so nothing was priced. To refresh: "
                      f"{fresh['how_to_refresh']}.", code="filing_unverified",
                      fields=[{"path": "effective_date", "code": "filing_unverified", "message": fresh["message"]}],
                      details={"filing_freshness": fresh})
    elig = q["eligibility_detail"]
    if not elig["eligible"] and not req.allow_ineligible:
        raise Refusal("Safeway's underwriting guide would decline this risk: "
                      + "; ".join(r["rule"] for r in elig["reasons"])
                      + ". Set allow_ineligible=true to see the filed-rate premium anyway.",
                      code="ineligible", details={"eligibility": elig})
    ranges = []
    if req.price_ranges:
        base = Decimal(q["total"])
        moves = []
        for field, why, label, r in range_scenarios(req):
            try:
                alt, _ = _price(r, decoder, providers)
                ranges.append({"field": field, "why": why, "scenarios": [
                    {"label": "as priced", "total": q["total"]},
                    {"label": label, "total": alt["total"], "eligible": alt["eligibility_detail"]["eligible"],
                     "eligibility": alt["eligibility"]}]})
                moves.append((Decimal(alt["total"]) - base, r))
            except Refusal as e:
                ranges.append({"field": field, "why": why, "scenarios": [{"label": label, "refused": str(e)}]})
        if moves:
            def combo(sign):
                pick = [r for d, r in moves if d * sign > 0]
                if not pick:
                    return q["total"]
                merged = req.model_copy(deep=True)
                for r in pick:
                    for i, d in enumerate(r.drivers):
                        if d.gpa is not None and merged.drivers[i].gpa is None:
                            merged.drivers[i].gpa = d.gpa
                        if d.incidents and not merged.drivers[i].incidents:
                            merged.drivers[i].incidents = d.incidents
                        if d.sr22 == "yes" and merged.drivers[i].sr22 != "yes":
                            merged.drivers[i].sr22 = "yes"
                        if d.sr22_form and merged.drivers[i].sr22_form is None:
                            merged.drivers[i].sr22_form = d.sr22_form
                return _price(merged, decoder, providers)[0]["total"]
            ranges_total = {"low": combo(-1), "high": combo(1)}
        else:
            ranges_total = None
    else:
        ranges_total = None
    out = {
        "api_version": API_VERSION,
        "request_id": request_id(req),
        "engine": {**q["engine"], "rate_filing": q["filing"]["rate_filing"], "class_plan": q["filing"]["class_plan"]},
        "summary": summarise(q),
        "eligibility": elig,
        "filing_freshness": fresh,
        "price_range": ranges_total,
        "ranges": ranges,
        "requested_vs_priced": q["requested_vs_priced"],
        "assumptions": notes["assumptions"] + q["assumptions"],
        "missing_inputs_that_could_change_price": q["missing_inputs_that_could_change_price"],
        "warnings": notes["warnings"] + q["warnings"],
        "vehicle_sources": notes["vehicle_sources"],
        "filing": q["filing"],
    }
    if include_trace:
        out["trace"] = q["trace"]
    return out
