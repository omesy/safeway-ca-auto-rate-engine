# Safeway CA Auto Rate Engine — write-up

Engine **v6**, API **1.4.0**. Local FastAPI service at `http://127.0.0.1:8000`. Numbers below are from `scripts/accuracy_check.py` and `pytest` run 2026-12-06 (177 passed).

---

## 1. Summary

This project is a filed-rate quote engine for Safeway Insurance Company (NAIC 12521) California personal auto. It takes a risk profile (canonical `QuoteRequest`, or a raw walk `risk` object via `POST /v1/quote/walk`) plus coverage selections and returns per-coverage premiums, fees and total, each step traced to table, page and filing. Against ten website walks it matches **10/10 anchors**, **498/524** priced sweep points, **8311/8332** lines and **524/524** fees; live walk 11 is **69/69** prices and **6/6** eligibility; the three `/v1/examples` match the site to the cent. The 26 residual points are explained in `reports/gap_report.md` (20 stale captures, 5 inconsistent site totals, 1 rounding residual).

---

## 2. Governing filings

For a quote effective **2026-10-15** (every walk), `resolve_rate_set` selects:

| Role | Filing | Effective / disposition |
| --- | --- | --- |
| Rate filing (manual) | **PERR-134856483** | Eff. 2026-07-01; Approved 2026-06-24, +0.7% |
| Class plan / UW guide | **PERR-134905770** | Eff. 2026-07-10 (on approval); Approved 2026-07-10 |

Latest approved rate set and class plan with `effective ≤ quote date` win. Excluded filings returned on every quote:

| Filing | Reason |
| --- | --- |
| PERR-134207626 | Superseded on 2026-07-01 by PERR-134856483 (2025 manual; **not transcribed**) |
| PERR-134228158 | Superseded on 2026-07-10 by PERR-134905770 |
| PERR-134193184 | Withdrawn 2024-08-08 |
| PERR-134824969 | Rejected at intake 2026-02-23 |
| PERR-134855530 | Withdrawn 2026-02-25 |
| PERR-134796404 | Form filing (policy jacket, eff. 2026-04-01) — no rates |

---

## 3. How a premium is computed

**Worksheet (Rating Manual p.123), per vehicle × assigned driver, per coverage.** Order encoded in `engine/rating.py` `rate_vehicle`:

1. Base rate × territory frequency × severity → round **whole** (CDW to **thousandths**).
2. Multiply multi-car, symbol (comp/coll), limit/CDW-by-deductible, mature, model-year factors.
3. Round raw premium to **0.001**.
4. Apply vehicle additives (restraint, ABS, anti-theft, car type) → round to **penny**; then deductible (comp/coll) after the vehicle factor (site order; same filed totals).
5. Vehicle surcharge if salvaged/modified → penny.
6. Driver factors DF1×DF2 (experience, marital, points, academic, mileage, usage) → penny.
7. Renewal × Good Driver → round **whole**.
8. Expense additive on BI/PD; rental from GD table when collision is present.
9. Policy: sum vehicles; annual term ×2.0 then whole (p.123); add fees.

**Driver assignment (UW guide p.12):** rate every driver on every vehicle; rank vehicles by highest cell, drivers by premiums on that vehicle order (lexicographic). Fits **419/419** informative walk points (`analysis/assignment_search.py`). Surplus drivers are unrated; surplus vehicles use Excess / NO DRIVER rows (GD if all assigned drivers qualify).

**Fees:** Policy fee from UW guide p.18 (new/renewal × 6/12 months × all-GD or not). Fraud assessment **$0.88 per vehicle** is not printed in the filing (CDI pass-through); inferred from walk fee totals (**524/524**). SR-22: UW guide p.8 fee only — Owner’s/Operator’s **$30**, Broad Form **$60**; no rating factor. Prior insurance with another carrier: **no filed premium factor** (PERR-134856483 / PERR-134905770); website discount claim is warned; UW p.10 is photos/proof for writing physical damage.

