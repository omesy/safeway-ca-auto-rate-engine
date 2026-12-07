# Changelog

## API 1.4.0 (engine v6) - 2026-12-06

No filed factor, table, rounding point, fee amount, driver-assignment rule, or
validation/eligibility/confidence/freshness behaviour changed. Walk comparison remains
10/10 anchors, 498/524 points, 8311/8332 lines, 524/524 fees; live walk 11 69/69 with
6/6 eligibility; the three `/v1/examples` match the site to the cent.

### Added

- **`POST /v1/quote/walk`**: accepts a raw walk `risk` object plus a sweep `selections`
  object (optional `axis`/`target` for the harness lag fix, plus the usual quote options).
  Conversion to the canonical `QuoteRequest` lives in `service/walk_adapt.py` (shared with
  `compare_walks.apply_sweep_target`). The response is the normal quote plus
  `input_mapping`: every walk field converted, defaulted or ignored.
- CLI: `python quote.py --walk walks/walk_09/walk.json [--anchor | --point N]`.
- `reports/gap_report.md` / `.json`: explanation of the 26 remaining mismatched points,
  11 skipped points, and recheck≠anchor walks. `/v1/version` exposes `gap_classes` counts.
- `reports/writeup.md`: results, gaps, version log, interface and known limitations.

## API 1.3.1 (engine v6) - 2026-12-06


No filed factor, table, rounding point, fee amount or driver-assignment rule changed. Example prices with
`sr22=no` match API 1.3.

### Breaking

- **`sr22_form` is required when `sr22` is `"yes"`.** Omitting it is `422 invalid_input` on `drivers[i].sr22_form`
  (message: owner or operator $30, broad $60; UW guide p.8). Migration: if you previously sent `sr22=yes` without a
  form and read the fee from `price_ranges`, set `sr22_form` to `owner`, `operator` or `broad` so the headline total
  includes the filing fee.
- **`sr22_form` with `sr22` other than `"yes"` is refused** (`422 invalid_input`: "sr22_form is only valid when sr22 is yes").

### Changed

- **Prior insurance is informational only.** It no longer appears in `missing_inputs_that_could_change_price` (the
  filings contain no prior-insurance factor; walk prices match the filed rate). Unknown/omitted status yields a
  warning that the website claims a discount the filed rates do not contain. Known statuses keep their existing note;
  UW guide p.10 photos/proof remains an underwriting warning when physical damage is priced without proof.
- Quote `summary.fee_lines` lists each fee (policy, fraud, SR-22, …) with its citation, including when the trace is omitted.

## API 1.3 (engine v6) - 2026-12-06

No filed factor, table, rounding point or driver-assignment rule changed. Prices for `sr22=no` with known
prior insurance match API 1.2.1: walk comparison 10/10 anchors, 498/524 points, 8311/8332 lines, 524/524 fees;
live walk 11 69/69 with 6/6 eligibility; the three `/v1/examples` match the site to the cent.

### Breaking

- **`drivers[i].sr22` is required** (`"yes"` | `"no"` | `"unknown"`). Omitting it is `422 invalid_input` naming
  `drivers[i].sr22`. Migration: set `"sr22": "no"` when the driver does not need an SR-22 (the answer recorded on
  every historic walk and the three examples).

### Added

- **SR-22 filing fee** from UW guide (PERR-134905770) p.8: Owner's/Operator's `$30`, Broad Form `$60`. Optional
  `sr22_form`: `"owner"` | `"operator"` | `"broad"`. On `yes` without form type the fee is not invented; it is a
  missing input affecting fees (medium confidence) and, when `price_ranges` is true, `$30` / `$60` scenarios.
  `unknown` likewise. No rating factor, eligibility hit or Good Driver effect — the filings file none.
- **`prior_insurance`**: `{status: continuous|lapsed|none|unknown, proof_available: bool|null}`. Clears the old
  perpetual "prior insurance proof" missing-input caveat when status is known. Filings file no prior-insurance
  discount; the response warns that the website claims one. Carrier / limits / months / lapse_days were dropped
  because the filings never use them (see `docs/rules_sr22_prior_insurance.md`).

### Changed

- Sticky summary: when every coverage is high, shows "All coverages: high confidence" with no cause text.

## API 1.2.1 (engine v6) - 2026-12-06

No filed factor, table, rounding point, driver-assignment rule, eligibility rule, input validation or
`filing_freshness` behaviour changed. Every price is identical to API 1.2.

### Changed

- **CDW confidence is high** when priced per the filed worksheet. The confidence entry records the basis
  (`filed worksheet (manual p.123); live site matched at every deductible in walk 11`); the existing warning
  about the filed rating examples showing CDW as $0 remains. `min_confidence=high` is now attainable for
  complete full-coverage quotes. An unchecked MVR or other input rule still lowers CDW as before.

## API 1.2 (engine v6) - 2026-12-06

No filed factor, table, rounding point, driver-assignment rule, eligibility rule or input validation changed. Every
price is identical to API 1.1: walk comparison 10/10 anchors, 498/524 points, 8311/8332 lines, 524/524 fees; live
walk 11 69/69 with 6/6 eligibility; the three `/v1/examples` match the site to the cent.

### Breaking

- **Confidence no longer reflects filing freshness.** In 1.1 a quote dated after the filing catalog was last checked
  had every coverage capped at medium with a "filing catalog was last checked" cause, so `min_confidence: "high"`
  refused it. Confidence now describes the inputs only: with the shipped catalog (checked 2026-10-02) quotes that
  were medium for that reason alone are high again, and `min_confidence` is no longer affected by freshness.
  Callers that relied on confidence to catch an out-of-date filing should read `filing_freshness` or set
  `require_current_filing`.

