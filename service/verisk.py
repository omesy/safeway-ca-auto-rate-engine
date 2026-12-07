"""Verisk ISO symbols through the Verisk Underwriting API gateway (gateway.verisk.com).

Model years 2011 and later: ISO Risk Analyzer Personal Auto Symbols, VIN Search v3 (separate comprehensive
and collision symbols, California values with StateCode=CA). 2010 and older: VINMASTER VIN Search v1
(VSR physical damage symbol). This matches the manual's symbol tables (1989 & older, 1990-2010, 2011+).

Documented (gateway.verisk.com/docs): OAuth client-credentials token at /token (Basic consumer key:secret,
valid about 60 minutes), the endpoints, Bearer auth, OrgId/ShipId at Header.Authorization, the Body fields.
Not public: the response schema (Verisk sends it to subscribers). Symbol fields are therefore found by name
(see _COMP / _COLL / _PD) and can be pinned with VERISK_COMP_FIELD / VERISK_COLL_FIELD / VERISK_PD_FIELD.
Run scripts/vendor_check.py on the first UAT credentials to see real responses.
"""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import httpx

from .symbols import SymbolLookupError, SymbolResult

BASE = {"uat": "https://gatewayuat.verisk.com", "prod": "https://gateway.verisk.com"}
RAPA_PATH = "/rating/riskanalyzerpersonalauto/vin/search/v3"
VINMASTER_PATH = "/rating/vinmaster/vinsearch/v1"
RAPA_FIRST_YEAR = 2011

_COMP = re.compile(r"comp.*symbol|symbol.*comp", re.I)
_COLL = re.compile(r"coll.*symbol|symbol.*coll", re.I)
_PD = re.compile(r"physical.?damage.*symbol|^(vsr)?symbol$", re.I)
_NOT_SYMBOL = re.compile(r"relativ|descr|lpmp|liab|pip|med|bodily|date|indicator|year", re.I)
_INTERIM = re.compile(r"interim", re.I)


@dataclass
class VeriskConfig:
    consumer_key: str | None = None
    consumer_secret: str | None = None
    org_id: str | None = None
    ship_id: str | None = None
    env: str = "uat"
    base_url: str | None = None
    state: str = "CA"
    wrap_request: bool = False
    comp_field: str | None = None
    coll_field: str | None = None
    pd_field: str | None = None
    timeout: float = 10.0
    retries: int = 1
    cache_dir: Path | None = None

    @classmethod
    def from_env(cls, env=os.environ) -> "VeriskConfig":
        g = lambda k, d=None: env.get(f"VERISK_{k}") or d  # noqa: E731
        return cls(consumer_key=g("CONSUMER_KEY"), consumer_secret=g("CONSUMER_SECRET"), org_id=g("ORG_ID"),
                   ship_id=g("SHIP_ID"), env=g("ENV", "uat").lower(), base_url=g("BASE_URL"), state=g("STATE", "CA"),
                   wrap_request=g("WRAP_REQUEST", "0") in ("1", "true", "yes"), comp_field=g("COMP_FIELD"),
                   coll_field=g("COLL_FIELD"), pd_field=g("PD_FIELD"), timeout=float(g("TIMEOUT", "10")),
                   retries=int(g("RETRIES", "1")), cache_dir=Path(g("CACHE_DIR")) if g("CACHE_DIR") else None)

    @property
    def base(self) -> str:
        return (self.base_url or BASE[self.env]).rstrip("/")


def _records(node):
    """Every dict in the response, depth first (vehicle records may be nested or in arrays)."""
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _records(v)
    elif isinstance(node, list):
        for v in node:
            yield from _records(v)


def _pick(rec: dict, exact: str | None, pattern: re.Pattern):
    if exact:
        return rec.get(exact)
    hits = {k: v for k, v in rec.items() if pattern.search(k) and not _NOT_SYMBOL.search(k)
            and isinstance(v, (str, int)) and str(v).strip()}
    if len(hits) > 1:
        raise SymbolLookupError(f"Verisk response has several candidate symbol fields {sorted(hits)}; "
                                "set VERISK_COMP_FIELD / VERISK_COLL_FIELD / VERISK_PD_FIELD")
    return next(iter(hits.values()), None)


def _num(v, what):
    try:
        return int(str(v).strip())
    except ValueError as e:
        raise SymbolLookupError(f"Verisk returned a non-numeric {what} symbol {v!r}") from e


