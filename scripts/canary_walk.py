"""Canary re-walk: price fixed scenarios on Safeway's public quote site and compare with the engine.

  python scripts/canary_walk.py --check            # offline: engine vs the last recorded site prices
  .venv/bin/python scripts/canary_walk.py --walk   # live: drive the quote site (Playwright), then compare
  options: --only <scenario id>   --headed

Quotes only: the script never clicks "Proceed to Purchase". Run it by hand; it is not scheduled.
Reports go to canary/reports/<date>.json. Exit code 1 when any price differs.
"""
from __future__ import annotations

import json
import sys
import time
from datetime import date
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from service.quoting import price  # noqa: E402
from service.schema import QuoteRequest  # noqa: E402

SCEN = ROOT / "canary" / "scenarios.json"
REPORTS = ROOT / "canary" / "reports"
HOME = "https://www.safewayinsurance.com/"

HELPERS = r"""
window.__wait=ms=>new Promise(r=>setTimeout(r,ms));
window.__elN=(m,n)=>[...document.querySelectorAll('[ng-model]')].filter(e=>e.getAttribute('ng-model')===m)[n||0];
window.__elV=(m,n)=>[...document.querySelectorAll('[ng-model]')].filter(e=>e.getAttribute('ng-model')===m&&e.offsetParent)[n||0];
window.__in=async(m,v,n,vis)=>{const e=vis?__elV(m,n):__elN(m,n);if(!e)return 'missing '+m;e.focus();
 if(e.tagName==='SELECT'){const o=[...e.options].find(o=>o.text.trim()===v);
  if(!o)return 'no option '+v+' in '+m;e.value=o.value}
 else{Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(e,v)}
 for(const t of ['input','change','blur'])e.dispatchEvent(new Event(t,{bubbles:true}));await __wait(700);return 'ok'};
window.__radio=async(name,v)=>{const e=document.querySelector('input[type=radio][name="'+name+'"][value="'+v+'"]')
 ||[...document.querySelectorAll('input[type=radio]')].find(i=>i.getAttribute('ng-model')===name&&i.value===v);
 if(!e)return 'missing radio '+name+'='+v;(e.closest('label')||e).click();await __wait(900);return 'ok'};
window.__btn=t=>{const b=[...document.querySelectorAll('button,input[type=button],input[type=submit],a')]
 .find(b=>b.offsetParent&&(b.innerText||b.value||'').trim()===t);if(!b)return 'no button '+t;
 if(/purchase/i.test(t))return 'refused';b.click();return 'ok'};
window.__add=t=>{const b=[...document.querySelectorAll('button')].filter(b=>b.offsetParent&&b.innerText.trim()===t).pop();
 if(!b)return 'no button '+t;b.click();return 'ok'};
window.__leaf=t=>{const e=[...document.querySelectorAll('a,button,span,div')].find(e=>e.offsetParent&&e.innerText&&
 e.innerText.trim()===t&&e.children.length===0);if(!e)return 'missing '+t;e.click();return 'ok'};
window.__cov=async(n,label,ms)=>{const e=[...document.querySelectorAll('input[name='+n+']')]
 .find(i=>(i.closest('label')||i.parentElement).innerText.trim()===label);if(!e)return 'missing '+n+'='+label;
 if(e.checked)return 'ok';(e.closest('label')||e).click();await __wait(ms);return 'ok'};
window.__issues=()=>{const t=document.body.innerText;const i=t.indexOf('Resolve the Following');
 return i>0?t.slice(i+28,i+400).split('Summary')[0].replace(/\n+/g,' / ').trim():''};
window.__read=()=>{const t=document.body.innerText;const g=k=>{const m=t.match(new RegExp(k+'\\n\\s*\\$([0-9,]+\\.\\d\\d)'));
 return m?m[1].replace(/,/g,''):null};return {total_premium:g('Total Premium'),total_fees:g('Total Fees'),
 rating_error:t.includes('A Rating Error'),issues:__issues()}};
"""


def _money(n):
    return f"${n:,}"


def coverage_clicks(req: QuoteRequest):
    c = req.coverages
    out = [("BICoverage", "/".join(_money(int(p) * 1000) for p in c.bodily_injury_property_damage.split("/")))]
    if c.medical_payments:
        out.append(("MPCoverage", _money(c.medical_payments)))
    if c.uninsured_motorist_bodily_injury:
        out.append(("UMCoverage", "/".join(_money(int(p) * 1000) for p in c.uninsured_motorist_bodily_injury.split("/"))))
    for i, vc in enumerate(c.vehicles):
        if vc.comprehensive_deductible:
            out.append((f"Vehicle{i}CPCoverage", f"{_money(vc.comprehensive_deductible)} Deductible"))
        if vc.collision_deductible:
            out.append((f"Vehicle{i}CLCoverage", f"{_money(vc.collision_deductible)} Deductible"))
    for i, vc in enumerate(c.vehicles):
        if vc.cdw:
            out.append((f"Vehicle{i}CWCoverage", "YES"))
        if vc.umpd:
            out.append((f"Vehicle{i}UDCoverage", "YES"))
        if vc.rental_daily:
            raise NotImplementedError("rental labels are not mapped for the canary yet")
    return out