### Added

- `filing_freshness` on every quote: `{"status": "current" | "unverified", "catalog_checked", "age_days",
  "quote_after_check", "message", "how_to_refresh"}`. `unverified` when the effective date is after the catalog
  check date, the catalog is more than 30 days old, or the check date is later than today (a data error, logged
  by `engine.rating`). The "newer approved Safeway filing may exist" warning stays, now ending "(see
  filing_freshness)" instead of claiming confidence is capped.
- `require_current_filing: bool = false` on `/v1/quote`; when true and the filing is unverified, 422 with the new
  error code `filing_unverified` (details carry `filing_freshness`).
- `/v1/version` `filing_catalog` gains `future_dated`.

## API 1.1 (engine v6) - 2026-12-06

No filed factor, table, rounding point or driver-assignment rule changed. Every price is identical to API 1.0: walk
comparison 10/10 anchors, 498/524 points, 8311/8332 lines, 524/524 fees; live walk 11 69/69; the three
`/v1/examples` match the site to the cent.

### Breaking

- **One error envelope** for every non-2xx response on every endpoint:
  `{"error": {"code", "message", "fields": [{"path", "code", "message"}], "details"}, "api_version",
  "engine_version", "request_id"}`. It replaces `{"error": "refused", "reason"}`, FastAPI's `{"detail": [...]}` and
  the `HTTPException` bodies of `/v1/filings` and `/v1/vehicles/decode`. Field paths are dotted and indexed
  (`drivers[0].incidents[1].date`). Codes: `invalid_input`, `unsupported_option`, `territory_not_found`,
  `filing_not_transcribed`, `no_filing_in_force`, `ineligible`, `below_min_confidence`, `invalid_vin`,
  `vin_decode_unavailable`, `symbol_unavailable`, `vehicle_not_listed`, `not_found`, `method_not_allowed`,
  `internal_error`. The envelope and examples are in the OpenAPI document. Responses carry `X-Request-Id`.
- `/v1/vehicles/decode` returns 502 `vin_decode_unavailable` (was `decode_failed`).
- **Ineligible risks are refused** (422 `ineligible`) unless the request sets `allow_ineligible: true`, in which
  case the quote is returned with `eligibility.eligible = false` and a warning.
- **Confidence entries are objects**: `{"liability/UM/med": {"level": "medium", "because": ["drivers[0].mvr_checked=false"]}}`
  instead of `"medium"`. A `fees` entry is always present (the old `annual fees` entry is folded into it) and a
  `UMPD` entry appears when UMPD is priced. Confidence is decided in one place (`CONFIDENCE_RULES` in
  `engine/rating.py`) and never depends on `price_ranges`.
- **`missing_inputs_that_could_change_price` items are objects**: `{"input", "affects": [confidence keys]}`.
- **Cross-field validation** refuses impossible inputs with `invalid_input` and a field path: years licensed above
  age minus 16 (California's minimum licensing age), date of birth on/after the effective date, drivers under 15,
  incidents or a mature-driver course dated after the effective date, and effective dates more than 60 days in the
  past (unless `allow_backdated: true`) or more than 12 months ahead (`RATE_ENGINE_MAX_BACKDATE_DAYS`,
  `RATE_ENGINE_MAX_ADVANCE_MONTHS`).

### Added

- Top-level `eligibility: {eligible, reasons: [{code, driver_or_vehicle, name, rule, source, page}]}`. The text in
  `summary.eligibility` is unchanged and equals each reason's `rule`.
- Request options `allow_ineligible`, `allow_backdated`; driver field `good_student` (the yes/no answer when no GPA
  is known; `false` prices not-good-student without a GPA range).
- Filing-catalog freshness: `data/filing_catalog.json` records when the filing list was last checked against SERFF
  (`scripts/serff_watch.py` updates it after a search that finds nothing new). Quotes dated after that carry a
  "newer approved filing may exist" warning and confidence capped at medium. `/v1/version` reports
  `filing_catalog` (with a message when it is over 30 days old) and `quote_date_window`.
- Refused limits say why: 15/30/5, 15/30/10, 25/50/15 and 25/50/25 are below California's 30/60/15 minimum since
  2025-01-01; other values are not filed or not offered.
- `filing.catalog_refreshed` in quote responses; `eligible` on each range scenario.

### Fixed

- Symbol warnings, symbol assumptions, the missing-VIN input and the vehicle's physical-damage confidence entry
  appear only for vehicles carrying comprehensive or collision, and symbol providers (including Verisk) are no longer
  called for liability-only vehicles. The excess-vehicle warning appears only when the excess vehicle carries UMBI,
  UMPD or comprehensive.
- An unchecked MVR, a missing GPA (licensed under 8 years) and a make-level vehicle-group fallback now lower
  confidence on the coverages they affect; previously liability stayed "high".
- The canary scenario "insured-daughter-three-vehicles" records the Good Student "No" answer it gives the site.

### Web page

- Decline banner with UW guide pages and an "Allow ineligible risks" option; sticky price summary; field errors shown
  next to the inputs; single-column layout under 768 px with no horizontal overflow; Years with Safeway kept when an
  example loads; accurate footer about NHTSA vPIC; labels, focus states and `role="alert"` on banners.
