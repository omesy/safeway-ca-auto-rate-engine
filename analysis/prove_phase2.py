"""Evidence pack for Phase 2. Writes analysis/phase2_proof.md and exits non-zero on any failure.

  1. Provenance: every factor in factors.json is printed on the manual page it cites.
  2. Rule text: every encoded underwriting rule is quoted from the guide or manual.
  3. Independent recompute: a second worksheet implementation (no engine rating code), fed with
     driver classes worked out by hand from the rules, must equal the engine on every line.

  python3 analysis/prove_phase2.py
"""
import copy
import json
import re
import subprocess
import sys
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from engine.rating import quote  # noqa: E402  (only the public quote() is used)

FIL = ROOT / "input_source/filings"
MANUAL = FIL / "PERR-134856483/Rating Manual Safeway 070126 - revised 061026.pdf"
GUIDE = FIL / "PERR-134905770/Underwriting Guide- Safeway Ins Co Eff August 1 2025 Unmarked 060126.pdf"
F = json.loads((ROOT / "data/PERR-134856483/factors.json").read_text())
TERR = json.loads((ROOT / "data/PERR-134856483/territories.json").read_text())
COVS = ["BIPD", "UMBI", "UMPD", "CDW", "MED", "COMP", "COLL"]
report, failures = [], []


def text(pdf, first=None, last=None):
    args = ["pdftotext", "-layout"] + (["-f", str(first), "-l", str(last)] if first else []) + [str(pdf), "-"]
    return subprocess.run(args, capture_output=True, text=True, check=True).stdout


# ---------------------------------------------------------------- 1. provenance
def leaves(x, path=()):
    if isinstance(x, dict):
        for k, v in x.items():
            if not str(k).startswith("_"):
                yield from leaves(v, path + (str(k),))
    elif isinstance(x, list):
        for i, v in enumerate(x):
            yield from leaves(v, path + (i,))
    elif isinstance(x, (int, float)) and not isinstance(x, bool):
        yield path, x


def printed(v, page):
    a = abs(v)
    forms = {f"{a:.3f}", f"{a:.2f}", f"{a:.4f}", f"{a:,.0f}" if a == int(a) else None, f"{a:.0f}" if a == int(a) else None}
    forms.discard(None)
    for s in forms:
        pat = rf"(?<![\d.,]){re.escape(s)}(?![\d])"
        if v < 0:
            pat = rf"(\(\s*{re.escape(s)}\s*\)|-\s*{re.escape(s)}(?![\d]))"
        if re.search(pat, page):
            return True
    return False


def coverage_rows(table, t):
    """(label, [values]) for every row whose values run across coverages (or the model-year 3 columns)."""
    rows = t.get("rows")
    if isinstance(rows, dict):
        for k, v in rows.items():
            if isinstance(v, list):
                yield k, [x for x in v if not isinstance(x, str)]
            elif isinstance(v, dict):
                yield k, [v[c] for c in COVS]
    elif isinstance(rows, list) and table == "mileage":
        for r in rows:
            yield f"{r[0]}-{r[1]}", r[2]
    elif isinstance(rows, list):
        for r in rows:
            if r[1] is not None:
                yield str(r[0]), r[3:]
    for k, v in t.items():
        if isinstance(v, dict) and set(COVS) <= set(v):
            yield k, [v[c] for c in COVS]
    if table == "renewal":
        for k, v in t["_by_cov"].items():
            yield k, [v[c] for c in COVS]


def row_printed(vals, page):
    def one(v):
        a = abs(v)
        forms = sorted({f"{a:.3f}", f"{a:.2f}", f"{a:.1f}", f"{a:g}"}, key=len, reverse=True)
        alt = "|".join(re.escape(s) + r"0*" for s in forms)
        return rf"(?:\(\s*(?:{alt})\s*\)|-(?:{alt}))" if v < 0 else rf"(?:{alt})"
    pat = r"(?<![\d.])" + r"\s+".join(one(v) for v in vals) + r"(?![\d])"
    return re.search(pat, page) is not None


