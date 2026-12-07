"""Reproduce the filing's own worked example (manual p.123, PERR-134856483):
50/100/25, $1000 deductibles, 2024 standard SUV, 13K miles, commute, 7 yrs licensed,
single, good driver, ZIP 92660. Filed result: BI/PD 926 (incl. $20 expense), CP 105, CL 379."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from engine.rating import quote

risk = {"Effective": "2026-10-15T00:00:00Z", "Auto": {
    "Drivers": [{"First": "Sample", "Last": "Driver", "Relation": "Self", "Marital": "Single", "YearsLicensed": 7,
                 "Violations": None, "Losses": None, "DefensiveCourse": "No"}],
    "Vehicles": [{"Year": 2024, "Make": "Generic", "Model": "SUV", "Trim": "", "VIN": "", "Use": "commute",
                  "Cost": 25000, "Mileage": 13000, "AntiTheft": "Active", "Garaged": {"ZIP": "92660"},
                  "Symbols": {"COMP": 10.285, "COLL": 2.895}}]}}
sel = {"bodily injury / property damage": "$50,000/$100,000/$25,000", "comprehensive deductible": "$1,000 Deductible",
       "collision deductible": "$1,000 Deductible", "uninsured motorist bodily injury": "NONE", "medical payments": "NONE",
       "rental": "NONE", "uninsured motorist property damage": "NO"}

import engine.rating as R
_orig = R.Tables.vehicle_group
R.Tables.vehicle_group = lambda self, *a, **k: (15, "manual p.123 sample: standard SUV")  # sample states the car type
q = quote(risk, sel)
qa = quote(risk, sel, term_months=12)
R.Tables.vehicle_group = _orig
lines = lambda q: (q["lines"]["Bodily Injury and Property Damage"], q["lines"]["Comprehensive Coverage"],  # noqa: E731
                   q["lines"]["Collision Coverage"])
for name, got, exp in (("6-month", lines(q), ("926.00", "105.00", "379.00")),
                       ("annual (x2.0 multiplier)", lines(qa), ("1852.00", "210.00", "758.00"))):
    print(f"filed sample calculation, {name}:", "PASS" if got == exp else "FAIL", got, "expected", exp)
    assert got == exp
