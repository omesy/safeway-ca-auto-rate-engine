# Gap report — Safeway CA Auto Rate Engine

Source: `results.json` from `scripts/accuracy_check.py` / `compare_walks.py` against `input_source/walks`
(anchors 10/10, points 498/524, lines 8311/8332, fees 524/524).

## 1. Gap-class summary

| Gap class | Definition | Count |
| --- | --- | ---: |
| `stale_capture` | The captured site price equals the engine price of a previous option on the same axis (page not refreshed), sometimes confirmed by a screenshot where the clicked radio differs from the applied option. | 20 |
| `site_total_inconsistent` | Every coverage line matches the engine, but the site's displayed Total Premium does not equal the sum of its own line premiums. | 5 |
| `rounding_residual` | The changed coverage line differs by at most $2 after other gap classes are ruled out. | 1 |
| `stale_or_substituted` | Site lines equal the engine price for a different option on the same axis than the recorded target (stale page or silent substitution). | 0 |
| `assignment_tiebreak` | An alternate driver-to-vehicle assignment matches the site; the default UW p.12 ranking does not. | 0 |
| `unexplained` | No classifier rule matched after assignment and option searches. | 0 |

## 2. The 26 mismatched points

| Walk | Axis | Target | Mismatched line(s) | Site | Engine | Δ | Class | Reason |
| --- | --- | --- | --- | ---: | ---: | ---: | --- | --- |
| walk_03 | vehicle 3's comprehensive deductible | $100 Deductible | Comprehensive Coverage (vehicle 3) | 0.00 | 70.00 | 70.00 | `stale_capture` | site shows the price of the previous option 'NONE' (page not refreshed when captured) |
| walk_03 | vehicle 3's comprehensive deductible | $200 Deductible | Comprehensive Coverage (vehicle 3) | 0.00 | 65.00 | 65.00 | `stale_capture` | screenshot shows '$200 Deductible' clicked but 'NONE' applied and priced: page not refreshed when captured |
| walk_04 | vehicle 3's comprehensive deductible | $100 Deductible | Comprehensive Coverage (vehicle 3) | 0.00 | 70.00 | 70.00 | `stale_capture` | site shows the price of the previous option 'NONE' (page not refreshed when captured) |
| walk_04 | vehicle 3's comprehensive deductible | $200 Deductible | Comprehensive Coverage (vehicle 3) | 0.00 | 65.00 | 65.00 | `stale_capture` | screenshot shows '$200 Deductible' clicked but 'NONE' applied and priced: page not refreshed when captured |
| walk_05 | vehicle 2's rental | $20 / 30 DAYS | Rental (max daily/days) (vehicle 2) | 0.00 | 10.00 | 10.00 | `stale_capture` | site shows the price of the previous option 'NONE' (page not refreshed when captured) |
| walk_06 | collision deductible | $2,000 Deductible | Collision Coverage | 173.00 | 172.00 | -1.00 | `rounding_residual` | within $2 on the changed line; rounding/factor precision not yet reproduced |
| walk_06 | vehicle 2's comprehensive deductible | $250 Deductible | Comprehensive Coverage (vehicle 2) | 62.00 | 60.00 | -2.00 | `stale_capture` | site shows the price of the previous option '$200 Deductible' (page not refreshed when captured) |
| walk_06 | vehicle 2's comprehensive deductible | $1,000 Deductible | Total Premium (site line sum 921.00 vs displayed TP 933.00) | 933.00 | 921.00 | -12.00 | `site_total_inconsistent` | every line matches, but the site's own lines sum to 921.00 while it shows Total Premium 933.00 (total not refreshed at capture) |
| walk_07 | vehicle 2's collision deductible | $100 Deductible | Collision Coverage (vehicle 2) | 0.00 | 128.00 | 128.00 | `stale_capture` | site shows the price of the previous option 'NONE' (page not refreshed when captured) |
| walk_07 | vehicle 2's collision deductible | $200 Deductible | Collision Coverage (vehicle 2) | 128.00 | 120.00 | -8.00 | `stale_capture` | site shows the price of the previous option '$100 Deductible' (page not refreshed when captured) |
| walk_07 | vehicle 2's collision deductible | $250 Deductible | Collision Coverage (vehicle 2) | 120.00 | 116.00 | -4.00 | `stale_capture` | site shows the price of the previous option '$200 Deductible' (page not refreshed when captured) |
| walk_07 | vehicle 2's rental | $20 / 30 DAYS | Rental (max daily/days) (vehicle 2) | 0.00 | 10.00 | 10.00 | `stale_capture` | site shows the price of the previous option 'NONE' (page not refreshed when captured) |
| walk_07 | vehicle 2's rental | $30 / 30 DAYS | Rental (max daily/days) (vehicle 2) | 0.00 | 14.00 | 14.00 | `stale_capture` | screenshot shows '$30 / 30 DAYS' clicked but 'NONE' applied and priced: page not refreshed when captured |
| walk_08 | vehicle 2's comprehensive deductible | $250 Deductible | Comprehensive Coverage (vehicle 2) | 35.00 | 34.00 | -1.00 | `stale_capture` | site shows the price of the previous option '$200 Deductible' (page not refreshed when captured) |
| walk_08 | vehicle 2's comprehensive deductible | $2,000 Deductible | Comprehensive Coverage (vehicle 2) | 27.00 | 22.00 | -5.00 | `stale_capture` | site shows the price of the previous option '$1,000 Deductible' (page not refreshed when captured) |
| walk_08 | vehicle 2's collision deductible | $250 Deductible | Total Premium (site line sum 2771.00 vs displayed TP 2774.00) | 2774.00 | 2771.00 | -3.00 | `site_total_inconsistent` | every line matches, but the site's own lines sum to 2771.00 while it shows Total Premium 2774.00 (total not refreshed at capture) |
| walk_08 | vehicle 2's collision deductible | $1,000 Deductible | Collision Coverage (vehicle 2) | 121.00 | 97.00 | -24.00 | `stale_capture` | site shows the price of the previous option '$250 Deductible' (page not refreshed when captured) |
| walk_09 | rental | $20 / 30 DAYS | Total Premium (site line sum 1843.00 vs displayed TP 1833.00) | 1833.00 | 1843.00 | 10.00 | `site_total_inconsistent` | every line matches, but the site's own lines sum to 1843.00 while it shows Total Premium 1833.00 (total not refreshed at capture) |
| walk_09 | rental | $40 / 30 DAYS | Rental (max daily/days) | 14.00 | 20.00 | 6.00 | `stale_capture` | site shows the price of the previous option '$30 / 30 DAYS' (page not refreshed when captured) |
| walk_09 | rental | $50 / 30 DAYS | Rental (max daily/days) | 20.00 | 25.00 | 5.00 | `stale_capture` | site shows the price of the previous option '$40 / 30 DAYS' (page not refreshed when captured) |
| walk_09 | vehicle 2's comprehensive deductible | $200 Deductible | Total Premium (site line sum 1731.00 vs displayed TP 1734.00) | 1734.00 | 1731.00 | -3.00 | `site_total_inconsistent` | every line matches, but the site's own lines sum to 1731.00 while it shows Total Premium 1734.00 (total not refreshed at capture) |
| walk_09 | vehicle 2's comprehensive deductible | $2,000 Deductible | Comprehensive Coverage (vehicle 2) | 39.00 | 32.00 | -7.00 | `stale_capture` | site shows the price of the previous option '$1,000 Deductible' (page not refreshed when captured) |
| walk_10 | vehicle 2's comprehensive deductible | $2,000 Deductible | Total Premium (site line sum 2797.00 vs displayed TP 2805.00) | 2805.00 | 2797.00 | -8.00 | `site_total_inconsistent` | every line matches, but the site's own lines sum to 2797.00 while it shows Total Premium 2805.00 (total not refreshed at capture) |
| walk_10 | vehicle 2's rental | $30 / 30 DAYS | Rental (max daily/days) (vehicle 2) | 10.00 | 14.00 | 4.00 | `stale_capture` | site shows the price of the previous option '$20 / 30 DAYS' (page not refreshed when captured) |
| walk_10 | vehicle 2's rental | $40 / 30 DAYS | Rental (max daily/days) (vehicle 2) | 14.00 | 20.00 | 6.00 | `stale_capture` | site shows the price of the previous option '$30 / 30 DAYS' (page not refreshed when captured) |
| walk_10 | vehicle 2's rental | $50 / 30 DAYS | Rental (max daily/days) (vehicle 2) | 14.00 | 25.00 | 11.00 | `stale_capture` | screenshot shows '$50 / 30 DAYS' clicked but '$30 / 30 DAYS' applied and priced: page not refreshed when captured |

