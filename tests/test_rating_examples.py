"""Filed Rating Examples (PERR-134856483, 'Rating Examples 2026 revised 061026').

Two checks per example:
  * every factor printed in the example is the factor our tables return for the example's inputs;
  * the example's own factors, run through the engine's worksheet rounding, give its premiums.
Known conflicts with the manual are asserted explicitly so a table change cannot hide them.
"""
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from engine.rating import D, Tables, r0, r2, surcharge_points  # noqa: E402

T = Tables("PERR-134856483")
COV = {"BI/PD": "BIPD", "MP": "MED", "UMBI": "UMBI", "UMPD": "UMPD", "CDW": "CDW", "CP": "COMP", "CL": "COLL"}

# Example -> coverage -> printed worksheet column:
# rate, freq, sev, base, multicar, symbol, limit, mature, model year, deductible, raw1,
# passive, antilock, antitheft, cartype, (vf), surcharge, raw2, exp, marital, points, academic, (df1),
# mileage, usage, (df2), raw3, renewal, good driver, final
EX = {
    "1": {"zip": "90036", "year": 2001, "car": ("FORD", "ESCORT", "LX"), "multicar": "no_discount", "band": "2<3", "marital": "SINGLE 2<3",
          "points": "1", "academic": "NOT G.S. (0<3)", "usage": "commute", "gd": "no", "limits": {"BIPD": "15/30/5", "MED": "2000", "UMPD": "3500"},
          "ded": {}, "sym": None, "expense": ("ngd", "first", 25), "policy_fee": ("new", "otherwise", 40), "total": 1666,
          "cols": {
              "BIPD": [102.97, 1.300, 1.080, 145, 1.100, 1.000, 0.920, 1.000, 1.010, 1.000, 148.21, -0.010, -0.025, 0, -0.020, 1.000, 140.06,
                       0.850, 0.062, 0.245, 0.040, 1.277, 1.210, 1072.99, 1.000, 1.339, 1437],
              "MED": [3.87, 1.560, 0.940, 6, 1.178, 1.000, 2.290, 1.000, 1.000, 1.000, 16.19, 0.040, 0.000, 0, -0.010, 1.000, 16.68,
                      0.295, 0.060, 0.180, 0.070, 1.542, 1.102, 97.55, 1.000, 1.250, 122],
              "UMPD": [4.31, 1.520, 0.950, 6, 1.000, 1.000, 1.000, 1.000, 1.000, 1.000, 6.00, 0.000, 0.000, 0, -0.034, 1.000, 5.80,
                       0.410, 0.050, 0.400, 0.012, 1.022, 1.099, 33.89, 1.000, 1.253, 42]}},
    "2": {"zip": "92612", "year": 2008, "car": ("HONDA", "ACCORD", "LX"), "multicar": "no_discount", "band": "14<24", "marital": "SINGLE 14<24",
          "points": "0", "academic": "OTHER", "usage": "commute", "gd": "yes", "limits": {"BIPD": "100/300/50", "MED": "5000", "UMBI": "30/60", "CDW": "200"},
          "ded": {"COMP": "100", "COLL": "200"}, "sym": "11", "expense": ("gd", "first", 20), "policy_fee": ("new", "all_gd", 32), "total": 938,
          "cols": {
              "BIPD": [102.97, 0.980, 0.920, 93, 1.100, 1.000, 1.450, 1.000, 1.215, 1.000, 180.23, -0.010, -0.025, 0, -0.060, 1.000, 163.11,
                       -0.020, 0.062, -0.095, -0.010, 1.277, 1.210, 532.93, 1.000, 0.954, 508],
              "MED": [3.87, 1.350, 1.020, 5, 1.178, 1.000, 2.860, 1.000, 1.000, 1.000, 16.85, 0.040, 0.000, 0, 0.100, 1.000, 19.21,
                      -0.020, 0.060, -0.060, 0.000, 1.542, 1.102, 68.60, 1.000, 0.962, 66],
              "UMBI": [9.84, 1.120, 1.015, 11, 1.176, 1.000, 1.740, 1.000, 1.000, 1.000, 22.51, 0.020, 0.050, 0, 0.090, 1.000, 26.11,
                       -0.132, 0.050, -0.050, 0.010, 1.400, 1.250, 83.67, 1.000, 0.965, 81],
              "COMP": [1.53, 1.440, 0.840, 2, 1.052, 6.569, 1.000, 1.000, 1.300, 1.100, 19.76, -0.070, -0.150, 0.010, -0.010, 1.000, 15.41,
                       -0.068, -0.010, -0.150, -0.010, 1.750, 1.031, 44.40, 1.000, 0.962, 43],
              "COLL": [25.11, 0.820, 1.140, 23, 1.062, 2.482, 1.000, 1.000, 1.300, 1.030, 81.18, 0.010, -0.030, 0, 0.050, 1.000, 83.62,
                       -0.088, -0.040, -0.200, -0.015, 1.308, 1.250, 195.47, 1.000, 0.960, 188]}},
    "3A": {"zip": "94605", "year": 2008, "car": ("FORD", "EXPLORER", "XLT"), "multicar": "discount", "band": "1<2",
           "marital": "SINGLE 1<2", "points": "0", "academic": "NOT G.S. (0<3)", "usage": "pleasure", "gd": "no",
           "limits": {"BIPD": "100/300/50", "MED": "5000", "UMBI": "30/60", "CDW": "200"}, "ded": {"COMP": "100", "COLL": "200"},
           "sym": "8", "expense": ("ngd", "first", 25), "policy_fee": None, "total": 1812,
           "cols": {
               "BIPD": [102.97, 0.900, 0.730, 68, 0.810, 1.000, 1.450, 1.000, 1.215, 1.000, 97.04, -0.010, -0.025, 0, 0.100, 1.000, 103.35,
                        1.320, 0.062, -0.095, 0.040, 1.277, 1.000, 788.10, 1.000, 1.339, 1055],
               "MED": [3.87, 1.440, 1.030, 6, 0.931, 1.000, 2.860, 1.000, 1.000, 1.000, 15.98, 0.040, 0.000, 0, -0.100, 1.000, 15.02,
                       0.380, 0.060, -0.060, 0.070, 1.542, 1.000, 77.14, 1.000, 1.250, 96],
               "UMBI": [9.84, 1.480, 0.955, 14, 0.925, 1.000, 1.740, 1.000, 1.000, 1.000, 22.53, 0.020, 0.050, 0, -0.100, 1.000, 21.85,
                        0.295, 0.150, -0.050, 0.010, 1.400, 1.000, 104.38, 1.000, 1.300, 136],
               "COMP": [1.53, 1.485, 0.990, 2, 0.865, 5.492, 1.000, 1.000, 1.300, 1.100, 13.59, -0.070, -0.150, 0.010, 0.060, 1.000, 11.55,
                        0.530, 0.060, -0.150, 0.085, 1.750, 1.000, 66.05, 1.000, 1.250, 83],
               "COLL": [25.11, 0.900, 0.850, 19, 0.820, 2.372, 1.000, 1.000, 1.300, 1.030, 49.48, 0.010, -0.030, 0, -0.035, 1.000, 46.76,
                        1.176, 0.109, -0.200, 0.020, 1.308, 1.000, 325.61, 1.000, 1.281, 417]}},
    "3B": {"zip": "94605", "year": 2008, "car": ("TOYOTA", "PRIUS", ""), "multicar": "discount", "band": "24<34",
           "marital": "MARRIED 24<34", "points": "1", "academic": "OTHER", "usage": "commute", "gd": "yes",
           "limits": {"BIPD": "100/300/50", "MED": "5000", "UMBI": "30/60", "CDW": "200"}, "ded": {"COMP": "100", "COLL": "200"},
           "sym": "14", "expense": ("gd", "first", 20), "policy_fee": ("new", "otherwise", 40), "total": 877,
           "cols": {
               "BIPD": [102.97, 0.900, 0.730, 68, 0.810, 1.000, 1.450, 1.000, 1.215, 1.000, 97.04, -0.010, -0.025, 0, -0.060, 1.000, 87.82,
                        -0.020, 0.062, 0.245, -0.010, 1.277, 1.210, 391.05, 1.000, 0.954, 373],
               "MED": [3.87, 1.440, 1.030, 6, 0.931, 1.000, 2.860, 1.000, 1.000, 1.000, 15.98, 0.040, 0.000, 0, 0.100, 1.000, 18.22,
                       -0.020, 0.060, 0.180, 0.000, 1.542, 1.102, 81.00, 1.000, 0.962, 78],
               "UMBI": [9.84, 1.480, 0.955, 14, 0.925, 1.000, 1.740, 1.000, 1.000, 1.000, 22.53, 0.020, 0.050, 0, 0.090, 1.000, 26.13,
                        -0.132, 0.050, 0.100, 0.010, 1.400, 1.250, 98.04, 1.000, 0.965, 95],
               "COMP": [1.53, 1.485, 0.990, 2, 0.865, 8.562, 1.000, 1.000, 1.300, 1.100, 21.18, -0.070, -0.150, 0.000, -0.010, 1.000, 16.31,
                        -0.068, -0.010, 0.020, -0.010, 1.750, 1.031, 57.47, 1.000, 0.962, 55],
               "COLL": [25.11, 0.900, 0.850, 19, 0.820, 2.895, 1.000, 1.000, 1.300, 1.030, 60.39, 0.010, -0.030, 0, 0.050, 1.000, 62.20,
                        -0.088, -0.040, 0.160, -0.015, 1.308, 1.250, 225.07, 1.000, 0.960, 216]}},
}

