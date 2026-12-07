"""Canonical quote request: one shape for every caller, in canonical units.

Limits are thousands ("100/300/50"), deductibles and Medical Payments are whole dollars, dates are ISO.
Website strings ("$500 Deductible") are not accepted here; the adapter produces them for the engine.
"""
from __future__ import annotations

import re
from datetime import date
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

BIPD_LIMITS = ("30/60/15", "50/100/25", "50/100/50", "100/300/25", "100/300/50", "100/300/100")
UMBI_LIMITS = ("30/60",)
MED_LIMITS = (500, 1000, 2000, 5000)
DEDUCTIBLES = (100, 200, 250, 500, 1000, 2000)
RENTAL_DAILY = (20, 30, 40, 50)
VIN_RE = re.compile(r"^[A-HJ-NPR-Z0-9]{17}$")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Marital(str, Enum):
    single = "single"
    married = "married"
    widowed = "widowed"
    divorced = "divorced"
    separated = "separated"
    domestic_partner = "domestic_partner"


class Relation(str, Enum):
    self_ = "self"
    spouse = "spouse"
    child = "child"
    parent = "parent"
    other_relative = "other_relative"
    other = "other"


class Use(str, Enum):
    pleasure = "pleasure"
    commute = "commute"
    business = "business"
    artisan = "artisan"


class AntiTheft(str, Enum):
    none = "none"
    alarm_only = "alarm_only"
    active = "active"
    passive = "passive"
    lojack = "lojack"
    tele_trac = "tele_trac"
    other = "other"


class IncidentKind(str, Enum):
    minor = "minor"
    major = "major"
    accident_pd = "accident_pd"
    accident_bi = "accident_bi"


class Incident(Strict):
    kind: IncidentKind
    date: date
    description: str | None = Field(None, description="conviction code or text, e.g. 'VC 22350 speeding'")
    dui: bool = Field(False, description="alcohol/drug, evading or manslaughter conviction (10-year Good Driver bar)")
    at_fault: bool | None = Field(None, description="accidents only; false = not chargeable")
    amount_paid: float | None = Field(None, ge=0, description="accidents only; PD paid <= $1,000 is not chargeable")
    rated_points: int | None = Field(None, ge=0, le=20, description="surcharge points from an MVR / conviction table")
    dmv_points: int | None = Field(None, ge=0, le=10)


class Driver(Strict):
    first_name: str = Field(min_length=1)
    last_name: str = Field(min_length=1)
    date_of_birth: date
    relation: Relation
    marital_status: Marital
    years_licensed: int = Field(ge=0, le=90, description="years licensed in the US/Canada")
    gpa: float | None = Field(None, ge=0, le=5, description="drivers licensed under 8 years: good-student GPA")
    good_student: bool | None = Field(None, description="the Good Student yes/no answer when no GPA is given "
                                      "(false: priced not-good-student with no GPA range)")
    mvr_checked: bool = Field(False, description="true when incidents come from an MVR (no incidents = clean record)")
    sr22: Literal["yes", "no", "unknown"] = Field(
        description="court- or DMV-ordered SR-22 proof of insurance filing; required so the question cannot be skipped")
    sr22_form: Literal["owner", "operator", "broad"] | None = Field(
        None, description="required when sr22=yes: owner/operator $30, broad $60 (UW guide p.8); forbidden otherwise")
    incidents: list[Incident] = Field(default_factory=list)
    surcharge_points: int | None = Field(None, ge=0, le=30, description="total rated points, overrides incidents")
    good_driver: bool | None = Field(None, description="override the Good Driver test (normally derived)")
    mature_course_date: date | None = Field(None, description="mature driver improvement course completion")


class PriorInsurance(Strict):
    """Prior coverage with another carrier. Informational only: filings file no premium factor (see
    docs/rules_sr22_prior_insurance.md). proof_available documents UW guide p.10 photos-or-proof for physical damage."""
    status: Literal["continuous", "lapsed", "none", "unknown"]
    proof_available: bool | None = Field(
        None, description="whether proof of prior (physical damage) coverage is available; UW guide p.10")


class IsoSymbol(Strict):
    comp: int = Field(ge=1, le=99)
    coll: int = Field(ge=1, le=99)