def provenance():
    pages = {p: text(MANUAL, p, p) for p in range(1, 9)}
    checked, missing = 0, []
    for table, t in F.items():
        if not isinstance(t, dict) or "_page" not in t:
            continue
        pg = "\n".join(pages[p] for p in t.get("_pages", [t["_page"]]))
        for path, v in leaves({k: val for k, val in t.items() if k not in ("mature_driver",) and not k.startswith("_")
                               and k not in ("min_age", "course_valid_years")}):
            checked += 1
            if not printed(v, pg):
                missing.append((table, path, v))
    # deliberate non-printed values: symbol 29 erratum, and the open bounds of the mileage "All Other" row
    missing = [m for m in missing if not (m[0] == "symbol_2011_newer" and m[2] == 25626.0)
               and not (m[0] == "mileage" and m[1][1] == len(F["mileage"]["rows"]) - 1 and m[1][2] in (0, 1))]
    rows_ok, rows_bad = 0, []
    for table, t in F.items():
        if not isinstance(t, dict) or "_page" not in t:
            continue
        pg = re.sub(r"[ \t]+", " ", "\n".join(pages[p] for p in t.get("_pages", [t["_page"]])))
        for label, vals in coverage_rows(table, t):
            if row_printed(vals, pg):
                rows_ok += 1
            else:
                rows_bad.append((table, label))
    report.append(f"## 1. Provenance\n\n{checked} numeric factors checked against the text of the manual page each table "
                  f"cites (pdftotext of `{MANUAL.name}`). Not found: {len(missing)}.\n")
    report.append(f"- Row check: {rows_ok} table rows found on their page as the same values in the same order "
                  f"(BI/PD, UMBI, UMPD, CDW, MED, COMP, COLL); rows not found: {len(rows_bad)}.")
    report.extend(f"- ROW NOT FOUND {r}" for r in rows_bad)
    if rows_bad:
        failures.append(f"provenance: {len(rows_bad)} rows not printed in order")
    report.extend(f"- NOT FOUND {m}" for m in missing)
    if missing:
        failures.append(f"provenance: {len(missing)} factors not on their page")
    g = F["model_year"]["_subsequent_growth"]
    ok = "1.36%" in pages[3] + pages[4] and "1.90%" in pages[3] + pages[4] and [round(x, 4) for x in g] == [0.0136, 0.019, 0.019]
    report.append(f"- Model-year 'Subsequent years = X 1.36% / 1.90% / 1.90%' printed and encoded: {'yes' if ok else 'NO'}\n")
    if not ok:
        failures.append("model year growth")


