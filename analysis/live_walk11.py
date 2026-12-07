"""Live walk 11 (2026-12-05): one driver, two vehicles, priced on safewayxchange.com.

Each entry in OBS is a site observation (selections + driver/vehicle edits -> lines shown).
Run: python -I analysis/live_walk11.py
"""
import copy
import json
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from engine.rating import quote  # noqa: E402

GARAGE = {"Line1": "", "Line2": "", "City": "Los Angeles", "State": "CA", "ZIP": "90034"}
RISK = {
    "TOI": "19.0 Personal Auto", "State": "CA", "Effective": "2026-12-20T00:00:00Z",
    "Applicant": {"First": "Testa", "Last": "Walkeleven", "DOB": "1962-03-10T00:00:00Z", "Gender": "Male",
                  "Marital": "Single", "Mailing": GARAGE},
    "Auto": {
        "Drivers": [{"First": "Testa", "Last": "Walkeleven", "DOB": "1962-03-10T00:00:00Z", "LicState": "CA",
                     "Relation": "Self", "Status": "Licensed", "Gender": "Male", "Marital": "Single",
                     "YearsLicensed": 40, "DefensiveCourse": "No", "Losses": None, "Violations": None}],
        "Vehicles": [
            {"Year": 2021, "Make": "Toyota", "Model": "Prius", "Trim": "LE", "Use": "commute", "Mileage": 12000,
             "OneWayMiles": 9, "Garaged": GARAGE, "AntiTheft": "None", "AntiLock": "Yes",
             "ISOSymbol": {"COMP": 34, "COLL": 38}},
            {"Year": 2018, "Make": "Ford", "Model": "F-150", "Trim": "XLT", "Use": "commute", "Mileage": 9000,
             "OneWayMiles": 9, "Garaged": GARAGE, "AntiTheft": "None", "AntiLock": "Yes",
             "ISOSymbol": {"COMP": 34, "COLL": 18}},
        ],
    },
}
BASE_SEL = {
    "bodily injury / property damage": "$30,000/$60,000/$15,000",
    "medical payments": "NONE", "uninsured motorist bodily injury": "NONE",
    "comprehensive deductible": "NONE", "collision deductible": "NONE",
    "uninsured motorist property damage": "NO", "rental": "NONE",
    "vehicle 2's comprehensive deductible": "NONE", "vehicle 2's collision deductible": "NONE",
    "vehicle 2's uninsured motorist property damage": "NO", "vehicle 2's rental": "NONE",
}

# name, selection overrides, risk edit (callable or None), site lines (premium lines only), site fees
OBS = [
    ("anchor: BIPD 30/60/15 only", {}, None,
     {"Bodily Injury and Property Damage": "927.00"}, "33.76"),
]


WALK = ROOT / "input_source/live_walks/walk_11"
SEL_KEY = {"Bodily Injury and Property Damage": "bodily injury / property damage", "Medical Payments": "medical payments",
           "Uninsured Motorist Bodily Injury": "uninsured motorist bodily injury",
           "Comprehensive Coverage": "comprehensive deductible", "Collision Coverage": "collision deductible",
           "Collision Deductable Waiver (CDW)": "collision deductible waiver",
           "Uninsured Motorist Property Damage": "uninsured motorist property damage", "Rental (max daily/days)": "rental"}


def from_site_lines(name, lines, edit=None):
    """Turn a captured page state (line -> premium, 'line @' -> option shown) into an observation."""
    sel, prem = {}, {}
    for k, v in lines.items():
        if k.startswith("Total"):
            continue
        if k.endswith(" @"):
            base = k[:-2]
            veh = base.split(" (vehicle ")[1].rstrip(")") if " (vehicle " in base else None
            key = SEL_KEY[base.split(" (vehicle ")[0]]
            sel[(f"vehicle {veh}'s " if veh else "") + key] = v
        else:
            prem[k] = v
    return name, sel, edit, prem, lines["Total Fees"]


def load_log(fname, edit=None, prefix=""):
    p = WALK / fname
    if not p.exists():
        return []
    # A page read with every line at 0.00 was captured mid-reprice (behind the CDW "One/All Vehicles" dialog).
    return [from_site_lines(prefix + s["step"], s["lines"], edit) for s in json.loads(p.read_text())
            if s.get("lines") and s["lines"].get("Total Premium") != "0.00"]


