"""Contract checks for the quote output: walk 09 anchor, filing resolution, refusals, disclosures."""
import copy
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from engine.rating import quote, resolve_rate_set  # noqa: E402

RISK = json.loads((ROOT / "examples/walk_09_profile.json").read_text())
SEL = json.loads((ROOT / "examples/walk_09_selections.json").read_text())


def refused(risk, sel, **kw):
    try:
        quote(risk, sel, **kw)
    except ValueError:
        return True
    return False


def test_walk09_anchor():
    q = quote(RISK, SEL)
    assert q["total"] == "1866.76" and q["total_premium"] == "1833.00" and q["total_fees"] == "33.76"
    assert q["lines"]["Bodily Injury and Property Damage"] == "1372.00"
    assert q["lines"]["Collision Coverage"] == "250.00"
    assert q["lines"]["Collision Coverage (vehicle 2)"] == "107.00"
    assert sorted(n.split()[0] for n in q["driver_assignment"].values()) == ["Florian", "Marcus"]
    assert q["requested_vs_priced"] == [{"status": "all coverages priced exactly as requested"}]
    assert all(s["source"] for s in q["trace"])
    assert q["engine"]["version"]


def test_filing_resolution():
    rs = resolve_rate_set(date(2026, 10, 15))
    assert rs["rate_filing"] == "PERR-134856483" and rs["class_plan"] == "PERR-134905770"
    for f in ("PERR-134207626", "PERR-134228158", "PERR-134855530", "PERR-134824969", "PERR-134193184", "PERR-134796404"):
        assert f in rs["excluded_filings"], f
    for d in (date(2026, 6, 30), date(2024, 1, 1)):
        try:
            resolve_rate_set(d)
            raise AssertionError(f"{d} should be refused")
        except ValueError:
            pass


def test_refusals():
    s = dict(SEL); s["bodily injury / property damage"] = "NONE"
    assert refused(RISK, s)
    s = dict(SEL); s["bodily injury / property damage"] = "$250,000/$500,000/$100,000"
    assert refused(RISK, s)
    s = dict(SEL); s["collision deductible"] = "$750 Deductible"
    assert refused(RISK, s)
    s = dict(SEL); s["rental"] = "$60/30 DAYS"
    assert refused(RISK, s)
    r = copy.deepcopy(RISK); r["Auto"]["Vehicles"][0]["Garaged"]["ZIP"] = "10001"
    assert refused(r, SEL)
    assert refused(RISK, SEL, min_confidence="high")
    assert not refused(RISK, SEL, min_confidence="medium")


def test_coverage_dependencies_disclosed():
    s = dict(SEL); s["comprehensive deductible"] = "NONE"
    q = quote(RISK, s)
    assert q["lines"]["Collision Coverage"] == "0.00"
    assert any(c.get("coverage") == "COLL" and c["status"] == "adjusted" for c in q["requested_vs_priced"])


def test_assignment_rule():
    from engine.rating import assignment_order
    # walk 01, comprehensive $100 on vehicle 1: greedy would put Esme on vehicle 1; the site rates
    # drivers on the top vehicle (vehicle 3) and puts Hiroshi there.
    M = [[389, 391, 381], [351, 356, 355], [422, 427, 424]]
    assert assignment_order(M) == ([2, 0, 1], [1, 2, 0])
    # ties on the top vehicle break on the next vehicle (walk 01, med pay $500)
    M = [[492, 496, 492], [365, 369, 368], [437, 441, 438]]
    assert assignment_order(M) == ([0, 2, 1], [1, 2, 0])


def test_gpa():
    r = copy.deepcopy(RISK); r["Auto"]["Drivers"][0]["YearsLicensed"] = 5
    q = quote(r, SEL)
    assert any("GPA" in m["input"] for m in q["missing_inputs_that_could_change_price"])
    r["Auto"]["Drivers"][0]["GPA"] = 3.5
    q2 = quote(r, SEL)
    assert not any("GPA" in m["input"] for m in q2["missing_inputs_that_could_change_price"])
    assert any(s["step"].startswith("GPA 3.5") and s["value"] == "G.S. (3<8)" for s in q2["trace"])
    assert q2["total"] != q["total"]


def total(q):
    return float(q["total"])


def with_driver(i=0, **kw):
    r = copy.deepcopy(RISK)
    r["Auto"]["Drivers"][i].update(kw)
    return r


