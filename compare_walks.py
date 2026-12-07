"""Run every walk anchor/sweep point through the engine and compare line by line.

Usage: python -I compare_walks.py <walks_dir> <out_json>
"""
import json
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine.rating import quote  # noqa: E402
from service.walk_adapt import LAG_RESETS_OTHER_LEVERS, apply_sweep_target  # noqa: E402

SCREENSHOT_CHECKS = json.loads((Path(__file__).resolve().parent / "analysis/screenshot_checks.json").read_text())["checks"]


def money(s):
    return Decimal(s.replace("$", "").replace(",", ""))


def lines_match(q, p_lines):
    return {l: {"site": str(money(v)), "engine": q["lines"].get(l, "0.00")} for l, v in p_lines.items()
            if l not in ("Total Premium", "Total Fees") and Decimal(q["lines"].get(l, "0")) != money(v)}


def explain(w, p, axis, target, sel, prev_target, diffs):
    """Classify why a point does not match. Order matters: most specific first."""
    risk = w["risk"]
    if axis and prev_target is not None:
        s2 = dict(sel); s2[axis] = prev_target
        if not lines_match(quote(risk, s2), p["lines"]):
            return "stale_capture", f"site shows the price of the previous option '{prev_target}' (page not refreshed when captured)"
    if axis:
        opts = sorted({q["target"] for q in w["sweep"]["points"] if q["axis"] == axis and not q.get("skipped")} | {w["sweep"]["anchor"]["selections"].get(axis)})
        for o in opts:
            if o in (target, prev_target) or o is None:
                continue
            s2 = dict(sel); s2[axis] = o
            if not lines_match(quote(risk, s2), p["lines"]):
                return "stale_or_substituted", f"site lines equal the engine price for '{o}', not the selected '{target}' (stale page capture or silent substitution)"
    import itertools
    n_d, n_v = len(risk["Auto"]["Drivers"]), len(risk["Auto"]["Vehicles"])
    for perm in itertools.permutations(range(n_d), n_v):
        if not lines_match(quote(risk, sel, assignment_override=perm), p["lines"]):
            return "assignment_tiebreak", f"site assigned drivers differently (near-tie in driver x vehicle premiums); matches with assignment {perm}"
    if all(abs(Decimal(d["site"]) - Decimal(d["engine"])) <= 2 for d in diffs.values()):
        return "rounding_residual", "within $2 on the changed line; rounding/factor precision not yet reproduced"
    return "unexplained", ""


