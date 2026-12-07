# Safeway CA personal auto rate engine (first concept)

Reproduces Safeway Insurance Company (NAIC 12521) California personal auto quotes
from its filed rating manual (PERR-134856483, eff. 2026-07-01) and underwriting
guide (PERR-134905770). Every number carries a trace back to table, page and filing.

## Use

    python quote.py examples/walk_09_profile.json examples/walk_09_selections.json        # readable worksheet
    python quote.py examples/walk_09_profile.json examples/walk_09_selections.json --json # full quote + trace
    python quote.py --walk input_source/walks/walk_09/walk.json --anchor               # raw walk risk path
    python compare_walks.py <path>/walks results.json   # line-by-line check vs all walks
    # gap write-up: reports/gap_report.md · plan write-up: reports/writeup.md

    python tests/test_filed_examples.py                 # filing's own worked example (manual p.123)
    python tests/test_engine_contract.py                # walk 09 anchor, filing resolver, refusals, Phase 2 rules
    python tests/test_rating_examples.py                # filed Rating Examples 1, 2, 3A, 3B
    python analysis/prove_phase2.py                     # provenance, rule text, independent recompute
    python analysis/live_walk11.py                      # Phase 2 features vs live site prices (walk 11)
    python quote.py profile.json selections.json --annual --renewal-years 2
    .venv/bin/uvicorn service.app:app                   # Phase 3 HTTP service (see below)
    .venv/bin/python -m pytest tests                    # all tests: engine, service, errors, monitor, Verisk, UI (Playwright)
    .venv/bin/python scripts/accuracy_check.py          # accuracy guardrail: walks, live walk 11, /v1/examples (exit 1 on regression)

`engine.rating.quote(risk, selections, min_confidence="high", term_months=6, renewal_years=None)`
refuses (`ConfidenceRefusal`) any quote with a coverage whose confidence is below the caller's threshold.
Other refusals raise `RatingRefusal` with a machine-readable `code` and the input `path`; both subclass
`ValueError`. See [CHANGELOG.md](CHANGELOG.md) for API changes.

Driver inputs beyond the walk profile: `Violations` / `Losses` as lists of
`{"Type": "speeding" | "DUI" | "accident" | ..., "Date": "YYYY-MM-DD", "Amount": paid, "AtFault": bool}`,
`Points` (caller-supplied surcharge points, overrides the count), `GoodDriver`,
`GPA`, `DefensiveCourseDate`. Vehicle inputs: `ISOSymbol` (number, or `{"COMP", "COLL"}`),
`Symbols` (factors), `Salvaged`, `Modified`, `Use` = pleasure / commute / business / artisan.
Policy input: `RenewalYears`.

Python 3.10+, standard library only. `pdftotext` (poppler) is needed only to
re-run `extract/extract_manual.py` and `extract/extract_factors.py`.

## Current results (all 10 walks)

Engine v6 against `input_source/walks` (identical to v5 on all 535 points) (`python compare_walks.py input_source/walks results.json`):