**Physical-damage symbols:** Walks are VIN-less. The site ignores cost and uses its own ISO symbols (separate **comp** and **coll** factors). Those factors were back-solved from walk anchors with every other factor from the filing (`data/vehicle_symbols_observed.json`); each pair is the unique stable solution across walks. Production should replace with a licensed ISO source (Verisk adapter exists; needs credentials).

---

## 4. Results

| Check | Result |
| --- | --- |
| Anchors exact | 10 / 10 |
| Sweep points exact | 498 / 524 |
| Lines | 8311 / 8332 |
| Fees | 524 / 524 |
| Live walk 11 prices | 69 / 69 |
| Live walk 11 eligibility | 6 / 6 |

| `/v1/examples` id | Engine total | Site (premium + fees) |
| --- | ---: | --- |
| walk11-full | 1879.76 | 1846.00 + 33.76 |
| student-good-student-med | 2348.88 | 2308.00 + 40.88 |
| insured-daughter-three-vehicles | 5195.64 | 5153.00 + 42.64 |

**Gaps:** see `reports/gap_report.md`.

| Class | Count |
| --- | ---: |
| `stale_capture` | 20 |
| `site_total_inconsistent` | 5 |
| `rounding_residual` | 1 |
| `unexplained` | 0 |

Also: 11 skipped walker points; walk_10 recheck $3,049.76 vs anchor $3,024.76 (Δ $25).

---

## 5. How we got here

**No git repository** in this working copy (cannot `git log` / check out intermediate commits). Engine scores below are from saved result files (`analysis/results_v1.json`–`v5.json`, `results.json`) and README/`CHANGELOG.md`. Rows marked *(recon.)* have no dated commit; v4→v5 cause split is from **diffing those result files** (which points gained exactness) plus README’s description of the v5 bundle.

| Version | Date | What changed | Why (evidence) | Filing citation | Anchors | Points | Lines |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: |
| Engine v1 *(recon.)* | — | First table transcription; cost-based symbols | Baseline walk compare | PERR-134856483 tables | 0/10 | 0/524 | 5733/8332 |
| Engine v2 *(recon.)* | — | Wiring/factor fixes; **site ISO symbols back-solved** (site ignores cost) | Anchors start matching; `vehicle_symbols_observed.json` | Observed factors, not filed | 9/10 | 386/524 | 7741/8332 |
| Engine v3 *(recon.)* | — | Further coverage/selection fixes | Result file step | — | 9/10 | 399/524 | 7758/8332 |
| Engine v4 *(recon.)* | — | Last anchor; large sweep gain | `analysis/results_v4.json` | — | **10/10** | **485/524** | **8268/8332** |
| Engine v5a *(recon.; part of v5)* | — | **Driver assignment:** rank vehicles by highest driver×vehicle cell; rank drivers lexicographically on that vehicle order (ties broken on the next vehicle) | 9 walk_01 points had wrong assignment under v4 (multi-line BI/PD+comp+coll reshuffles); new rule fits **419/419** informative points (`analysis/assignment_search.py`); assignment strings differ on those 9 in `results_v4` vs `results_v5` | UW guide **p.12** (highest-rated driver → highest-rated vehicle) | 10/10 | 494/524 *(recon. cumulative)* | — |
| Engine v5b *(recon.; part of v5)* | — | **Comp/Coll deductible after vehicle factor** (`DEDUCTIBLE_STAGE="vehicle"`), not in raw premium as the worksheet lists | Fixed **3** points: walk_07/08/10 `collision deductible` `$1,000` — site Collision **623** vs engine **624** under raw order | Same filed deductible factors (manual deductible table / p.123 worksheet totals unchanged; site order) | 10/10 | 497/524 *(recon. cumulative)* | — |
| Engine v5c *(recon.; part of v5)* | — | **Harness lag fix:** when recorded selection ≠ sweep target, set target; also **reset the previous lever to anchor** (`LAG_RESETS_OTHER_LEVERS`) | Fixed **1** point: walk_02 `vehicle 2's comprehensive deductible`=`NONE` — v4 had rental still `$50/30` from prior lever (`selection_lag_fixed.reset_to_anchor` in v5); 103 points carry a lag fix overall | Capture harness (not a filed rule) | 10/10 | **498/524** | **8311/8332** |
| Engine v5 *(recorded bundle)* | — | Above three changes + gap classifier / screenshot checks | README “v5 changes over v4”; `analysis/results_v5.json` | — | 10/10 | 498/524 | 8311/8332 |
| Engine v6 | — | Phase 2: surcharge points, Good Driver, mature, symbol tables, **excess vehicles**, renewal/annual, **CDW/UMPD** + UW **p.15 rule 7** (all-or-none), usage/salvage/modified, eligibility | Proven on filed examples + **live walk 11** (69/69); **does not change** the ten-walk scores (`results_v5` exactness ≡ `results.json`) | Manual p.8 / p.123; UW guide p.2, p.5, p.12, p.14, p.15 | 10/10 | 498/524 | 8311/8332 |
| API 1.0–1.4.0 | 2026-12-06 | Service surface (envelope, eligibility, confidence, freshness, SR-22, prior, walk endpoint, …) | `CHANGELOG.md` | — | same walk scores | same | same |