class Site:
    def __init__(self, page, log):
        self.p, self.log = page, log

    def try_js(self, expr):
        if not self.p.evaluate("typeof window.__read === 'function'"):
            self.p.evaluate(HELPERS)
        return self.p.evaluate(f"(async()=>{{return await ({expr})}})()")

    def js(self, expr):
        r = self.try_js(expr)
        if isinstance(r, str) and r != "ok":
            raise RuntimeError(f"site step failed: {expr[:80]} -> {r}")
        return r

    def wait(self, s):
        time.sleep(s)

    def start(self, zip_):
        self.p.goto(HOME, wait_until="domcontentloaded")
        if self.p.locator("#btnReject").is_visible():
            self.p.click("#btnReject")
        box = self.p.locator("#ctl00_Body_GetAQuote1_TxtQuoteZip")
        box.click()
        box.press_sequentially(zip_, delay=60)
        self.p.click("#ctl00_Body_GetAQuote1_btnQuote_input")
        self.p.wait_for_url("**/Quote/Master/**", timeout=30000)
        self.wait(4)

    def general(self, req: QuoteRequest, contact):
        d = next(x for x in req.drivers if x.relation.value == "self")
        for m, v in (("FirstName.Value", d.first_name.upper()), ("LastName.Value", d.last_name.upper()),
                     ("OnlineDOB.Value", d.date_of_birth.strftime("%m/%d/%Y")), ("EmailName.Value", contact["email"]),
                     ("MobilePhone.Value", contact["phone"]),
                     ("EffectiveDate.Value", req.effective_date.strftime("%m/%d/%Y"))):
            self.js(f"__in({json.dumps(m)},{json.dumps(v)})")
        self.js("__radio('AllDriversUSLicense.Value','Y')")
        self.js("__btn('Continue')")
        self.wait(7)

    def vehicle(self, i, v, site_v):
        n = json.dumps(i)
        self.js(f"__in('veh.VehYear.Value',{json.dumps(str(v.year))},{n})")
        self.wait(2.5)
        self.js(f"__in('veh.VehMake.Value',{json.dumps(site_v['make'])},{n})")
        self.wait(3.5)
        self.js(f"__in('veh.VehModel.Value',{json.dumps(site_v['model'])},{n})")
        self.wait(3)
        self.js(f"__in('veh.VehStyle.Value',{json.dumps(site_v['style'])},{n})")
        self.wait(3)
        anti = {"none": "NO DEVICE", "alarm_only": "ALARM ONLY", "tele_trac": "TELETRAC"}.get(v.anti_theft.value,
                                                                                            v.anti_theft.value.upper())
        for m, val in (("veh.VehAlarm.Value", anti), ("veh.VehAutoBelt.Value", "DUAL AIR BAG"),
                       ("veh.VehABS.Value", "ALL WHEELS"), ("veh.VehUse.Value", v.use.value.upper()),
                       ("veh.VehOdis.Value", str(v.one_way_miles or 0)), ("veh.VehAnnMiles.Value", str(v.annual_miles))):
            self.js(f"__in({json.dumps(m)},{json.dumps(val)},{n})")
        self.js(f"__radio('VehCustModOnline{i}',{json.dumps('Y' if v.modified else 'N')})")
        self.js(f"__radio('VehSalvagedOnline{i}',{json.dumps('Y' if v.salvaged else 'N')})")
        syms = self.p.evaluate(f"(()=>{{const v=angular.element(__elN('veh.VehYear.Value',{i})).scope().veh;"
                               f"return [v.VehCPSym.Value,v.VehCLSym.Value]}})()")
        self.log.append({"vehicle": i + 1, "site_symbols": syms})
        return syms

    def driver(self, i, d, site_d):
        n = json.dumps(i)
        if i:
            self.js("__add('Add Another Driver')")
            self.wait(3.5)
            for m, v in (("drv.DrvFName.Value", d.first_name.upper()), ("drv.DrvLName.Value", d.last_name.upper()),
                         ("drv.DrvDOB.Value", d.date_of_birth.strftime("%m/%d/%Y"))):
                self.js(f"__in({json.dumps(m)},{json.dumps(v)},{n},true)")
        self.js(f"__in('drv.DrvMar.Value',{json.dumps('SINGLE' if d.marital_status.value != 'married' else 'MARRIED')},{n},true)")
        self.js(f"__radio('DrvSex{i}',{json.dumps(site_d['gender'])})")
        if i:
            # the named insured's relationship select is hidden, so visible ones start at driver 2
            self.js(f"__in('drv.DrvRelationship.Value',{json.dumps(site_d['relationship'])},{i - 1},true)")
        gs = d.years_licensed < 8 and (d.gpa >= 3.0 if d.gpa is not None else bool(d.good_student))
        yn = json.dumps("Y" if gs else "N")
        r = self.try_js(f"__radio('DrvGoodStudent{i}',{yn})")
        if r != "ok" and i == 0:
            r = self.try_js(f"__radio('drv.DrvGoodStudent.Value',{yn})")
        if r != "ok" and gs:
            raise RuntimeError(f"site step failed: Good Student for driver {i + 1} -> {r}")
        self.js(f"__in('drv.DrvLicYears.Value',{json.dumps(str(d.years_licensed))},{n},true)")
        self.js(f"__in('drv.DrvLicMonths.Value','0',{n},true)")

    def to_coverages(self):
        self.js("__btn('Continue')")
        self.wait(7)
        if "DRIVER INFORMATION" in self.p.inner_text("body"):
            self.js("__btn('Continue')")
        self.wait(12)


