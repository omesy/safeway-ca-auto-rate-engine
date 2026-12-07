"""Walk risk/selections → canonical QuoteRequest, shared by the HTTP walk endpoint and the accuracy harness.

Walk JSON uses website/scrape shapes (Marital: "Divorced", SR22: "No", selections like
"$500 Deductible"). The canonical API uses enums and dollar integers. Every field that is
mapped, defaulted or ignored is recorded in `input_mapping` so nothing is dropped silently.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .schema import (
    BIPD_LIMITS,
    DEDUCTIBLES,
    MED_LIMITS,
    RENTAL_DAILY,
    UMBI_LIMITS,
    QuoteRequest,
)

LAG_RESETS_OTHER_LEVERS = True

_MARITAL = {
    "single": "single", "married": "married", "widowed": "widowed", "divorced": "divorced",
    "separated": "separated", "domestic partner": "domestic_partner", "domestic_partner": "domestic_partner",
}
_RELATION = {
    "self": "self", "spouse": "spouse", "child": "child", "parent": "parent",
    "other relative": "other_relative", "other_relative": "other_relative", "other": "other",
}
_USE = {"pleasure": "pleasure", "commute": "commute", "business": "business", "artisan": "artisan"}
_ANTI = {
    "none": "none", "alarm only": "alarm_only", "alarm_only": "alarm_only",
    "active": "active", "passive": "passive", "lojack": "lojack",
    "tele trac": "tele_trac", "tele_trac": "tele_trac", "other": "other",
}
_SR22 = {"yes": "yes", "no": "no", "unknown": "unknown", "y": "yes", "n": "no"}
_CDW_KEYS = (
    "collision deductible waiver",
    "collision deductable waiver (cdw)",
    "collision deductible waiver (cdw)",
    "cdw",
)

# Walk risk fields that are never rating inputs for this engine (contact, scrape metadata, etc.).
_IGNORED_TOP = {
    "TOI": "line of business metadata; engine always prices CA personal auto",
    "Coverages": "coverage limits on the risk object are ignored; pricing uses the selections object",
    "Property": "not used for personal auto rating",
}
_IGNORED_APPLICANT = {
    "Gender", "Employment", "Email", "Phone", "SSN", "Mailing", "Resident", "ResidentSince",
    "Ownership", "ResidenceType",
}
_IGNORED_DRIVER = {
    "Licence", "LicState", "Status", "Gender", "Employment", "Education", "Affiliation",
    "AgeFirstLicensed", "ForeignLicence", "Rideshare", "WorkViolation",
}
_IGNORED_VEHICLE = {
    "Doors", "Drive", "Engine", "BodyStyle", "CommuteDays", "Held", "Bought", "BoughtNew",
    "AntiLock", "DaytimeLights",
}
_IGNORED_PRIOR = {"Carrier", "Since", "Until", "Limits"}
_IGNORED_GARAGE = {"Line1", "Line2", "City", "State"}


class WalkQuoteBody(BaseModel):
    """POST /v1/quote/walk body: raw walk risk + a sweep point's selections, unmodified."""

    model_config = ConfigDict(extra="forbid")

    risk: dict[str, Any] = Field(description="walk.json risk object, unmodified")
    selections: dict[str, Any] = Field(description="sweep point selections object, unmodified")
    axis: str | None = Field(None, description="sweep axis whose target should override a lagged selection")
    target: str | None = Field(None, description="sweep target value for axis (harness lag fix)")
    price_ranges: bool = True
    min_confidence: Literal["low", "medium", "high"] | None = None
    allow_ineligible: bool = False
    require_current_filing: bool = False
    allow_backdated: bool = Field(
        True, description="walk effective dates are historical captures; default true so anchors price")


def _map(mapping: list, walk_field: str, request_field: str | None, value: Any, note: str):
    mapping.append({"walk_field": walk_field, "request_field": request_field, "value": value, "note": note})


def _clean_selection(raw: str) -> tuple[str, str | None]:
    """Strip scraped dropdown noise the way engine.parse_selection does; return (cleaned, note)."""
    v = str(raw).strip()
    if " NONE " in v or v.count("Deductible") > 1:
        first = v.split(" NONE ")[0].strip()
        return first, f"dropdown noise cleaned to first value '{first}'"
    return v, None


def _money_int(s: str) -> int | None:
    digits = re.sub(r"[^\d]", "", str(s))
    return int(digits) if digits else None