# ---------------------------------------------------------------- 2. rule text
RULES = [
    ("Surcharge points: minor 1/1, PD accident 3/3, BI accident 4/4, major 6/7", "manual",
     r"Minor Violation\s+1\s+1.*Chargeable Accident \(PD\)\s+3\s+3.*Chargeable Accident \(BI\)\s+4\s+4.*Major Violation\s+6\s+7"),
    ("Experience period 3 years (accidents, minor), 10 years (major)", "guide",
     r"experience period for accidents and minor convictions is the 3-year.*Major Convictions shall be the 10-year"),
    ("PD/collision accident chargeable only above $1,000 paid", "guide", r"payments in aggregate of greater than\s+\$1000"),
    ("Chargeable = at least 51% at fault (AtFault=False not charged)", "guide", r"at least 51% of the legal cause"),
    ("Good Driver: licensed 3 years", "guide", r"continuously licensed to drive a motor vehicle for the preceding\s+three years"),
    ("Good Driver: no more than one DMV point in 3 years", "guide", r"More than one DMV violation point count"),
    ("Good Driver: no at-fault BI accident", "guide", r"An at fault accident which resulted in bodily injury or death"),
    ("Good Driver: no more than one PD accident (one point)", "guide", r"More than one at fault accident involving property damage"),
    ("Good Driver: no two-point conviction", "guide", r"A two-point DMV violation conviction"),
    ("Good Driver: 10-year bar VC 23140/23152/23153/2800.2, PC 191.5", "guide", r"previous ten years.*23140, 23152, 23153, or 2800.2.*191.5"),
    ("Good Driver discount for excess vehicles if all assigned drivers qualify", "guide",
     r"Good Driver discount will be applied to the extra vehicle\(s\) if all assigned drivers"),
    ("Excess vehicles: lowest record/experience/marital/training/academic factors", "guide",
     r"remaining vehicle\(s\) will receive the lowest factors"),
    ("Mature driver: 55+, DMV course, no incidents since, 3 years", "guide",
     r"drivers\s+age 55 and over.*no at fault accidents or traffic convictions since completing the course.*up to\s+3 years"),
    ("Mature driver factors BI/PD .975, CDW .950, COMP .975", "manual", r"DISCOUNT\s+0\.975\s+1\.000\s+1\.000\s+0\.950\s+1\.000\s+0\.975\s+1\.000"),
    ("Good student: 3.0 GPA, <8 years, named insured or single relatives", "guide",
     r"named insured and to single resident relatives.*less than 8 years of driving experience.*\(3\.0\)"),
    ("Renewal: 7.5% after first year continuously insured", "guide", r"Renewal discount \(7\.5% discount after 1st year\)"),
    ("CDW only with collision", "guide", r"Collision Deductible Waiver \(CDW\) will be written only with Collision"),
    ("UMPD only on vehicles without collision", "guide", r"Uninsured Motorist Property Damage \(UMPD\) will be written on vehicles without Collision"),
    ("Rule 7: CDW or UMPD on all vehicles (applied, as the live site does)", "guide", r"If any one vehicle has CDW or UMPD, all other vehicles must"),
    ("Rental only with collision", "guide", r"Rental Car coverage will not be written without Collision"),
    ("Liability mandatory", "guide", r"All policies must have Liability"),
    ("Offered liability limits start at 30/60/15", "guide", r"Liability is available in the following combinations: \$30/60/15,000"),
    ("Policy fees: new 40/32 (6 mo), 65/52 (annual); renewal 25/20, 50/40", "guide",
     r"new business on a semi-annual term is \$40; the policy fee is \$32.*renewal business on a semi-annual term is \$25; "
     r"the fee is \$20.*annual policy, the policy fee is \$52 for a Good Driver policy and \$65.*annual term is \$50; the fee is \$40"),
    ("Annual premium = 2.0 x 6-month vehicle total incl. expense, rounded", "manual", r"x 2\.0 Multiplier for Annual Premium"),
    ("CDW base rounded to thousandths; others to whole", "manual", r"TOTAL BASE RATE.*Round to the whole \(CDW to thousandths\)"),
    ("Rounding points: penny after raw, vehicle, surcharge, driver factors; whole after good driver", "manual",
     r"RAW PREMIUM .*Round to the penny.*VEHICLE FACTOR .*Round to the penny.*ADJ RAW PREMIUM .*Round to the penny.*"
     r"\(DF1\*DF2\) .*Round to the penny.*PREMIUM .*Round to the whole"),
    ("Unacceptable drivers: major in 3 yrs, >2 PD or >1 BI accident, >4 points", "guide",
     r"major conviction in the last 3 years.*more than two chargeable property damage only\s+accidents, or more than one "
     r"chargeable bodily injury accident.*more than 4 driver safety points"),
    ("Unacceptable vehicles: >$80,000, business use, modified (GD exempt except business)", "guide",
     r"exceeding \$80,000\.\*.*commercial or business purposes\.\*\*.*modified, specially built, or customized vehicles\.\*"),
    ("Vehicles >15 model years: physical damage only if $2,500+ or Good Driver", "guide",
     r"over 15 model years old are acceptable for Liability.*\$2500 or more or to any vehicle driven by a Good Driver"),
    ("No VIN symbol: cost/market table (or prior year's symbol + 1)", "guide", r"higher\s+symbol of: the cost or market value"),
]
# Text deleted between the marked and unmarked guide; the engine must not rely on it.
DELETED = [("Modified vehicles cannot be rated with ISO symbols (deleted in the in-force guide)", r"cannot be rated with ISO symbols")]


def rule_text():
    docs = {"manual": re.sub(r"\s+", " ", text(MANUAL, 1, 8) + text(MANUAL, 120, 125)),
            "guide": re.sub(r"\s+", " ", text(GUIDE))}
    report.append("## 2. Rule text\n\n| Rule | Source | Found |\n| --- | --- | --- |")
    for rule, doc, pat in RULES:
        ok = re.search(re.sub(r"\\s\+|\s+", r"\\s*", pat), docs[doc], re.S | re.I) is not None
        report.append(f"| {rule} | {'Rating Manual 07/01/26' if doc == 'manual' else 'UW Guide (PERR-134905770)'} | {'yes' if ok else 'NO'} |")
        if not ok:
            failures.append(f"rule text not found: {rule}")
    for rule, pat in DELETED:
        gone = re.search(re.sub(r"\s+", r"\\s*", pat), docs["guide"], re.I) is None
        engine_src = (ROOT / "engine/rating.py").read_text()
        ok = gone and "ISO symbols" not in engine_src.replace("ISO symbol factors", "")
        report.append(f"| {rule} | UW Guide (PERR-134905770) | {'absent, engine does not use it' if ok else 'PROBLEM'} |")
        if not ok:
            failures.append(f"deleted rule still relied on: {rule}")
    report.append("")


