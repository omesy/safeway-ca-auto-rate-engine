"""Command-line entry point.

  python quote.py profile.json selections.json            # human-readable worksheet
  python quote.py profile.json selections.json --json     # full machine-readable quote
  python quote.py --walk walks/walk_09/walk.json [--anchor | --point N]
  options: --annual (12-month term), --renewal-years N (years continuously insured with Safeway)
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine.rating import quote  # noqa: E402
from service.quoting import price  # noqa: E402
from service.symbols import default_providers  # noqa: E402
from service.walk_adapt import apply_sweep_target, walk_to_quote_request  # noqa: E402


def render(q):
    conf = q["confidence"]
    conf_s = ", ".join(
        f"{k}={v['level'] if isinstance(v, dict) else v}" for k, v in conf.items())
    out = [f"Safeway Insurance Co. (NAIC 12521) - CA personal auto - {q['term_months']}-month term",
           f"Rates: {q['filing']['rate_filing']} (eff. {q['filing']['effective']}, {q['filing']['status']}); "
           f"rules: {q['filing']['uw_guide']}", "",
           "Driver assignment: " + "; ".join(f"{k} <- {v}" for k, v in q["driver_assignment"].items())
           + (f"; unrated: {', '.join(q['unrated_drivers'])}" if q["unrated_drivers"] else ""), "",
           f"{'Coverage line':<52}{'Premium':>10}"]
    for k, v in q["lines"].items():
        out.append(f"{k:<52}{v:>10}")
    out += [f"{'Total premium':<52}{q['total_premium']:>10}", f"{'Fees':<52}{q['total_fees']:>10}",
            f"{'TOTAL %d-MONTH COST' % q['term_months']:<52}{q['total']:>10}", "",
            "Confidence: " + conf_s,
            "", "Requested vs priced:"] + [f"  - {c}" for c in q["requested_vs_priced"]]
    out += ["", "Underwriting eligibility:"] + [f"  - {e}" for e in q["eligibility"]]
    out += ["", "Assumptions made for you:"] + [
        f"  - {a['field']}: {a['assumed']}  ({a['why']})" for a in q["assumptions"]]
    out += ["", "Inputs that could change this price:"] + [
        f"  - {m}" for m in q["missing_inputs_that_could_change_price"]]
    if q["warnings"]:
        out += ["", "Warnings:"] + [f"  - {w}" for w in q["warnings"]]
    out += ["", "Filings excluded:"] + [f"  - {k}: {v}" for k, v in q["filing"]["excluded_filings"].items()]
    e = q["engine"]
    out += ["", f"Engine {e['version']}" + (f"; walk match: anchors {e['walk_match']['anchors_exact']}, points "
                                           f"{e['walk_match']['points_exact']}, lines {e['walk_match']['lines_exact']}"
                                           if "walk_match" in e else "")]
    out += ["", f"Full calculation trace: {len(q['trace'])} steps (use --json); each step cites its table, page and filing."]
    return "\n".join(out)


def render_service(out: dict) -> str:
    """Readable summary from a /v1/quote (or /v1/quote/walk) response."""
    s = out["summary"]
    lines = [
        f"Safeway CA personal auto — API {out['api_version']} / engine {out['engine']['version']}",
        f"Total {s['total']} (premium {s['total_premium']} + fees {s['total_fees']}) · {s['term_months']}-month term",
        f"Filing {out['engine'].get('rate_filing')} / {out['engine'].get('class_plan')}",
        "",
        f"{'Coverage line':<52}{'Premium':>10}",
    ]
    for k, v in s["lines"].items():
        lines.append(f"{k:<52}{v:>10}")
    elig = out["eligibility"]
    lines += ["", f"Eligible: {elig.get('eligible')}",
              "", "Confidence: " + ", ".join(
                  f"{k}={v['level'] if isinstance(v, dict) else v}" for k, v in s["confidence"].items())]
    if out.get("selection_lag_fixed"):
        lines += ["", f"Selection lag fixed: {out['selection_lag_fixed']}"]
    if out.get("input_mapping"):
        ignored = sum(1 for m in out["input_mapping"] if m["request_field"] is None)
        lines += ["", f"Input mapping: {len(out['input_mapping'])} entries ({ignored} ignored/defaulted away)"]
    return "\n".join(lines)


def _resolve_walk(path: Path) -> Path:
    if path.exists():
        return path
    alt = Path("input_source") / path
    if alt.exists():
        return alt
    alt2 = Path("input_source") / "walks" / path
    if alt2.exists():
        return alt2
    raise SystemExit(f"walk file not found: {path}")


def quote_walk(walk_path: Path, point: int | None, as_json: bool):
    w = json.loads(_resolve_walk(walk_path).read_text())
    if point is None:
        p = w["sweep"]["anchor"]
        axis = target = None
        label = "anchor"
    else:
        pts = w["sweep"]["points"]
        if point < 0 or point >= len(pts):
            raise SystemExit(f"--point {point} out of range 0..{len(pts) - 1}")
        p = pts[point]
        if p.get("skipped"):
            raise SystemExit(f"point {point} is skipped: {p['skipped']}")
        axis, target = p.get("axis"), p.get("target")
        label = f"point {point} ({axis}={target})"
    sel, lag = apply_sweep_target(p["selections"], axis, target,
                                  anchor_selections=w["sweep"]["anchor"]["selections"])
    req, mapping = walk_to_quote_request(w["risk"], sel, price_ranges=False, allow_backdated=True)
    out = price(req, None, default_providers(), include_trace=as_json)
    out["input_mapping"] = mapping
    if lag:
        out["selection_lag_fixed"] = lag
    if as_json:
        print(json.dumps(out, indent=1))
    else:
        print(f"Walk {w.get('walk_id', walk_path)} · {label}")
        print(render_service(out))


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--walk" in argv or (argv and argv[0] == "--walk"):
        p = argparse.ArgumentParser(description="Safeway CA auto quote")
        p.add_argument("--walk", required=True, type=Path, help="path to walk.json (or walks/walk_NN/walk.json)")
        g = p.add_mutually_exclusive_group()
        g.add_argument("--anchor", action="store_true", help="price the sweep anchor (default)")
        g.add_argument("--point", type=int, help="0-based index into sweep.points")
        p.add_argument("--json", action="store_true")
        args = p.parse_args(argv)
        quote_walk(args.walk, None if args.point is None else args.point, args.json)
        return

    if len(argv) < 2:
        raise SystemExit(__doc__)
    risk = json.loads(Path(argv[0]).read_text())
    sel = json.loads(Path(argv[1]).read_text())
    ren = int(argv[argv.index("--renewal-years") + 1]) if "--renewal-years" in argv else None
    q = quote(risk, sel, term_months=12 if "--annual" in argv else 6, renewal_years=ren)
    print(json.dumps(q, indent=1) if "--json" in argv else render(q))


if __name__ == "__main__":
    main()