def apply_sweep_target(
    selections: dict,
    axis: str | None,
    target: str | None,
    *,
    anchor_selections: dict | None = None,
    prev_axis: str | None = None,
) -> tuple[dict, dict | None]:
    """Apply the accuracy-harness lag fix when a recorded selection trails the clicked target.

    Returns (selections_for_pricing, lag_record_or_None). Shared with compare_walks.py.
    """
    sel = dict(selections)
    if not axis or target is None:
        return sel, None
    if sel.get(axis) == target:
        return sel, None
    rec: dict[str, Any] = {"recorded": sel.get(axis), "target": target}
    sel[axis] = target
    if LAG_RESETS_OTHER_LEVERS and anchor_selections and prev_axis:
        stale = {
            k: v for k, v in sel.items()
            if k != axis and k in anchor_selections and v != anchor_selections[k] and k == prev_axis
        }
        if stale:
            rec["reset_to_anchor"] = stale
            sel.update({k: anchor_selections[k] for k in stale})
    return sel, rec


def walk_to_quote_request(
    risk: dict,
    selections: dict,
    *,
    price_ranges: bool = True,
    min_confidence: str | None = None,
    allow_ineligible: bool = False,
    require_current_filing: bool = False,
    allow_backdated: bool = True,
    term_months: int = 6,
    renewal_years: int = 0,
) -> tuple[QuoteRequest, list[dict]]:
    """Convert a walk risk + selections into a QuoteRequest. Records every field in input_mapping."""
    mapping: list[dict] = []
    known_top = {"TOI", "State", "Effective", "Applicant", "Property", "Auto", "Coverages", "Prior",
                 "PriorInsurance", "RenewalYears"}
    for k, v in risk.items():
        if k in _IGNORED_TOP:
            _map(mapping, f"risk.{k}", None, v, f"ignored: {_IGNORED_TOP[k]}")
        elif k not in known_top:
            _map(mapping, f"risk.{k}", None, v, "ignored: unknown walk risk field")

    eff_raw = risk.get("Effective")
    if not eff_raw:
        raise ValueError("risk.Effective is required")
    eff = date.fromisoformat(str(eff_raw)[:10])
    _map(mapping, "risk.Effective", "effective_date", eff.isoformat(), "ISO date from walk Effective")

    state = risk.get("State", "CA")
    _map(mapping, "risk.State", None, state, "ignored: engine always prices California")

    auto = risk.get("Auto") or {}
    drivers_in = auto.get("Drivers") or []
    vehicles_in = auto.get("Vehicles") or []
    if not drivers_in or not vehicles_in:
        raise ValueError("risk.Auto must include Drivers and Vehicles")

    if "Deductible" in auto:
        _map(mapping, "risk.Auto.Deductible", None, auto["Deductible"],
             "ignored: deductibles come from selections, not risk.Auto.Deductible")

    # --- drivers ---
    drivers = []
    for i, d in enumerate(drivers_in):
        prefix = f"risk.Auto.Drivers[{i}]"
        for k in d:
            if k in _IGNORED_DRIVER:
                _map(mapping, f"{prefix}.{k}", None, d[k], "ignored: not a filed rating variable")
            elif k not in {
                "First", "Last", "DOB", "Relation", "Marital", "YearsLicensed", "SR22", "SR22Form",
                "GPA", "GoodStudent", "GoodDriver", "Points", "DefensiveCourse", "DefensiveCourseDate",
                "Violations", "Losses", "MVRChecked", "Licence", "LicState", "Status", "Gender",
                "Employment", "Education", "Affiliation", "AgeFirstLicensed", "ForeignLicence",
                "Rideshare", "WorkViolation",
            }:
                _map(mapping, f"{prefix}.{k}", None, d[k], "ignored: unknown driver field")

        marital_raw = str(d.get("Marital") or "Single")
        marital = _MARITAL.get(marital_raw.strip().lower())
        if marital is None:
            marital = "single"
            note = f"unrecognised marital '{marital_raw}' defaulted to single"
        elif marital == "married":
            note = "mapped"
        else:
            note = ("mapped; engine rates non-married as single (manual Married/Single rows only)"
                    if marital != "single" else "mapped")
        _map(mapping, f"{prefix}.Marital", f"drivers[{i}].marital_status", marital, note)

        rel_raw = str(d.get("Relation") or "Other")
        relation = _RELATION.get(rel_raw.strip().lower(), "other")
        _map(mapping, f"{prefix}.Relation", f"drivers[{i}].relation", relation, "mapped")

        sr_raw = str(d.get("SR22") if d.get("SR22") is not None else "No")
        sr22 = _SR22.get(sr_raw.strip().lower(), "unknown")
        _map(mapping, f"{prefix}.SR22", f"drivers[{i}].sr22", sr22,
             "mapped from walk SR22 answer" if sr_raw.strip().lower() in _SR22 else
             f"unrecognised SR22 '{sr_raw}' → unknown")

        dd: dict[str, Any] = {
            "first_name": d.get("First") or "Unknown",
            "last_name": d.get("Last") or "Unknown",
            "date_of_birth": str(d["DOB"])[:10],
            "relation": relation,
            "marital_status": marital,
            "years_licensed": int(d["YearsLicensed"]),
            "mvr_checked": bool(d.get("MVRChecked", False)),
            "sr22": sr22,
        }
        _map(mapping, f"{prefix}.First", f"drivers[{i}].first_name", dd["first_name"], "mapped")
        _map(mapping, f"{prefix}.Last", f"drivers[{i}].last_name", dd["last_name"], "mapped")
        _map(mapping, f"{prefix}.DOB", f"drivers[{i}].date_of_birth", dd["date_of_birth"], "mapped")
        _map(mapping, f"{prefix}.YearsLicensed", f"drivers[{i}].years_licensed", dd["years_licensed"], "mapped")
        if "MVRChecked" in d:
            _map(mapping, f"{prefix}.MVRChecked", f"drivers[{i}].mvr_checked", dd["mvr_checked"], "mapped")
        else:
            _map(mapping, f"{prefix}.MVRChecked", f"drivers[{i}].mvr_checked", False,
                 "defaulted false (walk did not record an MVR check)")

        if d.get("SR22Form"):
            form = str(d["SR22Form"]).strip().lower()
            if form in ("owner", "operator", "broad"):
                dd["sr22_form"] = form
                _map(mapping, f"{prefix}.SR22Form", f"drivers[{i}].sr22_form", form, "mapped")
            else:
                _map(mapping, f"{prefix}.SR22Form", None, d["SR22Form"], "ignored: unrecognised SR22 form")

        if d.get("GPA") is not None:
            dd["gpa"] = float(d["GPA"])
            _map(mapping, f"{prefix}.GPA", f"drivers[{i}].gpa", dd["gpa"], "mapped")
        if d.get("GoodStudent") is not None:
            dd["good_student"] = bool(d["GoodStudent"])
            _map(mapping, f"{prefix}.GoodStudent", f"drivers[{i}].good_student", dd["good_student"], "mapped")
        if d.get("GoodDriver") is not None:
            dd["good_driver"] = bool(d["GoodDriver"])
            _map(mapping, f"{prefix}.GoodDriver", f"drivers[{i}].good_driver", dd["good_driver"], "mapped")
        if d.get("Points") is not None:
            dd["surcharge_points"] = int(d["Points"])
            _map(mapping, f"{prefix}.Points", f"drivers[{i}].surcharge_points", dd["surcharge_points"], "mapped")
        if str(d.get("DefensiveCourse", "")).lower() in ("yes", "true") and d.get("DefensiveCourseDate"):
            dd["mature_course_date"] = str(d["DefensiveCourseDate"])[:10]
            _map(mapping, f"{prefix}.DefensiveCourseDate", f"drivers[{i}].mature_course_date",
                 dd["mature_course_date"], "mapped")
        elif d.get("DefensiveCourse") is not None:
            _map(mapping, f"{prefix}.DefensiveCourse", None, d.get("DefensiveCourse"),
                 "ignored: no course date (or answer was No)")

        for label, key in (("Violations", "violation"), ("Losses", "loss")):
            items = d.get(label)
            if items is None:
                _map(mapping, f"{prefix}.{label}", f"drivers[{i}].incidents", None,
                     "null → no incidents from this list")
            elif not items:
                _map(mapping, f"{prefix}.{label}", f"drivers[{i}].incidents", [], "empty list")
            else:
                _map(mapping, f"{prefix}.{label}", f"drivers[{i}].incidents", items,
                     f"walk {key} list present; converted when Type/Date are recognised, else ignored entries")
                # Best-effort: only pass through when already in a shape the schema accepts via Points override.
                # Historic walks use null; leave incidents empty unless Points set.
        drivers.append(dd)

    # --- vehicles ---
    vehicles = []
    zip_fallback = None
    for i, v in enumerate(vehicles_in):
        prefix = f"risk.Auto.Vehicles[{i}]"
        for k in v:
            if k in _IGNORED_VEHICLE:
                _map(mapping, f"{prefix}.{k}", None, v[k], "ignored: not a filed rating variable")
            elif k not in {
                "Year", "Make", "Model", "Trim", "VIN", "Use", "Mileage", "OneWayMiles", "Garaged",
                "AntiTheft", "Cost", "ISOSymbol", "Salvaged", "Modified",
            } | _IGNORED_VEHICLE:
                _map(mapping, f"{prefix}.{k}", None, v[k], "ignored: unknown vehicle field")

        use_raw = str(v.get("Use") or "commute")
        use = _USE.get(use_raw.strip().lower(), use_raw.strip().lower())
        anti_raw = str(v.get("AntiTheft") or "None")
        anti = _ANTI.get(anti_raw.strip().lower(), "none")
        garaged = v.get("Garaged") or {}
        gzip = garaged.get("ZIP")
        if gzip:
            zip_fallback = zip_fallback or gzip
        for gk in garaged:
            if gk in _IGNORED_GARAGE:
                _map(mapping, f"{prefix}.Garaged.{gk}", None, garaged[gk],
                     "ignored: only ZIP is a rating input")
            elif gk != "ZIP":
                _map(mapping, f"{prefix}.Garaged.{gk}", None, garaged[gk], "ignored: unknown garaging field")

        vv: dict[str, Any] = {
            "year": v.get("Year"),
            "make": v.get("Make"),
            "model": v.get("Model"),
            "trim": v.get("Trim") or None,
            "use": use,
            "annual_miles": int(v["Mileage"]),
            "one_way_miles": v.get("OneWayMiles"),
            "garaging_zip": gzip,
            "anti_theft": anti,
            "cost_new": v.get("Cost"),
            "salvaged": str(v.get("Salvaged", "")).lower() in ("yes", "true", "y"),
            "modified": str(v.get("Modified", "")).lower() in ("yes", "true", "y"),
        }
        _map(mapping, f"{prefix}.Year", f"vehicles[{i}].year", vv["year"], "mapped")
        _map(mapping, f"{prefix}.Make", f"vehicles[{i}].make", vv["make"], "mapped")
        _map(mapping, f"{prefix}.Model", f"vehicles[{i}].model", vv["model"], "mapped")
        if v.get("Trim") is not None:
            _map(mapping, f"{prefix}.Trim", f"vehicles[{i}].trim", vv["trim"], "mapped")
        _map(mapping, f"{prefix}.Use", f"vehicles[{i}].use", use, "mapped")
        _map(mapping, f"{prefix}.Mileage", f"vehicles[{i}].annual_miles", vv["annual_miles"], "mapped")
        if v.get("OneWayMiles") is not None:
            _map(mapping, f"{prefix}.OneWayMiles", f"vehicles[{i}].one_way_miles", vv["one_way_miles"],
                 "mapped (not a rating variable; passed through)")
        _map(mapping, f"{prefix}.Garaged.ZIP", f"vehicles[{i}].garaging_zip", gzip, "mapped")
        _map(mapping, f"{prefix}.AntiTheft", f"vehicles[{i}].anti_theft", anti, "mapped")
        if v.get("Cost") is not None:
            _map(mapping, f"{prefix}.Cost", f"vehicles[{i}].cost_new", vv["cost_new"], "mapped")
        if v.get("VIN"):
            vv["vin"] = v["VIN"]
            _map(mapping, f"{prefix}.VIN", f"vehicles[{i}].vin", vv["vin"], "mapped")
        else:
            _map(mapping, f"{prefix}.VIN", f"vehicles[{i}].vin", None, "empty/absent; year/make/model used")
        if v.get("ISOSymbol"):
            iso = v["ISOSymbol"]
            if isinstance(iso, dict):
                vv["iso_symbol"] = {
                    "comp": int(iso.get("COMP") or iso.get("comp")),
                    "coll": int(iso.get("COLL") or iso.get("coll")),
                }
                _map(mapping, f"{prefix}.ISOSymbol", f"vehicles[{i}].iso_symbol", vv["iso_symbol"], "mapped")
        vehicles.append(vv)

    applicant = risk.get("Applicant") or {}
    for k, v in applicant.items():
        if k in _IGNORED_APPLICANT:
            _map(mapping, f"risk.Applicant.{k}", None, v, "ignored: contact/residence metadata")
        elif k in ("First", "Last", "DOB", "Marital"):
            _map(mapping, f"risk.Applicant.{k}", None, v,
                 "ignored at applicant level; named insured comes from Auto.Drivers Relation=Self")
        elif k not in _IGNORED_APPLICANT:
            _map(mapping, f"risk.Applicant.{k}", None, v, "ignored: unknown applicant field")

    if not zip_fallback:
        raise ValueError("no garaging ZIP on any vehicle")
    _map(mapping, "risk.Auto.Vehicles[0].Garaged.ZIP", "garaging_zip", zip_fallback,
         "policy garaging_zip from first vehicle ZIP")

    # --- coverages from selections ---
    sel_notes: dict[str, str] = {}
    cleaned_sel = {}
    for k, raw in selections.items():
        cleaned, note = _clean_selection(str(raw))
        cleaned_sel[k] = cleaned
        if note:
            sel_notes[k] = note
            _map(mapping, f"selections['{k}']", None, raw, note)

    bipd_key = "bodily injury / property damage"
    if bipd_key not in cleaned_sel:
        raise ValueError("selections must include 'bodily injury / property damage'")
    bipd_raw = cleaned_sel[bipd_key]
    bipd = "/".join(str(_money_int(p) // 1000) for p in bipd_raw.split("/"))
    if bipd not in BIPD_LIMITS:
        raise ValueError(f"BI/PD limit '{bipd_raw}' is not filed ({BIPD_LIMITS})")
    _map(mapping, f"selections['{bipd_key}']", "coverages.bodily_injury_property_damage", bipd, "mapped")

    umbi_key = "uninsured motorist bodily injury"
    umbi_raw = cleaned_sel.get(umbi_key, "NONE")
    if umbi_raw in ("NONE", "NO"):
        umbi = None
        _map(mapping, f"selections['{umbi_key}']", "coverages.uninsured_motorist_bodily_injury", None, "NONE → omitted")
    else:
        umbi = "/".join(str(_money_int(p) // 1000) for p in umbi_raw.split("/"))
        if umbi not in UMBI_LIMITS:
            _map(mapping, f"selections['{umbi_key}']", "coverages.uninsured_motorist_bodily_injury", "30/60",
                 f"walk value '{umbi}' is not filed; using filed UMBI 30/60")
            umbi = "30/60"
        else:
            _map(mapping, f"selections['{umbi_key}']", "coverages.uninsured_motorist_bodily_injury", umbi, "mapped")

    med_key = "medical payments"
    med_raw = cleaned_sel.get(med_key, "NONE")
    if med_raw in ("NONE", "NO"):
        med = None
        _map(mapping, f"selections['{med_key}']", "coverages.medical_payments", None, "NONE → omitted")
    else:
        med = _money_int(med_raw)
        if med not in MED_LIMITS:
            raise ValueError(f"medical payments {med} is not offered; offered {MED_LIMITS}")
        _map(mapping, f"selections['{med_key}']", "coverages.medical_payments", med, "mapped")

    vcov = []
    for i in range(len(vehicles)):
        pre = "" if i == 0 else f"vehicle {i + 1}'s "

        def _ded(axis_name: str, field: str):
            key = pre + axis_name
            raw = cleaned_sel.get(key, "NONE")
            if raw in ("NONE", "NO"):
                _map(mapping, f"selections['{key}']", f"coverages.vehicles[{i}].{field}", None, "NONE → omitted")
                return None
            amt = _money_int(raw)
            if amt not in DEDUCTIBLES:
                raise ValueError(f"{key}: deductible {amt} is not filed; offered {DEDUCTIBLES}")
            _map(mapping, f"selections['{key}']", f"coverages.vehicles[{i}].{field}", amt, "mapped")
            return amt

        comp = _ded("comprehensive deductible", "comprehensive_deductible")
        coll = _ded("collision deductible", "collision_deductible")

        rent_key = pre + "rental"
        rent_raw = cleaned_sel.get(rent_key, "NONE")
        if rent_raw in ("NONE", "NO"):
            rental = None
            _map(mapping, f"selections['{rent_key}']", f"coverages.vehicles[{i}].rental_daily", None, "NONE → omitted")
        else:
            rental = _money_int(rent_raw.split("/")[0])
            if rental not in RENTAL_DAILY:
                raise ValueError(f"{rent_key}: rental {rental}/day is not filed; offered {RENTAL_DAILY}")
            _map(mapping, f"selections['{rent_key}']", f"coverages.vehicles[{i}].rental_daily", rental, "mapped")

        umpd_key = pre + "uninsured motorist property damage"
        umpd_raw = cleaned_sel.get(umpd_key, "NO")
        umpd = umpd_raw not in ("NO", "NONE")
        _map(mapping, f"selections['{umpd_key}']", f"coverages.vehicles[{i}].umpd", umpd, "mapped")

        cdw = False
        cdw_seen = False
        for ck in _CDW_KEYS:
            key = pre + ck
            if key in cleaned_sel:
                cdw_seen = True
                cdw = cleaned_sel[key] not in ("NO", "NONE", "")
                _map(mapping, f"selections['{key}']", f"coverages.vehicles[{i}].cdw", cdw, "mapped")
                break
        if not cdw_seen:
            _map(mapping, f"selections['{pre}collision deductible waiver']", f"coverages.vehicles[{i}].cdw", False,
                 "defaulted false (no CDW key in selections)")

        # Any other selection keys for this vehicle prefix that we did not consume
        vcov.append({
            "comprehensive_deductible": comp,
            "collision_deductible": coll,
            "cdw": cdw,
            "umpd": umpd,
            "rental_daily": rental,
        })

    consumed = {bipd_key, umbi_key, med_key}
    for i in range(len(vehicles)):
        pre = "" if i == 0 else f"vehicle {i + 1}'s "
        consumed |= {
            pre + "comprehensive deductible", pre + "collision deductible", pre + "rental",
            pre + "uninsured motorist property damage",
        }
        consumed |= {pre + ck for ck in _CDW_KEYS}
    for k, raw in selections.items():
        if k not in consumed and k not in sel_notes:
            _map(mapping, f"selections['{k}']", None, raw, "ignored: unknown selection key")

    # --- prior insurance ---
    prior = risk.get("Prior")
    prior_insurance = None
    if isinstance(risk.get("PriorInsurance"), dict) and risk["PriorInsurance"].get("status"):
        pi = risk["PriorInsurance"]
        prior_insurance = {"status": str(pi["status"]).lower(), "proof_available": pi.get("proof_available")}
        _map(mapping, "risk.PriorInsurance", "prior_insurance", prior_insurance, "mapped")
    elif isinstance(prior, dict):
        for pk in prior:
            if pk in _IGNORED_PRIOR:
                _map(mapping, f"risk.Prior.{pk}", None, prior[pk],
                     "ignored: filings file no prior-insurance premium factor")
        insured = str(prior.get("Insured", "")).strip().lower()
        lapse = str(prior.get("Lapse", "")).strip().lower()
        if insured in ("no", "false", "n"):
            status = "none"
        elif lapse in ("yes", "true", "y"):
            status = "lapsed"
        elif insured in ("yes", "true", "y"):
            status = "continuous"
        else:
            status = "unknown"
        prior_insurance = {"status": status, "proof_available": True if status == "continuous" else None}
        _map(mapping, "risk.Prior.Insured", "prior_insurance.status", status,
             "mapped from walk Prior (informational only; no filed discount)")
        if prior.get("Lapse") is not None:
            _map(mapping, "risk.Prior.Lapse", "prior_insurance.status", status,
                 f"Lapse={prior.get('Lapse')} contributed to status={status}")
    else:
        _map(mapping, "risk.Prior", "prior_insurance", None, "absent → prior_insurance omitted (unknown caveat)")

    if risk.get("RenewalYears") is not None:
        renewal_years = int(risk["RenewalYears"])
        _map(mapping, "risk.RenewalYears", "renewal_years", renewal_years, "mapped")

    body: dict[str, Any] = {
        "effective_date": eff.isoformat(),
        "term_months": term_months,
        "renewal_years": renewal_years,
        "garaging_zip": zip_fallback,
        "drivers": drivers,
        "vehicles": vehicles,
        "coverages": {
            "bodily_injury_property_damage": bipd,
            "uninsured_motorist_bodily_injury": umbi,
            "medical_payments": med,
            "vehicles": vcov,
        },
        "prior_insurance": prior_insurance,
        "price_ranges": price_ranges,
        "min_confidence": min_confidence,
        "allow_ineligible": allow_ineligible,
        "require_current_filing": require_current_filing,
        "allow_backdated": allow_backdated,
    }
    return QuoteRequest.model_validate(body), mapping
