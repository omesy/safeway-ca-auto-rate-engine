"""VIN decoding and physical-damage symbol providers.

Order for each vehicle: caller ISO symbol > licensed vendor (when configured) > the engine's own
fallbacks (symbols observed on the Safeway site, then the filed cost table). NHTSA vPIC is free and
decodes year/make/model/trim from a VIN, but it carries no ISO symbols.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Protocol
from urllib.parse import quote

import httpx

CACHE = Path(__file__).resolve().parent.parent / "data" / "cache" / "vin"
NHTSA_URL = "https://vpic.nhtsa.dot.gov/api/vehicles/DecodeVinValuesExtended/{vin}?format=json"


class VinDecodeError(Exception):
    pass


@dataclass
class Decoded:
    year: int
    make: str
    model: str
    trim: str | None
    body: str | None
    source: str


class VinDecoder(Protocol):
    def decode(self, vin: str) -> Decoded: ...


class NhtsaDecoder:
    """NHTSA vPIC DecodeVinValuesExtended, cached on disk per VIN."""

    def __init__(self, cache_dir: Path = CACHE, timeout: float = 8.0, client: httpx.Client | None = None):
        self.cache_dir, self.timeout, self.client = cache_dir, timeout, client

    def _fetch(self, vin: str) -> dict:
        p = self.cache_dir / f"{vin}.json"
        if p.exists():
            return json.loads(p.read_text())
        try:
            c = self.client or httpx.Client(timeout=self.timeout)
            r = c.get(NHTSA_URL.format(vin=vin))
            r.raise_for_status()
            row = r.json()["Results"][0]
        except (httpx.HTTPError, KeyError, IndexError, ValueError) as e:
            raise VinDecodeError(f"NHTSA vPIC lookup failed for {vin}: {e}") from e
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(row, indent=1))
        return row

    def decode(self, vin: str) -> Decoded:
        row = self._fetch(vin)
        year, make, model = row.get("ModelYear"), row.get("Make"), row.get("Model")
        if not (year and make and model):
            raise VinDecodeError(f"NHTSA vPIC could not decode {vin}: {row.get('ErrorText') or 'no year/make/model'}")
        trim = row.get("Trim") or None  # "Series" often holds factory model codes (e.g. Toyota "ZVW51L"), not a trim
        return Decoded(int(year), make.upper(), model.upper(), trim.upper() if trim else None,
                       row.get("BodyClass") or None, "NHTSA vPIC DecodeVinValuesExtended")


@dataclass
class SymbolResult:
    comp: int
    coll: int
    source: str


class SymbolProvider(Protocol):
    name: str

    def lookup(self, vin: str | None, year: int, make: str, model: str, trim: str | None,
               effective: date | None = None) -> SymbolResult | None: ...


class SymbolLookupError(Exception):
    """A configured provider failed; the quote falls back to the next source and warns."""


def _dig(body, path: str):
    for part in path.split("."):
        if isinstance(body, list):
            body = body[int(part)] if part.isdigit() and int(part) < len(body) else None
        elif isinstance(body, dict):
            body = body.get(part)
        else:
            return None
    return body


@dataclass
class VendorConfig:
    """How to call a licensed ISO symbol vendor. Every field can be set from SYMBOL_VENDOR_* env vars.

    `url` may contain {vin}, {year}, {make}, {model}, {trim}. GET sends nothing else; POST sends a JSON body
    {"vin", "year", "make", "model", "trim"}. Field paths are dotted ("results.0.isoComp"). Vendors that
    return one symbol for older vehicles set `symbol_field`; it is used when comp/coll are absent.
    """
    url: str | None = None
    api_key: str | None = None
    method: str = "POST"
    auth_header: str = "Authorization"
    auth_scheme: str = "Bearer"
    comp_field: str = "comp_symbol"
    coll_field: str = "coll_symbol"
    symbol_field: str | None = "symbol"
    timeout: float = 8.0
    retries: int = 1
    cache_dir: Path | None = None
    label: str = "licensed vendor"

    @classmethod
    def from_env(cls, env=os.environ) -> "VendorConfig":
        g = lambda k, d=None: env.get(f"SYMBOL_VENDOR_{k}") or d  # noqa: E731
        return cls(url=g("URL"), api_key=g("KEY"), method=g("METHOD", "POST").upper(),
                   auth_header=g("AUTH_HEADER", "Authorization"), auth_scheme=g("AUTH_SCHEME", "Bearer"),
                   comp_field=g("COMP_FIELD", "comp_symbol"), coll_field=g("COLL_FIELD", "coll_symbol"),
                   symbol_field=g("SYMBOL_FIELD", "symbol"), timeout=float(g("TIMEOUT", "8")),
                   retries=int(g("RETRIES", "1")), cache_dir=Path(g("CACHE_DIR")) if g("CACHE_DIR") else None,
                   label=g("LABEL", "licensed vendor"))


class VendorSymbolProvider:
    """Adapter for a licensed ISO symbol source (e.g. Verisk ISO symbols through a VIN data vendor).

    Inactive until SYMBOL_VENDOR_URL is set. A failed call raises SymbolLookupError after `retries`;
    "no symbol for this VIN" (404, or no symbol fields in the response) returns None. Results are cached
    on disk only when SYMBOL_VENDOR_CACHE_DIR is set: check the licence before enabling it.
    """
    name = "vendor"

    def __init__(self, url: str | None = None, api_key: str | None = None, client: httpx.Client | None = None,
                 config: VendorConfig | None = None):
        self.cfg = config or VendorConfig.from_env()
        if url is not None:
            self.cfg.url = url
        if api_key is not None:
            self.cfg.api_key = api_key
        self.client = client

    @property
    def configured(self) -> bool:
        return bool(self.cfg.url)

    def _call(self, vin, year, make, model, trim) -> httpx.Response:
        cfg = self.cfg
        fields = {"vin": vin, "year": year, "make": make, "model": model, "trim": trim}
        url = cfg.url.format(**{k: quote("" if v is None else str(v), safe="") for k, v in fields.items()})
        headers = {"Accept": "application/json"}
        if cfg.api_key:
            headers[cfg.auth_header] = f"{cfg.auth_scheme} {cfg.api_key}".strip()
        c = self.client or httpx.Client(timeout=cfg.timeout)
        last = None
        for _ in range(cfg.retries + 1):
            try:
                r = c.request(cfg.method, url, headers=headers, json=fields if cfg.method == "POST" else None)
                if r.status_code < 500:
                    return r
                last = f"HTTP {r.status_code}"
            except httpx.HTTPError as e:
                last = f"{type(e).__name__}: {e}"
        raise SymbolLookupError(f"{cfg.label} unavailable ({last})")

    def _parse(self, body) -> SymbolResult | None:
        cfg = self.cfg
        comp, coll = _dig(body, cfg.comp_field), _dig(body, cfg.coll_field)
        if (comp is None or coll is None) and cfg.symbol_field:
            one = _dig(body, cfg.symbol_field)
            comp, coll = (one, one) if one is not None else (comp, coll)
        if comp is None or coll is None:
            return None
        try:
            return SymbolResult(int(comp), int(coll), cfg.label)
        except (TypeError, ValueError) as e:
            raise SymbolLookupError(f"{cfg.label} returned a non-numeric symbol ({comp!r}, {coll!r})") from e

    def lookup(self, vin, year, make, model, trim, effective=None):
        if not self.configured or not vin:
            return None
        cached = self.cfg.cache_dir / f"{vin}.json" if self.cfg.cache_dir else None
        if cached and cached.exists():
            return self._parse(json.loads(cached.read_text()))
        r = self._call(vin, year, make, model, trim)
        if r.status_code == 404:
            return None
        if r.status_code >= 400:
            raise SymbolLookupError(f"{self.cfg.label} refused the request (HTTP {r.status_code})")
        try:
            body = r.json()
        except ValueError as e:
            raise SymbolLookupError(f"{self.cfg.label} returned non-JSON") from e
        res = self._parse(body)
        if cached and res:
            cached.parent.mkdir(parents=True, exist_ok=True)
            cached.write_text(json.dumps(body))
        return res


def default_providers() -> list:
    from .verisk import VeriskSymbolProvider
    return [VeriskSymbolProvider(), VendorSymbolProvider()]
