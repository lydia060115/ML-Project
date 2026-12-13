# The edges of the conclusion

A single paired number (with minus without, K=10) says nothing about where it stops
holding. This folder tests the edges that a reader will ask about: the week-to-week
direction, the rounds where the load column was blanked, the hits that land while a courier's
feed is down and the recovery after it, the orders that sit on the split boundaries, and the
two orders where the column visibly helps and visibly hurts.

All four checks use the same paired comparison as the rest of the folder: the Improved
model with `courier_open_orders` against the Improved model without it, same view, same
quota, alert histories built by A's `pickup_pilot.select_alerts`.

The same four checks on the order-weighted model C now ships are in `latest_c/`
(`D_boundary_checks_*_ow.json`, `D_outage_rounds_*_ow.json`), with the readings in
`latest_c/README.md`.

## 1. Week-to-week direction

Weekly cells follow the first eligible day of the order, so weekly denominators do not add
up to the whole-period figure; the whole-period number is the one to quote.

| dataset | positive weeks | worst week | worst gap | best week | best gap |
| --- | --- | --- | --- | --- | --- |
| window 2022-08-20 -> 09-24, clean | 5 of 6 | 2022-08-27 | +0.00 pp (net 0) | 2022-09-24 | +6.59 pp |
| window 2022-08-20 -> 09-24, both columns corrupted | 4 of 6 | 2022-08-27 | -0.17 pp (net -2) | 2022-09-10 | +7.11 pp |
| window 2022-07-16 -> 08-19, clean | 4 of 5 | 2022-08-13 | -0.19 pp (net -2) | 2022-07-23 | +3.20 pp |
| window 2022-07-16 -> 08-19, both columns corrupted | 4 of 5 | 2022-08-13 | -0.37 pp (net -4) | 2022-07-23 | +2.35 pp |
| Test `mixed` | 5 of 6 | 2022-10-23 | -1.37 pp (net -15) | 2022-10-09 | +4.57 pp |

The direction never reverses for a whole period, but it does reverse for individual weeks,
and the worst week is not the same week in every dataset. On Test the one negative week
(-15 hits) is also the largest single-week denominator swing of the period.

Test `mixed`, week by week:

| week | denominator | with | without | net | gap |
| --- | --- | --- | --- | --- | --- |
| 09-25 -> 10-02 | 1,512 | 1,437 | 1,408 | +29 | +1.92 pp |
| 10-02 -> 10-09 | 1,327 | 1,296 | 1,250 | +46 | +3.47 pp |
| 10-09 -> 10-16 | 2,233 | 2,081 | 1,979 | +102 | +4.57 pp |
| 10-16 -> 10-23 | 1,841 | 1,656 | 1,648 | +8 | +0.43 pp |
| 10-23 -> 10-30 | 1,092 | 974 | 989 | -15 | -1.37 pp |
| 10-30 -> 11-01 | 165 | 158 | 153 | +5 | +3.03 pp |

Validation double-corrupted, week by week:

| week | denominator | with | without | net | gap |
| --- | --- | --- | --- | --- | --- |
| 08-20 -> 08-27 | 1,131 | 1,118 | 1,118 | +0 | +0.00 pp |
| 08-27 -> 09-03 | 1,176 | 1,131 | 1,133 | -2 | -0.17 pp |
| 09-03 -> 09-10 | 1,527 | 1,440 | 1,419 | +21 | +1.38 pp |
| 09-10 -> 09-17 | 1,954 | 1,784 | 1,645 | +139 | +7.11 pp |
| 09-17 -> 09-24 | 1,172 | 1,109 | 1,081 | +28 | +2.39 pp |
| 09-24 -> 09-25 | 258 | 231 | 215 | +16 | +6.20 pp |

## 2. Orders whose first look had the load column blanked

The corrupted views blank `courier_open_orders` for whole courier-days. An order whose
**first eligible row** falls inside such a block is the hardest case for this feature: the
model sees no load at the only moment that decides whether the order enters the shortlist
at all.

| dataset | cohort | denominator | with | without | net | gap |
| --- | --- | --- | --- | --- | --- | --- |
| validation double-corrupted | first look blanked | 765 | 717 | 700 | +17 | +2.22 pp |
| validation double-corrupted | rest | 6,453 | 6,096 | 5,911 | +185 | +2.87 pp |
| Test `mixed` | first look blanked | 877 | 842 | 808 | +34 | +3.88 pp |
| Test `mixed` | rest | 7,293 | 6,707 | 6,646 | +61 | +0.84 pp |