class VeriskSymbolProvider:
    name = "verisk"

    def __init__(self, config: VeriskConfig | None = None, client: httpx.Client | None = None, clock=time.monotonic):
        self.cfg = config or VeriskConfig.from_env()
        self.client, self.clock = client, clock
        self._token, self._expires = None, 0.0

    @property
    def configured(self) -> bool:
        c = self.cfg
        return bool(c.consumer_key and c.consumer_secret and c.org_id and c.ship_id)

    def _http(self) -> httpx.Client:
        if self.client is None:
            self.client = httpx.Client(timeout=self.cfg.timeout)
        return self.client

    def _access_token(self) -> str:
        if self._token and self.clock() < self._expires:
            return self._token
        try:
            r = self._http().post(f"{self.cfg.base}/token", data={"grant_type": "client_credentials"},
                                  auth=(self.cfg.consumer_key, self.cfg.consumer_secret),
                                  headers={"Accept": "application/json"})
        except httpx.HTTPError as e:
            raise SymbolLookupError(f"Verisk token service unavailable ({type(e).__name__})") from e
        if r.status_code != 200:
            raise SymbolLookupError(f"Verisk token service refused the credentials (HTTP {r.status_code})")
        body = r.json()
        self._token = body["access_token"]
        self._expires = self.clock() + max(int(body.get("expires_in", 3600)) - 60, 30)
        return self._token

    def request_body(self, vin: str, year: int, effective: date | None) -> tuple[str, dict]:
        c = self.cfg
        header = {"Authorization": {"OrgId": c.org_id, "ShipId": c.ship_id}, "Quoteback": vin}
        eff = (effective or date.today()).strftime("%Y%m%d")
        if year >= RAPA_FIRST_YEAR:
            path, body = RAPA_PATH, {"VIN": vin, "ModelYear": str(year), "StateCode": c.state, "EffectiveDate": eff}
        else:
            path, body = VINMASTER_PATH, {"VIN": vin, "Year": str(year), "EffectiveDate": eff}
        msg = {"Header": header, "Body": body}
        return path, ({"Request": msg} if c.wrap_request else msg)

    def call(self, vin: str, year: int, effective: date | None = None) -> tuple[str, int, object]:
        """POST the symbol search; returns (path, status, parsed JSON or text). Used by lookup and vendor_check."""
        path, msg = self.request_body(vin, year, effective)
        last = None
        for attempt in range(self.cfg.retries + 2):
            headers = {"Authorization": f"Bearer {self._access_token()}", "Accept": "application/json"}
            try:
                r = self._http().post(self.cfg.base + path, json=msg, headers=headers)
            except httpx.HTTPError as e:
                last = f"{type(e).__name__}: {e}"
                continue
            if r.status_code == 401 and attempt == 0:
                self._token = None
                continue
            if r.status_code >= 500:
                last = f"HTTP {r.status_code}"
                continue
            try:
                return path, r.status_code, r.json()
            except ValueError:
                return path, r.status_code, r.text
        raise SymbolLookupError(f"Verisk symbol search unavailable ({last})")

    def parse(self, body, year: int) -> SymbolResult | None:
        c, found = self.cfg, {}
        for rec in _records(body):
            comp, coll = _pick(rec, c.comp_field, _COMP), _pick(rec, c.coll_field, _COLL)
            if comp is None or coll is None:
                pd = _pick(rec, c.pd_field, _PD)
                if pd is None:
                    continue
                comp = coll = pd
            interim = any(_INTERIM.search(k) and str(v).strip().upper() == "Y" for k, v in rec.items())
            found[(_num(comp, "comprehensive"), _num(coll, "collision"))] = interim
        if not found:
            return None
        if len(found) > 1:
            raise SymbolLookupError("Verisk returned several vehicle records with different symbols "
                                    f"{sorted(found)}; pass iso_symbol for the exact vehicle")
        (comp, coll), interim = next(iter(found.items()))
        product = "ISO Risk Analyzer" if year >= RAPA_FIRST_YEAR else "VINMASTER"
        return SymbolResult(comp, coll, f"Verisk {product}" + (" (interim: prior model year match)" if interim else ""))

    def lookup(self, vin, year, make, model, trim, effective=None):
        if not self.configured or not vin:
            return None
        cached = self.cfg.cache_dir / f"{vin}_{(effective or date.today()):%Y%m%d}.json" if self.cfg.cache_dir else None
        if cached and cached.exists():
            return self.parse(json.loads(cached.read_text()), year)
        path, status, body = self.call(vin, year, effective)
        if status == 404:
            return None
        if status >= 400:
            raise SymbolLookupError(f"Verisk refused the symbol search (HTTP {status}): {str(body)[:200]}")
        if not isinstance(body, (dict, list)):
            raise SymbolLookupError("Verisk returned non-JSON")
        res = self.parse(body, year)
        if cached and res:
            cached.parent.mkdir(parents=True, exist_ok=True)
            cached.write_text(json.dumps(body))
        return res
