# Build a rate engine: Safeway Insurance, California personal auto

## The task

Build a rate engine for Safeway Insurance Company's California personal auto
program. It should take a standardised applicant profile plus a coverage
selection and return the premium Safeway would quote, broken down by coverage.

The `walks/` folder has real quotes from Safeway's website. Your engine is right
when it reproduces them. Aim for the exact dollar on each coverage line and on the
total, not just a close total. Wherever it doesn't match, explain why.

Use whatever language, libraries and tools you like, AI coding tools included.
We care about how you get to the answer as much as the answer itself.

## Background: what these rates are and how they work

**Insurers have to file their rates.** In California, Proposition 103 requires
"prior approval": an insurer can't charge a personal auto rate until the
California Department of Insurance (CDI) has approved it. Insurers submit filings
through SERFF, a national electronic filing system. Each filing has a tracking
number (e.g. `PERR-134856483`) and a set of attached documents. A carrier can only
charge what is filed, so the filings fully specify the price, at least in
principle.

**What's in a filing.** A typical auto rate filing contains:
- **Rating manual:** the rules plus every table you need to compute a premium,
  including base rates, factor tables, the order of operations and rounding
  rules. This is the core document.
- **Class plan / underwriting guide:** how applicants and vehicles are put into
  classes, and which policy fees are charged.
- **Actuarial exhibits, rate application workbooks and objection letters:** the
  insurer's justification for the rates, and the back-and-forth with the
  regulator. Useful context, rarely needed for pricing.
- **Rating examples:** worked premium calculations. These are very useful for
  checking your arithmetic.

Not every filing is in force. Some here were withdrawn or rejected, and older
approved filings have since been superseded. `filings/manifest.json` gives each
filing's type, status and dates. Working out which documents apply to a quote
dated in the walks is part of the task.

**How a premium is built.** Most personal auto programs follow the same broad
shape:
- The premium is computed separately for each coverage: bodily injury / property
  damage liability, uninsured motorist, medical payments, comprehensive,
  collision and so on.
- Each coverage starts from a **base rate** and is multiplied (and sometimes
  added to) by **factors**. Typical factors:
  - **territory:** where the car is garaged, usually by ZIP
  - **vehicle:** model year, plus a "symbol" from the VIN or the car's value
  - **driver:** years licensed, driving record, marital status, mileage, usage
  - **coverage:** the limit or deductible chosen
  - **discounts:** multi-car, good driver and similar
- Rounding happens at specific points, and the manual says where. Getting it
  wrong costs you the exact match.
- Policy-level fees go on top.
- Terms here are 6 months.

California also bans some factors other states use. Gender and credit score can't
be used for personal auto. Prop 103 requires that driving record, annual mileage
and years licensed carry the most weight.

**What the walks are.** A "walk" is one applicant run through Safeway's public
quoting website by an automated agent. It fills in the applicant, vehicles and
drivers, reaches the price page, then changes one coverage option at a time and
records each new price. So for each applicant you get the starting quote plus
dozens of what-ifs, and each what-if moves a single coverage lever. That makes
them well suited to isolating one factor at a time. The applicants are synthetic,
so the names, emails and phone numbers are dummy data.

## What's in this folder

### `filings/`
Every California filing by Safeway Insurance Company (NAIC 12521) in our SERFF
catalog, one directory per tracking number. `manifest.json` lists each filing's
type, disposition, dates and documents (with SHA-256). The withdrawn and rejected
filings are included alongside the approved ones.

### `walks/walk_NN/`
Ten walks, all of which got a quote. Each directory has:
- **`screenshots/`:** the website's pages in order: start, address, vehicles,
  drivers, then the price pages. Use these to see exactly what was entered and
  shown.
- **`walk.json`:**
  - **`risk`:** the applicant profile that was entered: drivers, vehicles,
    garaging address, history. Treat this as the standardised input profile.
    Its `Coverages` is only the initial ask. What was actually priced is in
    `sweep`.
  - **`premium`, `months`:** the quoted total for the 6-month term.
  - **`sweep.anchor`:** the first quote:
    - `selections`: the coverage options chosen on the page
    - `lines`: the premium shown for each coverage, plus fees
    - `premium`: the total
  - **`sweep.points`:** further quotes for the same applicant, each changing one
    option (`axis` → `target`) from the anchor. They have the same shape as the
    anchor. A point marked `skipped` couldn't be priced and says why.
  - **`sweep.recheck`:** the anchor priced again at the end of the walk, to check
    the price was stable.
  - **`breakdown`:** the raw key/value pairs the website returned.

## What to deliver

1. **A working engine.** It should take a profile (at minimum, the walk `risk`
   objects) plus a coverage selection, and return a per-coverage and total
   premium.
2. **A comparison against the walks:**
   - how many anchor and sweep prices you reproduce exactly, line by line
   - for the ones you don't, what explains the gap
3. **Short written answers** to the questions below. Notes are fine.

## Questions to think about

1. **Interface:** what input and output should this engine expose to its users?
   - Think about who calls it.
   - Think about what happens when the profile is missing something the filing
     needs.
   - Think about how a caller would know which filing a number came from and how
     much to trust it.
2. **Homeowners:** how would you extend this to homeowners insurance? What
   changes and what carries over:
   - in the inputs
   - in the filings
   - in how you'd check you got it right
3. **Scale:** how would you parallelise building rate engines like this 1000×?
   That's many carriers, all 50 states, several lines of business. What
   tradeoffs and costs come with that, in:
   - compute
   - people
   - correctness and verification
   - keeping engines current as carriers re-file