OBS += load_log("coverage_log.json")
OBS += load_log("umpd_log.json", prefix="umpd: ")

FULL = {"bodily injury / property damage": "$100,000/$300,000/$50,000", "medical payments": "$1,000",
        "uninsured motorist bodily injury": "$30,000/$60,000",
        "comprehensive deductible": "$500 Deductible", "collision deductible": "$500 Deductible",
        "collision deductible waiver": "YES",
        "vehicle 2's comprehensive deductible": "$500 Deductible", "vehicle 2's collision deductible": "$500 Deductible",
        "vehicle 2's collision deductible waiver": "YES"}


def driver_edit(**kw):
    def f(risk):
        risk["Auto"]["Drivers"][0].update(kw)
    return f


def vehicle_edit(idx, **kw):
    def f(risk):
        risk["Auto"]["Vehicles"][idx].update(kw)
    return f


MATURE = driver_edit(DefensiveCourse="Yes", DefensiveCourseDate="2025-06-15")
OBS += [
    ("full coverage base", FULL, None, {"Total Premium": "1846.00"}, "33.76"),
    ("mature driver course 06/15/2025", FULL, MATURE, {"Total Premium": "1827.00"}, "33.76"),
    ("mature driver, MED $500", {**FULL, "medical payments": "$500"}, MATURE, {"Total Premium": "1810.00"}, "33.76"),
    # The quote form's "at-fault accidents in last 36 months" count is not rated online: price and Good Driver unchanged.
    ("self-reported accident count (not rated online)", FULL, None, {"Total Premium": "1846.00"}, "33.76"),
    ("self-reported accident count, MED $500", {**FULL, "medical payments": "$500"}, None, {"Total Premium": "1829.00"}, "33.76"),
    ("speeding 22350 on 03/15/2026 (site: rated points 1, DMV points 1)", FULL,
     driver_edit(Violations=[{"Type": "Speeding", "Date": "2026-03-15"}]), {"Total Premium": "2317.00"}, "33.76"),
    ("two speeding 22350 (03/15/2026, 08/01/2025): points 2, Good Driver lost on both vehicles", FULL,
     driver_edit(Violations=[{"Type": "Speeding", "Date": "2026-03-15"}, {"Type": "Speeding", "Date": "2025-08-01"}]),
     {"Total Premium": "3287.00"}, "41.76"),
    # Accident records entered as conviction codes carry the site's rated/DMV points (shown in the page model).
    ("speeding + code 1 'ACCIDENT - NO BODILY INJURY' 08/01/2025 (site: rated 1, DMV 0; total points 2, GD kept)", FULL,
     driver_edit(Violations=[{"Type": "Speeding", "Date": "2026-03-15"},
                             {"Type": "PD accident", "Date": "2025-08-01", "Points": 1, "DMVPoints": 0}]),
     {"Total Premium": "2391.00"}, "33.76"),
    ("speeding + code 2 'AT FAULT ACCIDENT' 08/01/2025 (site: rated 2, DMV 0; total points 3, GD kept)", FULL,
     driver_edit(Violations=[{"Type": "Speeding", "Date": "2026-03-15"},
                             {"Type": "PD accident", "Date": "2025-08-01", "Points": 2, "DMVPoints": 0}]),
     {"Total Premium": "2648.00"}, "33.76"),
    ("Prius anti-theft LOJACK (site: Anti-Theft Discount)", FULL, vehicle_edit(0, AntiTheft="LOJACK"),
     {"Total Premium": "1821.00"}, "33.76"),
    ("Prius salvaged (site: Salvaged Vehicle Surcharge)", FULL, vehicle_edit(0, Salvaged=True),
     {"Total Premium": "1922.00"}, "33.76"),
    ("Prius modified (site: Modified Vehicle Surcharge, accepted for a Good Driver)", FULL, vehicle_edit(0, Modified=True),
     {"Total Premium": "1982.00"}, "33.76"),
    ("F-150 (excess vehicle) pleasure use", FULL, vehicle_edit(1, Use="pleasure"), {"Total Premium": "1809.00"}, "33.76"),
    ("F-150 (excess vehicle) artisan use", FULL, vehicle_edit(1, Use="artisan"), {"Total Premium": "1979.00"}, "33.76"),
    ("F-150 (excess vehicle) business use (site prices and accepts it)", FULL, vehicle_edit(1, Use="business"),
     {"Total Premium": "1979.00"}, "33.76"),
]