def test_violations_points_and_good_driver():
    base = quote(RISK, SEL)
    tkt = quote(with_driver(Violations=[{"Type": "speeding", "Date": "2025-03-01"}]), SEL)
    assert any(s["coverage"] == "POINTS" and "minor" in s["step"] for s in tkt["trace"])
    assert total(tkt) > total(base)
    assert any(s["step"] == "qualifies" for s in tkt["trace"] if s["coverage"] == "GOOD DRIVER")  # 1 DMV point still GD
    two = quote(with_driver(Violations=[{"Type": "speeding", "Date": "2025-03-01"}, {"Type": "speeding", "Date": "2026-01-01"}]), SEL)
    assert any(s["step"].startswith("does not qualify") for s in two["trace"] if s["coverage"] == "GOOD DRIVER")
    assert total(two) > total(tkt)
    old = quote(with_driver(Violations=[{"Type": "speeding", "Date": "2021-01-01"}]), SEL)
    assert old["total"] == base["total"]  # outside the 3-year experience period
    dui = quote(with_driver(Violations=[{"Type": "DUI", "Date": "2019-05-01"}]), SEL)
    assert any("DUI" in s["step"] for s in dui["trace"] if s["coverage"] == "GOOD DRIVER")
    pd = quote(with_driver(Losses=[{"Type": "accident", "Date": "2025-06-01", "Amount": 4000}]), SEL)
    assert any("PD accident counted at 3" in a["why"] for a in pd["assumptions"])
    small = quote(with_driver(Losses=[{"Type": "accident", "Date": "2025-06-01", "Amount": 800}]), SEL)
    assert small["total"] == base["total"]
    override = quote(with_driver(Points=5, Losses=[{"Type": "accident", "Date": "2025-06-01", "Amount": 4000}]), SEL)
    assert any(s["step"] == "caller-supplied surcharge points" for s in override["trace"])
    assert override["confidence"]["driver points"]["level"] == "medium"


def test_ten_year_bar_and_eligibility():
    q = quote(with_driver(Violations=[{"Type": "evading a police officer", "Date": "2018-05-01"}]), SEL)
    assert any("evading" in s["step"] for s in q["trace"] if s["coverage"] == "GOOD DRIVER")
    assert not any("unacceptable" in e for e in q["eligibility"])  # major is outside the 3-year window
    q = quote(with_driver(Violations=[{"Type": "reckless driving", "Date": "2025-05-01"}]), SEL)
    assert any("major conviction in the last 3 years" in e for e in q["eligibility"])
    r = copy.deepcopy(RISK); r["Auto"]["Vehicles"][0]["Cost"] = 95000
    assert not any("unacceptable" in e for e in quote(r, SEL)["eligibility"])  # waived: driven by a Good Driver
    two = [{"Type": "speeding", "Date": "2025-03-01"}, {"Type": "speeding", "Date": "2026-01-01"}]
    for d in r["Auto"]["Drivers"]:
        d["Violations"] = two
    assert any("exceeds $80,000" in e for e in quote(r, SEL)["eligibility"])


def test_good_student_only_named_insured_or_single():
    r = with_driver(1, YearsLicensed=5, GPA=3.8)  # married spouse
    q = quote(r, SEL)
    assert any(a["field"].endswith("good_student") and a["assumed"] is False for a in q["assumptions"])


def test_excess_rows_are_lowest():
    from engine.rating import Tables
    T = Tables("PERR-134856483")
    covs = T.f["marital"]["_cols"]
    not_lowest = set()
    for table, excess in (("driving_experience", "Excess"), ("marital", "NO DRIVER"),
                          ("academic", "Excess Vehicle"), ("points", "0")):
        rows = T.f[table]["rows"]
        for c in range(7):
            if rows[excess][c] > min(v[c] for v in rows.values()):
                not_lowest.add((table, covs[c]))
    # Manual's explicit Excess experience row is above the 54+ row for these; guide p.12 says "lowest factors".
    assert not_lowest == {("driving_experience", "UMBI"), ("driving_experience", "UMPD"), ("driving_experience", "COMP")}


def test_mature_driver():
    r = with_driver(DOB="1960-01-01", DefensiveCourse="Yes", DefensiveCourseDate="2025-01-10")
    q = quote(r, SEL)
    assert any(s["coverage"] == "MATURE DRIVER" for s in q["trace"])
    assert any(s["step"] == "mature driver" for s in q["trace"] if s["coverage"] == "BIPD")
    young = quote(with_driver(DefensiveCourse="Yes", DefensiveCourseDate="2025-01-10"), SEL)
    assert any(a["field"].endswith("mature_driver") and "under 55" in a["why"] for a in young["assumptions"])
    nodate = quote(with_driver(DOB="1960-01-01", DefensiveCourse="Yes"), SEL)
    assert any("course completion date" in m["input"] for m in nodate["missing_inputs_that_could_change_price"])


def test_excess_vehicle():
    r = copy.deepcopy(RISK)
    r["Auto"]["Drivers"] = r["Auto"]["Drivers"][:1]
    q = quote(r, SEL)
    assert "Excess vehicle (no assigned driver)" in q["driver_assignment"].values()
    assert any(s["step"] == "excess vehicles" for s in q["trace"])
    assert any(s["step"] == "experience Excess" for s in q["trace"])