def compare(walks_dir):
    results = []
    for wdir in sorted(Path(walks_dir).glob("walk_*")):
        w = json.loads((wdir / "walk.json").read_text())
        pts = [("anchor", None, None, w["sweep"]["anchor"])]
        pts += [("point", p["axis"], p["target"], p) for p in w["sweep"]["points"]]
        # Price screenshots: anchor, then every sweep point in order (skipped ones included); no recheck shot.
        shots = iter(sorted(str(s.relative_to(wdir.parent)) for s in (wdir / "screenshots").glob("*_price.png")))
        last_on_axis = {}
        prev_axis = None
        for kind, axis, target, p in pts:
            prev_axis, axis_before = axis, prev_axis
            prev_axis_for_point = axis_before if axis_before != axis else None
            prev_target = last_on_axis.get(axis, w["sweep"]["anchor"]["selections"].get(axis)) if axis else None
            if axis and not p.get("skipped"):
                last_on_axis[axis] = target
            rec = {"walk": wdir.name, "kind": kind, "axis": axis, "target": target}
            rec["screenshot"] = next(shots, None)
            if p.get("skipped"):
                rec["status"] = "skipped"; results.append(rec); continue
            sel, lag = apply_sweep_target(
                p["selections"], axis, target,
                anchor_selections=w["sweep"]["anchor"]["selections"],
                prev_axis=prev_axis_for_point)
            if lag:
                rec["selection_lag_fixed"] = lag
            try:
                q = quote(w["risk"], sel)
            except Exception as e:  # noqa: BLE001
                rec.update(status="error", error=f"{type(e).__name__}: {e}"); results.append(rec); continue
            diffs = {}
            for line, shown in p["lines"].items():
                if line in ("Total Premium", "Total Fees"):
                    continue
                ours = Decimal(q["lines"].get(line, "0"))
                if ours != money(shown):
                    diffs[line] = {"site": str(money(shown)), "engine": str(ours)}
            n_lines = len([l for l in p["lines"] if l not in ("Total Premium", "Total Fees")])
            rec.update(
                status="ok",
                lines_total=n_lines, lines_matched=n_lines - len(diffs), diffs=diffs,
                premium_site=str(money(p["lines"]["Total Premium"])), premium_engine=q["total_premium"],
                fees_site=str(money(p["lines"]["Total Fees"])), fees_engine=q["total_fees"],
                total_site=str(money(p["premium"])), total_engine=q["total"],
                exact_total=money(p["premium"]) == Decimal(q["total"]),
                assignment=q["driver_assignment"])
            if diffs:
                rec["gap_class"], rec["gap_reason"] = explain(w, p, axis, target, sel, prev_target, diffs)
                chk = SCREENSHOT_CHECKS.get(rec["screenshot"])
                if chk:
                    rec["screenshot_check"] = chk
                    if rec["gap_class"] == "stale_or_substituted" and chk["verdict"] == "stale_capture":
                        rec["gap_class"] = "stale_capture"
                        rec["gap_reason"] = (f"screenshot shows '{chk['clicked']}' clicked but '{chk['applied']}' applied "
                                             f"and priced: page not refreshed when captured")
            elif not rec["exact_total"]:
                site_sum = sum(money(v) for l, v in p["lines"].items() if l not in ("Total Premium", "Total Fees"))
                if site_sum != money(p["lines"]["Total Premium"]):
                    rec["gap_class"] = "site_total_inconsistent"
                    rec["gap_reason"] = (f"every line matches, but the site's own lines sum to {site_sum} while it shows "
                                         f"Total Premium {money(p['lines']['Total Premium'])} (total not refreshed at capture)")
                else:
                    rec["gap_class"], rec["gap_reason"] = "unexplained", "lines match but total differs"
            results.append(rec)
    return results


def summarise(results):
    ok = [r for r in results if r["status"] == "ok"]
    s = {"priced_points": len(ok),
         "skipped": sum(r["status"] == "skipped" for r in results),
         "errors": sum(r["status"] == "error" for r in results),
         "anchors_exact_total": sum(r["exact_total"] for r in ok if r["kind"] == "anchor"),
         "anchors": sum(r["kind"] == "anchor" for r in ok),
         "points_exact_total": sum(r["exact_total"] for r in ok),
         "lines_matched": sum(r["lines_matched"] for r in ok),
         "lines_total": sum(r["lines_total"] for r in ok),
         "fees_exact": sum(r["fees_site"] == r["fees_engine"] for r in ok)}
    by_line = {}
    for r in ok:
        for line, d in r["diffs"].items():
            key = line.split(" (vehicle")[0]
            by_line.setdefault(key, 0)
            by_line[key] += 1
    s["mismatches_by_line_type"] = by_line
    import collections
    s["gap_classes"] = dict(collections.Counter(r["gap_class"] for r in ok if r.get("gap_class")))
    capture = ("stale_capture", "stale_or_substituted", "site_total_inconsistent")
    s["exact_after_explained"] = s["points_exact_total"] + sum(1 for r in ok if r.get("gap_class") in capture)
    return s


if __name__ == "__main__":
    res = compare(sys.argv[1])
    summ = summarise(res)
    Path(sys.argv[2]).write_text(json.dumps({"summary": summ, "results": res}, indent=1))
    print(json.dumps(summ, indent=1))