CIVIC = {"Year": 2008, "Make": "Honda", "Model": "Civic", "Trim": "LX", "Use": "commute", "Mileage": 7000,
         "OneWayMiles": 9, "Garaged": GARAGE, "AntiTheft": "None", "AntiLock": "Yes", "ISOSymbol": {"COMP": 13, "COLL": 13}}


def add_civic(risk):
    risk["Auto"]["Vehicles"].append(dict(CIVIC))


V3 = {"vehicle 3's comprehensive deductible": "NONE", "vehicle 3's collision deductible": "NONE",
      "vehicle 3's uninsured motorist property damage": "NO", "vehicle 3's rental": "NONE"}
V3_PD = {**V3, "vehicle 3's comprehensive deductible": "$500 Deductible", "vehicle 3's collision deductible": "$500 Deductible"}
OBS += [
    # The site adds UMPD (no collision) or CDW (with collision) to the Civic by itself: UW guide rule 7.
    ("+ 2008 Civic LX (site symbols 13/13, pre-2011 table; second excess vehicle), no physical damage",
     {**FULL, **V3}, add_civic, {"Total Premium": "2279.00"}, "34.64"),
    ("+ Civic comp $500", {**FULL, **V3, "vehicle 3's comprehensive deductible": "$500 Deductible"}, add_civic,
     {"Total Premium": "2307.00"}, "34.64"),
    ("+ Civic comp/coll $500 (18 model years old, Good Driver: acceptable)", {**FULL, **V3_PD}, add_civic,
     {"Total Premium": "2415.00"}, "34.64"),
    ("+ Civic comp/coll $500, MED $500", {**FULL, **V3_PD, "medical payments": "$500"}, add_civic,
     {"Total Premium": "2390.00"}, "34.64"),
]

DAUGHTER = {"First": "Testb", "Last": "Walkeleven", "DOB": "2007-05-01T00:00:00Z", "LicState": "CA", "Relation": "Child",
            "Status": "Licensed", "Gender": "Female", "Marital": "Single", "YearsLicensed": 2, "DefensiveCourse": "No",
            "Losses": None, "Violations": None}


def add_daughter(gpa=None):
    def f(risk):
        add_civic(risk)
        risk["Auto"]["Drivers"].append({**DAUGHTER, **({"GPA": gpa} if gpa is not None else {})})
    return f


OBS += [
    # Site discount labels: Good Student on the Prius (daughter), Good Driver on the F-150 (insured), Civic excess, no GD.
    # Both reads were behind "A Rating Error has Occurred": the Civic's collision is unacceptable once it is no longer
    # Good-Driver driven (confirmed on fresh quote 52483352), so these totals are the site's unofficial figures.
    ("+ daughter 19, single, licensed 2 yrs, not good student (3 vehicles, 2 drivers)", {**FULL, **V3_PD},
     add_daughter(None), {"Total Premium": "5298.00"}, "42.64"),
    ("+ daughter marked Good Student", {**FULL, **V3_PD}, add_daughter(3.5), {"Total Premium": "5008.00"}, "42.64"),
]

