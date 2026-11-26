# latest_c — the same ablation on C's latest model

C's `topk_optimization` (branch `c`, `4e84430`) replaced the classifier the main tables ablate
with an order-weighted refit: 240 trees, learning rate 0.05, 31 leaves, `min_child_samples` 20,
seed 42, trained on the corrupted (mixed) training view, one row-order rank per
`region_id, snapshot, order_id`, and per-order equal total weight. This folder repeats D's
experiment under that recipe, so the column is measured on the model the group actually ships
and not only on the baseline underneath it.

**The with arm is C's model, not a lookalike.** Trained from C's script and plan, its predictions
equal C's shipped `delivery/models/order_weighted.txt` on every clean Test candidate — 2,600,831
rows, max absolute difference **0.0** — and A's grader returns C's headline numbers to four
decimals: K=10 clean **94.0514 %**, mixed **93.6475 %**. The without arm differs from it by one
column.

## Coverage, all views

Gap (with − without), K=10 coverage / hits:

| view | with | without | gap | hits |
|---|---|---|---|---|
| Test clean | 94.0514 % | 91.3953 % | **+2.6561 pp** | 7,684 / 7,467 (+217) |
| Test noise only | 93.9412 % | 91.4443 % | +2.4969 pp | 7,675 / 7,471 (+204) |
| Test missing only | 94.2472 % | 91.6524 % | +2.5948 pp | 7,700 / 7,488 (+212) |
| Test outage only | 94.0392 % | 91.3219 % | +2.7173 pp | 7,683 / 7,461 (+222) |
| Test mixed | 93.6475 % | 91.2974 % | +2.3501 pp | 7,651 / 7,459 (+192) |
| validation clean | 95.1233 % | 91.7567 % | +3.3666 pp | 6,866 / 6,623 (+243) |
| validation mixed | 94.6661 % | 91.7567 % | +2.9094 pp | 6,833 / 6,623 (+210) |

The shape of the main tables survives the switch: positive in all seven views, widest at the
tight budget (K=5 **+4.92 to +5.44 pp**), narrower at K=10, nearly closed at K=20
(**+0.29 to +0.40 pp** on Test), strongest when only the outage layer is on and weakest when
all three are stacked. The K=10 gap is wider than on the Original pair (+2.05 → +2.66 pp clean,
+1.16 → +2.35 pp mixed), because the refit lifts the arm that keeps the column and leaves the
one without it at 91.4 / 91.3 %.

## Single column, at the new recipe

One telemetry column at a time is taken from the corrupted view, everything else from the clean
view, and both arms are scored on all four mixes (the `single_column` construction, same window):

| view (validation, K=10) | with | without | gap | with hits |
|---|---|---|---|---|
| only `waiting` corrupted | 95.2341 % | 91.7567 % | +3.4774 pp | 6,874 |
| only `courier_open_orders` corrupted | 94.8047 % | 91.7567 % | +3.0480 pp | 6,843 |
| both corrupted | 94.6661 % | 91.7567 % | +2.9094 pp | 6,833 |
| neither (clean) | 95.1233 % | 91.7567 % | +3.3666 pp | 6,866 |

Swapping the workload column alone costs the with arm **0.32 pp and 23 hits**, swapping `waiting`
alone gives back 0.11 pp and 8 hits, and the gap narrows 3.37 → 3.05 pp when only that column
moves — the same ordering the shipped sixteen-cell grid found (2.55 → 1.86 pp). The control
still holds exactly: for the without arm the rows are identical whether or not
`courier_open_orders` was corrupted (max |difference| **0.0** on 2,568,244 rows, both pairs).

## Confidence intervals

Orders attributed to their first eligible week, whole seven-day blocks resampled 5,000 times
(seed 20261126), the same procedure as `intervals/`:

| view | K | gap | 95 % interval | net hits |
|---|---|---|---|---|
| Test mixed | 5 | +4.92 pp | [+2.13, +7.23] | +402 |
| Test mixed | 10 | **+2.35 pp** | **[+0.50, +3.68]** | +192 |
| Test mixed | 20 | +0.32 pp | [+0.12, +0.53] | +26 |
| validation both corrupted | 5 | +4.61 pp | [−0.10, +8.16] | +333 |
| validation both corrupted | 10 | +2.91 pp | [+0.83, +5.40] | +210 |
| validation both corrupted | 20 | +0.69 pp | [−0.16, +1.78] | +50 |

On the Original pair the Test K=10 interval straddled zero (+1.16 pp, [−0.39, +2.61]); at the
new recipe it clears it (+2.35 pp, [+0.50, +3.68]) and so does K=20 (+0.32, [+0.12, +0.53]).
The tight budget keeps the widest interval, as expected from 165–1,131 orders per week.

## Where the gain sits

Cross table of region candidate volume × the courier's own open-order count at K=10, both
attribution rules, every cell reconciled to the whole view:

| view | 101+ candidates: net | outside 101+ | cell sum |
|---|---|---|---|
| Test mixed | **+210** (alert round +202) | −18 (−10) | 7,187 + 464 − 272 − 247 = 8,170 |
| validation both corrupted | **+218** (+212) | −8 (−2) | 6,447 + 386 − 176 − 209 = 7,218 |

Same joint condition as the shipped grid: the column pays where the pool is crowded and loses
a little where the quota is not binding. Week by week at K=10: validation clean **6/6 positive**
(worst +0.27 pp), validation both corrupted **6/6 positive** (worst +0.17 pp), Test mixed
**4 positive / 2 negative** (worst −1.82 pp on 165 orders in the two-day final week).

## Files

| file | content |
|---|---|
| `run_order_weighted_ablation.py` | trains both arms from C's recipe, checks the with arm against C's model, scores seven views with member A's grader |
| `D_order_weighted_sync.json` | params, features, replication check, per-view coverage / hits / alerts / lead, gaps and deltas |
| `order_weighted_with.txt` / `order_weighted_without.txt` | the two arms, 7 and 6 inputs |
| `D_order_weighted_single_column.json` | four column mixes, both arms, invariance assertion |
| `D_intervals_*_ow_k{5,10,20}.json` | the six interval runs |
| `D_group_cross_*_ow.json` / `.csv` | the two cross tables |
| `cells/*_metrics.json` | A's grader output for the eight single-column cells |

```bash
python latest_c/run_order_weighted_ablation.py \
  --corrupted-dir <pickup_corrupted_v1> \
  --test-dir <DS4023_test_A> \
  --validation-dir <clean validation bundle> \
  --c-model member_c/topk_optimization/delivery/models/order_weighted.txt \
  --out /tmp/lade_order_weighted
```

The script installs a duckdb parquet reader before calling A's `score_submission`, because the
shipped scores hit the pyarrow `Repetition level histogram size mismatch` bug on this machine;
readings, keys and replay rules are A's untouched code. The single-column, interval and cross
runs reuse the shipped `single_column`, `intervals/run_interval_bootstrap.py` and
`grouping/run_group_cross.py` scripts unchanged, only pointed at the new score tables.