Intermediate v5a/v5b/v5c point counts are *(recon.)*: ordered by isolating each fix against current code (toggling deductible stage / lag reset) and attributing the remaining +9 to assignment via `results_v4`↔`results_v5` assignment diffs; undated.

### v4 → v5: reconciling 39 misses → 26

At v4: **39** priced points not exact (`524 − 485`). At v5/v6: **26** (`524 − 498`). **13** points became exact, all between `results_v4` and `results_v5`:

| Cause | Points fixed | Which |
| --- | ---: | --- |
| Assignment tie-break (walk_01) | **9** | med `$2,000`; UMBI `$30k/$60k`; comp `$100/$200/$250/$1,000/$2,000`; coll `NONE` and `$2,000` |
| Deductible-after-vehicle ($1 Collision) | **3** | walk_07, walk_08, walk_10 · `collision deductible` `$1,000` (623→624) |
| Selection lag + reset previous lever | **1** | walk_02 · `vehicle 2's comprehensive deductible` `NONE` (stale rental) |
| **Total** | **13** | 39 − 13 = **26** remaining |

**Corrections to common assumptions:** (1) There were **not** four $1 collision fixes at `$1,000`/`$2,000` — only **three** `$1,000` points closed; walk_06 `$2,000` Collision **173 vs 172** remains `rounding_residual`. (2) Excess-vehicle rating, CDW pricing, and UW p.15 rule 7 are **v6 Phase 2** features; they are verified on walk 11 / `prove_phase2.py`, but they **did not** move the ten-walk match from 485→498 (that move is entirely the v5 bundle above).

Early discoveries that also shaped the engine (mostly before v4): website ISO symbols ≠ cost table; recorded selections lag the clicked target on many points; UW p.12 assignment ranking. Later API review rounds added caller-facing behaviour without changing filed walk prices.

---

## 6. Answer — Interface

**Callers:** AI shopping agents, comparison sites, analysts and QA replaying walks or canaries.

**Request:** `POST /v1/quote` with `QuoteRequest` (effective date, ZIP, drivers with required `sr22` / `sr22_form` when yes, vehicles, coverages, optional `prior_insurance`, options `price_ranges`, `min_confidence`, `allow_ineligible`, `require_current_filing`, `allow_backdated`). `POST /v1/quote/walk` accepts unmodified walk `risk` + `selections` (optional `axis`/`target` lag fix) and returns the same quote plus **`input_mapping`** for every field converted, defaulted or ignored.

**Response:** `summary` (lines, totals, `fee_lines`, assignment, confidence); `eligibility`; `filing_freshness`; `price_range` / `ranges`; `requested_vs_priced`; `assumptions`; `missing_inputs_that_could_change_price`; `warnings`; `vehicle_sources`; optional `trace`; `request_id`; headers `X-API-Version`, `X-Engine-Version`, `X-Rate-Filing`, `X-Class-Plan`.

