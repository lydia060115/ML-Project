# Where the gain sits: region competition and the courier's own load

The usual split of the gain (region candidate volume alone) is a one-dimensional
summary. This folder crosses it with the courier's own open-order count at the same
round, so the question is not only "crowded region" but "crowded region while that
courier was loaded".

The comparison is the paired one: the same view, the same quota (K=10), the Improved
model with `courier_open_orders` minus the Improved model without it. Both alert
histories are produced by A's own `pickup_pilot.select_alerts`, and the script asserts
that their totals reproduce the shipped figures.

## Design

Bins are fixed before any scoring, and both dimensions are read at the order's
attribution round, not aggregated over its whole lifetime.

| dimension | bins |
| --- | --- |
| region candidate volume (candidates in that region and half-hour) | 1-20, 21-50, 51-100, 101+ |
| courier load (`courier_open_orders` for that order at that round) | 1, 2-3, 4-7, 8-15, 16+ |

A separate `missing` load bin exists only in views that blanked the column (Test `mixed`,
validation double-corrupted); it is never merged into a real bin, and it is reported with
its own denominator.

Two attribution rules are reported side by side, because "where the order sits" is not
unique once both models alert:

- `first_eligible` - the order's first candidate row in the view (this is the rule the
  weekly buckets already use)
- `alert_round` - the round in which either model first alerted the order, falling back
  to `first_eligible` when both models missed it

Both rules assign exactly one row per known late order, so the cells partition the
denominator. The script asserts the partition adds back to the whole-view figures rather
than hoping it does.

## Test `mixed`, K=10, the primary paired comparison

2,600,831 candidates, 332,319 orders, 8,170 known late. Alerts 176,514 (with) and
178,173 (without); hits 7,549 and 7,454; **net +95**.

Reconciliation, `first_eligible`: 8,170 = 7,108 hit by both + 441 with only + 346 without
only + 275 missed by both; 7,549 and 7,454 hits; net +95. `alert_round` reconciles to the
same totals.

By region candidate volume, `first_eligible`:

| volume | denominator | both | with only | without only | both missed | net |
| --- | --- | --- | --- | --- | --- | --- |
| 1-20 | 487 | 487 | 0 | 0 | 0 | 0 |
| 21-50 | 1,262 | 1,257 | 0 | 5 | 0 | -5 |
| 51-100 | 1,868 | 1,812 | 5 | 48 | 3 | -43 |
| 101+ | 4,553 | 3,552 | 436 | 293 | 272 | +143 |

By courier load, `first_eligible`:

| load | denominator | both | with only | without only | both missed | net |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 475 | 456 | 15 | 4 | 0 | +11 |
| 2-3 | 492 | 465 | 12 | 11 | 4 | +1 |
| 4-7 | 903 | 845 | 5 | 39 | 14 | -34 |
| 8-15 | 1,909 | 1,691 | 28 | 125 | 65 | -97 |
| 16+ | 3,514 | 2,866 | 324 | 144 | 180 | +180 |
| missing | 877 | 785 | 57 | 23 | 12 | +34 |

The two dimensions cross as follows, net hits per cell, `first_eligible`:

| volume \ load | 1 | 2-3 | 4-7 | 8-15 | 16+ | missing |
| --- | --- | --- | --- | --- | --- | --- |
| 1-20 | 0 | 0 | 0 | 0 | 0 | 0 |
| 21-50 | 0 | -1 | -2 | -2 | 0 | 0 |
| 51-100 | -2 | -3 | -12 | -21 | -1 | -4 |
| 101+ | +13 | +5 | -20 | **-74** | **+181** | +38 |

Under `alert_round` the same shape appears with the mass shifted, not moved: 101+ x 16+
+147, 101+ x 8-15 -89, and the outside-high-competition total shrinks from -48 to -16.

## Validation double-corrupted view, K=10

2,568,244 candidates, 323,731 orders, 7,218 known late. Alerts 173,562 / 174,756, hits
6,813 / 6,611, **net +202**. This view blanks both telemetry columns, so it is the
validation counterpart of Test `mixed` and also carries a `missing` load bin.

| volume | denominator | both | with only | without only | both missed | net |
| --- | --- | --- | --- | --- | --- | --- |
| 1-20 | 431 | 431 | 0 | 0 | 0 | 0 |
| 21-50 | 894 | 891 | 0 | 3 | 0 | -3 |
| 51-100 | 2,116 | 2,083 | 7 | 22 | 4 | -15 |
| 101+ | 3,777 | 3,019 | 382 | 162 | 214 | +220 |