- Anchors exact on every line and total: 10 / 10
- Sweep points exact: 498 / 524 priced (8,311 / 8,332 lines); fees 524 / 524
- Remaining 26 points are classified automatically (`gap_class` in results.json, with
  the point's screenshot path):
  - 20 stale capture: the site priced an earlier option. Four of these were ambiguous
    by price alone; their screenshots (analysis/screenshot_checks.json) show the clicked
    radio button differs from the option the page applied.
  - 5 site total inconsistent: every line matches, but the site's displayed total
    does not equal the sum of its own lines.
  - 1 rounding residual: walk 06 Collision at $2,000, site 173 vs engine 172. No
    filed factor or symbol value reproduces it; it needs a factor of at least 0.65016
    against the filed 0.65.
- 523 / 524 points are exact or explained by capture errors.

v5 changes over v4: driver assignment ranks vehicles by their highest cell and
drivers by premium on the top vehicle (ties broken on the next vehicle), which fits
419 / 419 informative points (`analysis/assignment_search.py`); the Comp/Coll
deductible factor is applied after the vehicle factor, as the site does (same filed
worksheet totals, fixes three 623-vs-624 points); and the harness resets the previous
lever to its anchor value when the recorder lagged.

v6 (Phase 2) adds, all from the manual and underwriting guide:

- Surcharge points from violations and accidents (manual p.8: minor 1, PD accident 3,
  BI accident 4, major 6 then 7), experience periods (3 years; 10 for majors), PD
  accidents paid $1,000 or less and not-at-fault accidents not charged, 14+ cap.
- Good Driver qualification (UW guide p.5): 3+ years licensed, at most 1 DMV point,
  no BI accident, at most one PD accident, no two-point conviction in 3 years, no DUI in 10.
- Mature driver discount (age 55+, course within 3 years, no incidents since).
- Symbol tables for 1989 & older, 1990-2010 and 2011+; caller ISO symbols; model
  years beyond 2029 extrapolated with the filed "subsequent years" growth; 1983 & prior.
- Excess vehicles (more vehicles than drivers) on the filed Excess / NO DRIVER rows.
- Renewal discount and renewal policy fees; annual term (x2 per line, annual fees).
- CDW (only with collision, factor by collision deductible) and UMPD (only without
  collision); the "all vehicles or none" rule 7 is applied by adding CDW or UMPD to
  the other vehicles, as the live site does.
- Business / artisan usage (with an underwriting-review warning), salvaged and modified
  vehicle surcharges, and refusal of limits that are filed but no longer offered
  (anything below 30/60/15; e.g. 15/30/5).

`data/PERR-134856483/factors.json` is now generated from the PDF by
`extract/extract_factors.py` (pages 1-8) merged with `uw_rules.json` (guide-only rules);
a test checks it against the earlier hand transcription.

### Proof of Phase 2 (`python3 analysis/prove_phase2.py` → `analysis/phase2_proof.md`)

- Provenance: 1,810 factor values and 304 table rows (all seven coverages, in order) are
  printed on the manual page each table cites. The exceptions are the symbol 29 erratum
  and the open-ended mileage bounds.
- Rule text: 30 encoded rules are quoted from the in-force guide (unmarked
  PERR-134905770) or the manual, including the p.123 rounding points and the annual
  x2.0 multiplier. One more check confirms the engine doesn't use the one rule the
  in-force guide deleted.
- Independent recompute: 17 scenarios, one or more per Phase 2 feature, re-priced
  by a second worksheet implementation with driver classes typed in by hand. Every line
  equals the engine.
- Negative controls: five deliberate errors (corrupted factors, wrong points, wrong
  Good Driver flag, missing mature discount) are all caught.
- Filed sample p.123 also reproduces the annual figures (1,852 / 210 / 758).

Findings from the proof, fixed in the engine:
- the Good Driver 10-year bar also covers evading (VC 2800.2) and vehicular manslaughter;
- good student applies only to the named insured or single relatives;
- underwriting acceptability (unacceptable drivers and vehicles, guide p.2) is now
  reported in an `eligibility` field;
- the "modified vehicles cannot use ISO symbols" sentence was deleted in the in-force
  guide, so the engine no longer cites it.

Disclosed, not changed:
- The manual's "Excess" experience row is not the lowest for UMBI, UMPD or COMP,
  although the guide says excess vehicles get the "lowest factors". The engine uses the
  manual row and warns.
- The guide's rental premiums ($9/13/19/23 and $12/19/23/30) differ from the manual's
  (p.7, $10/14/20/25 and $13/20/25/32). The engine uses the manual, which the walks match.
- PERR-134905770 was approved effective 2026-07-10, but the guide's cover says
  August 1, 2026. Quotes dated in between get a warning.

### Live walk 11 (`python3 analysis/live_walk11.py` → `analysis/live_walk11_results.json`)

Phase 2 features priced on the public quote site (quotes only, synthetic data; evidence in
`input_source/live_walks/walk_11/`): 69 / 69 site prices and 6 / 6 eligibility outcomes match.
Confirmed live: CDW and UMPD at every deductible, rental, limits, mature driver, minor
violations and Good Driver loss at 2 DMV points, a major violation refused, LoJack,
salvaged, modified (accepted for a Good Driver), all usages, the 1990-2010 symbol table,
excess vehicles on the Excess rows (Good Driver only if all drivers are), two-driver
assignment, and a full two-driver / three-vehicle quote line by line.

Engine changes from the live walks:
- Raw premium is rounded to thousandths, not the worksheet's cents (fits walk 11 and walk 05).
- Rule 7 applied (see above); business use is a referral warning, not a refusal (the site prices it).
- Per-incident `Points` / `DMVPoints` overrides on violations, because the site rates accident
  conviction codes 1 ("no bodily injury") or 2 ("at fault") points, as filed Example 1 does, not
  the 3 in manual p.8. With the p.8 schedule the engine says $3,965; the site charges $2,391.
- A vehicle over 15 model years old with collision and no value supplied is unacceptable unless
  Good-Driver driven (site: "unable to offer Physical Damage Coverage for this category of
  vehicle"); comprehensive alone is priced, with a warning.
- Good Student Medical Payments uses -0.159, not the manual's printed (0.160) (p.6, all three
  2026 manual versions). With -0.160 the engine was $1 low on every two-vehicle Good Student
  quote. Removing coverages one at a time put the gap in MED, and a second quote with the
  student as the only driver (one and two vehicles, MED $500 / $1,000 / $2,000, line premiums
  visible) pinned the factor: all 8 Good Student prices fit only -0.1591 to -0.1583. The engine
  keeps the filed table and applies this value from `SITE_OBSERVED_FACTORS`, recorded in the
  quote's assumptions and trace.

Not testable online: the annual term and renewal discount are not offered, and the
self-reported accident count is not rated. The site shows "A Rating Error has Occurred" (line premiums hidden) when a child on a
two-driver policy is marked Good Student; it doesn't when the student is the named insured.

### Filed rating examples

The arithmetic of all four filed examples reproduces exactly ($1,666, $938, $1,812 + $877).
Every factor they print matches our tables for their stated inputs, except where the
examples contradict the manual (asserted in `tests/test_rating_examples.py`):

- Example 1 counts a PD accident as 1 point; manual p.8 says 3. The engine follows the
  manual and lists this as an assumption.
- Example 1 uses 15/30/5 liability, which expired 2024-12-31; the engine refuses it.
- Examples 2 and 3 round the CDW base to whole dollars ($0); the worksheet (p.123) rounds
  it to thousandths. The engine follows the worksheet and rates CDW at high confidence, with a warning that the filed examples show $0.
- Example 3B rates the married driver licensed 28 years with the single 14-24 year rows,
  the Prius as car type 8 (filed list: group 18), and comprehensive anti-theft as 0.000.

## Phase 3: production interface

The engine and its scripts still need only the standard library. The service and the
monitoring scripts run in a virtualenv:

    python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
    .venv/bin/playwright install chromium               # only for canary_walk.py --walk
    .venv/bin/uvicorn service.app:app --port 8000

### Web page (`service/ui/index.html`, served at http://127.0.0.1:8000/)

A single page for people who want to see how a quote is built. On the left is the quote form:
policy, drivers (with violations and accidents), vehicles with their own coverages, policy
coverages, and options. A VIN can be decoded live with NHTSA. Examples load quotes that were also
priced on Safeway's website. On the right, the quote is shown as eight steps, each marked done (✓),
needs attention (!) or failed (✕):

1. Check the inputs: validation errors are listed field by field, and the field policy explains
   what is refused, assumed or priced as a range.
2. Identify each vehicle: where its identity and ISO symbol came from, and any assumed symbol.
3. Pick the filing in force: the rate filing and underwriting guide used, and why other Safeway
   filings are not used.
4. Assess the drivers: points and Good Driver status with the rule cited, driver assignment,
   and underwriting acceptability.
5. Price each coverage: premium per coverage per vehicle. Click one to see every worksheet factor,
   the running result and the manual page it comes from.
6. Add policy fees.
7. Flag what is uncertain: confidence by coverage, assumptions, inputs that could still change
   the price, warnings.
8. Final price: total, policy lines, the price range when inputs were missing, and for an
   unedited example, whether Safeway's site charged the same.

A sticky summary at the top of the results column shows the total, premium + fees, term,
eligibility, the lowest confidence with its cause, the price range, and for an unedited example
whether it matches Safeway's site (or the dollar difference). A risk the underwriting guide declines
is refused with a banner listing the reasons and UW guide pages; "Allow ineligible risks" under
Options prices it anyway, with the banner kept above the price. A refused quote stops at the step
that failed; input errors are also shown next to the offending input. The layout is a single column
below 768 px. The raw request and response can be viewed, downloaded, or copied as a curl command.
The page uses no external libraries. Prices are computed locally; VIN decoding sends only the VIN to
NHTSA (vPIC); nothing is sent to Safeway.

### HTTP service (`service/`, FastAPI + pydantic)

| Endpoint | Returns |
| --- | --- |
| `POST /v1/quote?include_trace=false` | summary, price range, assumptions, warnings, filing; trace on request |
| `POST /v1/quote/walk` | same as `/v1/quote`, from a raw walk `risk` + `selections` (optional `axis`/`target`); adds `input_mapping` |
| `GET /v1/vehicles/decode/{vin}` | year/make/model/trim from NHTSA vPIC, and the ISO symbol the providers would use |
| `GET /v1/filings?effective=YYYY-MM-DD` | rate filing and class plan in force on that date |
| `GET /v1/version` | engine version, filings, filing-catalog freshness, quote date window, live-site match count, field policy, gap_classes |
| `GET /v1/health` | liveness |
| `GET /v1/examples` | ready-made requests with the price Safeway's site showed for each |
| `GET /` | the web page above |

The request body for `/v1/quote` is the canonical schema in `service/schema.py` (unknown fields are rejected).
`POST /v1/quote/walk` takes the walk.json `risk` object and a sweep point's `selections` unmodified
(`service/walk_adapt.py` converts them and lists every mapped/defaulted/ignored field in `input_mapping`).
`examples/canonical_walk11_full.json` is the walk 11 full-coverage quote and returns
$1,846.00 + $33.76, as the site does. Each response, and the `X-API-Version`, `X-Engine-Version`,
`X-Rate-Filing` and `X-Class-Plan` headers, carries the API version, engine release and filings used.
`request_id` hashes the normalised request with the API and engine versions, so the same input
on the same release always gives the same id. API version is **1.4.0**.

Missing inputs follow `FIELD_POLICY` (`service/quoting.py`, also served by `/v1/version`):

- Refused (HTTP 422 with the error envelope below): no years licensed; no vehicle
  identity; a ZIP outside the filed territories; limits or deductibles not filed or no longer
  offered; comprehensive/collision with no ISO symbol, no observed symbol and no cost; anything
  below `min_confidence`; a risk the underwriting guide declines (unless `allow_ineligible`); an
  unverified filing when `require_current_filing` is set.
- Assumed (listed in `assumptions`): marital status other than married rates as single; with no
  VIN symbol, the symbol observed on the Safeway site for that year/make/model; renewal_years 0
  is new business.
- Priced as a range (`ranges` plus a combined `price_range` low/high; turn off with
  `price_ranges: false`): a missing GPA for a driver licensed under 8 years adds a good-student
  scenario; no MVR (`mvr_checked` false, no incidents) adds a one-minor-violation scenario.

**Errors.** Every non-2xx response on every endpoint is
`{"error": {"code", "message", "fields": [{"path", "code", "message"}], "details"}, "api_version",
"engine_version", "request_id"}`, with paths such as `drivers[0].incidents[1].date`. Codes:
`invalid_input`, `unsupported_option` (the field message says why, e.g. 25/50/15 is below California's
30/60/15 minimum since 2025-01-01), `territory_not_found`, `filing_not_transcribed`, `no_filing_in_force`,
`ineligible`, `below_min_confidence`, `filing_unverified`, `invalid_vin`, `vin_decode_unavailable`, `symbol_unavailable`,
`vehicle_not_listed`, `not_found`, `method_not_allowed`, `internal_error` (`service/errors.py`; documented
with examples in `/docs`).

**Eligibility.** Every quote has `eligibility: {eligible, reasons: [{code, driver_or_vehicle, rule,
source, page}]}` from the underwriting guide's Unacceptable Drivers / Vehicles rules (UW guide p.2).
An ineligible risk is refused with `ineligible` unless the request sets `allow_ineligible: true`.

**Confidence.** Each entry in `summary.confidence` is `{level, because}`. `CONFIDENCE_RULES`
(`engine/rating.py`) is the only place that decides it: an unchecked MVR lowers every coverage on that
driver's vehicles and the fees to medium; a missing GPA (licensed under 8 years) lowers that driver's
vehicles to medium; a make-level vehicle-group fallback lowers that vehicle to medium; a symbol
observed on the site is medium and a cost-table symbol low for comp/coll. Confidence is about the
inputs only: filing freshness never lowers it (see below). `price_ranges` never changes
confidence. Each item in `missing_inputs_that_could_change_price` lists the confidence keys it affects.

**Validation.** Impossible inputs are refused with `invalid_input` and the field path: years licensed
above age minus 16 (California's minimum licensing age, `service/validation.py`), a date of birth on or
after the effective date, drivers under 15, incidents or a mature-driver course after the effective
date, and effective dates more than 60 days ago (unless `allow_backdated: true`) or more than 12 months
ahead (`RATE_ENGINE_MAX_BACKDATE_DAYS`, `RATE_ENGINE_MAX_ADVANCE_MONTHS`).

**SR-22.** Each driver requires `sr22` (`yes`/`no`/`unknown`). The only filed effect is the UW guide p.8 filing fee ($30 Owner's or Operator's, $60 Broad Form) via optional `sr22_form`; there is no rating factor. `unknown` or `yes` without form type lowers fee confidence and, with `price_ranges`, shows the $30/$60 scenarios.

**Prior insurance.** Optional `prior_insurance: {status, proof_available}` is informational only (not a missing price input). The website claims proof unlocks a discount; PERR-134856483 / PERR-134905770 file none, so the premium is unchanged and a warning says so.

**Filing freshness.** `data/filing_catalog.json` records when the filing list was last checked against
SERFF (currently 2026-10-02). Every quote carries `filing_freshness: {status, catalog_checked, age_days,
quote_after_check, message, how_to_refresh}`; `status` is `unverified` (with a warning) when the effective
date is after the check date, the catalog is over 30 days old, or the check date is in the future (a data
error, logged). It does not affect confidence or `min_confidence`; set `require_current_filing: true` to
refuse unverified quotes with `filing_unverified`. `/v1/version` and the page header flag a catalog over
30 days old. After a manual
SERFF search, `scripts/serff_watch.py <saved results>` updates the date when it finds nothing new.

### Vehicle and symbol lookup (`service/symbols.py`)

A VIN is checked (check digit) and decoded with NHTSA vPIC (free, no key), cached in
`data/cache/vin/`. If the decoder is unreachable, the request's year/make/model is used; with
neither, the quote is refused. ISO symbols come from, in order: the caller's `iso_symbol`;
Verisk; another licensed vendor; the symbol observed on the Safeway site; the filed cost table (needs `cost_new`).
Each vehicle's sources are listed in `vehicle_sources`.

#### Verisk ISO symbols (`service/verisk.py`, first in the provider list)

Verisk is the source of ISO symbols, through its Underwriting API gateway. The adapter is built
from Verisk's public gateway documentation:
- It gets an OAuth client-credentials token from `/token`, caches it until shortly before it expires,
  and renews it on a 401.
- Model years 2011 and later go to ISO Risk Analyzer Personal Auto Symbols VIN Search v3, which
  returns separate comprehensive and collision symbols. California values come back with `StateCode=CA`.
- Model years 2010 and older go to VINMASTER VIN Search v1, which returns one VSR physical damage
  symbol used for both.
- Each search sends the policy's effective date, so the symbols are those in force on that date.

Verisk only gives response schemas to subscribers, so the adapter finds the symbol fields by name.
If one VIN returns several records with different symbols (for example two engines), the quote
falls back to the next source with a warning rather than guessing.

    export VERISK_CONSUMER_KEY=... VERISK_CONSUMER_SECRET=... VERISK_ORG_ID=... VERISK_SHIP_ID=...
    export VERISK_ENV=uat                                # or prod
    .venv/bin/python scripts/vendor_check.py <VIN> [<VIN> ...] --raw

`vendor_check.py` prints the request (IDs masked), Verisk's status, the full response and the symbols
the service would use. Run it on the first UAT credentials with a 2011+ VIN and a pre-2011 VIN.
If it says no symbols were found, or that several fields could be symbols, pin the field names with
`VERISK_COMP_FIELD`, `VERISK_COLL_FIELD` and `VERISK_PD_FIELD`. If every call is a 400, set
`VERISK_WRAP_REQUEST=1` (the docs write paths as `Request.Header...`, which may mean an outer
`Request` key). Other settings: `VERISK_BASE_URL`, `VERISK_TIMEOUT` (10), `VERISK_RETRIES` (1),
`VERISK_CACHE_DIR` (off; check the licence first).

Getting credentials: Verisk issues the consumer key and secret, OrgId and ShipId with a
subscription to ISO Risk Analyzer Personal Auto symbols and VINMASTER. Contacts from the docs:
VehAPIHELP@verisk.com (Risk Analyzer API) and Vinmaster@verisk.com. Ask them for UAT access and
the JSON request/response samples.

#### Other vendors

The generic adapter (`VendorSymbolProvider`) is inactive until `SYMBOL_VENDOR_URL` is set. The
vendor's contract is configured with environment variables, not code:

| Variable | Default | Meaning |
| --- | --- | --- |
| `SYMBOL_VENDOR_URL` | (off) | endpoint; may contain `{vin}`, `{year}`, `{make}`, `{model}`, `{trim}` |
| `SYMBOL_VENDOR_METHOD` | `POST` | POST sends JSON `{vin, year, make, model, trim}`; GET sends only the URL |
| `SYMBOL_VENDOR_KEY`, `_AUTH_HEADER`, `_AUTH_SCHEME` | -, `Authorization`, `Bearer` | credential header (scheme may be empty, e.g. `X-Api-Key`) |
| `SYMBOL_VENDOR_COMP_FIELD`, `_COLL_FIELD` | `comp_symbol`, `coll_symbol` | dotted paths in the response, e.g. `results.0.iso.comp` |
| `SYMBOL_VENDOR_SYMBOL_FIELD` | `symbol` | single symbol used for both when comp/coll are absent (older vehicles) |
| `SYMBOL_VENDOR_TIMEOUT`, `_RETRIES` | `8`, `1` | seconds per call; retries on timeouts and 5xx |
| `SYMBOL_VENDOR_CACHE_DIR` | (off) | cache responses per VIN; check the licence first |
| `SYMBOL_VENDOR_LABEL` | `licensed vendor` | name shown in `vehicle_sources` and warnings |

A 404 or a response without symbols means "no symbol for this VIN": the next source is used
silently. An outage, a 4xx, a non-JSON or non-numeric response falls back too, with a warning
in the quote (`/v1/vehicles/decode` lists it in `symbol_errors`). To verify a new vendor, set the
variables, start the service and call `/v1/vehicles/decode/{vin}` for a few VINs: `iso_symbol.source`
should name the vendor. Any other object with `name` and `lookup(vin, year, make, model, trim)` can
be added to the provider list.

### Monitoring (run by hand, not scheduled)

`scripts/serff_watch.py <saved results file>`: SERFF Filing Access's agreement prohibits
automating its search, so the search is manual. In SERFF Filing Access (CA, Property & Casualty,
Safeway Insurance Company, 19.0 Personal Auto), save the results page as HTML, CSV or text.
The script compares it with `input_source/filings/manifest.json` and the filings the engine knows,
and reports new filings, changed dispositions, and approved rate filings missing from
`engine/rating.py`. Exit code 1 means action is needed; details go to `data/serff_watch_last.json`.

`scripts/canary_walk.py --check | --walk [--only <id>] [--headed]`: prices the fixed scenarios
in `canary/scenarios.json` with the engine. `--check` compares them with the last recorded site
prices (offline). `--walk` re-prices them on the public quote site with Playwright, using
synthetic contacts and quotes only (it refuses any purchase button). Reports and screenshots go to
`canary/reports/`; exit code 1 on any price difference. Scenarios may have several drivers and
vehicles; list the named insured first and give each other driver the site's relationship label
(e.g. `DAUGHTER`). On a failure the report records the page heading, listed issues and any
dialog text, with an `_error.png` screenshot. Live runs on 2026-12-05 matched: the student Good Student
quote ($2,308.00 + $40.88) and the insured + daughter, three-vehicle full-coverage quote
($5,153.00 + $42.64).

## Layout

| Path | What |
| --- | --- |
| engine/rating.py | filing resolver, filed worksheet, points/Good Driver, driver assignment, fees, trace |
| data/PERR-134856483/factors.json | factor tables extracted from manual p.1-8 with page numbers, plus uw_rules.json |
| extract/extract_factors.py | rebuilds factors.json from the manual PDF |
| data/PERR-134856483/territories.json, vehicle_groups.json | extracted from the manual PDF |
| data/vehicle_symbols_observed.json | Comp/Coll ISO symbol factors inferred from walks (NOT filed) |
| extract/extract_manual.py | rebuilds territory and vehicle tables from the PDF |
| compare_walks.py | comparison harness + gap classifier |
| analysis/ | symbol and driver-assignment solvers used to discover the rules, earlier result runs |
| service/ | Phase 3: canonical schema, quoting adapter and field policy, symbol providers, FastAPI app, web page (ui/) |
| scripts/ | serff_watch.py (assisted filing watch), canary_walk.py (canary re-walk), vendor_check.py (Verisk connection check) |
| canary/ | canary scenarios and reports |

## Known limits

The renewal discount and annual term could not be priced on the live site, so they are
checked against the filing text and examples only; the other Phase 2 rules were priced
live (walk 11). Points from free-text
violations need a `Type` and `Date`; unstructured entries are warned and score 0.
The annual fraud fee is assumed equal to the 6-month $0.88/vehicle. Without a VIN, the
"prior year's symbol + 1" rule (UW guide p.8) cannot be applied, so the cost table is
used. Good student is applied only when a `GPA` is supplied on the driver (threshold 3.0).
Quotes dated before 2026-07-01 are refused until the 01/01/2025 manual (PERR-134207626)
is transcribed. Phases 1, 2 and 3 are done (Phase 1 stale points verified from screenshots,
not re-walked). Phase 3 open items: the Verisk adapter is built and tested against a mock gateway, but it needs a
Verisk subscription and credentials before its first real call, which will confirm the response
field names. Neither monitor is scheduled.