def test_renewal_and_annual_term():
    base = quote(RISK, SEL)
    ren = quote(RISK, SEL, renewal_years=2)
    assert float(ren["total_premium"]) < float(base["total_premium"])
    assert ren["total_fees"] == "21.76"  # renewal 6-month fee $20 (all GD) + 2 x $0.88
    annual = quote(RISK, SEL, term_months=12)
    assert annual["total_premium"] == f"{2 * float(base['total_premium']):.2f}"
    assert annual["total_fees"] == "53.76"  # new-business annual fee $52 (all GD) + 2 x $0.88
    assert annual["confidence"]["fees"]["level"] == "medium"
    assert any("term_months=12" in b for b in annual["confidence"]["fees"]["because"])
    assert refused(RISK, SEL, term_months=3)


def test_cdw_and_umpd_rules():
    s = dict(SEL); s["collision deductible waiver"] = "YES"
    q = quote(RISK, s)
    assert float(q["lines"]["Collision Deductable Waiver (CDW)"]) > 0
    assert q["confidence"]["CDW"]["because"][0].startswith("filed worksheet (manual p.123)")
    # walk 09 drivers have no MVR, so CDW stays medium for that reason (not the worksheet)
    assert q["confidence"]["CDW"]["level"] == "medium"
    assert any("no MVR" in b for b in q["confidence"]["CDW"]["because"])
    assert any(c["vehicle"] == 2 and c["coverage"] in ("CDW", "UMPD") and c["status"] == "added"
               for c in q["requested_vs_priced"] if isinstance(c, dict))  # rule 7, as the live site applies it
    assert float(q["lines"]["Collision Deductable Waiver (CDW) (vehicle 2)"]) > 0 or \
        float(q["lines"]["Uninsured Motorist Property Damage (vehicle 2)"]) > 0
    s = dict(SEL); s["uninsured motorist property damage"] = "YES"
    q = quote(RISK, s)
    assert any(c.get("coverage") == "UMPD" and c["status"] == "adjusted" for c in q["requested_vs_priced"])
    s = dict(SEL); s["vehicle 2's collision deductible"] = "NONE"; s["vehicle 2's uninsured motorist property damage"] = "YES"
    q = quote(RISK, s)
    assert float(q["lines"]["Uninsured Motorist Property Damage (vehicle 2)"]) > 0
    s = dict(SEL); s["collision deductible"] = "NONE"; s["collision deductible waiver"] = "YES"
    q = quote(RISK, s)
    assert any(c.get("coverage") == "CDW" and c["status"] == "adjusted" for c in q["requested_vs_priced"])


def test_business_use_and_surcharge():
    base = quote(RISK, SEL)
    r = copy.deepcopy(RISK); r["Auto"]["Vehicles"][0]["Use"] = "business"
    q = quote(r, SEL)
    assert total(q) > total(base) and any("underwriting review" in w for w in q["warnings"])
    r = copy.deepcopy(RISK); r["Auto"]["Vehicles"][0]["Salvaged"] = True
    assert total(quote(r, SEL)) > total(base)
    r = copy.deepcopy(RISK); r["Auto"]["Vehicles"][0]["Use"] = "racing"
    assert refused(r, SEL)


def test_expired_limits_refused():
    s = dict(SEL); s["bodily injury / property damage"] = "$15,000/$30,000/$5,000"
    assert refused(RISK, s)


def test_symbols_all_model_years():
    r = copy.deepcopy(RISK)
    v = r["Auto"]["Vehicles"][1]
    v.update(Year=2005, Make="Honda", Model="Accord", Trim="LX", Cost=16500)
    q = quote(r, SEL)
    assert any("symbol_1990_2010" in (s["source"] or "") for s in q["trace"])
    v.update(ISOSymbol=11)
    q = quote(r, SEL)
    assert any(s["step"] == "symbol 11" and s["value"] == "2.482" for s in q["trace"] if s["coverage"] == "COLL")
    v.pop("ISOSymbol"); v.update(Year=1987, Cost=4000)
    q = quote(r, SEL)
    assert any("symbol_1989_older" in (s["source"] or "") for s in q["trace"])
    assert any(s["step"] == "model year 1983 & prior" or s["step"] == "model year 1987" for s in q["trace"])
    v.update(Year=2031, Cost=30000)
    q = quote(r, SEL)
    assert any(a["field"] == "vehicle 2.model_year_factor" for a in q["assumptions"])


def test_factors_match_hand_transcription():
    hand = json.loads((ROOT / "tests/factors_hand_transcribed.json").read_text())
    pdf = json.loads((ROOT / "data/PERR-134856483/factors.json").read_text())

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

    a, b = dict(leaves(hand)), dict(leaves(pdf))
    common = set(a) & set(b)
    assert len(common) > 500, len(common)
    diffs = {k: (a[k], b[k]) for k in common if abs(a[k] - b[k]) > 1e-9}
    assert not diffs, sorted(diffs.items())[:10]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print(name, "PASS")
