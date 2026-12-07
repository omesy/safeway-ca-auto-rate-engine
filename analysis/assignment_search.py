"""Score candidate driver-assignment rules against every walk point.

For each priced point, find the driver->vehicle assignments whose engine lines equal the
site lines, then check which candidate rule picks one of them.

Usage: python analysis/assignment_search.py input_source/walks
"""
import itertools
import json
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import engine.rating as R  # noqa: E402
from compare_walks import money  # noqa: E402


def site_perms(w, sel, p):
    risk = w["risk"]
    nd, nv = len(risk["Auto"]["Drivers"]), len(risk["Auto"]["Vehicles"])
    good = []
    for perm in itertools.permutations(range(nd), nv):
        q = R.quote(risk, sel, assignment_override=perm)
        if all(Decimal(q["lines"].get(l, "0")) == money(v) for l, v in p["lines"].items()
               if l not in ("Total Premium", "Total Fees")):
            good.append(perm)
    return good, nd, nv


def greedy(M):
    nv, nd = len(M), len(M[0])
    p, ud, uv = [None] * nv, set(), set()
    for val, ni, d in sorted(((M[i][d], -i, d) for i in range(nv) for d in range(nd)), reverse=True):
        i = -ni
        if i in uv or d in ud:
            continue
        p[i] = d; uv.add(i); ud.add(d)
    return tuple(p)


def rank_pair(vscore, dscore):
    vord = sorted(range(len(vscore)), key=lambda i: (-vscore[i], i))
    dord = sorted(range(len(dscore)), key=lambda d: (-dscore[d], d))
    p = [None] * len(vscore)
    for k, i in enumerate(vord):
        p[i] = dord[k]
    return tuple(p)


def rules(cells, df1):
    nv, nd = len(cells), len(cells[0])
    tot = lambda o: sum(o.values())  # noqa: E731
    M = {
        "total": [[tot(cells[i][d]) for d in range(nd)] for i in range(nv)],
        "no_rental": [[tot(cells[i][d]) - cells[i][d]["RENTAL"] for d in range(nd)] for i in range(nv)],
        "bipd": [[cells[i][d]["BIPD"] for d in range(nd)] for i in range(nv)],
        "liab_um_med": [[sum(cells[i][d][c] for c in ("BIPD", "UMBI", "UMPD", "MED")) for d in range(nd)] for i in range(nv)],
        "phys": [[sum(cells[i][d][c] for c in ("COMP", "COLL", "CDW")) for d in range(nd)] for i in range(nv)],
    }
    out = {}
    for k, m in M.items():
        out[f"greedy_{k}"] = greedy(m)
        out[f"maxsum_{k}"] = max(itertools.permutations(range(nd), nv), key=lambda p: (sum(m[i][d] for i, d in enumerate(p)), [-x for x in p]))
        out[f"rank_rowcol_{k}"] = rank_pair([sum(m[i]) for i in range(nv)], [sum(m[i][d] for i in range(nv)) for d in range(nd)])
    for k, m in M.items():
        for vk, vf in (("sum", lambda i, m=m: sum(m[i])), ("max", lambda i, m=m: max(m[i])), ("min", lambda i, m=m: min(m[i]))):
            vs = [vf(i) for i in range(nv)]
            top = sorted(range(nv), key=lambda i: (-vs[i], i))[0]
            out[f"rank_top_v{vk}_{k}"] = rank_pair(vs, [m[top][d] for d in range(nd)])
            vord = sorted(range(nv), key=lambda i: (-vs[i], i))
            dord = sorted(range(nd), key=lambda d: ([-m[i][d] for i in vord], d))
            p = [None] * nv
            for r_, i in enumerate(vord):
                p[i] = dord[r_]
            out[f"rank_lex_v{vk}_{k}"] = tuple(p)
            out[f"rank_top_v{vk}_total_d{k}"] = rank_pair([[sum(r) for r in M["total"]][i] for i in range(nv)], [m[top][d] for d in range(nd)]) if vk == "sum" else None
    for c in ("BIPD", "COLL", "sum"):
        ds = [sum(df1[d].values()) if c == "sum" else df1[d][c] for d in range(nd)]
        for k, m in M.items():
            out[f"rank_df1{c}_v{k}"] = rank_pair([sum(m[i]) for i in range(nv)], ds)
    return out


def main(walks_dir):
    score, fails, n_inf = {}, {}, 0
    for wdir in sorted(Path(walks_dir).glob("walk_*")):
        w = json.loads((wdir / "walk.json").read_text())
        pts = [w["sweep"]["anchor"]] + [p for p in w["sweep"]["points"] if not p.get("skipped")]
        for p in pts:
            sel = dict(p["selections"])
            if p.get("axis"):
                sel[p["axis"]] = p["target"]
            good, nd, nv = site_perms(w, sel, p)
            allp = list(itertools.permutations(range(nd), nv))
            if not good or len(good) == len(allp):
                continue
            n_inf += 1
            cap = {}
            orig = R.rate_vehicle

            def spy(*a, **k):
                o = orig(*a, **k)
                if not k.get("record", True):
                    cap.setdefault("cells", []).append(o)
                return o
            R.rate_vehicle = spy
            q = R.quote(w["risk"], sel)
            R.rate_vehicle = orig
            flat = cap["cells"]
            cells = [[flat[i * nd + d] for d in range(nd)] for i in range(nv)]
            T = R.Tables("PERR-134856483")
            tr = R.Trace()
            drs = [R.classify_driver(d, tr) for d in w["risk"]["Auto"]["Drivers"]]
            df1 = [{c: sum((T.col("driving_experience", d.band, c), T.col("marital", f"{d.marital} {d.band}", c),
                            T.col("points", str(d.points), c), T.col("academic", d.academic, c))) for c in R.COVS} for d in drs]
            for name, perm in rules(cells, df1).items():
                if perm is None:
                    continue
                s = score.setdefault(name, [0, 0])
                ok = perm in good
                s[0] += ok; s[1] += 1
                if not ok:
                    fails.setdefault(name, []).append(f"{wdir.name}:{p.get('axis')}={p.get('target')}")
    print("informative points:", n_inf)
    for name, (ok, n) in sorted(score.items(), key=lambda kv: -kv[1][0]):
        print(f"{name:32s} {ok}/{n}  fails e.g. {fails.get(name, [])[:3]}")


if __name__ == "__main__":
    main(sys.argv[1])