class Vehicle(Strict):
    vin: str | None = None
    year: int | None = Field(None, ge=1950, le=2100)
    make: str | None = None
    model: str | None = None
    trim: str | None = None
    use: Use
    annual_miles: int = Field(ge=0, le=200000)
    one_way_miles: int | None = Field(None, ge=0, le=999)
    garaging_zip: str | None = Field(None, pattern=r"^\d{5}$", description="defaults to the policy ZIP")
    anti_theft: AntiTheft = AntiTheft.none
    iso_symbol: IsoSymbol | None = None
    cost_new: int | None = Field(None, ge=0, description="cost new / present value; symbol fallback and $80k rule")
    salvaged: bool = False
    modified: bool = False

    @field_validator("vin")
    @classmethod
    def _vin(cls, v):
        if v is None or v == "":
            return None
        v = v.upper()
        if not VIN_RE.match(v):
            raise ValueError("VIN must be 17 characters, letters and digits, without I, O or Q")
        if not vin_check_digit_ok(v):
            raise ValueError("VIN check digit (position 9) does not match")
        return v

    @model_validator(mode="after")
    def _identity(self):
        if not self.vin and not (self.year and self.make and self.model):
            raise ValueError("each vehicle needs a VIN or year, make and model")
        return self


class VehicleCoverage(Strict):
    comprehensive_deductible: int | None = None
    collision_deductible: int | None = None
    cdw: bool = False
    umpd: bool = False
    rental_daily: int | None = Field(None, description="rental max per day ($20/$30/$40/$50)")

    @field_validator("comprehensive_deductible", "collision_deductible")
    @classmethod
    def _ded(cls, v):
        if v is not None and v not in DEDUCTIBLES:
            raise ValueError(f"deductible {v} is not filed; offered {DEDUCTIBLES}")
        return v

    @field_validator("rental_daily")
    @classmethod
    def _rental(cls, v):
        if v is not None and v not in RENTAL_DAILY:
            raise ValueError(f"rental {v}/day is not filed; offered {RENTAL_DAILY}")
        return v


class Coverages(Strict):
    bodily_injury_property_damage: Literal[BIPD_LIMITS]  # type: ignore[valid-type]
    uninsured_motorist_bodily_injury: Literal[UMBI_LIMITS] | None = None  # type: ignore[valid-type]
    medical_payments: int | None = None
    vehicles: list[VehicleCoverage] = Field(default_factory=list,
                                            description="one entry per vehicle, same order; missing = liability only")

    @field_validator("medical_payments")
    @classmethod
    def _med(cls, v):
        if v is not None and v not in MED_LIMITS:
            raise ValueError(f"medical payments {v} is not offered; offered {MED_LIMITS}")
        return v


class QuoteRequest(Strict):
    effective_date: date
    term_months: Literal[6, 12] = 6
    renewal_years: int = Field(0, ge=0, le=60, description="years continuously insured with Safeway (0 = new business)")
    garaging_zip: str = Field(pattern=r"^\d{5}$")
    prior_insurance: PriorInsurance | None = Field(
        None, description="prior coverage with another carrier; omit or status=unknown keeps the site-warning caveat")
    drivers: list[Driver] = Field(min_length=1, max_length=10)
    vehicles: list[Vehicle] = Field(min_length=1, max_length=10)
    coverages: Coverages
    min_confidence: Literal["low", "medium", "high"] | None = None
    price_ranges: bool = Field(True, description="also price each plausible value of fields that are missing")
    allow_backdated: bool = Field(False, description="accept an effective_date more than 60 days in the past "
                                  "(RATE_ENGINE_MAX_BACKDATE_DAYS)")
    require_current_filing: bool = Field(False, description="refuse (error code 'filing_unverified') unless the "
                                         "filing catalog was checked on or after the effective date and within 30 days")
    allow_ineligible: bool = Field(False, description="price a risk the underwriting guide would decline (eligible=false "
                                   "plus a warning) instead of refusing it with error code 'ineligible'")

    @model_validator(mode="after")
    def _shape(self):
        selfs = [d for d in self.drivers if d.relation == Relation.self_]
        if len(selfs) != 1:
            raise ValueError("exactly one driver must have relation 'self' (the named insured)")
        if len(self.coverages.vehicles) > len(self.vehicles):
            raise ValueError("more coverage entries than vehicles")
        return self


_VIN_VALUES = {**{str(d): d for d in range(10)},
               **dict(zip("ABCDEFGH", range(1, 9))), **dict(zip("JKLMN", range(1, 6))), "P": 7, "R": 9,
               **dict(zip("STUVWXYZ", range(2, 10)))}
_VIN_WEIGHTS = (8, 7, 6, 5, 4, 3, 2, 10, 0, 9, 8, 7, 6, 5, 4, 3, 2)


def vin_check_digit_ok(vin: str) -> bool:
    total = sum(_VIN_VALUES[c] * w for c, w in zip(vin, _VIN_WEIGHTS))
    r = total % 11
    return vin[8] == ("X" if r == 10 else str(r))
