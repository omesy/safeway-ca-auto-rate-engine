"""Check the Verisk ISO symbol connection for a few VINs and show the raw responses.

  export VERISK_CONSUMER_KEY=... VERISK_CONSUMER_SECRET=... VERISK_ORG_ID=... VERISK_SHIP_ID=...   # VERISK_ENV=uat
  .venv/bin/python scripts/vendor_check.py <VIN> [<VIN> ...] [--effective YYYY-MM-DD] [--raw]

For each VIN: NHTSA decodes the model year (which picks Risk Analyzer for 2011+ or VINMASTER for older),
the request body is printed, then Verisk's HTTP status, the symbols the service would use, and with --raw
the full response. If symbols are not found or are ambiguous, read the raw response and pin the field names
with VERISK_COMP_FIELD / VERISK_COLL_FIELD / VERISK_PD_FIELD. A 400 on every call: try VERISK_WRAP_REQUEST=1.
Exit code 0 when every VIN returned symbols.
"""
from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from service.symbols import NhtsaDecoder, SymbolLookupError, VinDecodeError  # noqa: E402
from service.verisk import VeriskSymbolProvider  # noqa: E402


def _redact(msg: dict) -> dict:
    s = json.loads(json.dumps(msg))
    auth = (s.get("Request", s)).get("Header", {}).get("Authorization", {})
    for k in auth:
        auth[k] = auth[k][:2] + "***" if auth[k] else auth[k]
    return s


def main(argv, provider=None, decoder=None) -> int:
    args = [a for a in argv[1:] if not a.startswith("--")]
    eff = date.fromisoformat(argv[argv.index("--effective") + 1]) if "--effective" in argv else None
    if eff:
        args.remove(str(eff))
    if not args:
        print(__doc__)
        return 2
    v = provider or VeriskSymbolProvider()
    if not v.configured:
        print("Verisk is not configured: set VERISK_CONSUMER_KEY, VERISK_CONSUMER_SECRET, VERISK_ORG_ID, VERISK_SHIP_ID.")
        return 2
    dec = decoder or NhtsaDecoder()
    print(f"Verisk {v.cfg.env.upper()} {v.cfg.base}  effective {eff or date.today()}")
    ok = 0
    for vin in args:
        vin = vin.upper()
        try:
            d = dec.decode(vin)
        except VinDecodeError as e:
            print(f"\n{vin}: {e}")
            continue
        path, msg = v.request_body(vin, d.year, eff)
        print(f"\n{vin}: {d.year} {d.make} {d.model}  -> POST {path}\n  request {json.dumps(_redact(msg))}")
        try:
            _, status, body = v.call(vin, d.year, eff)
            print(f"  HTTP {status}")
            if "--raw" in argv:
                print("  " + json.dumps(body, indent=1).replace("\n", "\n  "))
            res = v.parse(body, d.year) if status < 400 and isinstance(body, (dict, list)) else None
        except SymbolLookupError as e:
            print(f"  ERROR {e}")
            continue
        if res:
            ok += 1
            print(f"  symbols comp {res.comp} / coll {res.coll}  ({res.source})")
        else:
            print("  no symbols found in the response" + ("" if "--raw" in argv else " (rerun with --raw)"))
    print(f"\n{ok} / {len(args)} VINs returned symbols")
    return 0 if ok == len(args) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
