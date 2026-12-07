"""Assisted SERFF watch: compare a SERFF Filing Access search you ran with the filings this project knows.

SERFF Filing Access's use agreement prohibits automating the search/download workflow, so the search is
done by hand and this script does the comparison:

  1. Open https://filingaccess.serff.com/sfa/home/CA, accept the agreement, choose Property & Casualty,
     company "Safeway Insurance Company", type of insurance 19.0 Personal Auto, and search.
  2. Save the results page (File > Save Page As..., HTML) or copy the results table into a .txt/.csv file.
  3. python scripts/serff_watch.py <saved results file>

Exit code 0: nothing new; data/filing_catalog.json is then marked as checked today (quotes dated after that
date carry a "newer filing may exist" warning). Exit code 1: new filings, changed dispositions, or approved
rate/rule filings the engine does not know yet (details printed and written to data/serff_watch_last.json).
"""
from __future__ import annotations

import csv
import io
import json
import re
import sys
from datetime import date, datetime
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from engine.rating import CLASS_PLANS, EXCLUDED, RATE_SETS  # noqa: E402

MANIFEST = ROOT / "input_source" / "filings" / "manifest.json"
OUT = ROOT / "data" / "serff_watch_last.json"
CATALOG = ROOT / "data" / "filing_catalog.json"
TRACKING = re.compile(r"\b[A-Z]{4}-\d{9}\b")
DISPOSITIONS = ("Approved", "Withdrawn", "Rejected", "Disapproved", "Closed", "Filed", "Pending", "Acknowledged",
                "Open", "Submitted", "Reviewed")


class _Table(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows, self._row, self._cell, self._in = [], None, [], False

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._in, self._cell = True, []

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._row is not None:
            self._row.append(" ".join("".join(self._cell).split()))
            self._in = False
        elif tag == "tr" and self._row:
            self.rows.append(self._row)
            self._row = None

    def handle_data(self, data):
        if self._in:
            self._cell.append(data)


def _from_rows(rows):
    """Rows of cells -> filings, using a header row when present, else pattern matching per row."""
    header = next((r for r in rows if any("tracking" in c.lower() for c in r)), None)
    out = {}
    for r in rows:
        if r is header:
            continue
        line = " | ".join(r)
        m = TRACKING.search(line)
        if not m:
            continue
        rec = {"tracking": m.group(0), "raw": line}
        if header and len(r) == len(header):
            for h, c in zip(header, r):
                h = h.lower()
                if "disposition" in h and "date" in h:
                    rec["disposed"] = c
                elif "status" in h or ("disposition" in h and "date" not in h):
                    rec["disposition"] = c
                elif "filing type" in h:
                    rec["filing_type"] = c
                elif "submi" in h and "date" in h:
                    rec["submitted"] = c
                elif "company" in h:
                    rec["company"] = c
                elif "product" in h:
                    rec["product"] = c
        rec.setdefault("disposition", next((d for d in DISPOSITIONS if d.lower() in line.lower()), None))
        out[rec["tracking"]] = rec
    return out


def parse(path: Path) -> dict:
    text = path.read_text(errors="replace")
    if path.suffix.lower() in (".html", ".htm") or "<table" in text.lower():
        t = _Table()
        t.feed(text)
        return _from_rows(t.rows)
    if path.suffix.lower() == ".csv":
        return _from_rows(list(csv.reader(io.StringIO(text))))
    return _from_rows([re.split(r"\t+| {2,}", ln.strip()) for ln in text.splitlines() if ln.strip()])


def compare(found: dict) -> dict:
    known = {f["tracking"]: f for f in json.loads(MANIFEST.read_text())}
    engine_known = {s["rate_filing"] for s in RATE_SETS} | {c["filing"] for c in CLASS_PLANS} | set(EXCLUDED)
    new, changed, engine_gap = [], [], []
    for t, rec in sorted(found.items()):
        k = known.get(t)
        if k is None:
            new.append(rec)
        elif rec.get("disposition") and k.get("disposition") and \
                rec["disposition"].split()[0].lower() != k["disposition"].split()[0].lower():
            changed.append({"tracking": t, "was": k["disposition"], "now": rec["disposition"]})
        approved = (rec.get("disposition") or "").lower().startswith("approved")
        ftype = rec.get("filing_type") or (k or {}).get("filing_type") or ""
        if approved and t not in engine_known and ("rate" in ftype.lower() or not ftype):
            engine_gap.append({"tracking": t, "disposition": rec.get("disposition"), "filing_type": ftype or None})
    missing_from_search = sorted(set(known) - set(found))
    return {"checked": datetime.now().isoformat(timespec="seconds"), "filings_in_search": len(found),
            "new": new, "changed_disposition": changed, "approved_not_in_engine": engine_gap,
            "known_but_not_in_this_search": missing_from_search}


def main(argv):
    if len(argv) != 2:
        print(__doc__)
        return 2
    found = parse(Path(argv[1]))
    if not found:
        print("No SERFF tracking numbers (e.g. PERR-134856483) found in that file.")
        return 2
    res = compare(found)
    OUT.write_text(json.dumps(res, indent=1))
    print(f"{res['filings_in_search']} filings in the search; manifest knows {len(json.loads(MANIFEST.read_text()))}.")
    for rec in res["new"]:
        print(f"NEW       {rec['tracking']}  {rec.get('disposition') or '?'}  {rec.get('filing_type') or ''}  "
              f"-> download into input_source/filings/{rec['tracking']}/ and add to manifest.json")
    for c in res["changed_disposition"]:
        print(f"CHANGED   {c['tracking']}  {c['was']} -> {c['now']}")
    for g in res["approved_not_in_engine"]:
        print(f"ENGINE    {g['tracking']} is approved but not in RATE_SETS / CLASS_PLANS / EXCLUDED (engine/rating.py)")
    if res["known_but_not_in_this_search"]:
        print("Not in this search (check the search filters): " + ", ".join(res["known_but_not_in_this_search"]))
    alert = res["new"] or res["changed_disposition"] or res["approved_not_in_engine"]
    print("Nothing new." if not alert else f"Details: {OUT}")
    if not alert and not res["known_but_not_in_this_search"]:
        cat = json.loads(CATALOG.read_text())
        cat["refreshed"], cat["how"] = date.today().isoformat(), f"serff_watch.py: search export {Path(argv[1]).name}"
        CATALOG.write_text(json.dumps(cat, indent=1) + "\n")
        print(f"Filing catalog marked as checked on {cat['refreshed']} ({CATALOG}).")
    return 1 if alert else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