## 3. Rounding residual — what was tested

**Point:** walk_06, axis `collision deductible`, target `$2,000 Deductible`.
Site Collision Coverage **173.00**, engine **172.00** (Δ −1.00); totals site 997.76 vs engine 996.76.

The gap classifier (`compare_walks.explain`) tries, in order: (1) price of the previous option on the axis
(`stale_capture`); (2) price of every other option on the axis (`stale_or_substituted`);
(3) every driver×vehicle assignment permutation (`assignment_tiebreak`); (4) |Δ| ≤ $2 (`rounding_residual`).
For this point (1)–(3) failed; only the $1 Collision residual remained.
Ruled out: wrong assignment, stale capture of another deductible, and wholesale factor-table error
(walk_06 anchor and its other matching points price to the cent on the same risk).
Not claimed: a specific alternate rounding stage that would fix only this cell without regressing the 498 matches.

## 4. Skipped points (11)

| Walk | Axis | Target | Site reason |
| --- | --- | --- | --- |
| walk_01 | bodily injury / property damage | NONE | the bodily injury / property damage control does not offer NONE: the page priced nothing with NONE |
| walk_02 | bodily injury / property damage | NONE | the bodily injury / property damage control does not offer NONE: the page priced nothing with NONE |
| walk_03 | bodily injury / property damage | NONE | the bodily injury / property damage control does not offer NONE: the page priced nothing with NONE |
| walk_04 | bodily injury / property damage | NONE | the bodily injury / property damage control does not offer NONE: the page priced nothing with NONE |
| walk_05 | bodily injury / property damage | NONE | the bodily injury / property damage control does not offer NONE: the page priced nothing with NONE |
| walk_05 | vehicle 2's rental | $30 / 30 DAYS | the vehicle 2's rental control does not offer $30 / 30 DAYS |
| walk_06 | bodily injury / property damage | NONE | the bodily injury / property damage control does not offer NONE: the page priced nothing with NONE |
| walk_07 | bodily injury / property damage | NONE | the bodily injury / property damage control does not offer NONE: the page priced nothing with NONE |
| walk_08 | bodily injury / property damage | NONE | the bodily injury / property damage control does not offer NONE: the page priced nothing with NONE |
| walk_09 | bodily injury / property damage | NONE | the bodily injury / property damage control does not offer NONE: the page priced nothing with NONE |
| walk_10 | bodily injury / property damage | NONE | the bodily injury / property damage control does not offer NONE: the page priced nothing with NONE |

## 5. Sweep recheck vs anchor

| Walk | Anchor total | Recheck total | Difference |
| --- | --- | --- | --- |
| walk_10 | $3,024.76 | $3,049.76 | 25.00 |

Only walk_10 differs: recheck $3,049.76 vs anchor $3,024.76 (Δ $25.00).
The accuracy harness prices the **anchor** selections and matches $3,024.76.
Implication: after the full sweep the site’s recheck capture is not the same coverage state as the
recorded anchor (capture drift), not an engine miss on the anchor itself. Walks 01–09 recheck equals anchor.