# Printed factors that are not what the filed tables give for the example's own stated inputs.
# Column index -> meaning: 13 anti-theft, 14 car type, 17 experience, 18 marital.
KNOWN_CONFLICTS = {
    ("3B", 14): "Prius printed with car type 8 FOREIGN; filed vehicle list puts PRIUS in group 18 STANDARD HYBRID/ELECTRIC",
    ("3B", 17): "Married driver licensed 28 years printed with the 14<24 experience row (same as Example 2)",
    ("3B", 18): "Married driver licensed 28 years printed with the SINGLE 14<24 marital row (same as Example 2)",
    ("3B", 13): "Comprehensive anti-theft 'No Device' printed as 0.000; table and Examples 2/3A use 0.010",
}


def group(ex):
    from engine.rating import Trace
    return T.vehicle_group(*ex["car"], Trace(), "example")[0]


def lookups(ex, c):
    """Factors our tables give for the example's stated inputs, in printed-column order (None = not checked)."""
    terr = T.terr[ex["zip"]]["bands"][c]
    lim_tbl = {"BIPD": "bipd_limits", "UMBI": "umbi_limits", "UMPD": "umpd_limits", "MED": "med_limits", "CDW": "cdw_by_coll_deductible"}
    lim = D(T.f[lim_tbl[c]][ex["limits"][c]]) if c in lim_tbl else D(1)
    sym = D(1)
    if c in ("COMP", "COLL"):
        _, row = T.symbol_by_number(ex["year"], ex["sym"])
        sym = D(row[3 if c == "COMP" else 4])
    my = D(T.f["model_year"]["rows"][str(ex["year"])][T.f["model_year"]["_cols"].index(c)]) if c in ("BIPD", "COMP", "COLL") else D(1)
    ded = D(T.f["deductible"][ex["ded"][c]]) if c in ex["ded"] else D(1)
    mrow = next(r for r in T.f["mileage"]["rows"] if r[0] == 3001)
    return [D(T.f["base_rates"][c]), T.band("frequency", terr["freq"], c), T.band("severity", terr["sev"], c), None,
            D(T.f["multi_car"][ex["multicar"]][c]), sym, lim, D(T.f["mature_driver"]["no_discount"][c]), my, ded, None,
            T.first_row("passive_restraint", c)[1], T.first_row("anti_lock", c)[1],
            D(T.f["anti_theft"]["NO DEVICE"]) if c == "COMP" else D(0), T.col("car_type", str(group(ex)), c),
            D(T.f["vehicle_surcharge"]["rows"]["no surcharge"][c]), None,
            T.col("driving_experience", ex["band"], c), T.col("marital", ex["marital"], c), T.col("points", ex["points"], c),
            T.col("academic", ex["academic"], c), D(mrow[2][T.f["mileage"]["_cols"].index(c)]), T.col("usage", ex["usage"], c),
            None, D(T.f["renewal"]["_by_cov"]["0"][c]), D(T.f["good_driver"][ex["gd"]][c]), None]