# ---------------------------------------------------------------- 3. independent recompute
def R(x, q):
    return x.quantize(Decimal(q), ROUND_HALF_UP)


def d(x):
    return Decimal(str(x))


def col(table, row, c):
    t = F[table]
    off = 1 if table == "car_type" else 0
    return d(t["rows"][row][t["_cols"].index(c) + off])


def worksheet(veh, idx, nveh, cov, drv, sym, group, renewal_key):
    """Manual p.123 worksheet written out independently. drv: hand-classified driver dict."""
    z = TERR[veh["Garaged"]["ZIP"]]["bands"]
    out = {}
    year = int(veh["Year"])
    for c in COVS:
        ch = cov.get(c)
        if not ch:
            out[c] = Decimal(0)
            continue
        fr = d(F["frequency_bands"]["rows"][str(z[c]["freq"])][COVS.index(c)])
        sv = d(F["severity_bands"]["rows"][str(z[c]["sev"])][COVS.index(c)])
        base = d(F["base_rates"][c]) * fr * sv
        base = R(base, "0.001") if c == "CDW" else R(base, "1")
        m = d(F["multi_car"]["discount" if nveh > 1 else "no_discount"][c])
        if c in ("COMP", "COLL"):
            m *= d(sym[c])
        limtab = {"BIPD": "bipd_limits", "UMBI": "umbi_limits", "UMPD": "umpd_limits", "MED": "med_limits"}
        if c in limtab:
            m *= d(F[limtab[c]][ch])
        if c == "CDW":
            m *= d(F["cdw_by_coll_deductible"][cov["COLL"]])
        m *= d(F["mature_driver"]["discount" if drv["mature"] else "no_discount"][c])
        if c in ("BIPD", "COMP", "COLL"):
            my = F["model_year"]
            i = my["_cols"].index(c)
            if str(year) in my["rows"]:
                m *= d(my["rows"][str(year)][i])
            elif year > 2029:
                m *= R(d(my["rows"]["2029"][i]) * (1 + d(my["_subsequent_growth"][i])) ** (year - 2029), "0.001")
            else:
                m *= d(my["rows"]["1983 & PRIOR"][i])
        # The worksheet says penny; one live point (walk 11) needs thousandths and one walk point (walk 05) rules out finer.
        raw = R(base * m, "0.001")
        vf = 1 + d(F["passive_restraint"]["rows"]["DUAL AIR BAGS"][c]) + d(F["anti_lock"]["rows"]["ALL WHEELS"][c])
        vf += col("car_type", str(group), c) + (d(F["anti_theft"]["NO DEVICE"]) if c == "COMP" else 0)
        x = R(raw * vf, "0.01")
        if c in ("COMP", "COLL"):
            x = R(x * d(F["deductible"][ch]), "0.01")
        sur = "salvaged vehicles" if veh.get("Salvaged") else "no surcharge"
        x = R(x * d(F["vehicle_surcharge"]["rows"][sur][c]), "0.01")
        df1 = 1 + col("driving_experience", drv["band"], c) + col("marital", drv["marital"], c) \
            + col("points", drv["points"], c) + col("academic", drv["academic"], c)
        mi = next(r for r in F["mileage"]["rows"] if r[0] <= int(veh["Mileage"]) <= r[1])
        use = {"commute": "commute", "pleasure": "pleasure", "business": "business"}[veh["Use"]]
        df2 = 1 + d(mi[2][COVS.index(c)]) + col("usage", use, c)
        x = R(x * df1 * df2, "0.01")
        x = R(x * d(F["renewal"]["_by_cov"][renewal_key][c]) * d(F["good_driver"]["yes" if drv["gd"] else "no"][c]), "1")
        out[c] = x
    gd = "gd" if drv["gd"] else "ngd"
    out["BIPD"] += d(F["expense_additive"][gd]["first" if idx == 0 else "additional"])
    return out


