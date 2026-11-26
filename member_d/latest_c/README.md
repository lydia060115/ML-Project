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

The ten row-level tables behind this table (177.4 MB) ship as `D_test_scores_ow.zip`
(133.4 MB compressed) on [`v1.3`](https://github.com/lydia060115/ML-Project/releases/tag/v1.3),
with `test_results/SCORES_OW.md` as the index and a `MANIFEST.md` inside carrying every table's
SHA-256. Re-grading those tables with A's grader returns these figures exactly — checked on
`clean` and `mixed`, both arms.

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

### The earlier window, same recipe

The `single_column` design also carries a second comparison window, `2022-07-16 → 08-20`, where
both arms never saw those orders at all (training stops at the cutoff). It is rebuilt here from
the raw file with A's construction and A's corruption generator, then scored the same way — 2,237,927
candidates, 284,225 orders, 4,006 known late, 566 unknown outcomes:

| view (2022-07-16 → 08-20, K=10) | with | without | gap | with hits |
|---|---|---|---|---|
| neither (clean) | 97.7034 % | 96.7549 % | +0.9485 pp | 3,914 |
| only `waiting` corrupted | 97.7034 % | 96.4803 % | +1.2231 pp | 3,914 |
| only `courier_open_orders` corrupted | 97.1792 % | 96.7549 % | +0.4243 pp | 3,893 |
| both corrupted | 97.1293 % | 96.4803 % | +0.6490 pp | 3,891 |

The direction repeats at every budget: K=5 gaps are 3.47–4.99 pp and K=20 0.03–0.07 pp. The
workload column is still the one that costs the with arm (0.95 → 0.42 pp, 3,914 → 3,893 hits),
corrupting `waiting` still widens the gap rather than shrinking it, and the without arm again
returns bit-identical scores across the two workload-corrupted views (max |difference| 0.0 on
2,237,927 rows; the parquet files themselves are byte-identical, same SHA-256). The gaps are
smaller than in the shipped window simply because this window is easier: both arms already cover
about 97 % of known-late orders there.

The eight row-level tables (108.9 MB) are too large for the repository and ship as
`D_column_scores_ow.zip` (90.6 MB compressed) on
[`v1.2`](https://github.com/lydia060115/ML-Project/releases/tag/v1.2), with a `MANIFEST.md`
inside carrying each table's SHA-256, both bundle hashes and the three commands that rebuild
the window. `score_window1_single_column.py` in this folder is the scorer; a rerun from it
reproduced the eight tables byte for byte.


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

## Stress grid

Thirty-six validation views — four corruption classes at three levels, three seeds each —
scored on both arms at K=10:

| class | cells | mean gap | min | max |
|---|---|---|---|---|
| noise only | 9 | +3.06 pp | +2.67 pp | +3.35 pp |
| missing only | 9 | +3.27 pp | +2.77 pp | +3.69 pp |
| outage only | 9 | +3.31 pp | +3.19 pp | +3.52 pp |
| mixed | 9 | +3.13 pp | +2.91 pp | +3.51 pp |
| **all** | **36** | **+3.19 pp** | **+2.67 pp** | **+3.69 pp** |

36 of 36 cells positive, 8,298 net hits over the grid, median +3.21 pp. The cell that comes
closest to zero is the mildest noise level, which is the input furthest from the corrupted view
the arms are trained on.

## Blackouts and the edges

Orders whose load column was blank on their first eligible row, against the rest:

| view | cohort | with | without | net | gap |
|---|---|---|---|---|---|
| validation both corrupted | first look blanked, 765 orders | 723 | 703 | +20 | +2.61 pp |
| validation both corrupted | rest, 6,453 orders | 6,110 | 5,920 | +190 | +2.94 pp |
| Test mixed | first look blanked, 877 orders | 837 | 807 | +30 | +3.42 pp |
| Test mixed | rest, 7,293 orders | 6,814 | 6,652 | +162 | +2.22 pp |

Replay after removing, on both sides, the carry-in cohort and every order whose outcome is
unknown at the cutoff: validation drops 575 orders (15 carry-in, 560 unknown), leaving 7,203
known lateness, 6,818 / 6,609, **+209, +2.90 pp** against +2.91 pp on the full view; Test drops
16 (all carry-in), leaving 8,154, 7,635 / 7,443, **+192, +2.35 pp**, unchanged. Inside the
blackout itself the tight budgets give back part of the gain — validation K=5 34 / 41
(−15.22 pp on 46 orders), K=10 41 / 43 (−4.35 pp), K=20 46 / 46; Test −3.33 pp at K=5 and flat
above. On the wider exposed cohort (274 validation, 209 Test) K=10 reads −1.82 pp and 0.00 pp,
with the loss inside the block (−16) and the gain after it (+11).

Two orders traced to their deadline. Validation rescues 18447 (region 43, first look
2022-09-04 08:00, 19 open orders, 232 candidates): 102nd with the column, 101st without, then
29th of 393 in the round it is alerted, 120 minutes before the deadline; the without arm never
alerts it. Validation also loses 54221 (region 43, 2022-09-24 09:00, load blank at first look,
443 candidates): 221st with, 257th without, and the without arm still alerts it as the 6th of
306 with 30 minutes left. Test repeats the pair — 10496 (region 35, load 43, 413 candidates)
moves 362 → 161 and is alerted 90 minutes ahead, 20536 (region 43, load 13, 333 candidates)
moves 250 → 277 and is alerted only by the without arm.

## Cost

100,000 rows taken every 26th row of the key-sorted Test mixed view, 4 threads, feature
selection included in every pass, two warm-up passes then three timed passes:

| arm | passes (s) | median (s) | rows / s | bytes | trees |
|---|---|---|---|---|---|
| with | 0.224 / 0.194 / 0.193 | **0.1943** | 514,720 | 849,460 | 240 |
| without | 0.152 / 0.152 / 0.150 | 0.1522 | 657,186 | 846,578 | 240 |

**+27.66 %** median per pass for the workload column. The gap is wider than the byte or tree
difference suggests because the column adds splits on every tree rather than rows to the score
table; the whole Test mixed view is 2,600,831 candidates, about 5.1 s of scoring at this rate.

## Figures and the demo page

Both pictures and the page read this folder, so nothing on screen quotes the older pair:
`figures/make_figures.py` draws the cross-table panel from `D_group_cross_test_mixed_ow.json`
and the column panel from `D_order_weighted_single_column.json` plus the outage rows of
`D_order_weighted_sync.json`; `demo/build_combined.py` builds its three tables from
`D_metrics_ow.json`, `D_two_week_ow.json`, `D_test_metrics_ow.json` and
`D_test_buckets_ow.json`, with B0's reference row left as B published it. The page keeps C's
own module at the top untouched — that panel is C's snapshot — and the ablation section below
it is the order-weighted comparison.

```bash
python member_d/figures/make_figures.py
python member_d/demo/build_combined.py
```

## Files

| file | content |
|---|---|
| `run_order_weighted_ablation.py` | trains both arms from C's recipe, checks the with arm against C's model, scores seven views with member A's grader |
| `D_order_weighted_sync.json` | params, features, replication check, per-view coverage / hits / alerts / lead, gaps and deltas |
| `order_weighted_with.txt` / `order_weighted_without.txt` | the two arms, 7 and 6 inputs |
| `D_order_weighted_single_column.json` | four column mixes, both arms, invariance assertion |
| `D_order_weighted_single_column_window1.json` | the same four mixes on the earlier window, rebuilt from the raw file |
| `score_window1_single_column.py` | rebuilds the four views of that window from a clean bundle and its corrupted twin, scores both arms, asserts the control |
| `../single_column/SCORES.md` | where the window's row-level tables live (release `v1.2`) |
| `../test_results/SCORES_OW.md` | where the held-out row-level tables live (release `v1.3`) |
| `D_intervals_*_ow_k{5,10,20}.json` | the six interval runs |
| `D_group_cross_*_ow.json` / `.csv` | three cross tables: Test mixed, validation both corrupted, validation clean |
| `D_stress_36_validation_ow.json` | the 36 stress cells, both arms, gaps and net hits |
| `D_boundary_checks_*_ow.json` | weekly direction, blackout cohort, replay, the two cases |
| `D_outage_rounds_*_ow.json` | first-look cohort, exposed cohort, inside / after the block |
| `D_cost_order_weighted.json` | the timing runs, machine, rows per second |
| `D_metrics_ow.json` | the validation numbers in the shape the page and the summary tables read |
| `D_two_week_ow.json` | the three contiguous fortnight blocks |
| `D_test_metrics_ow.json` | the five held-out views, both arms, B0's row beside them |
| `D_test_buckets_ow.json` | the held-out clock and week buckets |
| `cells/*_metrics.json` | A's grader output for the eight single-column cells |
| `cells_win1/*_metrics.json` | A's grader output for the earlier window's eight cells |

```bash
python latest_c/run_order_weighted_ablation.py \
  --corrupted-dir <pickup_corrupted_v1> \
  --test-dir <DS4023_test_A> \
  --validation-dir <clean validation bundle> \
  --c-model member_c/topk_optimization/delivery/models/order_weighted.txt \
  --out /tmp/lade_order_weighted
```

Add `--with-from-c` to take the with arm straight from `--c-model` and train only the without
arm, which is what a new C model needs: the run then writes `mode: taken from C` in the
replication block and everything downstream is unchanged.

The script installs a duckdb parquet reader before calling A's `score_submission`, because the
shipped scores hit the pyarrow `Repetition level histogram size mismatch` bug on this machine;
readings, keys and replay rules are A's untouched code. The single-column, interval, cross and
boundary runs reuse the shipped `single_column`, `intervals/run_interval_bootstrap.py`,
`grouping/run_group_cross.py`, `boundaries/run_boundary_checks.py` and
`boundaries/run_outage_rounds.py` scripts unchanged, only pointed at the new score tables.
