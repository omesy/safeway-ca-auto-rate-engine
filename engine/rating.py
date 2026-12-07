"""Safeway CA personal auto rate engine.

Design goals:
  * Every number in the output can be traced to a table, page and filing.
  * Every assumption the engine makes about a missing/ambiguous input is listed.
  * The algorithm mirrors the filed "Vehicle #1 Worksheet / Sample Calculation"
    (manual p.123) step for step, including its rounding points.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

log = logging.getLogger(__name__)
DATA = Path(__file__).resolve().parent.parent / "data"
COVS = ["BIPD", "UMBI", "UMPD", "CDW", "MED", "COMP", "COLL"]
D = lambda x: Decimal(str(x))  # noqa: E731


def r0(x): return x.quantize(Decimal("1"), ROUND_HALF_UP)
def r2(x): return x.quantize(Decimal("0.01"), ROUND_HALF_UP)
def r3(x): return x.quantize(Decimal("0.001"), ROUND_HALF_UP)


# --------------------------------------------------------------------------
# Filing selection
# --------------------------------------------------------------------------
# Which filed rate set governs a quote with a given effective date. Built from
# filings/manifest.json plus the SERFF disposition pages (effective dates).
ENGINE_VERSION = "v6"
RATE_SETS = [
    {"rate_filing": "PERR-134856483", "effective": date(2026, 7, 1),
     "data_dir": "PERR-134856483", "status": "Approved 2026-06-24, +0.7%"},
    {"rate_filing": "PERR-134207626", "effective": date(2025, 1, 1),
     "data_dir": None, "status": "Approved 2024-10-09"},  # 01/01/2025 manual not transcribed yet
]
CLASS_PLANS = [
    {"filing": "PERR-134905770", "effective": date(2026, 7, 10), "status": "Approved 2026-07-10 (effective on approval)",
     "uw_guide": "Underwriting Guide (PERR-134905770, eff. 2026-07-10)"},
    {"filing": "PERR-134228158", "effective": date(2024, 10, 24), "status": "Approved 2024-10-24",
     "uw_guide": "Underwriting Guide (PERR-134228158, eff. 2024-10-24)"},
]
EXCLUDED = {
    "PERR-134193184": "Withdrawn 2024-08-08",
    "PERR-134824969": "Rejected at intake 2026-02-23",
    "PERR-134855530": "Withdrawn 2026-02-25",
    "PERR-134796404": "Form filing (policy jacket, eff. 2026-04-01) - no rates",
}


def _latest(items, effective):
    live = [s for s in items if s["effective"] <= effective]
    return max(live, key=lambda s: s["effective"]) if live else None


def _vpath(label, field_):
    return f"vehicles[{int(label.split()[-1]) - 1}].{field_}" if label.startswith("vehicle ") else None


class RatingRefusal(ValueError):
    """A risk or option the filing cannot price. code: machine-readable reason; path: the input at fault, if any."""

    def __init__(self, code, message, path=None):
        super().__init__(message)
        self.code, self.path = code, path


CATALOG = json.loads((DATA / "filing_catalog.json").read_text())
CATALOG_STALE_DAYS = 30


CATALOG_HOW_TO_REFRESH = "run a SERFF search for Safeway (NAIC 12521), then scripts/serff_watch.py on the results"


def catalog_status(today: date | None = None):
    """When the filing catalog was last checked against SERFF, and whether that is more than 30 days ago.
    A check date after today is a data error: it is logged and the catalog counts as stale."""
    today = today or date.today()
    refreshed = date.fromisoformat(CATALOG["refreshed"])
    age = (today - refreshed).days
    future = refreshed > today
    if future:
        log.error("filing catalog check date %s is after today %s; treating the filing as unverified", refreshed, today)
    return {"refreshed": str(refreshed), "age_days": age, "stale": future or age > CATALOG_STALE_DAYS,
            "future_dated": future, "how": CATALOG["how"]}


def filing_freshness(effective: date, today: date | None = None):
    """Is the filing used for this quote known to be the latest? Separate from confidence, which is about inputs."""
    cat = catalog_status(today)
    after = effective > date.fromisoformat(cat["refreshed"])
    why = []
    if cat["future_dated"]:
        why.append(f"the catalog check date {cat['refreshed']} is in the future (data error)")
    if after:
        why.append(f"the effective date {effective} is after the filing catalog was last checked ({cat['refreshed']})")
    if cat["stale"] and not cat["future_dated"]:
        why.append(f"the catalog was last checked {cat['age_days']} days ago (more than {CATALOG_STALE_DAYS})")
    status = "unverified" if why else "current"
    message = (f"Filing not verified as current: {'; '.join(why)}; a newer approved Safeway filing may exist."
               if why else f"The filing catalog was checked against SERFF on {cat['refreshed']}, on or after the "
                           f"effective date {effective}, and is {cat['age_days']} days old.")
    return {"status": status, "catalog_checked": cat["refreshed"], "age_days": cat["age_days"],
            "quote_after_check": after, "message": message, "how_to_refresh": CATALOG_HOW_TO_REFRESH}


def resolve_rate_set(effective: date):
    """Latest approved rate set and class plan in force on the quote date, plus excluded filings."""
    rs = _latest(RATE_SETS, effective)
    if rs is None:
        raise RatingRefusal("no_filing_in_force", f"No approved rate filing in force on {effective}", "effective_date")
    if rs["data_dir"] is None:
        raise RatingRefusal("filing_not_transcribed", f"{rs['rate_filing']} governs quotes dated {effective}, but its manual is not "
                            "transcribed yet", "effective_date")
    cp = _latest(CLASS_PLANS, effective)
    if cp is None:
        raise RatingRefusal("no_filing_in_force", f"No approved class plan in force on {effective}", "effective_date")
    excluded = dict(EXCLUDED)
    for s in RATE_SETS:
        if s is not rs:
            excluded[s["rate_filing"]] = (f"Superseded on {rs['effective']} by {rs['rate_filing']}" if s["effective"] < rs["effective"]
                                          else f"Not yet effective (eff. {s['effective']})")
    for c in CLASS_PLANS:
        if c is not cp:
            excluded[c["filing"]] = (f"Superseded on {cp['effective']} by {cp['filing']}" if c["effective"] < cp["effective"]
                                     else f"Not yet effective (eff. {c['effective']})")
    return {**rs, "class_plan": cp["filing"], "class_plan_status": cp["status"], "uw_guide": cp["uw_guide"],
            "excluded_filings": excluded}


# --------------------------------------------------------------------------
# Trace: the audit log a caller can read
# --------------------------------------------------------------------------
@dataclass
class Trace:
    steps: list = field(default_factory=list)
    assumptions: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    missing: list = field(default_factory=list)
    eligibility: list = field(default_factory=list)
    declines: list = field(default_factory=list)

    def decline(self, code, who, path, why, section, guide="Underwriting Guide", page=2):
        """An underwriting acceptability failure: the text line plus a structured reason."""
        kind = "driver" if section == "Unacceptable Drivers" else "vehicle"
        rule = f"{who}: unacceptable {kind} - {why} (UW guide p.{page} '{section}')"
        self.eligibility.append(rule)
        self.declines.append({"code": code, "driver_or_vehicle": path, "name": who, "rule": rule,
                              "source": f"{guide} p.{page} '{section}'", "page": page})

    def step(self, scope, cov, name, op, value, result=None, source=None):
        self.steps.append({"scope": scope, "coverage": cov, "step": name, "op": op,
                           "value": str(value), "result": None if result is None else str(result),
                           "source": source})

    def assume(self, field_, value, why):
        a = {"field": field_, "assumed": value, "why": why}
        if a not in self.assumptions:
            self.assumptions.append(a)

    def need(self, what, affects=None, driver=None, fees=False):
        """A missing input. affects: confidence keys it can move ("all" = every coverage and the fees); for driver
        inputs pass driver (the driver's name) and quote() fills in that driver's vehicles."""
        if all(m["input"] != what for m in self.missing):
            self.missing.append({"input": what, "affects": affects or [], "_driver": driver, "_fees": fees})


# --------------------------------------------------------------------------
# Rating tables
# --------------------------------------------------------------------------
class Tables:
    def __init__(self, data_dir):
        p = DATA / data_dir
        self.f = json.loads((p / "factors.json").read_text())
        self.terr = json.loads((p / "territories.json").read_text())
        self.groups = json.loads((p / "vehicle_groups.json").read_text())
        self.meta = self.f["_meta"]

    def src(self, table):
        t = self.f.get(table, {})
        if "_page" not in t:
            return t.get("_source", table)
        s = f"{self.meta['filing']} · Rating Manual 07/01/26 · p.{t['_page']} · {table}"
        return s + (f"; {t['_source']}" if "_source" in t else "")

    def col(self, table, row, cov):
        t = self.f[table]
        return D(t["rows"][row][t["_cols"].index(cov) + (1 if table == "car_type" else 0)])

    def band(self, kind, n, cov):
        t = self.f[f"{kind}_bands"]
        return D(t["rows"][str(n)][t["_cols"].index(cov)])

    def first_row(self, table, cov):
        rows = self.f[table]["rows"]
        label = next(iter(rows))
        return label, D(rows[label][cov])

    def model_year(self, year, cov, tr: Trace, label):
        t = self.f["model_year"]
        rows, idx = t["rows"], t["_cols"].index(cov)
        if str(year) in rows:
            return D(rows[str(year)][idx]), f"model year {year}"
        newest = max(int(y) for y in rows if y.isdigit())
        if year > newest:
            g = D(t["_subsequent_growth"][idx])
            v = r3(D(rows[str(newest)][idx]) * (1 + g) ** (year - newest))
            tr.assume(f"{label}.model_year_factor", f"{year}: {v}",
                      f"beyond the table: {newest} factor x (1+{g})^{year - newest} ('Subsequent years' row, p.3), rounded to 3 places")
            return v, f"model year {year} (extrapolated)"
        return D(rows["1983 & PRIOR"][idx]), "model year 1983 & prior"

    def symbol_table(self, year):
        if year <= 1989:
            return "symbol_1989_older"
        return "symbol_1990_2010" if year <= 2010 else "symbol_2011_newer"

    def symbol_by_cost(self, year, cost):
        name = self.symbol_table(year)
        rows = [r for r in self.f[name]["rows"] if r[1] is not None]
        row = next((r for r in rows if r[1] <= cost <= r[2]), None)
        if row is None:
            row = rows[-1] if cost > rows[-1][2] else rows[0]
        return name, row

    def symbol_by_number(self, year, number):
        name = self.symbol_table(year)
        for r in self.f[name]["rows"]:
            lo, _, hi = str(r[0]).partition("-")
            if int(lo) <= int(number) <= int(hi or lo):
                return name, r
        raise RatingRefusal("invalid_input", f"ISO symbol {number} is not in {name} (manual p.{self.f[name]['_page']})")

    def vehicle_group(self, make, model, trim, tr: Trace, label):
        mk, mdl, trm = make.upper(), model.upper(), (trim or "").upper()
        rows = [g for g in self.groups if g["make"] == mk]
        variants = {mdl, mdl.replace("-", ""), mdl.split()[0]}
        exact = [g for g in rows if g["desc"] in variants]
        with_trim = [g for g in rows if any(g["desc"] == f"{v} {trm}" for v in variants)]
        if with_trim:
            g = with_trim[0]; how = "make+model+trim"
        elif exact:
            g = exact[0]; how = "make+model (generic row)"
        else:
            generic = [g for g in rows if g["desc"] == ""]
            if not generic:
                raise RatingRefusal("vehicle_not_listed", f"{label}: no vehicle group for {make} {model} in the filed vehicle list",
                                    _vpath(label, "make"))
            g = generic[0]; how = "make only (fallback)"
            tr.warnings.append(f"{label}: {make} {model} not listed; used make-level group {g['group']}")
        return g["group"], f"{g['source']['filing']} · vehicle list p.{g['source']['pdf_page']} · '{g['make']} {g['desc']}' ({how})"


# --------------------------------------------------------------------------
# Input normalisation
# --------------------------------------------------------------------------
BANDS = [(0, 1, "0<1"), (1, 2, "1<2"), (2, 3, "2<3"), (3, 5, "3<5"), (5, 8, "5<8"), (8, 14, "8<14"),
         (14, 24, "14<24"), (24, 34, "24<34"), (34, 44, "34<44"), (44, 54, "44<54"), (54, 999, "54+")]


def exp_band(years):
    for lo, hi, b in BANDS:
        if lo <= years < hi:
            return b


def money(s):
    return int(re.sub(r"[^\d]", "", s))


def parse_selection(raw: str, tr: Trace, key: str):
    """Website option strings -> canonical values. Handles scraped dropdown noise."""
    v = raw.strip()
    if " NONE " in v or v.count("Deductible") > 1:
        first = v.split(" NONE ")[0].strip()
        tr.warnings.append(f"selection '{key}' contained dropdown text; used first value '{first}'")
        v = first
    if v in ("NONE", "NO"):
        return None
    if v == "YES":
        return "YES"
    if "Deductible" in v:
        return str(money(v))
    if "DAYS" in v:
        return str(money(v.split("/")[0]))
    if "/" in v:
        return "/".join(str(money(p) // 1000) for p in v.split("/"))
    return str(money(v))


CDW_KEYS = ("collision deductible waiver", "collision deductable waiver (cdw)", "collision deductible waiver (cdw)", "cdw")


def selections_by_vehicle(sel: dict, n_veh: int, tr: Trace):
    """Website keys ('vehicle 2's collision deductible') -> per-vehicle coverage dict."""
    policy = {
        "BIPD": parse_selection(sel["bodily injury / property damage"], tr, "BI/PD"),
        "UMBI": parse_selection(sel.get("uninsured motorist bodily injury", "NONE"), tr, "UMBI"),
        "MED": parse_selection(sel.get("medical payments", "NONE"), tr, "MED"),
    }
    out = []
    for i in range(n_veh):
        pre = "" if i == 0 else f"vehicle {i + 1}'s "
        g = lambda k: sel.get(pre + k, "NONE")  # noqa: E731
        v = dict(policy)
        v["COMP"] = parse_selection(g("comprehensive deductible"), tr, pre + "comp")
        v["COLL"] = parse_selection(g("collision deductible"), tr, pre + "coll")
        v["UMPD"] = "3500" if g("uninsured motorist property damage") not in ("NO", "NONE") else None
        cdw = next((sel[pre + k] for k in CDW_KEYS if pre + k in sel), "NO")
        v["CDW"] = "YES" if parse_selection(cdw, tr, pre + "cdw") else None
        v["RENTAL"] = parse_selection(g("rental"), tr, pre + "rental")
        out.append(v)
    return out


DEDUCTIBLE_STAGE = "vehicle"  # "raw" = filed worksheet order; "driver"/"final" kept for walk experiments
RAW_PREMIUM_QUANTUM = "0.001"

# Factors where the live site provably rates a value other than the one printed in the manual.
SITE_OBSERVED_FACTORS = {
    ("academic", "G.S. (0<3)", "MED"): (
        "-0.159", "manual p.6 prints (0.160); live walk 11 (8 Good Student prices, 1 and 2 vehicles, MED $500/$1,000/"
        "$2,000) fit only -0.1591..-0.1583, so the site's table carries -0.159"),
}


def site_factor(T, table, row, cov):
    o = SITE_OBSERVED_FACTORS.get((table, row, cov))
    if o:
        return D(o[0]), f"{T.src(table)}; SITE-OBSERVED {o[1]}"
    return T.col(table, row, cov), T.src(table)

# Incident types and the words callers use for them.
INCIDENT_TYPES = {
    "minor": ("minor", "speed", "speeding", "moving", "red light", "stop sign", "unsafe", "lane", "signal"),
    "major": ("major", "dui", "dwi", "reckless", "hit and run", "evading", "speed contest", "exhibition",
              "over 100", "manslaughter", "explosive", "barrier"),
    "accident_bi": ("accident_bi", "bodily injury accident", "bi accident", "injury"),
    "accident_pd": ("accident_pd", "accident", "collision", "property damage", "pd accident"),
}
# UW guide p.5 item 3: VC 23140/23152/23153 (DUI), 2800.2 (evading, reckless), 23175/23190, PC 191.5/192(c)(3).
TEN_YEAR_GD_BAR = ("dui", "dwi", "alcohol", "drug", "narcotic", "evading", "manslaughter",
                   "23140", "23152", "23153", "2800.2", "23175", "23190", "191.5")
SURCHARGE_ROW = {"minor": "Minor Violation", "accident_pd": "Chargeable Accident (PD)",
                 "accident_bi": "Chargeable Accident (BI)", "major": "Major Violation"}


def _incident_type(x):
    s = str(x.get("Type", "")).lower()
    for t, words in INCIDENT_TYPES.items():
        if s == t or any(w in s for w in words):
            return t
    return None


def _date(s):
    return date.fromisoformat(str(s)[:10]) if s else None


def _years_between(a: date, b: date):
    return (b - a).days / 365.25


@dataclass
class DriverClass:
    name: str
    years: int | None
    band: str
    marital: str
    points: int
    academic: str
    good_driver: bool
    mature: bool
    excess: bool = False


def excess_driver(good_driver: bool):
    """UW guide p.12: extra vehicles get the lowest factors for record, experience, marital,
    training and academic standing; Good Driver if all assigned drivers are Good Drivers."""
    return DriverClass("Excess vehicle (no assigned driver)", None, "Excess", "NO DRIVER", 0, "Excess Vehicle",
                       good_driver, False, True)


def driver_incidents(d, eff: date, T: Tables, tr: Trace, name):
    """Chargeable incidents inside each type's experience period (UW guide p.6-7)."""
    rules = T.f["violation_rules"]
    out = []
    for kind, items in (("violation", d.get("Violations") or []), ("loss", d.get("Losses") or [])):
        if isinstance(items, dict):
            items = [items]
        for x in items:
            if not isinstance(x, dict):
                tr.warnings.append(f"{name}: {kind} entry '{x}' is not structured; cannot assign points")
                tr.need(f"{name}: structured {kind} detail (type and date)", driver=name, fees=True)
                continue
            t = _incident_type(x)
            when = _date(x.get("Date"))
            if t is None:
                tr.warnings.append(f"{name}: {kind} type '{x.get('Type')}' not recognised; no points assigned")
                continue
            if t.startswith("accident") and x.get("AtFault") is False:
                tr.step(name, "POINTS", f"{t} on {when} not at fault", "=", 0, None, "UW guide p.6: non-chargeable accident")
                continue
            if t == "accident_pd" and x.get("Amount") is not None and float(x["Amount"]) <= 1000:
                tr.step(name, "POINTS", f"PD accident on {when} paid ${x['Amount']}", "=", 0, None,
                        "UW guide p.6: PD/collision accidents chargeable only above $1,000 paid")
                continue
            if when is None:
                tr.need(f"{name}: date of each violation/accident", driver=name, fees=True)
                tr.assume(f"{name}.{kind}_date", "within experience period", "no date given; counted as recent")
            elif _years_between(when, eff) > rules["lookback_years"][t]:
                continue
            ten_year = bool(x.get("Dui")) or any(w in str(x.get("Type", "")).lower() for w in TEN_YEAR_GD_BAR)
            out.append({"type": t, "date": when, "dui": ten_year,
                        "points": int(x["Points"]) if x.get("Points") is not None else None,
                        "dmv_points": int(x["DMVPoints"]) if x.get("DMVPoints") is not None else None})
    return out


def surcharge_points(incidents, T: Tables):
    """Per-incident rated points from the caller (MVR / conviction-code table) win over the p.8 schedule."""
    sp = T.f["surcharge_points"]
    pts, seen = 0, {}
    for x in incidents:
        n = seen.get(x["type"], 0)
        seen[x["type"]] = n + 1
        if x.get("points") is not None:
            pts += x["points"]
            continue
        row = sp[SURCHARGE_ROW[x["type"]]]
        pts += row["first"] if n == 0 else row["each_additional"]
    return pts


def mvr_unknown(d):
    """No motor vehicle record behind this driver's points: the caller said so, or supplied nothing to rate from."""
    if d.get("MVRChecked") is not None:
        return not d["MVRChecked"]
    return not d.get("Violations") and not d.get("Losses") and d.get("Points") is None


def classify_driver(d, eff: date, T: Tables, tr: Trace, idx: int | None = None, guide: str = "Underwriting Guide"):
    name = f"{d['First']} {d['Last']} ({d['Relation']})"
    years = int(d["YearsLicensed"])
    band = exp_band(years)
    marital = "MARRIED" if d["Marital"] == "Married" else "SINGLE"
    if d["Marital"] not in ("Married", "Single"):
        tr.assume(f"{name}.marital", "SINGLE", f"'{d['Marital']}' is not 'Married'; manual only has Married/Single rows")

    incidents = driver_incidents(d, eff, T, tr, name)
    if d.get("Points") is not None:
        pts = int(d["Points"])
        tr.step(name, "POINTS", "caller-supplied surcharge points", "=", pts, None, "caller input (e.g. MVR vendor)")
    else:
        pts = surcharge_points(incidents, T)
        for x in incidents:
            if x.get("points") is not None:
                tr.step(name, "POINTS", f"{x['type']} on {x['date']}", "+", x["points"], None,
                        "caller-supplied rated points for this incident (MVR / conviction-code table)")
            else:
                tr.step(name, "POINTS", f"{x['type']} on {x['date']}", "+", SURCHARGE_ROW[x["type"]], None, T.src("surcharge_points"))
        if any(x["type"] == "accident_pd" and x.get("points") is None for x in incidents):
            tr.assume(f"{name}.points", pts, "PD accident counted at 3 surcharge points (manual p.8); filed Rating "
                      "Example 1 counts a PD accident as 1 point, so this may be overstated")
    if mvr_unknown(d):
        tr.need(f"MVR / violations detail for {name} (points assumed {pts})", driver=name, fees=True)
    row_pts = "14+" if pts >= 14 else str(pts)

    gdr = T.f["good_driver_rules"]
    vr = T.f["violation_rules"]["dmv_points"]
    recent = [x for x in incidents if x["date"] is None or _years_between(x["date"], eff) <= gdr["lookback_years"]]
    dmv = sum(x["dmv_points"] if x.get("dmv_points") is not None else vr[x["type"]] for x in recent)
    reasons = []
    if years < gdr["min_years_licensed"]:
        reasons.append(f"licensed {years} < {gdr['min_years_licensed']} years")
    if dmv > gdr["max_dmv_points"]:
        reasons.append(f"{dmv} DMV points in 3 years")
    if any(x["type"] == "accident_bi" for x in recent):
        reasons.append("at-fault BI accident in 3 years")
    if sum(x["type"] == "accident_pd" for x in recent) > gdr["max_pd_accidents"]:
        reasons.append("more than one at-fault PD accident in 3 years")
    if any(x["type"] == "major" for x in recent):
        reasons.append("two-point conviction in 3 years")
    if any(x["type"] == "major" and x["dui"] for x in incidents):
        reasons.append("DUI/evading/manslaughter-type conviction in 10 years")
    gd = not reasons if d.get("GoodDriver") is None else bool(d["GoodDriver"])
    tr.step(name, "GOOD DRIVER", "qualifies" if gd else "does not qualify: " + "; ".join(reasons or ["caller override"]),
            "=", gd, None, T.src("good_driver_rules"))

    gs_rule = T.f["good_student"]
    if years < gs_rule["max_years_licensed"]:
        yb = "0<3" if years < 3 else "3<8"
        gpa = d.get("GPA")
        if gpa is None and d.get("GoodStudent") is not None:
            gs = bool(d["GoodStudent"]) and not (marital == "MARRIED" and d.get("Relation") != "Self")
            academic = f"{'G.S.' if gs else 'NOT G.S.'} ({yb})"
            tr.step(name, "ACADEMIC", f"good student answered {'yes' if d['GoodStudent'] else 'no'} (no GPA)", "=",
                    academic, None, T.src("good_student"))
        elif gpa is None:
            academic = f"NOT G.S. ({yb})"
            tr.assume(f"{name}.good_student", False, "profile has no GPA; drivers <8 yrs licensed rate as not good student")
            tr.need(f"good-student GPA for {name} (<8 yrs licensed)", driver=name)
        else:
            gs = float(gpa) >= gs_rule["min_gpa"]
            if gs and marital == "MARRIED" and d.get("Relation") != "Self":
                gs = False
                tr.assume(f"{name}.good_student", False, "discount applies only to the named insured and single resident "
                          "relatives (UW guide p.14)")
            academic = f"{'G.S.' if gs else 'NOT G.S.'} ({yb})"
            tr.step(name, "ACADEMIC", f"GPA {gpa} vs {gs_rule['min_gpa']}", "=", academic, None, T.src("good_student"))
    else:
        academic = "OTHER"

    mature = False
    if str(d.get("DefensiveCourse", "No")).lower() in ("yes", "true"):
        md = T.f["mature_driver"]
        dob, course = _date(d.get("DOB")), _date(d.get("DefensiveCourseDate"))
        age = _years_between(dob, eff) if dob else None
        if course is None:
            tr.need(f"mature-driver course completion date for {name}", driver=name)
            tr.assume(f"{name}.mature_driver", False, "course reported without a completion date; discount needs it (UW guide p.14)")
        elif age is None or age < md["min_age"]:
            tr.assume(f"{name}.mature_driver", False, f"age {age and int(age)} under {md['min_age']} (UW guide p.14)")
        elif _years_between(course, eff) > md["course_valid_years"]:
            tr.assume(f"{name}.mature_driver", False, f"course on {course} is more than {md['course_valid_years']} years old")
        elif any(x["date"] is None or x["date"] >= course for x in incidents):
            tr.assume(f"{name}.mature_driver", False, "accident or conviction since completing the course")
        else:
            mature = True
            tr.step(name, "MATURE DRIVER", f"age {int(age)}, course {course}", "=", True, None, md["_source"])
    in3 = [x for x in incidents if x["date"] is None or _years_between(x["date"], eff) <= 3]
    majors3 = sum(x["type"] == "major" for x in in3)
    for bad, code, why in (
            (majors3 > 0, "major_conviction_3y", "major conviction in the last 3 years"),
            (sum(x["type"] == "major" for x in incidents) > 1, "multiple_major_10y", "more than one major conviction in 10 years"),
            (sum(x["type"] == "accident_pd" for x in in3) > 2, "pd_accidents_3y", "more than two chargeable PD accidents in 3 years"),
            (sum(x["type"] == "accident_bi" for x in in3) > 1, "bi_accidents_3y", "more than one chargeable BI accident in 3 years"),
            (dmv > 4, "dmv_points_3y", f"{dmv} driver safety points in 3 years (more than 4)")):
        if bad:
            tr.decline(code, name, f"drivers[{idx}]" if idx is not None else name, why, "Unacceptable Drivers", guide)
    return DriverClass(name, years, band, marital, pts if row_pts != "14+" else 14, academic, gd, mature)


# --------------------------------------------------------------------------
# One vehicle x one assigned driver: the filed worksheet
# --------------------------------------------------------------------------
USAGE_ALIASES = {"work": "commute", "school": "commute", "commute": "commute", "pleasure": "pleasure",
                 "business": "business", "artisan": "artisan", "farm": "pleasure"}


def rate_vehicle(T: Tables, veh, idx, n_veh, cov_sel, drv: DriverClass, tr: Trace, record=True,
                 symbol_override=None, group_override=None, renewal_years=0):
    label = f"vehicle {idx + 1}"
    zip_ = veh["Garaged"]["ZIP"]
    terr = T.terr.get(zip_)
    if terr is None:
        raise RatingRefusal("territory_not_found", f"{label}: garaging ZIP {zip_} is not in the filed territory table; cannot price",
                            _vpath(label, "garaging_zip"))
    group, gsrc = T.vehicle_group(veh["Make"], veh["Model"], veh.get("Trim"), tr, label)
    if group_override is not None:
        group, gsrc = group_override, "caller-supplied vehicle group"
    year = int(veh["Year"])
    if symbol_override is not None:
        sym = [symbol_override.get("symbol", "?"), None, None, symbol_override["COMP"], symbol_override["COLL"]]
        sym_src = symbol_override.get("source", "caller-supplied symbol")
    elif not (cov_sel.get("COMP") or cov_sel.get("COLL")):
        sym, sym_src = None, None
    elif veh.get("Cost") in (None, ""):
        raise RatingRefusal("symbol_unavailable", f"{label}: no ISO symbol, no observed symbol and no vehicle cost - cannot "
                            "rate comprehensive or collision (supply a VIN with a symbol provider, an ISO symbol, or the "
                            "cost new / present value)", _vpath(label, "iso_symbol"))
    else:
        tname, sym = T.symbol_by_cost(year, int(veh["Cost"]))
        sym_src = T.src(tname) + f" (cost ${int(veh['Cost']):,})"
        tr.assume(f"{label}.symbol", f"cost-based symbol {sym[0]} ({tname})",
                  "no VIN/ISO symbol; UW guide p.8: use the cost or market value table (or prior year's symbol + 1, not known)")
    multicar = "discount" if n_veh > 1 else "no_discount"
    mileage = int(veh["Mileage"])
    mrow = next(r for r in T.f["mileage"]["rows"] if r[0] <= mileage <= r[1])
    use = USAGE_ALIASES.get(str(veh["Use"]).lower())
    if use is None:
        raise RatingRefusal("unsupported_option", f"{label}: usage '{veh['Use']}' is not a filed usage class "
                            "(pleasure, commute, business, artisan)", _vpath(label, "use"))
    if use in ("business", "artisan"):
        tr.warnings.append(f"{label}: {use} use is rated at the filed factor but needs underwriting review (UW guide p.12)")
    surcharge = "modified vehicles" if veh.get("Modified") else "salvaged vehicles" if veh.get("Salvaged") else "no surcharge"
    ren_key = "0" if renewal_years <= 0 else "1" if renewal_years == 1 else "2+"
    out = {}
    log = (lambda *a, **k: tr.step(*a, **k)) if record else (lambda *a, **k: None)
    for c in COVS:
        choice = cov_sel.get(c)
        if choice is None:
            out[c] = Decimal(0)
            continue
        rate = D(T.f["base_rates"][c])
        fq, sv = terr["bands"][c]["freq"], terr["bands"][c]["sev"]
        ff, sf = T.band("frequency", fq, c), T.band("severity", sv, c)
        base = rate * ff * sf
        base = r3(base) if c == "CDW" else r0(base)
        tsrc = f"{terr['source']['filing']} · territory {terr['territory']} (ZIP {zip_}) p.{terr['source']['pdf_page']}"
        log(label, c, "base rate", "=", rate, None, T.src("base_rates"))
        log(label, c, f"frequency band {fq}", "x", ff, None, tsrc + " · manual p.8 freq table")
        log(label, c, f"severity band {sv}", "x", sf, base, tsrc + " · manual p.8 sev table; rounded to " +
            ("thousandths (CDW)" if c == "CDW" else "whole"))
        mult = [("multi-car " + multicar, D(T.f["multi_car"][multicar][c]), T.src("multi_car"))]
        if c in ("COMP", "COLL"):
            mult.append((f"symbol {sym[0]}", D(sym[3 if c == 'COMP' else 4]), sym_src))
        lim = {"BIPD": ("bipd_limits", choice), "UMBI": ("umbi_limits", choice), "UMPD": ("umpd_limits", choice),
               "MED": ("med_limits", choice), "CDW": ("cdw_by_coll_deductible", cov_sel.get("COLL"))}.get(c)
        if lim:
            mult.append((f"limit {lim[1]}", D(T.f[lim[0]][lim[1]]), T.src(lim[0])))
        if drv.mature:
            mult.append(("mature driver", D(T.f["mature_driver"]["discount"][c]), T.src("mature_driver")))
        if c in ("BIPD", "COMP", "COLL"):
            my, my_label = T.model_year(year, c, tr, label)
            mult.append((my_label, my, T.src("model_year")))
        ded = D(T.f["deductible"][choice]) if c in ("COMP", "COLL") else None
        if ded is not None and DEDUCTIBLE_STAGE == "raw":
            mult.append((f"deductible ${choice}", ded, T.src("deductible")))
        x = base
        for n, f_, s in mult:
            x = x * f_
            log(label, c, n, "x", f_, None, s)
        raw = x.quantize(Decimal(RAW_PREMIUM_QUANTUM), ROUND_HALF_UP) if RAW_PREMIUM_QUANTUM else x
        log(label, c, "RAW PREMIUM", "=", "", raw, f"rounded to {RAW_PREMIUM_QUANTUM}" if RAW_PREMIUM_QUANTUM else "not rounded")
        pr_label, pr = T.first_row("passive_restraint", c)
        al_label, al = T.first_row("anti_lock", c)
        vf_parts = [("passive restraint (all rows equal)", pr, T.src("passive_restraint")),
                    ("anti-lock brakes (all rows equal)", al, T.src("anti_lock"))]
        if c == "COMP":
            at = "NO DEVICE" if veh.get("AntiTheft", "None") in ("None", "", None) else str(veh["AntiTheft"]).upper()
            if at not in T.f["anti_theft"]:
                raise RatingRefusal("unsupported_option", f"{label}: anti-theft '{veh['AntiTheft']}' is not a filed device "
                                    "class", _vpath(label, "anti_theft"))
            vf_parts.append((f"anti-theft {at}", D(T.f["anti_theft"][at]), T.src("anti_theft")))
        vf_parts.append((f"car type {group} {T.f['car_type']['rows'][str(group)][0]}", T.col("car_type", str(group), c), gsrc))
        vf = 1 + sum(p[1] for p in vf_parts)
        for n, f_, s in vf_parts:
            log(label, c, n, "+", f_, None, s)
        x = r2(raw * vf)
        log(label, c, "VEHICLE FACTOR", "x", vf, x, "1 + sum of vehicle additives; rounded to penny")
        if ded is not None and DEDUCTIBLE_STAGE == "vehicle":
            x = r2(x * ded)
            log(label, c, f"deductible ${choice}", "x", ded, x,
                T.src("deductible") + "; applied after vehicle factor as the site does (worksheet lists it in raw "
                "premium; same filed totals, fits 3 more walk points); rounded to penny")
        vs = D(T.f["vehicle_surcharge"]["rows"][surcharge][c])
        if vs != 1:
            x = r2(x * vs)
            log(label, c, f"vehicle surcharge ({surcharge})", "x", vs, x, T.src("vehicle_surcharge") + "; rounded to penny")
        df1_parts = [(f"experience {drv.band}", T.col("driving_experience", drv.band, c), T.src("driving_experience")),
                     (f"marital {drv.marital if drv.excess else drv.marital + ' ' + drv.band}",
                      T.col("marital", drv.marital if drv.excess else f"{drv.marital} {drv.band}", c), T.src("marital")),
                     (f"points {drv.points}", T.col("points", "14+" if drv.points >= 14 else str(drv.points), c), T.src("points")),
                     (f"academic {drv.academic}", *site_factor(T, "academic", drv.academic, c))]
        df1 = 1 + sum(p[1] for p in df1_parts)
        if ("academic", drv.academic, c) in SITE_OBSERVED_FACTORS:
            tr.assume(f"academic {drv.academic} {c}", SITE_OBSERVED_FACTORS[("academic", drv.academic, c)][0],
                      SITE_OBSERVED_FACTORS[("academic", drv.academic, c)][1])
        idx_c = T.f["mileage"]["_cols"].index(c)
        df2_parts = [(f"mileage {mrow[0]}-{mrow[1]}", D(mrow[2][idx_c]), T.src("mileage")),
                     (f"usage {use}", T.col("usage", use, c), T.src("usage"))]
        df2 = 1 + sum(p[1] for p in df2_parts)
        for n, f_, s in df1_parts + df2_parts:
            log(label, c, n, "+", f_, None, s)
        x = r2(x * df1 * df2)
        log(label, c, f"DRIVER FACTORS ({drv.name})", "x", f"{df1} x {df2}", x, "DF1*DF2; rounded to penny")
        if ded is not None and DEDUCTIBLE_STAGE == "driver":
            x = r2(x * ded)
        gd = "yes" if drv.good_driver else "no"
        gdf = D(T.f["good_driver"][gd][c])
        ren = D(T.f["renewal"]["_by_cov"][ren_key][c])
        x = r0(x * ren * gdf)
        log(label, c, f"renewal {ren_key} yrs x{ren}; good driver {gd}", "x", gdf, x,
            T.src("renewal") + "; " + T.src("good_driver") + "; rounded to whole")
        if ded is not None and DEDUCTIBLE_STAGE == "final":
            x = r0(x * ded)
        out[c] = x
    gdk = "gd" if drv.good_driver else "ngd"
    exp = D(T.f["expense_additive"][gdk]["first" if idx == 0 else "additional"])
    if cov_sel.get("BIPD"):
        out["BIPD"] += exp
        log(label, "BIPD", f"expense additive ({gdk}, {'first' if idx == 0 else 'additional'} vehicle)", "+", exp, out["BIPD"], T.src("expense_additive"))
    rent = cov_sel.get("RENTAL")
    out["RENTAL"] = D(T.f["rental"][gdk][rent]) if rent and cov_sel.get("COLL") else Decimal(0)
    if rent:
        log(label, "RENTAL", f"rental ${rent}/day ({gdk})", "=", out["RENTAL"], None, T.src("rental"))
    return out


# --------------------------------------------------------------------------
# Policy-level quote
# --------------------------------------------------------------------------
OBSERVED_SYMBOLS = json.loads((DATA / "vehicle_symbols_observed.json").read_text())["vehicles"]


def resolve_symbols(veh, label, tr: Trace, T: Tables | None = None):
    """Physical-damage symbol: caller factors > caller ISO symbol > observed website lookup > cost table."""
    if veh.get("Symbols"):
        s = veh["Symbols"]
        return {"COMP": s["COMP"], "COLL": s["COLL"], "symbol": "caller", "source": "caller-supplied ISO symbol factors"}, "high"
    if veh.get("ISOSymbol") is not None and T is not None:
        iso = veh["ISOSymbol"]
        comp_n, coll_n = (iso.get("COMP"), iso.get("COLL")) if isinstance(iso, dict) else (iso, iso)
        tname, rc = T.symbol_by_number(int(veh["Year"]), comp_n)
        _, rl = T.symbol_by_number(int(veh["Year"]), coll_n)
        sym = f"{comp_n}/{coll_n}" if comp_n != coll_n else str(comp_n)
        return {"COMP": rc[3], "COLL": rl[4], "symbol": sym,
                "source": f"caller-supplied ISO symbol {sym} · {T.src(tname)}"}, "high"
    key = f"{veh['Year']}|{veh['Make'].upper()}|{veh['Model'].upper()}"
    if key in OBSERVED_SYMBOLS:
        o = OBSERVED_SYMBOLS[key]
        tr.assume(f"{label}.symbol", f"comp {o['COMP']} / coll {o['COLL']}",
                  f"no ISO symbol supplied; used symbol observed on Safeway site for {key} "
                  f"({', '.join(o['evidence'])}) - not from filing")
        return {"COMP": o["COMP"], "COLL": o["COLL"], "symbol": "observed",
                "source": f"vehicle_symbols_observed.json [{key}] (inferred from walks, not filed)"}, "medium"
    tr.warnings.append(f"{label}: no VIN and no known ISO symbol for {key}; used cost-based symbol table - comp/coll likely off")
    return None, "low"


def assignment_order(M):
    """UW guide p.12: highest rated driver to highest rated vehicle, second to second, etc.

    M[i][d] is the premium of vehicle i rated with driver d. Vehicles rank by their highest
    cell; drivers rank by their premiums on the vehicles in that order (lexicographic).
    Returns (vehicle order, driver order); surplus drivers fall off the end unrated and
    surplus vehicles are rated as excess vehicles.
    """
    nv, nd = len(M), len(M[0])
    vord = sorted(range(nv), key=lambda i: (-max(M[i]), i))
    dord = sorted(range(nd), key=lambda d: ([-M[i][d] for i in vord], d))
    return vord, dord


CONFIDENCE_RANK = {"low": 0, "medium": 1, "high": 2}

# The only place that decides confidence. Each rule: the level it caps confidence at and what it reaches.
#   "driver"     every coverage on the vehicles that driver is rated on (excess vehicles too, since their Good Driver
#                status follows the assigned drivers; every vehicle if the driver is unrated, since the record
#                could change the assignment)
#   "vehicle"    every coverage on that vehicle;  "vehicle_pd" that vehicle's comprehensive/collision/rental
#   plus "fees" when the rule can move the policy fee. Filing freshness is not an input and is reported separately
#   (filing_freshness), never here.
# Keys: "liability/UM/med" (policy lines), "vehicle N physical damage", "CDW", "UMPD", "fees", "driver points".
CONFIDENCE_RULES = {
    "mvr_not_checked": {"level": "medium", "scope": "driver", "fees": True},
    "gpa_missing": {"level": "medium", "scope": "driver", "fees": False},
    "group_fallback": {"level": "medium", "scope": "vehicle", "fees": False},
    "symbol_observed": {"level": "medium", "scope": "vehicle_pd", "fees": False},
    "symbol_cost_table": {"level": "low", "scope": "vehicle_pd", "fees": False},
    "cdw_worksheet": {"level": "high", "scope": "CDW", "fees": False},
    "annual_fraud_fee": {"level": "medium", "scope": "fees", "fees": True},
    "incident_points": {"level": "medium", "scope": "driver points", "fees": False},
    # SR-22 filing fee (UW guide p.8) is the only filed effect; form type picks $30 vs $60 (docs/rules_sr22_prior_insurance.md).
    "sr22_unknown": {"level": "medium", "scope": "fees", "fees": True},
}


SR22_FORM_LABEL = {"owner": "Owner's Filing (U)", "operator": "Operator's Filing (T)", "broad": "Broad Form Coverage (S)"}


def _norm_sr22(raw) -> str | None:
    if raw is None or raw == "":
        return None
    s = str(raw).strip().lower()
    if s in ("yes", "y", "true"):
        return "yes"
    if s in ("no", "n", "false"):
        return "no"
    if s in ("unknown", "unk", "?"):
        return "unknown"
    return s


def prior_insurance_status(risk: dict) -> tuple[str, bool | None]:
    """Return (status, proof_available). Walks use risk.Prior; the API uses risk.PriorInsurance."""
    pi = risk.get("PriorInsurance")
    if isinstance(pi, dict) and pi.get("status"):
        return str(pi["status"]).lower(), pi.get("proof_available")
    p = risk.get("Prior")
    if not isinstance(p, dict):
        return "unknown", None
    insured = str(p.get("Insured", "")).strip().lower()
    lapse = str(p.get("Lapse", "")).strip().lower()
    if insured in ("no", "false", "n"):
        return "none", None
    if lapse in ("yes", "true", "y"):
        return "lapsed", None
    if insured in ("yes", "true", "y"):
        return "continuous", None
    return "unknown", None



class ConfidenceRefusal(ValueError):
    def __init__(self, message, minimum, below, inputs):
        super().__init__(message)
        self.minimum, self.below, self.inputs = minimum, below, inputs
RULES_ENCODED_FROM = "PERR-134905770"
LINE_NAMES = {"COMP": "Comprehensive Coverage", "COLL": "Collision Coverage", "UMPD": "Uninsured Motorist Property Damage",
              "CDW": "Collision Deductable Waiver (CDW)", "RENTAL": "Rental (max daily/days)"}


def engine_info():
    """Engine release and its match rate against the latest walk comparison (results.json)."""
    info = {"version": ENGINE_VERSION}
    res = DATA.parent / "results.json"
    if res.exists():
        s = json.loads(res.read_text())["summary"]
        info["walk_match"] = {"anchors_exact": f"{s['anchors_exact_total']}/{s['anchors']}",
                              "points_exact": f"{s['points_exact_total']}/{s['priced_points']}",
                              "lines_exact": f"{s['lines_matched']}/{s['lines_total']}",
                              "fees_exact": f"{s['fees_exact']}/{s['priced_points']}"}
    return info


def _adjust(checks, i, cov, requested, why):
    checks.append({"vehicle": i + 1, "coverage": cov, "requested": requested, "priced": None, "status": "adjusted", "why": why})


def validate_coverages(T: Tables, sels, vehs, tr: Trace):
    """Refuse what the filing cannot price; record every coverage the rules change."""
    checks = []
    offered = T.f["offered_limits"]
    for c, tbl in (("BIPD", "bipd_limits"), ("UMBI", "umbi_limits"), ("MED", "med_limits")):
        v = sels[0][c]
        if v is None:
            continue
        if v not in T.f[tbl]:
            raise RatingRefusal("unsupported_option", f"{c} option {v} is not in the filed table (offered: {offered[c]})")
        if v not in offered[c]:
            raise RatingRefusal("unsupported_option", f"{c} option {v} is filed but no longer offered: limits below 30/60/15 expired 2024-12-31 "
                             f"(manual p.3; UW guide p.16 offers {offered[c]})")
    if sels[0]["BIPD"] is None:
        raise RatingRefusal("unsupported_option", "Liability (BI/PD) is mandatory: UW guide 'Combination of Coverages' rule 1; the site does not offer NONE")
    for i, s in enumerate(sels):
        for c, tbl in (("COMP", T.f["deductible"]), ("COLL", T.f["deductible"]), ("RENTAL", T.f["rental"]["gd"])):
            if s[c] is not None and s[c] not in tbl:
                raise RatingRefusal("unsupported_option", f"vehicle {i + 1}: {c} option {s[c]} is not in the filed table "
                                 f"(offered: {[k for k in tbl if not k.startswith('_')]}); refusing rather than substituting")
        if vehs[i].get("Garaged", {}).get("ZIP") not in T.terr:
            raise RatingRefusal("territory_not_found", f"vehicle {i + 1}: garaging ZIP {vehs[i].get('Garaged', {}).get('ZIP')} is not in "
                                  "the filed territory table; cannot price", f"vehicles[{i}].garaging_zip")
        if s["COLL"] and not s["COMP"]:
            tr.warnings.append(f"vehicle {i + 1}: collision requested without comprehensive; site drops collision (priced at 0)")
            _adjust(checks, i, "COLL", s["COLL"], "collision cannot be carried without comprehensive (observed site rule)")
            s["COLL"] = None
        if s["RENTAL"] and not s["COLL"]:
            _adjust(checks, i, "RENTAL", s["RENTAL"], "rental requires collision (UW guide p.15 rule 9)")
            s["RENTAL"] = None
        if s["CDW"] and not s["COLL"]:
            _adjust(checks, i, "CDW", "YES", "CDW is written only with collision (UW guide p.15 rule 5)")
            s["CDW"] = None
        if s["UMPD"] and s["COLL"]:
            _adjust(checks, i, "UMPD", "3500", "UMPD is written only on vehicles without collision (UW guide p.15 rule 6)")
            s["UMPD"] = None
    if any(s["CDW"] or s["UMPD"] for s in sels):
        for i, s in enumerate(sels):
            if s["CDW"] or s["UMPD"]:
                continue
            cov, val = ("CDW", "YES") if s["COLL"] else ("UMPD", "3500")
            s[cov] = val
            checks.append({"vehicle": i + 1, "coverage": cov, "requested": "NO", "priced": val, "status": "added",
                           "why": "UW guide p.15 rule 7: if any vehicle has CDW or UMPD, all must - CDW where the "
                                  "vehicle has collision, UMPD where it does not (the site adds it the same way)"})
    return checks


def build_confidence(causes, sels, perm, tr: Trace, driver_names, min_confidence=None):
    """Apply CONFIDENCE_RULES to the causes found; fill in what each missing input affects; enforce min_confidence."""
    nv = len(sels)

    def vehicle_keys(i, pd_only=False):
        keys = [] if pd_only else ["liability/UM/med"]
        keys += [f"vehicle {i + 1} physical damage"] if sels[i]["COMP"] or sels[i]["COLL"] else []
        keys += ["CDW"] if sels[i]["CDW"] else []
        keys += [] if pd_only or not sels[i]["UMPD"] else ["UMPD"]
        return keys

    def driver_vehicles(di):
        if di not in perm:
            return range(nv)
        return [i for i in range(nv) if perm[i] in (di, None)]

    conf = {k: {"level": "high", "because": []} for i in range(nv) for k in vehicle_keys(i, pd_only=True) if k != "CDW"}
    conf["liability/UM/med"] = {"level": "high", "because": []}
    if any(s["CDW"] for s in sels):
        conf["CDW"] = {"level": "high", "because": []}
    if any(s["UMPD"] for s in sels):
        conf["UMPD"] = {"level": "high", "because": []}
    conf["fees"] = {"level": "high", "because": []}
    if any(c[0] == "incident_points" for c in causes):
        conf["driver points"] = {"level": "high", "because": []}

    def keys_for(rule, idx):
        scope = CONFIDENCE_RULES[rule]["scope"]
        if scope == "driver":
            keys = [k for i in driver_vehicles(idx) for k in vehicle_keys(i)]
        elif scope == "vehicle":
            keys = vehicle_keys(idx)
        elif scope == "vehicle_pd":
            keys = [f"vehicle {idx + 1} physical damage"]
        else:
            keys = [scope]
        return list(dict.fromkeys(keys + (["fees"] if CONFIDENCE_RULES[rule]["fees"] else [])))

    inputs = {}
    for rule, idx, path, because in causes:
        level = CONFIDENCE_RULES[rule]["level"]
        for k in keys_for(rule, idx):
            e = conf[k]
            if CONFIDENCE_RANK[level] < CONFIDENCE_RANK[e["level"]]:
                e["level"] = level
            if because not in e["because"]:
                e["because"].append(because)
                inputs.setdefault(k, []).append(path)

    index = {n: i for i, n in enumerate(driver_names)}
    for m in tr.missing:
        d, fees = m.pop("_driver"), m.pop("_fees")
        if m["affects"] == ["all"]:
            m["affects"] = list(conf)
        elif d is not None:
            keys = [k for i in driver_vehicles(index[d]) for k in vehicle_keys(i)] + (["fees"] if fees else [])
            m["affects"] = list(dict.fromkeys(keys))

    if min_confidence is not None:
        below = {k: e for k, e in conf.items() if CONFIDENCE_RANK[e["level"]] < CONFIDENCE_RANK[min_confidence]}
        if below:
            why = "; ".join(f"{k} is {e['level']} because {', '.join(e['because'])}" for k, e in below.items())
            paths = list(dict.fromkeys(p for k in below for p in inputs.get(k, []) if p))
            raise ConfidenceRefusal(f"quote does not meet caller policy min_confidence={min_confidence}: {why}",
                                    min_confidence, below, paths)
    return conf


def quote(risk: dict, selections: dict, effective: date | None = None, assignment_override=None,
          min_confidence: str | None = None, term_months: int = 6, renewal_years: int | None = None,
          today: date | None = None):
    tr = Trace()
    eff = effective or date.fromisoformat(risk["Effective"][:10])
    rs = resolve_rate_set(eff)
    if rs["class_plan"] != RULES_ENCODED_FROM:
        tr.warnings.append(f"class plan in force is {rs['class_plan']}, but encoded rules (Good Driver, fees, assignment) "
                           f"come from {RULES_ENCODED_FROM}")
    if rs["class_plan"] == "PERR-134905770" and eff < date(2026, 8, 1):
        tr.warnings.append("PERR-134905770 was approved effective 2026-07-10, but its guide's cover says 'EFFECTIVE: "
                           "AUGUST 1, 2026'; for quotes dated before August 1 the site may still use the prior guide")
    if term_months not in (6, 12):
        raise RatingRefusal("unsupported_option", f"term of {term_months} months is not filed (6-month and annual only)")
    ren_years = int(risk.get("RenewalYears", 0) if renewal_years is None else renewal_years)
    T = Tables(rs["data_dir"])
    vehs = risk["Auto"]["Vehicles"]
    drivers = [classify_driver(d, eff, T, tr, i, rs["uw_guide"]) for i, d in enumerate(risk["Auto"]["Drivers"])]
    if not drivers:
        raise RatingRefusal("invalid_input", "at least one rated driver is required", "drivers")
    sels = selections_by_vehicle(selections, len(vehs), tr)
    coverage_check = validate_coverages(T, sels, vehs, tr)
    syms, causes = [], []  # causes: (rule, driver or vehicle index, input path, because)
    for i, v in enumerate(vehs):
        label = f"vehicle {i + 1}"
        if sels[i]["COMP"] or sels[i]["COLL"]:
            so, c = resolve_symbols(v, label, tr, T)
            if c == "medium":
                causes.append(("symbol_observed", i, f"vehicles[{i}].iso_symbol",
                               f"vehicles[{i}].iso_symbol missing: symbol observed on Safeway's site, not filed"))
            elif c == "low":
                causes.append(("symbol_cost_table", i, f"vehicles[{i}].iso_symbol",
                               f"vehicles[{i}].iso_symbol missing: symbol from the cost table"))
            if not v.get("VIN") and not v.get("Symbols") and v.get("ISOSymbol") is None:
                tr.need(f"vehicles[{i}].vin (no ISO symbol; physical-damage symbol inferred)", [f"{label} physical damage"])
        else:
            so = None
        syms.append(so)
        group, gsrc = T.vehicle_group(v["Make"], v["Model"], v.get("Trim"), Trace(), label)
        if "(fallback)" in gsrc:
            causes.append(("group_fallback", i, f"vehicles[{i}].model",
                           f"vehicles[{i}]: {v['Make']} {v['Model']} is not in the filed vehicle list; "
                           f"used make-level group {group}"))

    nv, nd = len(vehs), len(drivers)
    rate = lambda i, drv, t=None: rate_vehicle(T, vehs[i], i, nv, sels[i], drv, t or Trace(), record=t is not None,  # noqa: E731
                                                symbol_override=syms[i], renewal_years=ren_years)
    M = [[sum(rate(i, drivers[d]).values()) for d in range(nd)] for i in range(nv)]
    vord, dord = assignment_order(M)
    p = [None] * nv
    for rank, i in enumerate(vord):
        p[i] = dord[rank] if rank < nd else None
    perm = tuple(p) if assignment_override is None else tuple(assignment_override)
    assigned = [drivers[d] for d in perm if d is not None]
    excess = excess_driver(all(d.good_driver for d in assigned))
    tr.step("policy", "ASSIGN", "driver x vehicle premium matrix", "=",
            {f"vehicle {i + 1}": {drivers[d].name: str(M[i][d]) for d in range(nd)} for i in range(nv)},
            None, "UW guide (PERR-134905770) p.12 Driver Assignment Rules")
    tr.step("policy", "ASSIGN", "vehicle rank (highest premium with any driver)", "=",
            [f"vehicle {i + 1}" for i in vord], None,
            "'highest rated vehicle' read as the vehicle's highest cell; fits 419/419 informative walk points")
    tr.step("policy", "ASSIGN", "driver rank (premium on top vehicle, ties by next vehicle)", "=",
            [drivers[d].name for d in dord], None,
            "'highest rated driver' read as premium on the highest rated vehicle; fits 419/419 informative walk points")
    if None in perm:
        tr.step("policy", "ASSIGN", "excess vehicles", "=", [f"vehicle {i + 1}" for i, d in enumerate(perm) if d is None], None,
                "UW guide p.12: more vehicles than drivers - lowest record/experience/marital/academic factors "
                "('Excess', 'NO DRIVER', 0 points, 'Excess Vehicle' rows); Good Driver if all assigned drivers are")
        if any(sels[i]["UMBI"] or sels[i]["UMPD"] or sels[i]["COMP"] for i, d in enumerate(perm) if d is None):
            tr.warnings.append("excess vehicle rated on the manual's 'Excess' experience row; for UMBI, UMPD and COMP that "
                               "row is above the 54+ row, while the UW guide says 'lowest factors' - the site's choice is "
                               "not observed")
    assignment = {f"vehicle {i + 1}": (drivers[d].name if d is not None else excess.name) for i, d in enumerate(perm)}
    unrated = [drivers[i].name for i in range(nd) if i not in perm]

    per_veh = [rate(i, drivers[perm[i]] if perm[i] is not None else excess, tr) for i in range(nv)]

    for i, v in enumerate(vehs):
        gd_driven = (drivers[perm[i]] if perm[i] is not None else excess).good_driver
        label = f"vehicle {i + 1}"
        age = eff.year - int(v["Year"])
        cost = int(v["Cost"]) if v.get("Cost") not in (None, "") else None
        for bad, code, why, waived_for_gd in (
                (cost is not None and cost > 80000, "cost_over_80000", f"cost new/present value ${cost or 0:,} exceeds $80,000", True),
                (bool(v.get("Modified")), "modified_vehicle", "rebuilt, altered or modified vehicle", True),
                (age > 15 and (sels[i]["COMP"] or sels[i]["COLL"]) and cost is not None and cost < 2500, "old_vehicle_low_value",
                 f"{age} model years old with physical damage (allowed only if worth $2,500+ or Good Driver)", True),
                # The online quote has no value field: it refuses collision on such a vehicle unless Good-Driver
                # driven ("unable to offer Physical Damage Coverage for this category of vehicle") but prices comp alone.
                (age > 15 and sels[i]["COLL"] and cost is None, "old_vehicle_collision_no_value",
                 f"{age} model years old with collision, value not supplied (allowed only if worth $2,500+ or Good Driver)",
                 True)):
            if bad and not (waived_for_gd and gd_driven):
                tr.decline(code, label, f"vehicles[{i}]", why, "Unacceptable Vehicles", rs["uw_guide"])
        if age > 15 and cost is None and sels[i]["COMP"] and not sels[i]["COLL"] and not gd_driven:
            tr.warnings.append(f"{label}: {age} model years old with comprehensive and no value supplied - the online quote "
                               "prices it, but UW guide p.2 allows physical damage only if worth $2,500+ or Good Driver")
        if USAGE_ALIASES.get(str(v["Use"]).lower()) == "business":
            tr.warnings.append(f"{label}: business use is listed under 'Unacceptable Vehicles' with the note 'Some business "
                               "use may qualify' (UW guide p.2) - refer to underwriting; the online quote prices it")
    if tr.eligibility:
        tr.warnings.append("risk fails the underwriting guide's acceptability rules; the premium is the filed rate "
                           "but Safeway may decline the policy (see eligibility)")

    mult = 2 if term_months == 12 else 1
    lines = {"Bodily Injury and Property Damage": sum(p_["BIPD"] for p_ in per_veh),
             "Uninsured Motorist Bodily Injury": sum(p_["UMBI"] for p_ in per_veh),
             "Medical Payments": sum(p_["MED"] for p_ in per_veh)}
    for i, p_ in enumerate(per_veh):
        sfx = "" if i == 0 else f" (vehicle {i + 1})"
        for k, n in LINE_NAMES.items():
            lines[n + sfx] = p_[k]
    if mult == 2:
        lines = {k: r0(v * 2) for k, v in lines.items()}
        tr.step("policy", "TERM", "annual term", "x", 2, None, "manual p.123 worksheet: '2.0 Multiplier for Annual Premium'; rounded to whole")
    premium = sum(lines.values())
    all_gd = all(d.good_driver for d in drivers)
    fees_t = T.f["fees"]
    business = "renewal" if ren_years > 0 else "new"
    pf = D(fees_t["policy_fee"][business][str(term_months)]["all_gd" if all_gd else "otherwise"])
    fraud = D(fees_t["fraud_fee_per_vehicle"]) * nv
    tr.step("policy", "FEES", f"policy fee ({business}, {term_months} months, {'all drivers GD' if all_gd else 'not all GD'})",
            "+", pf, None, fees_t["_source"])
    tr.step("policy", "FEES", f"fraud assessment ${fees_t['fraud_fee_per_vehicle']} x {nv}", "+", fraud, None, fees_t["_fraud_note"])
    if ren_years > 0:
        tr.assume("policy.renewal_years", ren_years, "caller says the named insured has been continuously insured with Safeway "
                  "this many years (renewal factor and renewal policy fee)")
    else:
        tr.assume("policy.new_business", True, "quote is new business: renewal factor 1.000, new-business policy fee")
    if term_months == 12:
        tr.assume("policy.fraud_fee", f"${fees_t['fraud_fee_per_vehicle']}/vehicle", "annual-term fraud fee not observed; "
                  "6-month amount used")
    fees = pf + fraud

    # SR-22 filing fee (UW guide p.8): fee only; no rating factor. Form type picks $30 vs $60.
    sr22_fees = fees_t.get("sr22") or {}
    sr22_src = sr22_fees.get("_source", "Underwriting Guide p.8 'Financial Responsibility Filings'")
    for di, d in enumerate(risk["Auto"]["Drivers"]):
        ans = _norm_sr22(d.get("SR22"))
        form = (d.get("SR22Form") or "").strip().lower() or None
        if form not in ("owner", "operator", "broad"):
            form = None
        if ans is None:
            tr.need(f"drivers[{di}].sr22 (court- or DMV-ordered proof of insurance filing)", ["fees"], fees=True)
            causes.append(("sr22_unknown", di, f"drivers[{di}].sr22",
                           f"drivers[{di}].sr22 not supplied"))
        elif ans == "unknown":
            tr.need(f"drivers[{di}].sr22 (whether an SR-22 filing is required)", ["fees"], fees=True)
            causes.append(("sr22_unknown", di, f"drivers[{di}].sr22",
                           f"drivers[{di}].sr22=unknown"))
        elif ans == "yes":
            if form is None:
                raise RatingRefusal(
                    "invalid_input",
                    f"drivers[{di}].sr22=yes requires sr22_form (owner or operator: $30, broad: $60; UW guide p.8)",
                    f"drivers[{di}].sr22_form")
            amt = D(sr22_fees[form])
            fees += amt
            tr.step("policy", "FEES", f"SR-22 filing fee · {SR22_FORM_LABEL[form]} (driver {di + 1})",
                    "+", amt, None, sr22_src)
        # ans == "no": no filed fee or factor (matches all historic walks)

    if any(s["CDW"] for s in sels):
        causes.append(("cdw_worksheet", None, None,
                       "filed worksheet (manual p.123); live site matched at every deductible in walk 11"))
        tr.warnings.append("CDW priced per the filed worksheet (base to thousandths), which the live site matches at "
                           "every deductible (walk 11); the filed rating examples show CDW as $0")
    if term_months == 12:
        causes.append(("annual_fraud_fee", None, "term_months", "term_months=12: the annual-term fraud fee is not "
                       "observed; the 6-month amount is used"))
    gs_max = T.f["good_student"]["max_years_licensed"]
    for di, d in enumerate(risk["Auto"]["Drivers"]):
        if mvr_unknown(d):
            causes.append(("mvr_not_checked", di, f"drivers[{di}].mvr_checked",
                           f"drivers[{di}].mvr_checked=false" if d.get("MVRChecked") is False
                           else f"drivers[{di}]: no MVR, violations or points supplied"))
        if drivers[di].years < gs_max and d.get("GPA") is None and d.get("GoodStudent") is None:
            causes.append(("gpa_missing", di, f"drivers[{di}].gpa",
                           f"drivers[{di}].gpa missing (licensed {drivers[di].years} < {gs_max} years)"))
        if any(isinstance(x, dict) and x.get("Type") for x in (d.get("Violations") or []) + (d.get("Losses") or [])):
            causes.append(("incident_points", di, f"drivers[{di}].incidents",
                           f"drivers[{di}].incidents: surcharge points from the manual p.8 schedule"))
    freshness = filing_freshness(eff, today)
    if freshness["quote_after_check"]:
        tr.warnings.append(f"effective date {eff} is after the filing catalog was last checked against SERFF "
                           f"({freshness['catalog_checked']}); a newer approved Safeway filing may exist, so this is "
                           f"priced on {rs['rate_filing']} / {rs['class_plan']} (see filing_freshness)")
    elif freshness["status"] == "unverified":
        tr.warnings.append(freshness["message"] + f" Priced on {rs['rate_filing']} / {rs['class_plan']} "
                           "(see filing_freshness)")

    # Prior insurance is informational only: filings file no factor/fee (docs/rules_sr22_prior_insurance.md).
    prior_status, prior_proof = prior_insurance_status(risk)
    if prior_status == "unknown":
        tr.warnings.append(
            "Safeway's website says proof of prior insurance is needed for a discount; the filed rates "
            "(PERR-134856483 / PERR-134905770) contain no prior-insurance factor and observed walk prices "
            "match the filed rate, so the price does not depend on it.")
    else:
        tr.warnings.append(
            f"prior_insurance.status={prior_status}: Safeway's website warns that valid proof of prior insurance "
            "is required to receive a discount, but PERR-134856483 / PERR-134905770 file no prior-insurance "
            "discount factor; the filed premium is unchanged")
        needs_pd = any(s.get("COMP") or s.get("COLL") for s in sels)
        if needs_pd and prior_proof is not True:
            tr.warnings.append(
                "UW guide p.10: vehicles with comprehensive/collision need color photos or proof of prior "
                "physical damage coverage without a lapse (underwriting documentation; not a rating factor)")

    confidence = build_confidence(causes, sels, perm, tr, [dc.name for dc in drivers], min_confidence)
    return {
        "engine": engine_info(),
        "filing": {"rate_filing": rs["rate_filing"], "effective": str(rs["effective"]), "status": rs["status"],
                   "class_plan": rs["class_plan"], "class_plan_status": rs["class_plan_status"], "uw_guide": rs["uw_guide"],
                   "excluded_filings": rs["excluded_filings"], "catalog_refreshed": freshness["catalog_checked"]},
        "filing_freshness": freshness,
        "term_months": term_months,
        "driver_assignment": assignment, "unrated_drivers": unrated,
        "lines": {k: f"{v:.2f}" for k, v in lines.items()},
        "total_premium": f"{premium:.2f}", "total_fees": f"{fees:.2f}", "total": f"{premium + fees:.2f}",
        "requested_vs_priced": coverage_check or [{"status": "all coverages priced exactly as requested"}],
        "eligibility": tr.eligibility or ["no underwriting acceptability issue found in the supplied inputs"],
        "eligibility_detail": {"eligible": not tr.declines, "reasons": tr.declines},
        "confidence": confidence,
        "missing_inputs_that_could_change_price": tr.missing,
        "assumptions": tr.assumptions, "warnings": sorted(set(tr.warnings)),
        "trace": tr.steps,
    }
