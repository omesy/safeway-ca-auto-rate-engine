# Filed rules: SR-22 and prior insurance

Extracted 2026-12-06 from the filings in force for engine v6, the rating examples workbook,
the walk/live-site inputs, and (for context only) the superseded 01/01/2025 guides.

**Governing documents (in force)**

| Document | Filing | Effective |
|---|---|---|
| Rating Manual | PERR-134856483 | 2026-07-01 |
| Underwriting Guide | PERR-134905770 | 2026-07-10 (document header: August 1, 2025 / TOC line also prints “AUGUST 1, 2026”) |
| Rating Examples workbook | attached to both filings | 2026 (revised 2026-06-10 on the rate filing) |

**Not in force (context only):** `CA Underwriting Guide--Safeway Ins Co Effective 01012025 - Current.pdf` and `Rating Manual Safeway 010125 - Current.pdf` under PERR-134856483. Their SR-22 and “proof of prior coverage” text matches the in-force guide; they are cited below only to note continuity.

---

## 1. SR-22 / financial responsibility filings

### 1.1 Filing fee (UW guide p.8) — fee, not a premium factor

> **FINANCIAL RESPONSIBILITY FILINGS**
>
> **B. SR22 FILING**
> An SR22 filing is proof of the ability to respond to damages.
>
> 1. Broad Form Coverage (S)—Owner’s & Operator’s Filing … There is a **$60.00** filing fee.
> 2. Owner’s Filing (U) … There is a **$30.00** filing fee.
> 3. Operator’s Filing (T) … There is a **$30.00** filing fee.
> SR Filings are issued for drivers listed on the policy. All SR filings will be electronically filed with DMV.

- **Document / page:** Underwriting Guide (PERR-134905770) p.8, “Financial Responsibility Filings”.
- **Effect:** a **fee** (fully earned with other fees per the Fees section; not a rating-manual factor).
- **Also on the same page:** SR1P filing, $30.00, limited to Named Insured / resident spouse / unemancipated resident children — related FR filing, not an SR-22.

### 1.2 What the filings do **not** say about SR-22

| Topic | Finding |
|---|---|
| Rating factor / surcharge | **Silent.** Rating Manual (PERR-134856483) has no SR-22 factor, table or surcharge point. Rating Examples workbook never prices an SR-22. |
| Eligibility / unacceptable drivers | **Silent.** UW guide p.2 “Unacceptable Drivers” does not list needing an SR-22. |
| Good Driver effect | **Silent.** Good Driver rules (UW guide p.5) do not mention SR-22. |
| Policy-fee effect | **Silent.** Policy / fraud fees (UW guide p.18 / “Policy, and Fraud Fees”) are independent of SR-22. |
| Which form the website’s Yes maps to | **Silent.** Fees differ ($30 Owner’s / Operator’s vs $60 Broad Form). The site question is only Yes/No (see §3). |

### 1.3 Website / walk evidence

- Every walk risk driver carries `"SR22": "No"` (28 drivers across walks 01–10). **No walk or live quote has `SR22: "Yes"`**, so the live fee line for an SR-22 was never observed.
- Walk fee totals match policy fee + fraud assessment only (e.g. walk 09 Total Fees `$33.76` = `$32` GD policy fee + `$0.88 × 2` vehicles). No `$30` / `$60` SR line appears when SR22 is No.
- Driver screenshots (walk 09 `007_drivers.png` / `008_drivers.png`) show the driver form; the recorded risk field proves the site stores the answer even when the cropped shot does not show the control.

**Effect classification for the website question:** asked and stored by the website; the **only filed consequence of answering Yes is the filing fee on UW guide p.8**, amount depending on form type the filings distinguish and the website does not.

---

## 2. Prior insurance / continuous coverage / lapse

### 2.1 Renewal discount — continuous coverage **with Safeway** (UW guide p.14)

> **C. RENEWAL**
> The Renewal discount (7.5% discount after 1st year) is based on the number of years the Named
> Insured has been continuously insured with **Safeway** (with no lapse in coverage in excess of 30 days).

