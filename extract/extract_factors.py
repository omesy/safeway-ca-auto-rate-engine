"""Extract every factor table on rating-manual pages 1-8 into factors.json.

Each table keeps the PDF page it came from. Rules that live in the underwriting guide
(fees, pass-through amounts) are merged from uw_rules.json, which cites its own pages.

Usage: python extract/extract_factors.py <manual.pdf> <tracking> <out_dir>
"""
import json
import re
import subprocess
import sys
from pathlib import Path

COVS = ["BIPD", "UMBI", "UMPD", "CDW", "MED", "COMP", "COLL"]
NUM = r"\(?-?\d+(?:\.\d+)?\)?"


def num(tok):
    tok = tok.replace(",", "").replace("$", "")
    neg = tok.startswith("(") and tok.endswith(")")
    v = float(tok.strip("()"))
    return -v if neg else v


def pages(pdf, first=1, last=8):
    txt = subprocess.run(["pdftotext", "-layout", "-f", str(first), "-l", str(last), pdf, "-"],
                         capture_output=True, text=True, check=True).stdout
    return {first + i: p.splitlines() for i, p in enumerate(txt.split("\f")) if p.strip()}


def section(lines, header, stop=None):
    """Lines after the line starting with `header` up to the next blank-blank gap or `stop`."""
    out, on, blanks = [], False, 0
    for ln in lines:
        if not on:
            if ln.strip().upper().startswith(header.upper()):
                on = True
            continue
        if stop and ln.strip().upper().startswith(stop.upper()):
            break
        if not ln.strip():
            blanks += 1
            if blanks >= 2 and out:
                break
            continue
        blanks = 0
        out.append(ln)
    return out


def label_rows(lines, n, label_re=r"(.+?)"):
    """'LABEL  v1 v2 ... vn' rows (parentheses = negative)."""
    rx = re.compile(rf"^\s*{label_re}\s+((?:{NUM}\s+){{{n - 1}}}{NUM})\s*$")
    rows = {}
    for ln in lines:
        m = rx.match(ln)
        if m:
            rows[re.sub(r"\s+", " ", m.group(1).strip())] = [num(t) for t in m.group(2).split()]
    return rows


def by_cov(vals):
    return dict(zip(COVS, vals))