| load | denominator | both | with only | without only | both missed | net |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 394 | 385 | 7 | 1 | 1 | +6 |
| 2-3 | 483 | 473 | 5 | 5 | 0 | 0 |
| 4-7 | 872 | 806 | 12 | 30 | 24 | -18 |
| 8-15 | 1,765 | 1,600 | 36 | 71 | 58 | -35 |
| 16+ | 2,939 | 2,479 | 293 | 61 | 106 | **+232** |
| missing | 765 | 681 | 36 | 19 | 29 | +17 |

Cross table, net hits, `first_eligible`:

| volume \ load | 1 | 2-3 | 4-7 | 8-15 | 16+ | missing |
| --- | --- | --- | --- | --- | --- | --- |
| 1-20 | 0 | 0 | 0 | 0 | 0 | 0 |
| 21-50 | 0 | 0 | -2 | -1 | 0 | 0 |
| 51-100 | -1 | -2 | -5 | -11 | +4 | 0 |
| 101+ | +7 | +2 | -11 | **-23** | **+228** | +17 |

## What the cross table says

1. **The gain is a joint condition, not a region effect.** Of the +95 net on Test,
   **+181 comes from the single cell 101+ x 16+** and +38 from 101+ with a blanked load;
   the validation view puts +228 in that same cell. High competition alone is not enough:
   101+ x 8-15 *loses* 74 (Test) and 23 (validation), and 51-100 loses 43 and 15.
2. **Outside the high-competition group the gap is slightly negative, and not zero.**
   Test: -48 net over 3,617 known late orders (-1.33 pp on that subset); validation: -18
   over 3,441 (-0.52 pp). It lives almost entirely in 51-100 (more alerts for the without
   model there, because the quota is not binding), not in 1-20 or 21-50, which are flat at
   0 and -5 / 0 and -3.
3. **The mid-load cells are where the workload feature hurts.** 4-7 and 8-15 are negative
   in both views (-34/-97 on Test, -18/-35 on validation). With 16 or more open orders the
   feature pays; with eight to fifteen it costs. This is the cell a reader should press on:
   the column is not uniformly useful, it has a threshold-shaped effect that the one-dimensional
   volume split hides.
4. **A blanked load value behaves like a mid-to-high load order, not like a missing value
   to be dropped.** The missing bin is positive (+34 Test, +17 validation), i.e. when the
   column is absent the with model still wins by roughly as much as on the 1-load bin. The
   bin is small (877 and 765 orders), so this is a direction, not a magnitude.

## Limits

- The two attribution rules disagree on where the mass sits (-48 against -16 outside the
  high-competition group), because an order alerted in a crowded round may have first
  appeared in a quiet one. Both are reported; neither is claimed as the true location, and
  the direction of the finding (gain concentrated in 101+ x 16+) is stable across both.
- The load bins use the column under test as a grouping variable. That is legitimate as
  description (a cell is "orders whose recorded load was 16+"), but the cell boundary
  moves when the column is corrupted. The `missing` bin makes this visible instead of
  hidden, and the clean-view split would be the natural cross-check; it is not reported
  here because the primary comparison runs on corrupted views.
- Test is re-used material, so these cells are attribution, not fresh out-of-sample
  evidence. See `../test_results/D_test_report.md`, section on independence.
- No cell supports a causal reading ("more load causes more gain"). The cells are
  descriptive partitions of one paired comparison.

## Files

| file | content |
| --- | --- |
| `run_group_cross.py` | builds the cross table for any view, both attribution rules, with reconciliation |
| `D_group_cross_test_mixed.json` | Test `mixed`: bins, both rules, reconciliation, 24 cells per rule |
| `D_group_cross_test_mixed.csv` | the same cells as a flat table |
| `D_group_cross_validation_both_corrupted.json` | validation double-corrupted view, same structure |
| `D_group_cross_validation_both_corrupted.csv` | flat table |

## Reproducing

```
python run_group_cross.py --view-dir <DS4023_test_A>/mixed \
    --with-scores ../test_results/D_with_test_mixed_scores.parquet \
    --without-scores ../test_results/D_without_test_mixed_scores.parquet \
    --test-dir <DS4023_test_A> --out <ascii_dir> --label test_mixed --pkg <member_d>
```

The script asserts the cell totals against the alert histories it built, and those
histories against the shipped hit counts (7,549 / 7,454 on Test, 6,813 / 6,611 on
validation), so a rerun that drifts fails instead of quietly changing the table.