The gap survives in the hardest cohort in both datasets, and in the Test view it is
*larger* there (+3.88 pp against +0.84 pp): the with model's 842 hits against the without
model's 808 on the same blanked rows. The cohort is small (765 and 877 orders), so this is
a direction worth stating, not a number to build a claim on.

## 3. Boundary orders removed, full replay

Two kinds of order sit on a split edge: those still open when the window starts (carry-in,
identifiable as orders whose first eligible snapshot is the very first snapshot of the
window) and those whose outcome is not yet known at the cutoff. Both are removed here from
both sides, and each side replays from scratch on the reduced pool.

| dataset | removed | new denominator | with | without | net | gap after | gap before |
| --- | --- | --- | --- | --- | --- | --- | --- |
| validation double-corrupted | 15 carry-in late + 560 unknown = 575 | 7,203 | 6,798 | 6,599 | +199 | +2.76 pp | +2.80 pp |
| Test `mixed` | 16 carry-in late + 0 unknown = 16 | 8,154 | 7,533 | 7,438 | +95 | +1.17 pp | +1.16 pp |

The Test view has no unknown outcomes left among known late orders, so only 16 orders leave;
on validation the whole 560-order unknown cohort leaves and the gap moves by 0.04 pp. Note
that the removed 560 were never in the denominator, so what actually changes is the replay
itself: alerts freed from those orders can move to others, which is why the net moves from
+202 to +199 rather than staying put.

## 4. One rescues, one crowds out

Both cases are the same order under the two score columns of the same view, so the only
difference is the workload feature.

Test `mixed`:

| | rescued (order 10,496) | crowded out (order 15,752) |
| --- | --- | --- |
| region | 35 | 5 |
| first eligible | 2022-10-15 10:30 | 2022-09-28 09:00 |
| deadline | 2022-10-15 13:00 | 2022-09-28 13:00 |
| load at first look | 43 | 40 |
| candidates in that round | 413 | 517 |
| rank by with score / without score, first round | 55 / 259 | 175 / 178 |
| alerted by with | 11:30, rank 14 of 319, lead 90 min | never |
| alerted by without | never | 12:30, rank 9 of 351, lead 30 min |

Validation double-corrupted:

| | rescued (order 25,848) | crowded out (order 10,117) |
| --- | --- | --- |
| region | 47 | 35 |
| first eligible | 2022-09-09 08:00 | 2022-09-04 08:00 |
| deadline | 2022-09-09 11:00 | 2022-09-04 11:00 |
| load at first look | 20 | 12 |
| candidates in that round | 133 | 147 |
| rank by with score / without score, first round | 38 / 61 | 82 / 36 |
| alerted by with | 08:30, rank 18 of 170, lead 150 min | never |
| alerted by without | never | 10:30, rank 6 of 213, lead 30 min |

The two cases are the mechanism in miniature. The rescued order sits in a crowded region
with a heavily loaded courier: the load term lifts it 24 places in the first round and 204
places once the alerting round is chosen, and it enters the quota with 90 to 150 minutes of
lead. The crowded-out order sits in a heavily loaded region with a *moderately* loaded
courier: there the load term pushes it down (82 against 36 on validation), it never enters
the with model's quota, and the without model only reaches it 30 minutes before the deadline
by ranking it 9th of 351 in a late round.

The second case is also the honest counter-example: it shows that "with the column" is not
uniformly better, and it lines up with the 4-15 load bins in `../grouping/`, which are
negative in both datasets.

## What this establishes, and what it does not

- Established: the sign of the paired gap holds on every dataset for the whole period, holds
  on 5 of 6 and 4 of 5 weeks, survives the hardest first-look cohort, and is unchanged
  (within 0.04 pp) when boundary orders are removed and both sides replay.
- Not established: that no single week can be negative (they can), that the gain is positive
  for every subgroup (the 4-15 load bins of `../grouping/` are negative), or that boundary
  handling is neutral in general - here it moves the net by 3 hits out of 202, which is
  small but not zero.
- The carry-in detection is a definition, not a measurement: "first eligible snapshot equals
  the first snapshot of the window". Orders accepted before the window but first seen later
  would be missed, so the removal is a lower bound on boundary exposure.