RISK = json.loads((ROOT / "examples/walk_09_profile.json").read_text())
SEL = json.loads((ROOT / "examples/walk_09_selections.json").read_text())
OBS = json.loads((ROOT / "data/vehicle_symbols_observed.json").read_text())["vehicles"]
CLEAN_F = {"band": "14<24", "marital": "MARRIED 14<24", "points": "0", "academic": "OTHER", "gd": True, "mature": False}
CLEAN_M = {"band": "14<24", "marital": "MARRIED 14<24", "points": "0", "academic": "OTHER", "gd": True, "mature": False}
EXCESS = {"band": "Excess", "marital": "NO DRIVER", "points": "0", "academic": "Excess Vehicle", "mature": False}


def scen(name, why, drivers, mutate=None, sel=None, term=6, renewal=0, groups=(18, 1), syms=None):
    r = copy.deepcopy(RISK)
    if mutate:
        mutate(r)
    return {"name": name, "why": why, "risk": r, "sel": {**SEL, **(sel or {})}, "drivers": drivers, "term": term,
            "renewal": renewal, "groups": groups, "syms": syms}


def viol(i, *items):
    return lambda r: r["Auto"]["Drivers"][i].update(Violations=list(items))


def loss(i, *items):
    return lambda r: r["Auto"]["Drivers"][i].update(Losses=list(items))


def chain(*fs):
    def f(r):
        for g in fs:
            g(r)
    return f


SCENARIOS = [
    scen("baseline walk 09", "anchor", [CLEAN_F, CLEAN_M]),
    scen("one speeding ticket", "minor = 1 surcharge point; 1 DMV point keeps Good Driver",
         [{**CLEAN_F, "points": "1"}, CLEAN_M], viol(0, {"Type": "speeding", "Date": "2025-03-01"})),
    scen("two speeding tickets", "1+1 = 2 points; 2 DMV points loses Good Driver",
         [{**CLEAN_F, "points": "2", "gd": False}, CLEAN_M],
         viol(0, {"Type": "speeding", "Date": "2025-03-01"}, {"Type": "speeding", "Date": "2026-01-01"})),
    scen("PD accident $4,000", "manual p.8: 3 points; one PD accident (1 DMV point) keeps Good Driver",
         [{**CLEAN_F, "points": "3"}, CLEAN_M], loss(0, {"Type": "accident", "Date": "2025-06-01", "Amount": 4000})),
    scen("BI accident", "4 points; BI accident loses Good Driver",
         [{**CLEAN_F, "points": "4", "gd": False}, CLEAN_M], loss(0, {"Type": "bodily injury accident", "Date": "2025-06-01"})),
    scen("DUI 2019", "major, 10-year period: 6 points; loses Good Driver",
         [{**CLEAN_F, "points": "6", "gd": False}, CLEAN_M], viol(0, {"Type": "DUI", "Date": "2019-05-01"})),
    scen("two majors", "6 + 7 = 13 points", [{**CLEAN_F, "points": "13", "gd": False}, CLEAN_M],
         viol(0, {"Type": "DUI", "Date": "2019-05-01"}, {"Type": "reckless driving", "Date": "2021-05-01"})),
    scen("mature driver", "age 66, course 2025-01-10: BI/PD .975, COMP .975",
         [{**CLEAN_F, "mature": True}, CLEAN_M],
         lambda r: r["Auto"]["Drivers"][0].update(DOB="1960-01-01", DefensiveCourse="Yes", DefensiveCourseDate="2025-01-10")),
    scen("excess vehicle", "one driver, two vehicles: Excess rows, GD because the assigned driver is GD",
         [CLEAN_F, {**EXCESS, "gd": True}], lambda r: r["Auto"].update(Drivers=r["Auto"]["Drivers"][:1])),
    scen("renewal 2 years", "renewal factor 0.925", [CLEAN_F, CLEAN_M], renewal=2),
    scen("annual term", "x2.0 per line after expense additive", [CLEAN_F, CLEAN_M], term=12),
    scen("CDW on both vehicles", "CDW factor by collision deductible, base to thousandths", [CLEAN_F, CLEAN_M],
         sel={"collision deductible waiver": "YES", "vehicle 2's collision deductible waiver": "YES"}),
    scen("UMPD on vehicle 2 without collision", "UMPD $3,500", [CLEAN_F, CLEAN_M],
         sel={"vehicle 2's collision deductible": "NONE", "vehicle 2's uninsured motorist property damage": "YES"}),
    scen("business use vehicle 1", "usage 'business' row", [CLEAN_F, CLEAN_M],
         lambda r: r["Auto"]["Vehicles"][0].update(Use="business")),
    scen("salvaged vehicle 2", "vehicle surcharge row 'salvaged vehicles'", [CLEAN_F, CLEAN_M],
         lambda r: r["Auto"]["Vehicles"][1].update(Salvaged=True)),
    scen("2005 Accord ISO 11", "1990-2010 symbol table, symbol 11 (6.569 / 2.482)", [CLEAN_F, CLEAN_M],
         lambda r: r["Auto"]["Vehicles"][1].update(Year=2005, Make="Honda", Model="Accord", Trim="LX", ISOSymbol=11),
         groups=(18, 8), syms={1: {"COMP": 6.569, "COLL": 2.482}}),
    scen("2031 model year ISO 30", "2029 factor x (1+g)^2, rounded to 3 places", [CLEAN_F, CLEAN_M],
         lambda r: r["Auto"]["Vehicles"][1].update(Year=2031, ISOSymbol=30), syms={1: "iso30"}),
]


