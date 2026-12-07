"""Extract the large lookup tables (territories, vehicle groups) from a Safeway
CA rating manual PDF into versioned JSON, keeping provenance (filing, document,
page) for every row so the engine can cite where each factor came from.

Usage: python -I extract_manual.py <manual.pdf> <tracking> <out_dir>
"""
import json
import re
import subprocess
import sys
from pathlib import Path

COVS = ["BIPD", "UMBI", "UMPD", "CDW", "MED", "COMP", "COLL"]
TERR_RE = re.compile(r"^\s*(H\d+)\s+(\d{5})\s+((?:\d+\s+){13}\d+)\s*$")
GROUP_RE = re.compile(r"^(\S+)\s+(.*?)\s+(\d{1,2})\s*$")


def pages(pdf):
    txt = subprocess.run(["pdftotext", "-layout", pdf, "-"], capture_output=True,
                         text=True, check=True).stdout
    return txt.split("\f")


def main(pdf, tracking, out_dir):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    doc = Path(pdf).name
    territories, groups = {}, []
    in_groups = False
    for pno, page in enumerate(pages(pdf), start=1):
        for line in page.splitlines():
            m = TERR_RE.match(line)
            if m:
                nums = [int(x) for x in m.group(3).split()]
                territories[m.group(2)] = {
                    "territory": m.group(1),
                    "bands": {c: {"freq": nums[2 * i], "sev": nums[2 * i + 1]}
                              for i, c in enumerate(COVS)},
                    "source": {"filing": tracking, "document": doc, "pdf_page": pno},
                }
                continue
            if "Vehicle Group" in line and "Make" in line:
                in_groups = True
                continue
            if in_groups and "WORKSHEET" in line:
                in_groups = False
            if in_groups:
                g = GROUP_RE.match(line.strip())
                if g:
                    groups.append({
                        "make": g.group(1).upper(),
                        "desc": re.sub(r"\s+", " ", g.group(2)).upper().strip(),
                        "group": int(g.group(3)),
                        "source": {"filing": tracking, "document": doc, "pdf_page": pno},
                    })
                elif re.match(r"^(\S+)\s+(\d{1,2})$", line.strip()):
                    mk, grp = line.split()
                    groups.append({"make": mk.upper(), "desc": "", "group": int(grp),
                                   "source": {"filing": tracking, "document": doc, "pdf_page": pno}})
    (out / "territories.json").write_text(json.dumps(territories, indent=0))
    (out / "vehicle_groups.json").write_text(json.dumps(groups, indent=0))
    print(f"territories: {len(territories)} ZIPs, vehicle groups: {len(groups)} rows")


if __name__ == "__main__":
    main(*sys.argv[1:4])