def walk(scn, contact, headed=False):
    from playwright.sync_api import sync_playwright
    req = QuoteRequest.model_validate(scn["request"])
    if req.drivers[0].relation.value != "self":
        raise ValueError("list the named insured first: the site enters it as driver 1")
    log = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=not headed)
        page = browser.new_page()
        s = Site(page, log)
        try:
            s.start(req.garaging_zip)
            s.general(req, contact)
            for i, v in enumerate(req.vehicles):
                if i:
                    s.js("__add('Add Another Vehicle')")
                    s.wait(3.5)
                s.vehicle(i, v, scn["site"]["vehicles"][i])
            s.js("__btn('Continue')")
            s.wait(7)
            for i, d in enumerate(req.drivers):
                s.driver(i, d, scn["site"]["drivers"][i])
            s.to_coverages()
            per_click = 6 + 2 * len(req.vehicles)
            for name, label in coverage_clicks(req):
                s.js(f"__cov({json.dumps(name)},{json.dumps(label)},{per_click * 1000})")
            s.wait(4)
            got = s.js("__read()")
            page.screenshot(path=str(REPORTS / f"{date.today()}_{scn['id']}.png"), full_page=True)
        except Exception as ex:
            page.screenshot(path=str(REPORTS / f"{date.today()}_{scn['id']}_error.png"), full_page=True)
            state = s.try_js("({h: [...document.querySelectorAll('h1,h2')].map(e=>e.innerText.trim()).join(' | '),"
                             " issues: __issues(), modal: [...document.querySelectorAll('.modal-body')]"
                             ".filter(e=>e.offsetParent).map(e=>e.innerText.trim()).join(' || ')})")
            raise RuntimeError(f"{ex} | page: {state}") from ex
        finally:
            browser.close()
    return got, log


def engine(scn):
    q = price(QuoteRequest.model_validate(scn["request"]), None, [], include_trace=False)
    return q["summary"]


def main(argv):
    cfg = json.loads(SCEN.read_text())
    only = argv[argv.index("--only") + 1] if "--only" in argv else None
    live = "--walk" in argv
    if not live and "--check" not in argv:
        print(__doc__)
        return 2
    REPORTS.mkdir(parents=True, exist_ok=True)
    results, bad = [], 0
    for scn in cfg["scenarios"]:
        if only and scn["id"] != only:
            continue
        e = engine(scn)
        if live:
            try:
                site, log = walk(scn, cfg["contact"], headed="--headed" in argv)
            except Exception as ex:  # noqa: BLE001
                results.append({"id": scn["id"], "ok": False, "error": f"{type(ex).__name__}: {ex}"})
                bad += 1
                print(f"ERROR {scn['id']}: {ex}")
                continue
        else:
            site, log = {**scn["last_site"], "rating_error": None, "issues": "", "recorded": scn["observed"]}, []
        ok = bool(site.get("total_premium")) and all(
            Decimal(site[k]) == Decimal(e[k]) for k in ("total_premium", "total_fees"))
        bad += not ok
        results.append({"id": scn["id"], "ok": ok, "site": site, "engine": {k: e[k] for k in ("total_premium", "total_fees")},
                        "steps": log})
        print(f"{'MATCH' if ok else 'DIFF '} {scn['id']}: site {site.get('total_premium')} + {site.get('total_fees')}"
              f" | engine {e['total_premium']} + {e['total_fees']}"
              + (f" | site issues: {site['issues']}" if site.get("issues") else ""))
    if live:
        out = REPORTS / f"{date.today()}.json"
        out.write_text(json.dumps({"date": str(date.today()), "results": results}, indent=1))
        print(f"report: {out.relative_to(ROOT)}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