## 5. Hits during a blackout, and the recovery after it

The unified replay asks for two separate numbers: the hits that land while a courier's feed is
down, and the hits recovered once the feed returns. `run_outage_rounds.py` reads the
corruption flags and outage windows the course ships beside the data - not a guess from
looking at NaNs - and marks every alert row with `continuous_outage` from the flag file itself.

Two cohorts, both fixed before running: **first look** (the order's first eligible snapshot
falls inside a block) and **exposed** (the order has at least one eligible row inside a block
for its courier, so it could have been alerted while the feed was down). Recovery is an
exposed order whose alert is issued at or after the block ends.

| dataset | cohort | denominator | with | without | net | gap |
| --- | --- | --- | --- | --- | --- | --- |
| validation double-corrupted | first look | 46 | 41 | 44 | -3 | -6.52 pp |
| validation double-corrupted | exposed | 274 | 265 | 270 | -5 | -1.82 pp |
| Test `mixed` | first look | 30 | 29 | 29 | 0 | +0.00 pp |
| Test `mixed` | exposed | 209 | 206 | 208 | -2 | -0.96 pp |

Inside the exposed cohort, the with arm's hits split into "during the block" and "after the
block": validation -14 / +9, Test +2 / -4. So the blackout not only costs hits while it lasts;
the with model does not fully recover them once the feed returns, because the alerts it spent
inside the block went to orders it would not have chosen.

What it spends inside the block is visible directly in the alert counts:

| dataset | arm | alerts during blocks | hits during blocks | precision | gap |
| --- | --- | --- | --- | --- | --- |
| validation double-corrupted | with | 1,847 | 50 | 2.71% | -1.28 pp |
| validation double-corrupted | without | 1,605 | 64 | 3.99% | |
| Test `mixed` | with | 2,674 | 54 | 2.02% | -0.86 pp |
| Test `mixed` | without | 1,804 | 52 | 2.88% | |

The with model issues roughly 50 % more alerts while the feed is down and converts them worse:
the load term is reading a blanked or stale queue, so it re-ranks the shortlist on noise. This
is the one place where the column visibly costs - a local loss inside the blackout, on 209 and
274 orders - and it does not overturn the whole-period sign (Test mixed still +95 hits, +1.16
pp; validation +202, +2.80 pp), because blackouts cover 10 % of courier-days.

## Files

| file | content |
| --- | --- |
| `run_boundary_checks.py` | all four checks in one pass; weekly blocks are read from the shipped metric files |
| `run_outage_rounds.py` | hits during a blackout and the recovery after it, read off the shipped corruption flags |
| `D_boundary_checks_test_mixed.json` | Test `mixed`: weekly, outage cohort, boundary replay, two cases |
| `D_boundary_checks_validation_both_corrupted.json` | validation double-corrupted, same structure |
| `D_outage_rounds_test_mixed.json` | Test `mixed`: outage-round alert counts, hits and the exposed cohort |
| `D_outage_rounds_validation_both_corrupted.json` | validation double-corrupted, same structure |

## Reproducing

```
python run_boundary_checks.py \
    --view-dir <DS4023_test_A>/mixed \
    --with-scores ../test_results/D_with_test_mixed_scores.parquet \
    --without-scores ../test_results/D_without_test_mixed_scores.parquet \
    --test-dir <DS4023_test_A> --out <ascii_dir> --label test_mixed --split test \
    --pkg <member_d> \
    --weekly "test_mixed|<with metrics json>|<without metrics json>"
```

The weekly block takes one `--weekly` entry per dataset; the checks themselves read only
the view, the two score tables and the shipped metric files, so no model is retrained here.

The outage-round file is a second, independent pass over the same two score tables:

```
python run_outage_rounds.py \
    --window test --bundle <DS4023_test_A>/mixed \
    --with-scores ../test_results/D_with_test_mixed_scores.parquet \
    --without-scores ../test_results/D_without_test_mixed_scores.parquet \
    --code-dir <DS4023_test_A>/code --label test_mixed \
    --out <ascii_dir> --budgets 10
```

For the validation window use `--window validation --bundle <pickup_corrupted_v1>` and the two
`D_Improved_*_d_both_corrupted_scores.parquet` tables. The bundle must carry
`*_corruption_flags.parquet` and `*_outage_windows.parquet`; the course ships both.