**Missing inputs (`FIELD_POLICY`):** *Refuse* — no years licensed, no vehicle identity, ZIP off territory, unfiled limits, comp/coll with no symbol/cost, below `min_confidence`, ineligible unless allowed, unverified filing when required. *Assume and disclose* — non-married → single; observed site symbol; `renewal_years` 0 = new business. *Range* — missing GPA (&lt;8 years licensed); unchecked MVR (clean vs one minor).

**Trust:** each trace step cites filing/table/page; confidence states *why* (e.g. observed symbol → medium); `filing_freshness` is separate from confidence.

**Errors:** one envelope `{error:{code,message,fields,details}, api_version, engine_version, request_id}`. Codes include `invalid_input`, `unsupported_option`, `territory_not_found`, `filing_not_transcribed`, `no_filing_in_force`, `ineligible`, `below_min_confidence`, `filing_unverified`, `invalid_vin`, `vin_decode_unavailable`, `symbol_unavailable`, `vehicle_not_listed`, `not_found`, `method_not_allowed`, `internal_error`.

---

## 7. Answer — Homeowners

| | Changes | Carries over |
| --- | --- | --- |
| Inputs | Dwelling/HO coverages, construction, protection class, replacement cost; no driver assignment or auto symbols | Named insured, location/ZIP→territory, effective date, term, eligibility narrative |
| Filings | Separate HO rate/class filings and worksheet; new excluded-filing list | SERFF catalog freshness, “latest ≤ effective”, transcription gate |
| Verification | New walks/canaries against the HO site; filed rating examples for that line | Line-by-line compare, gap classes, accuracy floors, independent recompute, error envelope, confidence causes |

---

## 8. Answer — Scale (1000×)

| Layer | What this project showed | At 1000× |
| --- | --- | --- |
| Compute | One quote is deterministic CPU; walks are the expensive part | Stateless quote workers; cache filings/symbols; parallel walk harnesses |
| People | Many review rounds (eligibility, confidence, validation, errors, UI, freshness, CDW, SR-22, prior, walk endpoint) after prices were stable | Filing analysts + engine owners per carrier/state; shared platform for envelope/UI/freshness |
| Correctness | `accuracy_check` floors, pytest (177), Phase 2 provenance (1810 factors), live canary 69/69 | Same floors per engine; canaries on schedule; refuse unverified filings when policy requires |
| Keeping current | Catalog checked **2026-10-02**; stale is accepted and disclosed; `serff_watch.py` after manual SERFF search | Dedicated SERFF watch jobs; auto ticket when approved filing ≠ transcribed set |

Bugs caught by checks included: confidence incorrectly tied to catalog age; prior listed as a price-moving missing input despite no filed factor; CDW stuck medium; soft underpricing when `sr22=yes` without form.

---

## 9. Known limitations

- **Stale filing catalog (accepted):** last SERFF check **2026-10-02**; quotes after that are `filing_freshness.status=unverified`.
- **No licensed ISO symbol source** in the default deploy (observed walk symbols / cost table fallback).
- **2025 manual PERR-134207626** not transcribed (`filing_not_transcribed` if it governed).
- **5 points** where the site’s own Total Premium ≠ sum of its lines (`site_total_inconsistent`).
- **Single carrier / state;** **price-only** (no bind/pay/issue).
- **1 rounding residual** ($1 Collision on walk_06 at $2,000 deductible); filed 0.65 factor does not reproduce site 173 vs engine 172.

---

## 10. How to run it

```bash
.venv/bin/uvicorn service.app:app --port 8000
# quote (canonical)
curl -s http://127.0.0.1:8000/v1/quote -H 'content-type: application/json' \
  --data @examples/canonical_walk11_full.json
# quote (raw walk risk)
python quote.py --walk input_source/walks/walk_09/walk.json --anchor
# accuracy + tests
.venv/bin/python scripts/accuracy_check.py
.venv/bin/python -m pytest tests
```

Docs: `/docs`. Gap detail: `reports/gap_report.md`. Changelog: `CHANGELOG.md`.