def replay(col):
    """The example's own factors through the engine's rounding points (deductible in raw premium, as printed)."""
    rate, fq, sv, _, *rest = [D(x) for x in col]
    mc, sym, lim, mat, my, ded, raw1, pr, al, at, ct, vs, raw2, ex, ma, pt, ac, mi, us, raw3, ren, gd, final = rest
    base = r0(rate * fq * sv)
    a = r2(base * mc * sym * lim * mat * my * ded)
    b = r2(r2(a * (1 + pr + al + at + ct)) * vs)
    c = r2(b * (1 + ex + ma + pt + ac) * (1 + mi + us))
    return base, a, b, c, r0(c * ren * gd)


def test_factor_lookups():
    mismatches = {}
    for n, ex in EX.items():
        for c, col in ex["cols"].items():
            for i, (printed, ours) in enumerate(zip(col, lookups(ex, c))):
                if ours is not None and D(printed) != ours:
                    mismatches.setdefault((n, i), []).append((c, printed, str(ours)))
    assert set(mismatches) == set(KNOWN_CONFLICTS), {k: v for k, v in mismatches.items() if k not in KNOWN_CONFLICTS}


def test_worksheet_arithmetic():
    for n, ex in EX.items():
        for c, col in ex["cols"].items():
            base, a, b, cc, final = replay(col)
            printed = (D(col[3]), D(col[10]), D(col[16]), D(col[23]), D(col[26]))
            assert (base, a, b, cc, final) == printed, (n, c, (base, a, b, cc, final), printed)