- **Document / page:** UW guide (PERR-134905770) p.14; factors in Rating Manual “RENEWAL DISCOUNT” (factors.json `renewal`: 1.000 new business, 0.925 after first year).
- **Effect:** a **rating factor** already applied via `renewal_years` (years continuously insured with Safeway). A prior carrier elsewhere does **not** earn this discount.
- **Not** a “prior insurance with another carrier” rule.

### 2.2 Vehicle photos / proof of prior **physical damage** coverage (UW guide p.10)

> **E. VEHICLE PHOTOS AND PROOF OF PRIOR COVERAGE**
> Vehicles for which comprehensive and collision coverage is requested must have color photos
> taken at the inception of the Safeway policy or when added to the Safeway policy, or must have
> **proof of prior physical damage coverage without a lapse.** … The Company reserves the right to
> require proof of prior coverage or color photos even though comprehensive and collision coverage
> is not requested.

- **Document / page:** UW guide (PERR-134905770) p.10 (Vehicles §E); same rule restated for mid-term vehicle additions (~p.19).
- **Effect:** an **underwriting / documentation** requirement for writing COMP/COLL (photos **or** proof of prior PD coverage without lapse). **Not** a rating factor, fee, Good Driver rule or policy-fee rule. The filings do **not** say the quote premium changes when proof is missing; they say proof or photos are required to write the coverage.

### 2.3 Operational lapse rules (reinstatement / renewal processing) — not a quote input

> Policies cannot be reinstated with a lapse exceeding 30 days. … If a lapse in coverage exceeds 30 days, the policy must be rewritten.
> For Renewals, policies cannot be renewed with a lapse in coverage exceeding 30 days. …

- **Document / page:** UW guide cancellations / payments section (~p.18).
- **Effect:** processing rule for an **existing Safeway** policy. Not a new-business quote factor.

### 2.4 Filed discounts that exist (for contrast)

UW guide p.13–14 “Discounts”: Good Driver, Multi-car, Renewal (Safeway continuous), Good Student, Mature Driver; plus anti-theft / airbag / ABS device discounts. Rating Manual tables match those. **There is no “prior insurance” or “proof of prior insurance” discount table or factor.**

### 2.5 What the filings do **not** say about prior insurance with another carrier

| Topic | Finding |
|---|---|
| Premium discount for prior insurance / proof | **No filed factor.** See §2.4. |
| Surcharge for lapse / no prior insurance | **Silent** in the rating manual and UW guide discounts / fees. |
| Eligibility refusal for no prior insurance | **Silent** on UW guide p.2 unacceptable lists. |
| Carrier name, prior limits, months with prior carrier as rating inputs | **Silent** — walks record them; filings never use them in a factor. |

### 2.6 Website / walk evidence

Walk `risk.Prior` (all 10 historic walks):

```json
{"Insured": "Yes", "Carrier": "State Farm", "Since": "2023-11-15T00:00:00Z",
 "Until": "0001-01-01T00:00:00Z", "Lapse": "No", "Limits": "$100,000/$300,000"}
```

Start-page screenshot (walk 09 `004_address.png`):

- Field: **Prior Insurance Expiry Date** (set equal to the effective date in the walks).
- Yellow banner: **“Valid proof of your prior insurance will be required to receive a discount.”**

Live/walk prices with `Prior.Insured=Yes`, `Lapse=No` match the engine **without** any prior-insurance discount factor (examples and 524/524 fee points). So whatever discount the banner refers to is **not** visible as a separate filed rate difference in the transcribed manual, or it is one of the already-applied discounts (e.g. the site conflating proof with another discount). The engine’s existing missing-input line *“prior insurance proof (site warns it can change the quote)”* reflects that website warning, not a filed factor.

---

## 3. Suggested field shapes for Parts 1–2 (from evidence, not invention)

### SR-22 (per driver)

| Field | Why |
|---|---|
| `sr22`: `yes` \| `no` \| `unknown` | Website / walks store Yes/No; required so the question cannot be skipped (AutoInsuranceBench). |

**Dropped / not in the website Yes/No:** SR1P; Broad Form vs Owner’s vs Operator’s form letter. The filings need the form to pick `$30` vs `$60`; the website does not ask. Part 1 must not invent a default form — see §4.

### Prior insurance (policy-level)