# Fresh quote 52483352: insured + daughter, Prius, F-150, Civic, coverages built up one at a time from the defaults.
FRESH = add_daughter(None)
V3_COMP = {**V3, "vehicle 3's comprehensive deductible": "$500 Deductible"}
_steps = [
    ("default coverages", {}, "2678.00"),
    ("BIPD 100/300/50", {"bodily injury / property damage": "$100,000/$300,000/$50,000"}, "3449.00"),
    ("MED $1,000", {"medical payments": "$1,000"}, "3563.00"),
    ("UMBI 30/60", {"uninsured motorist bodily injury": "$30,000/$60,000"}, "3847.00"),
    ("Prius comp $500", {"comprehensive deductible": "$500 Deductible"}, "4004.00"),
    ("Prius coll $500", {"collision deductible": "$500 Deductible"}, "4875.00"),
    ("F-150 comp $500", {"vehicle 2's comprehensive deductible": "$500 Deductible"}, "4930.00"),
    ("F-150 coll $500", {"vehicle 2's collision deductible": "$500 Deductible"}, "5094.00"),
    ("Civic comp $500 (accepted without collision)", {"vehicle 3's comprehensive deductible": "$500 Deductible"}, "5130.00"),
]
_acc = dict(V3)
for _name, _over, _total in _steps:
    _acc.update(_over)
    OBS.append((f"fresh 2-driver: + {_name}", dict(_acc), FRESH, {"Total Premium": _total}, "42.64"))
OBS += [
    ("fresh 2-driver: full coverage, CDW on Prius/F-150, Civic comp (site adds UMPD to the Civic)", {**FULL, **V3_COMP},
     FRESH, {"Total Premium": "5153.00"}, "42.64"),
    ("fresh 2-driver: full coverage, Civic liability only (site adds UMPD to the Civic)", {**FULL, **V3}, FRESH,
     {"Bodily Injury and Property Damage": "3449.00", "Medical Payments": "114.00",
      "Uninsured Motorist Bodily Injury": "284.00", "Comprehensive Coverage": "157.00", "Collision Coverage": "871.00",
      "Collision Deductable Waiver (CDW)": "6.00", "Comprehensive Coverage (vehicle 2)": "55.00",
      "Collision Coverage (vehicle 2)": "164.00", "Collision Deductable Waiver (CDW) (vehicle 2)": "2.00",
      "Uninsured Motorist Property Damage (vehicle 3)": "15.00"}, "42.64"),
    # Good Student alone puts the page into "A Rating Error has Occurred" (no Civic physical damage here).
    ("fresh 2-driver: daughter marked Good Student, Civic liability only", {**FULL, **V3}, add_daughter(3.5),
     {"Total Premium": "4827.00"}, "42.64"),
]

# Second fresh quote: the daughter as named insured and only driver (no "A Rating Error"; Good Student priced cleanly).
def daughter_only(gpa=None, vehicles=1):
    def f(risk):
        d = {**DAUGHTER, "Relation": "Self", **({"GPA": gpa} if gpa is not None else {})}
        risk["Applicant"].update(First=d["First"], DOB=d["DOB"], Gender=d["Gender"])
        risk["Auto"]["Drivers"] = [d]
        risk["Auto"]["Vehicles"] = risk["Auto"]["Vehicles"][:vehicles]
    return f


ONE_VEH = {"vehicle 2's comprehensive deductible": None, "vehicle 2's collision deductible": None,
           "vehicle 2's uninsured motorist property damage": None, "vehicle 2's rental": None}
for _gpa, _tag, _totals in ((None, "not good student", ("2457.00", "2502.00", "2528.00", "2560.00")),
                            (3.5, "Good Student", ("2249.00", "2286.00", "2308.00", "2335.00"))):
    for _med, _t in zip(("NONE", "$500", "$1,000", "$2,000"), _totals):
        OBS.append((f"daughter only, Prius only, {_tag}, MED {_med}", {**ONE_VEH, "medical payments": _med},
                    daughter_only(_gpa), {"Total Premium": _t}, "40.88"))
for _med, _t in zip(("NONE", "$500", "$1,000", "$2,000"), ("2151.00", "2197.00", "2223.00", "2256.00")):
    OBS.append((f"daughter only, Prius + F-150 (excess), Good Student, MED {_med}", {"medical payments": _med},
                daughter_only(3.5, 2), {"Total Premium": _t}, "41.76"))