def test_totals_and_fees():
    for n, ex in EX.items():
        gdk, which, amount = ex["expense"]
        assert D(T.f["expense_additive"][gdk][which]) == amount
        fee = 0
        if ex["policy_fee"]:
            biz, key, fee = ex["policy_fee"]
            assert T.f["fees"]["policy_fee"][biz]["6"][key] == fee
        prem = sum(D(col[26]) for col in ex["cols"].values()) + amount + fee
        assert prem == ex["total"], (n, prem)


def test_points_conflict_is_known():
    # Example 3B: one speeding ticket = 1 point - matches manual p.8.
    assert surcharge_points([{"type": "minor"}], T) == 1
    # Example 1: one at-fault PD accident printed as 1 point; manual p.8 says 3. Engine follows the manual and discloses it.
    assert surcharge_points([{"type": "accident_pd"}], T) == 3


def test_cdw_example_rounding_conflict():
    # Example 2 prints CDW base 0.00 (whole-dollar rounding); worksheet p.123 rounds CDW base to thousandths.
    terr = T.terr["92612"]["bands"]["CDW"]
    base = D(T.f["base_rates"]["CDW"]) * T.band("frequency", terr["freq"], "CDW") * T.band("severity", terr["sev"], "CDW")
    assert r0(base) == 0 and base.quantize(Decimal("0.001")) > 0


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print(name, "PASS")
