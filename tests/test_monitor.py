"""Phase 3 monitoring scripts, offline: SERFF watch parsing/comparison and canary scenario wiring.

Run: .venv/bin/python tests/test_monitor.py
"""
import json
import sys
import tempfile
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
warnings.filterwarnings("ignore", category=DeprecationWarning)

import canary_walk  # noqa: E402
import serff_watch  # noqa: E402
from service.schema import QuoteRequest  # noqa: E402

KNOWN = [f["tracking"] for f in json.loads(serff_watch.MANIFEST.read_text())]


def _write(suffix, text):
    f = tempfile.NamedTemporaryFile("w", suffix=suffix, delete=False)
    f.write(text)
    f.close()
    return Path(f.name)


def _html(rows):
    head = "<tr><th>SERFF Tracking Number</th><th>Company Name</th><th>Filing Type</th><th>Submission Date</th>" \
           "<th>Disposition Status</th><th>Disposition Date</th></tr>"
    body = "".join(f"<tr><td>{t}</td><td>Safeway Insurance Company</td><td>{ft}</td><td>01/02/2026</td>"
                   f"<td>{d}</td><td>03/04/2026</td></tr>" for t, ft, d in rows)
    return f"<html><body><table>{head}{body}</table></body></html>"


def test_serff_known_search_is_quiet():
    manifest = json.loads(serff_watch.MANIFEST.read_text())
    found = serff_watch.parse(_write(".html", _html([(f["tracking"], f["filing_type"], f["disposition"])
                                                     for f in manifest])))
    res = serff_watch.compare(found)
    assert len(found) == len(manifest)
    assert not (res["new"] or res["changed_disposition"] or res["approved_not_in_engine"]), res
    assert found["PERR-134856483"]["filing_type"] == "Rate" and found["PERR-134856483"]["disposed"] == "03/04/2026"


def test_serff_flags_new_changed_and_engine_gap():
    found = serff_watch.parse(_write(".html", _html([
        ("PERR-134856483", "Rate", "Approved"),
        ("PERR-134207626", "Rate", "Withdrawn"),
        ("PERR-139999999", "Rate", "Approved"),
        ("PERR-138888888", "Form", "Approved"),
    ])))
    res = serff_watch.compare(found)
    assert [r["tracking"] for r in res["new"]] == ["PERR-138888888", "PERR-139999999"]
    assert res["changed_disposition"] == [{"tracking": "PERR-134207626", "was": "Approved", "now": "Withdrawn"}]
    assert [g["tracking"] for g in res["approved_not_in_engine"]] == ["PERR-139999999"]
    assert set(res["known_but_not_in_this_search"]) == set(KNOWN) - {"PERR-134856483", "PERR-134207626"}


def test_serff_text_and_csv_inputs():
    txt = _write(".txt", "PERR-139999999    Safeway Insurance Company    Rate    Approved\n"
                         "unrelated line\n")
    assert serff_watch.parse(txt)["PERR-139999999"]["disposition"] == "Approved"
    csv = _write(".csv", "SERFF Tracking Number,Filing Type,Disposition Status\nPERR-139999999,Rate,Pending\n")
    rec = serff_watch.parse(csv)["PERR-139999999"]
    assert (rec["filing_type"], rec["disposition"]) == ("Rate", "Pending")


def test_serff_main_exit_codes():
    out, serff_watch.OUT = serff_watch.OUT, Path(tempfile.mkdtemp()) / "last.json"
    try:
        assert serff_watch.main(["x", str(_write(".txt", "no tracking numbers here"))]) == 2
        assert serff_watch.main(["x", str(_write(".txt", "PERR-139999999  Rate  Approved"))]) == 1
        assert json.loads(serff_watch.OUT.read_text())["new"][0]["tracking"] == "PERR-139999999"
    finally:
        serff_watch.OUT = out


def test_canary_scenarios_match_engine():
    cfg = json.loads(canary_walk.SCEN.read_text())
    assert cfg["contact"]["email"].endswith("@example.com")
    for scn in cfg["scenarios"]:
        e = canary_walk.engine(scn)
        assert (e["total_premium"], e["total_fees"]) == (scn["last_site"]["total_premium"],
                                                       scn["last_site"]["total_fees"]), scn["id"]


def test_canary_scenarios_are_walkable():
    for scn in json.loads(canary_walk.SCEN.read_text())["scenarios"]:
        req, site = scn["request"], scn["site"]
        assert req["drivers"][0]["relation"] == "self", scn["id"]
        assert len(site["drivers"]) == len(req["drivers"]) and len(site["vehicles"]) == len(req["vehicles"]), scn["id"]
        assert all(d.get("relationship") for d in site["drivers"][1:]), scn["id"]
    assert any(len(s["request"]["drivers"]) > 1 for s in json.loads(canary_walk.SCEN.read_text())["scenarios"])


def test_canary_coverage_clicks_use_site_labels():
    scn = next(s for s in json.loads(canary_walk.SCEN.read_text())["scenarios"]
               if s["id"] == "insured-two-vehicles-full-coverage")
    clicks = dict(canary_walk.coverage_clicks(QuoteRequest.model_validate(scn["request"])))
    assert clicks["BICoverage"] == "$100,000/$300,000/$50,000"
    assert clicks["Vehicle0CPCoverage"].endswith(" Deductible")


def test_canary_never_purchases():
    assert "if(/purchase/i.test(t))return 'refused'" in canary_walk.HELPERS


if __name__ == "__main__":
    failed = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            try:
                fn()
                print(f"{name} PASS")
            except Exception as e:  # noqa: BLE001
                failed += 1
                print(f"{name} FAIL: {type(e).__name__}: {e}")
    sys.exit(1 if failed else 0)