def extract(pdf, tracking):
    P = pages(pdf)
    doc = Path(pdf).name
    t = {}

    # p.1 base rates, multi-car, pre-2011 symbols
    p1 = P[1]
    i = next(k for k, ln in enumerate(p1) if ln.strip().startswith("BASE RATES"))
    bi, pd, umbi, umpd, cdw, med, comp, coll = [num(x) for x in p1[i + 1].split()]
    combined = num(re.search(r"BIPD combined:\s*(\S+)", "\n".join(p1)).group(1))
    t["base_rates"] = {"_page": 1, "BIPD": combined, "UMBI": umbi, "UMPD": umpd, "CDW": cdw, "MED": med,
                       "COMP": comp, "COLL": coll, "_bi": bi, "_pd": pd}
    mc = label_rows(section(p1, "MULTI-CAR DISCOUNT"), 7)
    t["multi_car"] = {"_page": 1, "no_discount": by_cov(mc["NO DISCOUNT"]), "discount": by_cov(mc["DISCOUNT"])}

    def symbol_rows(lines, prefix=""):
        rows = []
        rx_full = re.compile(rf"^\s*{prefix}\s*(\d+)(?:-(\d+))?\s+\$?([\d,]+)-?\s+\$?([\d,]+)\s+({NUM})\s+({NUM})\s*$")
        rx_open = re.compile(rf"^\s*{prefix}\s*(\d+)(?:-(\d+))?\s+({NUM})\s+({NUM})\s*$")
        for ln in lines:
            m = rx_full.match(ln)
            if m:
                rows.append([m.group(1) + (f"-{m.group(2)}" if m.group(2) else ""), num(m.group(3)), num(m.group(4)),
                             num(m.group(5)), num(m.group(6))])
                continue
            m = rx_open.match(ln)
            if m:
                rows.append([m.group(1) + (f"-{m.group(2)}" if m.group(2) else ""), None, None,
                             num(m.group(3)), num(m.group(4))])
        return rows
    cols = ["symbol", "low", "high", "COMP", "COLL"]
    t["symbol_1989_older"] = {"_page": 1, "_cols": cols, "rows": symbol_rows(section(p1, "SYMBOL FACTOR FOR 1989", "SYMBOL FACTORS FOR 1990"))}
    t["symbol_1990_2010"] = {"_page": 1, "_cols": cols, "rows": symbol_rows(section(p1, "NEWER"))}
    t["symbol_2011_newer"] = {"_page": 2, "_cols": cols, "rows": symbol_rows(P[2], r"2011 & Newer")}
    for r in t["symbol_2011_newer"]["rows"]:
        r[0] = int(r[0])
        if r[0] == 29 and r[1] == 26626:
            r[1] = 25626.0
            t["symbol_2011_newer"]["_errata"] = ("symbol 29 low bound printed as $26,626 (above its $26,250 high); "
                                                 "read as $25,626 to close the gap after symbol 28")

    # p.3 limits and model year
    p3 = P[3]
    lim = {"bipd_limits": {}, "umbi_limits": {}, "umpd_limits": {}, "cdw_by_coll_deductible": {}, "med_limits": {}}
    hdr = next(ln for ln in p3 if "DED" in ln and "LIMITS" in ln)
    med_col = hdr.rindex("LIMITS")
    for ln in section(p3, "LIMITS", "BI/PD"):
        m = re.match(r"^\s*(\d+/\d+/\d+)\s+(\d\.\d+)", ln)
        if m:
            lim["bipd_limits"][m.group(1)] = num(m.group(2))
        for mm in re.finditer(r"(?<![\d/])(\d+(?:/\d+)?)\s+-\s+(\d\.\d+)", ln):
            k, v = mm.group(1), num(mm.group(2))
            if "/" in k:
                lim["umbi_limits"][k] = v
            elif k == "3500":
                lim["umpd_limits"][k] = v
            else:
                (lim["med_limits"] if mm.start() >= med_col - 2 else lim["cdw_by_coll_deductible"])[k] = v
    for k, v in lim.items():
        t[k] = {"_page": 3, **v}

    my_rows = {}
    growth = None
    for pno in (3, 4):
        for ln in P[pno]:
            m = re.match(rf"^\s*(\d{{4}}(?: & PRIOR)?)\s+({NUM})\s+({NUM})\s+({NUM})\s*$", ln)
            if m and pno == 3 and "MODEL YEAR" not in ln:
                my_rows[m.group(1)] = [num(m.group(2)), num(m.group(3)), num(m.group(4))]
            elif m and pno == 4:
                my_rows[m.group(1)] = [num(m.group(2)), num(m.group(3)), num(m.group(4))]
            g = re.search(r"Subsequent years = X\s+([\d.]+)%\s+([\d.]+)%\s+([\d.]+)%", ln)
            if g:
                growth = [float(x) / 100 for x in g.groups()]
    t["model_year"] = {"_page": 3, "_pages": [3, 4], "_cols": ["BIPD", "COMP", "COLL"], "rows": my_rows,
                       "_subsequent_growth": growth}

    # p.4 deductible, passive restraint, anti-lock
    p4 = P[4]
    t["deductible"] = {"_page": 4, **{k: v[0] for k, v in label_rows(section(p4, "DEDUCTIBLE"), 2, r"(\d+)").items()}}
    pr = label_rows(section(p4, "PASSIVE RESTRAINT"), 7)
    t["passive_restraint"] = {"_page": 4, "_additive": True, "rows": {k: by_cov(v) for k, v in pr.items()}}
    al = label_rows(section(p4, "ANTI-LOCK"), 7)
    t["anti_lock"] = {"_page": 4, "_additive": True, "rows": {k: by_cov(v) for k, v in al.items()}}

    # p.5 anti-theft, car type, surcharge, experience
    p5 = P[5]
    t["anti_theft"] = {"_page": 5, "_additive": True, "_coverage": "COMP",
                       **{k: v[0] for k, v in label_rows(section(p5, "ANTI-THEFT", "CAR TYPE"), 1).items()}}
    ct = {}
    for ln in section(p5, "CAR TYPE"):
        m = re.match(rf"^\s*(\d+)\s+(.+?)\s+((?:{NUM}\s+){{6}}{NUM})\s*$", ln)
        if m:
            ct[m.group(1)] = [m.group(2).strip()] + [num(x) for x in m.group(3).split()]
    t["car_type"] = {"_page": 5, "_additive": True, "_cols": COVS, "rows": ct}
    vs = label_rows(section(p5, "VEHICLE SURCHARGE"), 7)
    t["vehicle_surcharge"] = {"_page": 5, "rows": {k.lower(): by_cov(v) for k, v in vs.items()}}
    de = label_rows(section(p5, "DRIVING EXPERIENCE"), 7)
    t["driving_experience"] = {"_page": 5, "_additive": True, "_cols": COVS,
                               "rows": {k.replace(" ", ""): v for k, v in de.items()}}

    # p.6 marital, points, mature, mileage, academic, usage
    p6 = P[6]
    ms = label_rows(section(p6, "MARITAL STATUS"), 7)
    t["marital"] = {"_page": 6, "_additive": True, "_cols": COVS,
                    "rows": {re.sub(r"\((.*?)\)", r"\1", k).replace(" +", "+").replace("  ", " "): v for k, v in ms.items()}}
    pts = label_rows(section(p6, "DRIVING SAFETY RECORD"), 7, r"(\d+(?: and \+)?)")
    t["points"] = {"_page": 6, "_additive": True, "_cols": COVS, "rows": {k.replace(" and +", "+"): v for k, v in pts.items()}}
    md = label_rows(section(p6, "MATURE DRIVER"), 7)
    t["mature_driver"] = {"_page": 6, "discount": by_cov(md["DISCOUNT"]), "no_discount": by_cov(md["NO DISCOUNT"])}
    mi = []
    for ln in section(p6, "ANNUAL MILEAGE"):
        m = re.match(rf"^\s*(?:(\d+)\s*-\s*(\d+)|All Other)\s+((?:{NUM}\s+){{6}}{NUM})\s*$", ln)
        if m:
            lo = int(m.group(1)) if m.group(1) else mi[-1][1] + 1
            hi = int(m.group(2)) if m.group(2) else 99999999
            mi.append([lo, hi, [num(x) for x in m.group(3).split()]])
    t["mileage"] = {"_page": 6, "_additive": True, "_cols": COVS, "rows": mi}
    ac = label_rows(section(p6, "ACADEMIC STANDING"), 7)
    t["academic"] = {"_page": 6, "_additive": True, "_cols": COVS, "rows": ac}
    us = label_rows(section(p6, "USAGE"), 7)
    usage = {}
    for k, v in us.items():
        kk = "commute" if k.upper().startswith("COMMUTE") else k.lower()
        if kk in usage and usage[kk] != v:
            raise ValueError(f"usage rows for {kk} disagree")
        usage[kk] = v
    t["usage"] = {"_page": 6, "_additive": True, "_cols": COVS, "rows": usage}

    # p.7 renewal, good driver, expense additive, rental
    p7 = P[7]
    rn = label_rows(section(p7, "RENEWAL DISCOUNT"), 7, r"(\d\+?)")
    t["renewal"] = {"_page": 7, **{k: v[0] for k, v in rn.items()}, "_by_cov": {k: by_cov(v) for k, v in rn.items()}}
    gd = label_rows(section(p7, "GOOD DRIVER"), 7)
    t["good_driver"] = {"_page": 7, "no": by_cov(gd["NO"]), "yes": by_cov(gd["YES"])}
    txt7 = "\n".join(p7)
    g = re.search(r"\(Good Driver\)\s+\$([\d.]+) 1st vehicle, \$([\d.]+) each additional", txt7)
    n = re.search(r"\(Non-Good Driver\)\s+\$([\d.]+) 1st vehicle, \$([\d.]+) each additional", txt7)
    t["expense_additive"] = {"_page": 7, "gd": {"first": num(g.group(1)), "additional": num(g.group(2))},
                             "ngd": {"first": num(n.group(1)), "additional": num(n.group(2))}}
    rent = {"gd": {}, "ngd": {}}
    for ln in p7:
        m = re.match(r"^\s*\$(\d+)/ day\s+\$\s*([\d.]+)\s+\$\s*([\d.]+)", ln)
        if m:
            rent["gd"][m.group(1)] = num(m.group(2)); rent["ngd"][m.group(1)] = num(m.group(3))
    t["rental"] = {"_page": 7, **rent}

    # p.8 surcharge points, frequency and severity bands
    p8 = P[8]
    sp = {}
    for ln in section(p8, "SURCHARGE RATING POINTS"):
        m = re.match(r"^\s*([A-Za-z][A-Za-z ()]+?)\s+(\d+)\s+(\d+)\s*$", ln)
        if m:
            sp[m.group(1).strip()] = {"first": int(m.group(2)), "each_additional": int(m.group(3))}
    t["surcharge_points"] = {"_page": 8, **sp}
    for name, hdr, stop in (("frequency_bands", "Frequency Factors", "Severity Factors"),
                            ("severity_bands", "Severity Factors", None)):
        rows = label_rows(section(p8, hdr, stop), 7, r"(\d+)")
        t[name] = {"_page": 8, "_cols": COVS, "rows": {k: v for k, v in sorted(rows.items(), key=lambda kv: int(kv[0]))}}

    t["_meta"] = {"filing": tracking, "document": doc, "pages": "1-8",
                  "note": "Extracted by extract/extract_factors.py. Additive tables are added to a 1.0 constant; all others multiply."}
    return t


def main(pdf, tracking, out_dir):
    out = Path(out_dir)
    t = extract(pdf, tracking)
    uw = out / "uw_rules.json"
    if uw.exists():
        for k, v in json.loads(uw.read_text()).items():
            if not k.startswith("_"):
                t[k] = {**t[k], **v} if isinstance(t.get(k), dict) and isinstance(v, dict) else v
    (out / "factors.json").write_text(json.dumps(t, indent=1))
    print(f"wrote {out / 'factors.json'}: {len([k for k in t if not k.startswith('_')])} tables")


if __name__ == "__main__":
    main(*sys.argv[1:4])