def iso_row(year, n):
    name = "symbol_1989_older" if year <= 1989 else "symbol_1990_2010" if year <= 2010 else "symbol_2011_newer"
    for r in F[name]["rows"]:
        lo, _, hi = str(r[0]).partition("-")
        if int(lo) <= n <= int(hi or lo):
            return {"COMP": r[3], "COLL": r[4]}


def selections(sel, n):
    def opt(v):
        if v in ("NONE", "NO", None):
            return None
        if v == "YES":
            return "YES"
        nums = [int(re.sub(r"\D", "", p)) for p in v.split("/")]
        return "/".join(str(x // 1000) for x in nums) if "/" in v else str(nums[0])
    out = []
    for i in range(n):
        p = "" if i == 0 else f"vehicle {i + 1}'s "
        c = {"BIPD": opt(sel["bodily injury / property damage"]), "UMBI": opt(sel.get("uninsured motorist bodily injury")),
             "MED": opt(sel.get("medical payments")), "COMP": opt(sel.get(p + "comprehensive deductible")),
             "COLL": opt(sel.get(p + "collision deductible"))}
        c["CDW"] = "YES" if sel.get(p + "collision deductible waiver") == "YES" and c["COLL"] else None
        c["UMPD"] = "3500" if sel.get(p + "uninsured motorist property damage") == "YES" and not c["COLL"] else None
        out.append(c)
    if any(c["CDW"] or c["UMPD"] for c in out):  # rule 7: every vehicle gets CDW (with collision) or UMPD (without)
        for c in out:
            if not (c["CDW"] or c["UMPD"]):
                c["CDW" if c["COLL"] else "UMPD"] = "YES" if c["COLL"] else "3500"
    return out


def recompute():
    report.append("## 3. Independent recompute\n\nSecond implementation of the p.123 worksheet in this file (no engine rating "
                  "code); driver classes typed in by hand from the rules above. Driver-to-vehicle assignment is taken from "
                  "the engine (proven separately on 419/419 walk points).\n")
    report.append("| Scenario | Rule exercised | Engine total | Independent total | Lines equal |\n| --- | --- | --- | --- | --- |")
    for s in SCENARIOS:
        q = quote(s["risk"], s["sel"], term_months=s["term"], renewal_years=s["renewal"])
        vehs = s["risk"]["Auto"]["Vehicles"]
        names = [f"{d['First']} {d['Last']} ({d['Relation']})" for d in s["risk"]["Auto"]["Drivers"]]
        cls = dict(zip(names, s["drivers"]))
        cls["Excess vehicle (no assigned driver)"] = s["drivers"][-1]
        covs = selections(s["sel"], len(vehs))
        ren = "0" if s["renewal"] == 0 else "1" if s["renewal"] == 1 else "2+"
        lines = {}
        for i, v in enumerate(vehs):
            key = f"{v['Year']}|{v['Make'].upper()}|{v['Model'].upper()}"
            sym = (s["syms"] or {}).get(i)
            if sym == "iso30":
                sym = iso_row(int(v["Year"]), 30)
            sym = sym or OBS[key]
            drv = cls[q["driver_assignment"][f"vehicle {i + 1}"]]
            ws = worksheet(v, i, len(vehs), covs[i], drv, sym, s["groups"][i], ren)
            for c, val in ws.items():
                lines[(i, c)] = val
        mult = 2 if s["term"] == 12 else 1
        indep = {"Bodily Injury and Property Damage": sum(lines[(i, "BIPD")] for i in range(len(vehs))),
                 "Uninsured Motorist Bodily Injury": sum(lines[(i, "UMBI")] for i in range(len(vehs))),
                 "Medical Payments": sum(lines[(i, "MED")] for i in range(len(vehs)))}
        names_ = {"COMP": "Comprehensive Coverage", "COLL": "Collision Coverage", "UMPD": "Uninsured Motorist Property Damage",
                  "CDW": "Collision Deductable Waiver (CDW)"}
        for i in range(len(vehs)):
            for c, n in names_.items():
                indep[n + ("" if i == 0 else f" (vehicle {i + 1})")] = lines[(i, c)]
        indep = {k: R(v * mult, "1") for k, v in indep.items()}
        eng = {k: Decimal(v) for k, v in q["lines"].items() if not k.startswith("Rental")}
        same = all(eng[k] == indep[k] for k in indep)
        diffs = {k: (str(eng[k]), str(indep[k])) for k in indep if eng[k] != indep[k]}
        report.append(f"| {s['name']} | {s['why']} | {q['total_premium']} | {sum(indep.values()):.2f} | "
                      f"{'yes' if same else 'NO ' + json.dumps(diffs)} |")
        if not same:
            failures.append(f"recompute mismatch: {s['name']} {diffs}")
    report.append("")


def negative_controls():
    """Each check must fail when fed a deliberate error."""
    global F, report, failures
    keep_f, keep_r, keep_fail = F, report, failures
    controls = []

    def trial(name, prep, run):
        global F, report, failures
        F, report, failures = copy.deepcopy(keep_f), [], []
        undo = prep()
        run()
        caught = bool(failures)
        if undo:
            undo()
        controls.append((name, caught))

    def wrong_class(i, k, v):
        def prep():
            old = SCENARIOS[i]["drivers"][0][k]
            SCENARIOS[i]["drivers"][0] = {**SCENARIOS[i]["drivers"][0], k: v}
            return lambda: SCENARIOS[i]["drivers"].__setitem__(0, {**SCENARIOS[i]["drivers"][0], k: old})
        return prep

    trial("factor 0.245 -> 0.300 (points row 1, BI/PD)", lambda: F["points"]["rows"]["1"].__setitem__(0, 0.3), provenance)
    trial("base rate COLL 25.11 -> 25.12", lambda: F["base_rates"].__setitem__("COLL", 25.12), provenance)
    trial("ticket rated as 2 points instead of 1", wrong_class(1, "points", "2"), recompute)
    trial("two tickets kept as Good Driver", wrong_class(2, "gd", True), recompute)
    trial("mature discount omitted", wrong_class(7, "mature", False), recompute)
    F, report, failures = keep_f, keep_r, keep_fail
    report.append("## 4. Negative controls\n\nDeliberate errors fed to the checks above; each must be caught.\n")
    report.append("| Deliberate error | Caught |\n| --- | --- |")
    report.extend(f"| {n} | {'yes' if c else 'NO'} |" for n, c in controls)
    report.append("")
    failures.extend(f"negative control not caught: {n}" for n, c in controls if not c)


if __name__ == "__main__":
    provenance()
    rule_text()
    recompute()
    negative_controls()
    status = "ALL CHECKS PASS" if not failures else f"{len(failures)} FAILURES"
    head = [f"# Phase 2 proof\n\nGenerated by `analysis/prove_phase2.py`. Result: **{status}**\n"]
    head += [f"- {f}" for f in failures]
    (ROOT / "analysis/phase2_proof.md").write_text("\n".join(head + [""] + report) + "\n")
    print(status)
    for f in failures:
        print(" -", f)
    sys.exit(1 if failures else 0)