# name, risk edit, site refused to price ("unacceptable driver/vehicle")
ELIGIBILITY_OBS = [
    ("speeding + DUI 23152 08/01/2025 (site: rated 6, DMV 2; 'Driver 1 is an unacceptable driver', no price)",
     driver_edit(Violations=[{"Type": "Speeding", "Date": "2026-03-15"}, {"Type": "DUI", "Date": "2025-08-01"}]), True),
    ("Prius modified, Good Driver (site priced it)", vehicle_edit(0, Modified=True), False),
    ("F-150 business use (site priced it, no unacceptable-vehicle issue)", vehicle_edit(1, Use="business"), False),
    ("2008 Civic collision, insured only (Good Driver; site priced it)", add_civic, False, V3_PD),
    ("2008 Civic collision with the daughter added (excess vehicle not Good Driver; site: 'unable to offer Physical "
     "Damage Coverage for this category of vehicle')", FRESH, True, V3_PD),
    ("2008 Civic comprehensive only with the daughter added (site priced it)", FRESH, False, V3_COMP),
]


def run_eligibility(obs=None, verbose=True):
    out = []
    for name, edit, refused, *sel_over in obs or ELIGIBILITY_OBS:
        risk = copy.deepcopy(RISK)
        edit(risk)
        q = quote(risk, {**BASE_SEL, **FULL, **(sel_over[0] if sel_over else {})})
        ok = any("unacceptable" in e for e in q["eligibility"]) == refused
        out.append({"name": name, "ok": ok, "site_refused": refused, "engine_eligibility": q["eligibility"]})
        if verbose:
            print(("MATCH " if ok else "DIFF  ") + name + ("" if ok else f"  engine: {q['eligibility']}"))
    return out


# Filed-schedule predictions for the same two records (no per-incident overrides), kept for the gap report.
FILED_SCHEDULE_CHECKS = [
    ("speeding + PD accident at the p.8 schedule (3 points, 1 DMV point)", FULL,
     driver_edit(Violations=[{"Type": "Speeding", "Date": "2026-03-15"}, {"Type": "PD accident", "Date": "2025-08-01"}]),
     {"Total Premium": "2391.00"}, "33.76"),
]


def run(obs=OBS, verbose=True):
    out = []
    for name, sel_over, edit, site, fees in obs:
        risk = copy.deepcopy(RISK)
        if edit:
            edit(risk)
        sel = {k: v for k, v in {**BASE_SEL, **sel_over}.items() if v is not None}
        q = quote(risk, sel)
        if "Total Premium" in site:  # page hid line premiums ("A Rating Error has Occurred"); only the total shows
            diffs = {} if Decimal(site["Total Premium"]) == Decimal(q["total_premium"]) else {
                "Total Premium": (site["Total Premium"], q["total_premium"])}
            extra = {}
        else:
            diffs = {k: (v, q["lines"].get(k, "0.00")) for k, v in site.items() if Decimal(v) != Decimal(q["lines"].get(k, "0"))}
            extra = {k: v for k, v in q["lines"].items() if k not in site and Decimal(v) != 0}
        ok = not diffs and not extra and Decimal(fees) == Decimal(q["total_fees"])
        out.append({"name": name, "ok": ok, "diffs": diffs, "engine_only": extra,
                    "fees": (fees, q["total_fees"]), "assignment": q["driver_assignment"],
                    "warnings": q["warnings"], "eligibility": q["eligibility"]})
        if verbose:
            print(("MATCH " if ok else "DIFF  ") + name)
            for k, (s, e) in diffs.items():
                print(f"      {k}: site {s} engine {e}")
            for k, v in extra.items():
                print(f"      engine-only {k}: {v}")
            if Decimal(fees) != Decimal(q["total_fees"]):
                print(f"      fees: site {fees} engine {q['total_fees']}")
    return out


if __name__ == "__main__":
    res = run()
    print(f"{sum(r['ok'] for r in res)}/{len(res)} observations match")
    print("\nEligibility:")
    elig = run_eligibility()
    print(f"{sum(r['ok'] for r in elig)}/{len(elig)} eligibility outcomes match")
    print("\nFiled-schedule gaps (site vs engine without per-incident points):")
    gaps = run(FILED_SCHEDULE_CHECKS)
    (ROOT / "analysis/live_walk11_results.json").write_text(json.dumps(
        {"observations": res, "eligibility": elig, "filed_schedule_gaps": gaps}, indent=1, default=str))
