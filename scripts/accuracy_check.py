"""Accuracy guardrail: walk comparison, live walk 11 and the built-in /v1/examples, with pass/fail thresholds.

    .venv/bin/python scripts/accuracy_check.py

Exit 0 only if anchors 10/10, points >= 498/524, lines >= 8311/8332, fees 524/524, live walk 11 69/69 prices
and 6/6 eligibility, and every /v1/examples entry prices to its site_price to the cent.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

FLOORS = {"anchors_exact_total": 10, "points_exact_total": 498, "lines_matched": 8311, "fees_exact": 524}


def walks():
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "results.json"
        subprocess.run([sys.executable, "-I", "compare_walks.py", "input_source/walks", str(out)], cwd=ROOT,
                       check=True, capture_output=True)
        new = json.loads(out.read_text())
    s = new["summary"]
    ok = all(s[k] >= v for k, v in FLOORS.items()) and s["fees_exact"] == s["priced_points"]
    same = new == json.loads((ROOT / "results.json").read_text())
    print(f"walks: anchors {s['anchors_exact_total']}/{s['anchors']}, points {s['points_exact_total']}/{s['priced_points']}, "
          f"lines {s['lines_matched']}/{s['lines_total']}, fees {s['fees_exact']}/{s['priced_points']}"
          f"{'' if same else '  (differs from results.json)'}  {'PASS' if ok else 'FAIL'}")
    return ok


def live():
    subprocess.run([sys.executable, "-I", "analysis/live_walk11.py"], cwd=ROOT, check=True, capture_output=True)
    d = json.loads((ROOT / "analysis" / "live_walk11_results.json").read_text())
    p, e = d["observations"], d["eligibility"]
    ok = sum(o["ok"] for o in p) == len(p) == 69 and sum(o["ok"] for o in e) == len(e)
    print(f"live walk 11: prices {sum(o['ok'] for o in p)}/{len(p)}, eligibility {sum(o['ok'] for o in e)}/{len(e)}  "
          f"{'PASS' if ok else 'FAIL'}")
    return ok


def examples():
    from fastapi.testclient import TestClient

    from service import app as appmod
    c = TestClient(appmod.app)
    ok = True
    for ex in c.get("/v1/examples").json():
        r = c.post("/v1/quote", json=ex["request"])
        got = r.json()["summary"]["total"] if r.status_code == 200 else f"HTTP {r.status_code}"
        site = f"{Decimal(ex['site_price']['total_premium']) + Decimal(ex['site_price']['total_fees']):.2f}"
        hit = got == site
        ok &= hit
        print(f"example {ex['id']}: engine {got} vs site {site}  {'PASS' if hit else 'FAIL'}")
    return ok


if __name__ == "__main__":
    results = [walks(), live(), examples()]
    print("ALL PASS" if all(results) else "ACCURACY REGRESSION")
    sys.exit(0 if all(results) else 1)
