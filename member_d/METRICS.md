# Metric definitions used across the group

One page, so that a number quoted by A, B, C or D means the same thing. Every definition below is
the one A's `pickup_benchmark.py` implements; D's numbers follow it, and where D adds a ratio that
is *not* part of it, that is stated as such.

## 1. Splits

| split | window | days |
|---|---|---|
| training | 2022-05-03 → 2022-08-20 | 109 |
| validation | 2022-08-20 → 2022-09-24 | 36 |
| test | 2022-09-25 → 2022-11-01 | 37 |

Test numbers are only ever produced from A's `DS4023_test_A`; no member cuts a Test pool for
themselves.

## 2. Unit and replay

- The unit is a **candidate snapshot**: `(region_id, snapshot, order_id)`, one row per open order
  per region half-hour. Test has 2,600,831 such rows over 332,319 orders.
- Replay: for each region and each half-hour independently, rank candidates by score descending
  (`order_id` ascending breaks ties), alert up to **K** orders, and alert each order **at most
  once per strategy** across the whole window. This is A's `pickup_pilot.select_alerts`.
- Quotas: **K=10 is the headline**, K=5 the tight budget, K=20 the saturation check. All three
  are reported, never mixed in one comparison.

## 3. Coverage

```
coverage = distinct late orders alerted / known late orders
```

- **Denominator** = eligible orders whose outcome is known and whose pickup was later than the
  promised window: **8,170 on Test**, 7,218 on validation. Orders with an unknown outcome are
  excluded from the denominator, not counted as successes.
- **Numerator** = distinct orders alerted that are late. An order alerted five times counts once.

## 4. Two alert ratios, only one of them is Precision

| name | formula | status |
|---|---|---|
| `known_alert_precision` | hits / alerts **with a known outcome** | **the** Precision. A, B and C all use this denominator. |
| `confirmed_hit_share_all_alerts` | hits / **all** alerts | supplementary. Never called Precision, never compared against another member's Precision. |

On Test both are equal because unknown-outcome alerts are 0, but the definitions stay separate so
that the validation numbers (560 unknown alerts) are not misquoted.

Worked example, K=10, with `courier_open_orders`: 6,821 hits over 172,774 alerts with a known outcome
= **3.95%** (`known_alert_precision`); the same 6,821 hits over all 173,334 alerts = 3.94%
(`confirmed_hit_share_all_alerts`). Only 3.95% may be set beside A's, B's or C's Precision column.

## 5. Lead time

`median_lead_minutes` = median of `remaining` (minutes left before the promised pickup time) over
the hits only, not over all alerts. It is a median, not a mean, and it is never averaged across
quotas.

## 6. Sub-windows: weeks, region candidate volume, clock

- **Week**: an order belongs to the week its **first eligible snapshot** falls in, six buckets of
  seven days, Sunday to Saturday, half-open (`[start_inclusive, end_exclusive)`), last group two days
  because the window stops on 11-01: 09-25–10-01, 10-02–10-08, 10-09–10-15, 10-16–10-22, 10-23–10-29,
  10-30–10-31. A bucket's coverage is `hits from that cohort / cohort size`; the alerts a week
  *issues* are reported separately, since an order can be alerted in a later week than the one it
  belongs to. This is C's definition, field for field (`start_inclusive`, `end_exclusive`,
  `known_late_first_eligible_this_week`, `known_late_coverage_by_first_eligible_week`): D's validation
  buckets return C's six denominators and coverage exactly, and on Test D_with returns C's six
  published values.
- **Region candidate volume**: the bucket is the number of candidate orders competing in the order's
  first eligible region half-hour, cut at **20 / 50 / 100** (`1-20 / 21-50 / 51-100 / 101+`). This is
  **not** the courier's own open-order count (`courier_open_orders`, the column ablated): that is a
  per-courier quantity, the bucket is a per-region one, and the two never share a table. Cut-point sensitivity is
  checked at 10/30/60 and 15/40/80; the conclusion does not depend on the cut. This axis is D's own
  extension - B and C publish no such cut, so its numbers are only ever compared within D.
- **Clock**: local hour (+8 h, since snapshots are UTC) of the order's first eligible snapshot,
  cut at 22 / 06 / 10 / 14 / 18. Also D's own extension, declared as such.

**The same six weekly buckets are used inside the robustness grids.** Each robustness / stress cell
reports its coverage week by week with C's fields unchanged, so a per-week row is comparable field
for field: B ships the identical per-week columns (`B_robustness_weekly.csv`,
`B_corruption_sensitivity_weekly.csv`), C ships `03_stress/stress_weekly.csv` with
`worst_week_by_model.csv`, and D's 36 cells carry the same six blocks (216 week cells, from
`stress/D_stress_36_validation.json` → `weekly`), summed back to the cell total so the week rows
and the cell row never disagree.

The same holds for the **two-week blocks**: they are sums of C's weekly buckets over consecutive
pairs, not an independent replay, so they inherit C's denominator and attribution unchanged.
Where a D number may legitimately be quoted next to B's or C's, `PARITY.md` lists it explicitly.

In all three, coverage is attributed to the **cohort** (where the order starts), so no bucket can
exceed 100%; `alerts_issued` says what the bucket costs in alert volume.

## 7. Who produced which number

| label | meaning |
|---|---|
| `D_with` | D's model: C's classifier recipe retrained with `courier_open_orders` |
| `D_without` | the same recipe with that column dropped; the difference between the two rows is D's claim |
| `C` | C's published Test rows. `D_with` reproduces them digit for digit, which is the calibration |
| `B0` | B's published clean/perturbed rows, **quoted** from B's report, not recomputed by D |

## 8. What a number is not

- Coverage is measured on historical replay. It does not show that an alert prevented a late
  pickup; that would need an intervention.
- A's corruption is one fixed seed and one fixed set of rates. A conclusion is a sensitivity
  statement under those conditions, not a guarantee under any corruption.
- Alert volume is not a cost model: fewer alerts at equal coverage is better, but no yuan figure
  is attached here.