| Field | Why keep |
|---|---|
| `status`: `continuous` \| `lapsed` \| `none` \| `unknown` | Maps walk `Prior.Insured` + `Prior.Lapse` (Yes+No lapse → continuous; Insured No → none; Lapse Yes → lapsed). |
| `proof_available`: `bool` \| `null` | Website banner is about **proof**; UW guide p.10 is about proof (or photos) for PD coverage. |

| Field recorded by site / walks | Why drop from the API object |
|---|---|
| `Carrier`, `Limits`, `Since`, `Until` / expiry date | Filings never use them as a rating, fee or eligibility input. Expiry is collected on the site; keep out of the rate request unless a later filing cites it. |
| `months_with_prior_carrier`, `lapse_days` | Filings never define thresholds for a new-business prior-carrier lapse surcharge or discount (the 30-day lapse text is Safeway-continuous renewal / reinstatement only). |

---

## 4. Contradictions and gaps — stop before Part 1

Two points need an explicit product decision before coding fees/factors. Nothing below invents a rule; it flags where the sources disagree or are incomplete.

### Gap A — SR-22 fee amount when the answer is only Yes

- **Filings:** fee is `$30` (Owner’s or Operator’s) or `$60` (Broad Form), by form type (UW guide p.8).
- **Website / walks:** only `SR22` Yes/No; no form type; no observed Yes quote.
- **Contradiction?** Not a conflict of numbers — a **missing discriminator**. Charging either amount on a bare `yes` would be an assumption, not a filed default.

**Implemented (API 1.3.1):** on `sr22=yes`, `sr22_form` is **required** (422 if missing) so the headline total always includes the $30/$60 fee. On `no`, no fee. On `unknown`, missing input + lowered fee confidence (+ `$30`/`$60` ranges). Form with `sr22` ≠ yes is refused.

### Gap B — Website “prior insurance … discount” vs filed discounts

- **Website:** “Valid proof of your prior insurance will be required to receive a discount.”
- **Filings:** no prior-insurance discount factor; proof of prior **physical damage** coverage is an underwriting document rule (p.10), not a price table.
- **Contradiction:** the site claims a **discount** tied to proof; the in-force manual/guide do **not** file one.

**Proposed Part 2 behaviour (for confirmation):** exposing `prior_insurance` clears the perpetual missing-input caveat when status is known and, if COMP/COLL is requested, when `proof_available` is true **or** the caller acknowledges photos will be supplied (filings allow photos *or* proof). **Price stays unchanged** for continuous / lapsed / none, with a response note that the website warns proof is required for a discount but **no such discount appears in PERR-134856483 / PERR-134905770**. Only list prior insurance under `missing_inputs_that_could_change_price` when status/`proof_available` is unknown **and** we are reflecting the website warning (not a filed factor) — or drop it from that list entirely once the field is supplied, and put the website warning in `warnings` / `assumptions` instead so we do not claim the filed rate depends on it.

---

## 5. Older filings (not in force)

The 01/01/2025 UW guide carries the same p.8 SR-22 fee schedule and the same “proof of prior physical damage coverage without a lapse” vehicle rule. No additional SR-22 surcharge or prior-insurance discount appears there either. Do not apply anything from those PDFs as current law.

---

## 6. Bottom line for implementation

| Input | Filed effect to apply | Do not apply |
|---|---|---|
| `sr22=no` | none (walks) | — |
| `sr22=yes` | FR filing **fee** $30 or $60 per UW guide p.8 (form type required to choose) | rating factor, eligibility decline, GD/policy-fee change |
| `sr22=unknown` | missing input affecting fees; confidence; optional fee range | invent a premium |
| prior insurance continuous / with proof | clears documentation caveat; **no price change** in filed rate | a fabricated “prior insurance discount” |
| prior PD proof missing + COMP/COLL | underwriting note (photos or proof required, UW guide p.10); not a filed premium delta | refuse or surcharge without a filed rule |
| `renewal_years` / Safeway continuous | existing renewal factor (already implemented) | conflate with prior-carrier status |

## 7. Decisions confirmed (2026-12-06)

- **Gap A (updated 1.3.1):** `sr22=yes` requires `sr22_form`; headline total includes the fee. `unknown` still uses missing input + ranges.
- **Gap B (updated 1.3.1):** prior insurance is informational only — never in `missing_inputs_that_could_change_price`.
