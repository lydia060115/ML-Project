# DS4023 Member D — `courier_open_orders` Ablation · Quota Control · Result Reveal

**Naming.** `courier_open_orders` is the courier's own open-order count at decision time - the column dropped in the ablation. *Region candidate volume* is the number of candidate orders competing in the same region in the same half-hour - a business-side quantity no model consumes. Where a key name in this file or in `results/D_metrics.json` still says `workload`, `with_workload` / `without_workload` mean the column and the `workload` bucket block means the region candidate volume.

This folder is member D's ablation experiment plus the pages built on it. The experiment follows A/B/C's `lade-p-sh-pickup-alert-v1` protocol, data year **2022**, and every number in the first half of this file comes from the **2022-08-20 → 2022-09-24 validation window**. The reserved test period (**2022-09-25 → 2022-11-01**) is scored separately, at the end of the file, on member A's shipped Test views.

## The question

C already showed that ranking by predicted overdue probability beats earliest-deadline-first and logistic regression at K=10. What was left open: is `courier_open_orders` — the courier's current count of open pickups — worth anything? It turns "is this order tight?" into "is this courier busy right now?"

The cheapest possible contrast settles it: **same code, same training table, same hyper-parameters, same replay rules; the only change is dropping that one column.** C's `train_classifier.py` already exposes `--exclude-feature`, so it is reused unchanged.

## Data flow

1. `train_snapshots.parquet` — 5,453,640 training snapshots, boolean `late` label, training period 2022-05-03 → 08-20. Overdue share 202,690 / 5,453,640 (3.72%).
2. `validation_snapshots.parquet` — 2,568,244 validation candidates, features available at decision time only; 50,677 rounds (region × half-hour), 323,731 orders, 30 regions.
3. `validation_outcomes.parquet` — 323,731 orders' ground truth, used by the replay only; neither training nor scoring reads it.
4. `results/D_scores_with_workload.parquet` and `D_scores_without_workload.parquet` — scores for every validation candidate: `region_id:int64, snapshot:int64, order_id:int64, score:float64`, 2,568,244 rows each; `score` is the overdue probability.
5. Replay rule (identical to C's): at most K alerts per region per half-hour; an order is alerted once across the whole window and then removed from the candidate pool; scores descending, ties by ascending `order_id`. Coverage denominator is the **7,218** overdue orders that entered the pool with a known outcome.

## Features and parameters

With the column: `remaining, waiting, clock_sin, clock_cos, window_minutes, region_id, courier_open_orders` (7). Without: the same list minus the last one (6).

`region_id` uses `pd.CategoricalDtype` from the training set's `region_id.unique()` (30 categories); no unseen category in validation. Hyper-parameters are C's shipped values: `n_estimators=240, learning_rate=0.05, num_leaves=31, min_child_samples=20, n_jobs=4, random_state=42`, no class weights.

## Environment and how to run

Windows, anaconda Python 3.13.5, pandas 2.2.3, numpy 2.5.5, lightgbm 4.7.0 (C's original run: 4.6.0). Nothing has to be edited inside the script: the folders are passed in as arguments.

```powershell
& $env:CONDA_PREFIX\python.exe -X utf8 run_c_ablation.py `
    --c-dir       "<path-to-C-folder>"   `
    --a-dir       "<path-to-A-folder>"   `
    --out         "$env:TEMP\lade_c_ablation" `
    --deliver-dir "<path-to-this-folder>\results"   # optional: also drops d_ablation_official.json there
```

The two placeholders above are **not** machine paths shipped with this folder — they are the two folders you must point at, and they can sit anywhere on any machine. No `.py` file in this folder contains a hard-coded drive letter or a personal folder name.

| Argument | Points at |
|---|---|
| `--c-dir` | C's delivery folder: `train_classifier.py`, `results/C_scores.parquet` |
| `--a-dir` | A's bundle: `train_snapshots`, `validation_snapshots`, `validation_outcomes` (plus `A_metrics.json`, which C's trainer validates against) |
| `--out` | where the two models, two score tables and the json are written (default: a temp folder, because LightGBM's C++ writer cannot save into a non-ASCII path) |
| `--deliver-dir` | optional, copies `d_ablation_official.json` into results/ after the run |

`run_eta_ablation.py` takes the same `--a-dir` plus `--b-dir` (B's delivery folder, which holds `results/B_scores.parquet`) and `--out`.

The script does four things: trains twice through C's `train_classifier.py` (difference: `--exclude-feature courier_open_orders`) → re-runs `predict_proba` on the 2,568,244 snapshots with each saved model → replays K=5/10/20 with the shared rule → writes `D_metrics.json`. The supplementary experiment is `run_eta_ablation.py`.

## Main result

| K | with feature: coverage / hits / alerts / median lead | without: coverage / hits / alerts / median lead | Δcoverage | Δhits | Δalerts |
|---:|---|---|---:|---:|---:|
| 5 | 77.94% / 5,626 / 108,844 / 120 min | 74.05% / 5,345 / 108,695 / 90 min | **−3.89 pp** | +281 | +149 |
| 10 | 94.50% / 6,821 / 173,334 / 150 min | 91.95% / 6,637 / 174,501 / 120 min | **−2.55 pp** | +184 | −1,167 |
| 20 | 99.52% / 7,183 / 243,923 / 180 min | 98.97% / 7,144 / 246,846 / 150 min | **−0.55 pp** | +39 | −2,923 |

### The same ablation on C's order-weighted model

C replaced its classifier with an order-weighted refit at `4e84430` (240 trees, lr 0.05, 31 leaves, seed 42, trained on the corrupted view with per-order equal weight), so both arms were also retrained from that recipe; `latest_c/` carries the run. The with arm reproduces C's shipped `delivery/models/order_weighted.txt` on every clean Test candidate (2,600,831 rows, max |difference| 0.0) and returns C's K=10 94.0514 % / 93.6475 % to four decimals, so the comparison is again on C's own model rather than a lookalike.

| K | with feature: coverage / hits / alerts / median lead | without: coverage / hits / alerts / median lead | Δcoverage | Δhits | Δalerts |
|---:|---|---|---:|---:|---:|
| 5 | 79.73% / 5,755 / 108,658 / 90 min | 74.29% / 5,362 / 107,579 / 90 min | **−5.44 pp** | +393 | +1,079 |
| 10 | 95.12% / 6,866 / 172,335 / 120 min | 91.76% / 6,623 / 172,633 / 120 min | **−3.37 pp** | +243 | −298 |
| 20 | 99.58% / 7,188 / 241,914 / 180 min | 98.91% / 7,139 / 244,328 / 150 min | **−0.68 pp** | +49 | −2,414 |

Same direction, same ordering across the budgets, wider gap at every budget than the Original pair (−3.37 against −2.55 pp at K=10). On Test the gap is +2.66 pp clean, +2.50 noise, +2.59 missing, +2.72 outage and +2.35 mixed at K=10. Every deep check below was repeated at this recipe as well (`latest_c/`): the single-column mixes, the intervals (+2.35 pp, [+0.50, +3.68]), the cross table (+210 / +218 inside 101+ candidates), the weekly split, the 36-cell stress grid (36/36 positive, mean +3.19 pp, min +2.67 pp), the blackout cohort and boundary replay (+209 / +192 net after removing carry-in and unknown-outcome orders), and the cost of the column (+27.66 % median per 100,000 rows). The two figures in `figures/` and the demo page are drawn from these files, so the pictures and the tables quote the same model; each table that reports numbers says which version it ablates, and `PARITY.md` keeps the list.

## Weekly coverage (K = 10)

Each order is attributed to the day it **first entered the candidate pool**, and the numerator and the denominator always use the same orders, so the six denominators add up to 7,218 and the six numerators add up to the headline hit count.

| Week | Overdue orders that could be alerted | with feature | without feature | Δ |
|---|---:|---:|---:|---:|
| 2022-08-20..08-26 | 1,131 | 99.12% | 98.85% | +0.27 pp |
| 2022-08-27..09-02 | 1,176 | 96.09% | 96.51% | −0.43 pp |
| 2022-09-03..09-09 | 1,527 | 96.01% | 93.25% | +2.75 pp |
| 2022-09-10..09-16 | 1,954 | 90.28% | 84.75% | **+5.53 pp** |
| 2022-09-17..09-23 | 1,172 | 94.45% | 92.75% | +1.71 pp |
| 2022-09-24 | 258 | 90.31% | 84.11% | +6.20 pp |

Two-week windows (the same orders in numerator and denominator):

| Window | Overdue orders | with feature | without feature | Δ |
|---|---:|---:|---:|---:|
| 2022-08-20..09-02 (first two weeks) | 2,307 | 97.57% | 97.66% | **−0.09 pp** |
| 2022-09-11..09-24 (last two weeks) | 2,956 | 93.03% | 89.41% | **+3.62 pp** |

The two windows above overlap nowhere but skip nothing that matters, and they are the pair stored in `D_metrics.json`. Because "first two weeks / last two weeks" leaves the middle unexamined, the same 36 days are also cut into **three contiguous blocks** that tile the period exactly (14 + 14 + 8 = 36 days, 2,307 + 3,481 + 1,430 = 7,218 overdue orders), stored in `results/D_two_week.json`:

| Block (contiguous) | Days | Overdue orders | with feature | without feature | Δ |
|---|---:|---:|---:|---:|---:|
| 2022-08-20..09-02 | 14 | 2,307 | 97.57% | 97.66% | −0.09 pp |
| 2022-09-03..09-16 | 14 | 3,481 | 92.79% | 88.48% | **+4.31 pp** |
| 2022-09-17..09-24 | 8 | 1,430 | 93.71% | 91.19% | **+2.52 pp** |

Reading: the column is worth nothing in the first fortnight, worth +4.31 pp across the busiest one, and +2.52 pp in the closing eight days — the same conclusion as the weekly table, now stated in a form that covers the whole period exactly once.

Reading: the gain is not uniform. In the light first two weeks the column is **neutral** (accuracy costs nothing, but it buys nothing either); from 2022-09-03 it becomes positive and peaks in the busiest week (09-10..09-16, the largest denominator, 1,954 orders) and on the final day. That matches the mechanism: `courier_open_orders` only carries information when the courier is actually short of capacity. All three quotas (K=5, 10, 20) are stored in `D_metrics.json` → `weekly.buckets`; at K=5 the busiest week reads 72.52% vs 64.84% (+7.68 pp).

## Region candidate volume split (K = 10) — the gain is conditional on congestion

The weekly table answers *when* the column pays off. This table answers *under what load*. Region candidate volume is the number of candidate orders competing in that region at that half-hour: a business-side quantity that **no model consumes and that is not the column removed in the ablation** (`courier_open_orders`, the courier's own open-order count, is a different quantity), so splitting by it does not re-import the dropped feature. Each order is attributed to the candidate volume of the half-hour in which it first entered the pool, exactly as in the weekly table: numerator and denominator always cover the same orders, and the four denominators add up to 7,218.

| Open orders in the half-hour | Half-hours | Overdue orders | with feature | without feature | Δ |
|---|---:|---:|---:|---:|---:|
| 1–20 (quota can cover the whole pool) | 22,917 | 431 | 100.00% | 100.00% | **+0.00 pp** |
| 21–50 | 12,672 | 894 | 99.78% | 100.00% | −0.22 pp |
| 51–100 | 7,939 | 2,116 | 98.58% | 99.91% | −1.32 pp |
| 101+ | 7,149 | 3,777 | 90.34% | 84.67% | **+5.67 pp** |

The same split at the other quotas (`D_metrics.json` → `workload` block → `buckets`):

| Open orders | Δ at K=5 | Δ at K=10 | Δ at K=20 |
|---|---:|---:|---:|
| 1–20 | +0.00 pp | +0.00 pp | +0.00 pp |
| 21–50 | −8.61 pp | −0.22 pp | +0.00 pp |
| 51–100 | −0.76 pp | −1.32 pp | +0.00 pp |
| 101+ | **+9.90 pp** | **+5.67 pp** | +1.03 pp |

Two facts follow, and both belong in the report:

1. **Almost nothing outside congestion.** Where the half-hour holds no more orders than the quota can follow, both models identify *every* overdue order (100.00% each) — there is nothing left to discriminate, so the column cannot help. In the 21–100 range the with-feature model is *very slightly worse* (−2 and −28 hits at K=10, −77 and −16 at K=5). The plausible mechanism is that the column pulls rank toward regions whose couriers are loaded but whose orders are not in fact going to be late; the cost is a few dozen orders, i.e. small but consistent in sign.
2. **The whole net gain comes from the crowded end.** At K=10 the 101+ bucket contributes +214 hits while the other three buckets together contribute −30: the headline +184 is entirely earned where the region genuinely cannot keep up. At K=5 the same bucket earns +374 against −93 elsewhere.

**Boundary check.** The edges above are a business choice, so `D_metrics.json` → `workload` block → `boundary_sensitivity` recomputes the split under coarser, finer and data-driven edges. Only the grouping changes — the two rankings are untouched:

| Scheme (K=10) | smallest bucket | middle | middle | largest |
|---|---:|---:|---:|---:|
| primary 20/50/100 | +0.00 (n=431) | −0.22 (894) | −1.32 (2,116) | **+5.67** (3,777) |
| coarse 10/30/80 | +0.00 (220) | +0.00 (370) | −0.37 (1,899) | **+4.04** (4,729) |
| quartiles 85/148/246 | −0.48 (2,718) | −2.25 (2,131) | +4.29 (1,095) | **+15.54** (1,274) |
| binary at k=10 | +0.00 (220) | — | — | **+2.63** (6,998) |

Every scheme reproduces the same shape: zero where the pool fits inside the quota, mildly negative in the middle, strongly positive in the most crowded quarter (up to +15.54 pp). The direction is not an artefact of one set of cut-points.

**Mechanism check (supplementary, not primary evidence).** Bucketing by the dropped column itself — `courier_open_orders` at the order's first pool entry — is self-referential, so it is reported only as an explanation of *why* the effect grows with load:

| courier_open_orders | Overdue orders | with feature | without feature | Δ |
|---|---:|---:|---:|---:|
| 0–5 | 1,498 | 98.26% | 98.06% | +0.20 pp |
| 6–15 | 2,388 | 92.42% | 95.44% | −3.02 pp |
| 16–30 | 2,577 | 93.95% | 90.73% | +3.22 pp |
| 31+ | 755 | 95.50% | 72.98% | **+22.52 pp** |

Where the courier is genuinely buried (more than 30 open orders) the column is worth 22.5 pp at K=10; it is the extreme-load tail that the pool-size table also points at. The 31+ row rests on 755 overdue orders, so it is reported as a mechanism illustration rather than as a headline number.

## Comparability checks

1. **The with-feature run is bit-for-bit identical to C's shipped scores.** Joining C's `results/C_scores.parquet` against my `results/D_scores_with_workload.parquet` on `(region_id, snapshot, order_id)`: the key sets match exactly (2,568,244 rows each, both EXCEPT directions empty), **all 2,568,244 scores are exactly equal, max |Δ| = 0.0**, and the 10% / 50% / 90% / 99% probability quantiles plus the maximum agree to the last digit. The shared evaluator therefore returns the same hits, alerts, coverage, hit rate and median lead time. **Numerically the with-feature model is the same model as C's — so the gap is attributable solely to the dropped column.**
2. **No interface was modified.** Training, replay, de-duplication and tie-breaking are C's own functions; only `--exclude-feature` was passed.
3. **The environment difference produced no numeric drift.** lightgbm 4.7.0 here versus 4.6.0 in C's original run gives identical figures on the rows above — the bit-identical score column is the direct evidence.
4. **The weekly split is a partition, not a second experiment.** Summing the six buckets returns exactly 7,218 in the denominator and 5,626 / 6,821 / 7,183 in the numerator for K=5/10/20 — the same numbers as the headline table.

## Metric definitions

Three alert-side numbers are reported side by side. They must not be conflated, and only the middle one may be called Precision.

| Field in `D_metrics.json` | Formula | Status |
|---|---|---|
| `known_late_coverage` | hits ÷ 7,218 known-outcome overdue orders that entered the pool | **the main metric** |
| `known_alert_precision` | hits ÷ alerts whose outcome is known | **A/B/C's Precision — directly comparable** |
| `confirmed_hit_share_all_alerts` | hits ÷ all alerts, including the unknown-outcome ones | supplementary only, **never called Precision** |

At K=10 the two alert ratios differ only in the denominator: 6,821 / 172,774 = **3.95%** (A/B/C's definition, identical to C's README) versus 6,821 / 173,334 = **3.94%** (all alerts). K=5: 5.20% vs 5.17%. K=20: 2.95% vs 2.94%. The diff is the 560 alerts whose outcome is unknown — the same 560 that appear in A's and B's tables.

The independent check is the replay of C's own submitted scores through this evaluator: it returns **77.94 / 94.50 / 99.52** coverage and **5.20 / 3.95 / 2.95** precision, which is exactly what C's README reports.

Two rounding notes: K=20 coverage 7,183 / 7,218 = 99.52% where C's README records 99.51% (rounding only, same hit count); median lead time is the median minutes-to-deadline at the moment of the alert, among hits — the same definition as C.

## Conclusions

1. **Tighter quota, more value:** 3.89 pp at K=5, 2.55 pp at K=10, only 0.55 pp at K=20.
2. **At K=10 the feature strictly dominates:** with it back, 184 more overdue orders found, 1,167 fewer alerts sent, and 30 more minutes of lead time. Coverage, alert cost and timeliness all improve together — there is no "more alerts for more coverage" trade-off.
3. **It is worth more than a better model:** at the same quota the column is worth 2.55 pp on the Original pair (3.37 pp on the order-weighted model C now ships), whereas switching C for B's ETA regression is worth 1.04 pp (94.50% → 95.54%) and costs 10,365 extra alerts.
4. **The gain is concentrated in the busiest days:** neutral in the light first two weeks (−0.09 pp), +3.62 pp over the last two weeks, peaking at +5.53 pp in the week with the largest overdue count. This is a conditional gain, and the report must state it that way.
5. **It is also concentrated in the busiest half-hours, and the plane is steeper there.** Split by region candidate volume, the column is worth nothing where the pool fits inside the quota (+0.00 pp on 431 overdue orders), roughly nothing in the 21–100 range (−0.22 and −1.32 pp), and +5.67 pp where the half-hour holds more than 100 open orders (3,777 overdue orders) — that single bucket supplies the entire net +184. At the extreme courier load (more than 30 open orders) the gap reaches +22.52 pp. The correct claim is therefore **conditional and convex in congestion**, not a flat 2.55 pp everywhere; the report must also note the small, consistently negative cost outside the congested regime rather than hide it.
6. **The effect has a boundary:** at K=20 it is essentially nil in every region-candidate-volume bucket except the most crowded (+1.03 pp), so the feature addresses information scarcity in the most urgent hours.
7. Scope: **C's binary classifier only.** The effect is not extrapolated to A's rankers or B's regressor as a main claim.

## Supplementary experiment (same ablation on ETA regression, labelled supplementary)

Dropping the same column from B's ETA regressor to check whether the feature's value is model-independent:

| K | with feature | without | Δcoverage | Δhits | Δalerts |
|---:|---|---|---:|---:|---:|
| 5 | 80.02% / 5,776 | 74.98% / 5,412 | +5.04 pp | +364 | +123 |
| 10 | 95.54% / 6,896 | 92.01% / 6,641 | +3.53 pp | +255 | −117 |
| 20 | 99.74% / 7,199 | 99.06% / 7,150 | +0.68 pp | +49 | −632 |

The with-feature run again matches B's official replay field by field. The direction is the same and the magnitude differs — on a regressor the column is worth more (3.53 pp at K=10) — which is exactly the point: the value is not an artefact of one model. This stays a robustness side-check; **the main claim cites C only.**

## Independent Test set (2022-09-25 → 11-01)

Everything above is a validation-set result. The Test window has now been scored the way the group agreed to score it: **A builds the Test views once and ships them, B/C/D only score them with their frozen models, A's grader decides the numbers.** No member cuts their own Test pool, and D did not retrain or retune anything for this run.

Input is A's `DS4023_test_A`: five folders `clean / noise_only / missing_only / outage_only / mixed`, each holding `test_snapshots.parquet` and `test_outcomes.parquet` over the same **2,600,831 candidate rows / 332,319 eligible orders / 8,170 known overdue orders**, differing only in `waiting` and `courier_open_orders`. Replay is A's own `code/pickup_benchmark.py` (`score <view> <scores.parquet> <metrics.json> --split test`), the same rule as the validation table.

Two checks that this stands on B's and C's footing: **D_with is C's classifier retrained from the same recipe**, so its rows reproduce C's published Test rows digit for digit (93.04% / 7,601 hits / 176,302 alerts clean; 92.40% / 7,549 / 176,514 mixed); the check is exact - the two serialised model files differ, but on all 2,600,831 clean candidates they return bit-identical predictions (max absolute difference 0.0, 240 trees each), so the five `D_with` tables are C's row re-derived and serve as the equal-footing control, while the five `D_without` tables carry the new information. B0's row is quoted from B's own report on the same five views, not recomputed here.

| K=10 view | B0 (B's ETA regressor) | D with | D without | gap |
|---|---|---|---|---|
| clean | 95.25% / 7,782 | 93.04% / 7,601 | 90.99% / 7,434 | **+2.05 pp** |
| noise only | 95.23% / 7,780 | 92.99% / 7,597 | 90.99% / 7,434 | +2.00 pp |
| missing only | 95.25% / 7,782 | 93.02% / 7,600 | 91.13% / 7,445 | +1.89 pp |
| outage only | 95.18% / 7,776 | 93.00% / 7,598 | 90.95% / 7,431 | +2.05 pp |
| mixed | 94.90% / 7,753 | 92.40% / 7,549 | 91.24% / 7,454 | **+1.16 pp** |

Coverage / hits at K=10. Alerts, clean view: D 176,302, B0 185,651 - D does not buy its coverage with alert volume.

Reading:

1. **The direction survives the held-out period.** +2.05 pp at K=10 on clean Test orders (167 more overdue orders found than the same model without the column, 959 fewer alerts), against +2.55 pp on validation. This is not a validation-set artefact.
2. **The feature is worth more than its fragility.** Against each view's own clean row, D with the column moves -0.05 pp (noise), -0.02 (missing), -0.04 (outage) and -0.64 (mixed); D without it moves +0.00, +0.14, -0.04 and +0.25. Only the view where all three corruptions land at once costs D anything, and even there it costs 0.64 pp.
3. **Nothing reverses.** The with-minus-without gap narrows from +2.05 pp clean to **+1.16 pp in the mixed view** (95 more overdue orders found, 1,659 fewer alerts) but stays positive on all five, so dropping the column is still the losing move on dirty data - with a smaller margin than on clean data.
4. **The tighter the quota, the bigger the gap**, exactly as on validation: +4.82 pp at K=5 (77.29% vs 72.47%), +2.05 pp at K=10, +0.37 pp at K=20 (99.63% vs 99.27%). Under mixed the same ladder is +4.03 / +1.16 / +0.13 pp, so the value is concentrated where the quota actually binds.

The four corrupted views are **A's, not mine**: `noise_only / missing_only / outage_only / mixed` come out of `DS4023_test_A` as shipped, with A's rates (20% noise on `waiting` with a 5-minute sigma and on `courier_open_orders` within 20%, 10% random missing, 10% of courier-day blocks carrying one 60-minute outage) and A's own audit flags. Nothing in this folder regenerates them.

One practical trap, recorded because it cost an afternoon: a LightGBM text model that picks up CRLF line endings in transit **cannot be loaded** - LightGBM indexes the trees by byte offsets taken from `tree_sizes=`, so every CR byte shifts every later offset and the loader reports `Model format error, expect a tree here`. `run_test_ablation.py` normalises line endings after copying the model to an ASCII path. Two other environment rules are handled the same way: LightGBM's C++ layer cannot open non-ASCII paths, and A's snapshot tables need `duckdb` as a reader fallback on pyarrow builds that reject A's repetition-level histogram.

Reproduce it with the two shipped models (no retraining):

```powershell
python run_test_ablation.py `
    --a-dir     "<folder DS4023_test_A: clean/ noise_only/ missing_only/ outage_only/ mixed/ code/>" `
    --model-dir "results" `
    --out       "$env:TEMP\lade_test_scoring"
```

`--views clean` runs a single view; the default runs all five. The script writes the ten four-column score tables (`submissions/D_{with,without}_test_<view>_scores.parquet`), the ten grader outputs (`metrics/...`), and `summary.json`. Nothing in the script is machine-specific: every folder above is an argument.

### Where the gain sits on Test: region candidate volume, clock, week

The group's comment on D's part was "add the ablation over different time periods and different
workloads". Both are now done on the Test window, not on validation: `run_test_bucket_ablation.py`
replays A's own `select_alerts` on the five shipped views and attributes every hit to a cohort.

The replay is first checked against A's grader: it returns **7,601 / 7,434** hits on the clean view
(93.04% / 90.99%), **7,597 / 7,434**, **7,600 / 7,445**, **7,598 / 7,431**, **7,549 / 7,454** - all
ten figures identical to the metrics files, and D_with's weekly rows reproduce A's `weekly` block
digit for digit (94.84 / 97.36 / 92.97 / 90.11 / 89.93 / 95.76). So the attribution below sits on
exactly the replay the official numbers come from.

**By region candidate volume** - bucket = candidates in the order's first eligible region half-hour (not the courier's own open-order count); coverage %, K=10:

| bucket | known late | clean | noise | missing | outage | mixed |
|---|---|---|---|---|---|---|
| 1-20 | 487 | +0.00 | +0.00 | +0.00 | +0.00 | +0.00 |
| 21-50 | 1,262 | -0.24 | -0.32 | -0.55 | -0.24 | -0.40 |
| 51-100 | 1,868 | -1.45 | -1.61 | -1.61 | -1.50 | -2.30 |
| 101+ | 4,553 | **+4.33** | **+4.33** | **+4.22** | **+4.35** | **+3.14** |
| net | 8,170 | +2.05 | +2.00 | +1.89 | +2.05 | +1.16 |

Same shape as validation, and it explains the size of the Test gap: **the whole gain, and more,
is earned in the 4,553 late orders that start in half-hours holding more than 100 candidates** -
+197 hits clean, +143 under mixed. The two middle buckets are slightly negative in both models,
because where the quota is not binding the column cannot help and its extra resolution costs a
couple of hits. Nothing outside congestion, nearly all of it inside.

**By clock** - bucket = local hour of the first eligible snapshot; coverage %, K=10:

| bucket | known late | clean with / without | gap | mixed gap |
|---|---|---|---|---|
| 22-06 night | 818 | 99.51 / 98.66 | +0.86 | +0.73 |
| 06-10 morning | 24 | 100.00 / 100.00 | +0.00 | +0.00 |
| 10-14 midday | 0 | - | - | - |
| 14-18 afternoon | 5,586 | 91.55 / 90.78 | +0.77 | +0.09 |
| 18-22 evening | 1,742 | 94.66 / 87.94 | **+6.72** | **+4.82** |

The gain is an evening phenomenon: +6.72 pp clean and +4.82 pp mixed in the 18-22 cohort, almost
nothing in the afternoon bulk. (The midday bucket is empty because no known late order has its
first eligible snapshot between 10:00 and 14:00 - deadlines cluster around 18:00, so the cohorts
land in 14-18 and 18-22.)

**By week** - cohort by first eligible week, clean view, K=10. The six groups are C's, not D's own
construction: half-open `[start_inclusive, end_exclusive)` local weeks, Sunday to Saturday, the last
group two days - the same fields C stores as `known_late_first_eligible_this_week` and
`known_late_coverage_by_first_eligible_week`, and D_with returns C's six published values exactly:

| week | days | known late | with | without | gap |
|---|---|---|---:|---:|---:|---:|
| 09-25 – 10-01 | 7 | 1,512 | 94.84 | 92.86 | +1.98 |
| 10-02 – 10-08 | 7 | 1,327 | 97.36 | 95.18 | +2.19 |
| 10-09 – 10-15 | 7 | 2,233 | 92.97 | 88.85 | +4.12 |
| 10-16 – 10-22 | 7 | 1,841 | 90.11 | 89.46 | +0.65 |
| 10-23 – 10-29 | 7 | 1,092 | 89.93 | 90.02 | **-0.09** |
| 10-30 – 10-31 | 2 | 165 | 95.76 | 92.73 | +3.03 |

The last group is C's as well - it stops at the end of the Test window (2022-11-01, exclusive), which
is why it holds two days and 165 orders rather than a full week.

Five of six weeks are positive; the 10-23 week is flat at -0.09 pp (-2 hits) - not a reversal of
the claim, but the honest statement is "positive in five weeks, level in one", not "positive
everywhere". The loader week (10-30) has only two days and 165 orders, so it carries little weight.

All three tables (region candidate volume, clock, week) are printed on the page and stored in
`test_results/D_test_buckets.json`, which holds every bucket for all five views and both models, plus each
bucket's `alerts_issued` so a bucket's volume cost is visible next to its coverage.



`verify_test_submission.py` repeats, on D's ten files, what member B does on his own submission:

- **interface** - exactly `region_id, snapshot, order_id, score`, `int64/int64/int64/float64`, the same interface B and C hand to A;
- **row count and key order** - 2,600,831 rows, keys compared elementwise against A's `test_snapshots.parquet` for the same view, so a score cannot be attached to the wrong candidate;
- **provenance** - 1,000 sampled rows per file re-predicted from the frozen model; the largest absolute difference is **0.0** on all ten files, which is the check that the tables come from those two models and not from a later fit;
- **hashes** - SHA-256 of every score file, of `D_model.txt` and `D_model.joblib` for both models, and of A's `test_snapshots.parquet` / `test_outcomes.parquet` for every view;
- **distribution** - per-file min, max, mean and the 1/5/25/50/75/95/99 percentiles, so the ranking shape is auditable without the 17-22 MB files.

Output is `test_results/D_test_audit.json`, and the pass/fail summary is `test_results/D_test_qa.json`: **10 score files, 10 metrics files, 30 summary rows (5 views x 2 models x 3 quotas), 180 weekly records (5 x 2 x 3 x 6), no failures**. `test_results/D_test_weekly.csv` flattens the same 180 weekly records to one row per view / model / quota / week - that CSV is where the per-week sentences in the report come from.

The versions this was last run with: Python 3.13.5, pandas 2.2.3, lightgbm 4.7.0, duckdb 2.0.1, scikit-learn 1.6.1. Newer or older LightGBM loads the same text model; the two environment rules are in the paragraph above.

## Limitations

- Main table on validation, held-out check on Test. The Test views are A's shipped `DS4023_test_A` folders, not a pool D cut for itself.
- The ablation is run on C's classifier alone; A's rankers and B's regressor serve as supplementary checks, not as the main claim.
- **The candidate pool is a fixed input of the ablation.** The experiment runs on A's unified candidate pool as shipped, which keeps 566 orders accepted before 2022-08-20 and still pending at the boundary (they are absent from the training set); the earlier window carries 549 orders accepted before 2022-07-16 under the same rule, and `single_column/count_boundary_orders.py` reproduces both counts from `0000.parquet`. The pool geometry - the half-hour snapshot grid and the region radius - comes from the shared pipeline and stays fixed here, so every effect reported in this file is conditional on that pool. What this folder examines is the edge of that pool (`boundaries/README.md`, section 5) and the cut-points of the volume axis above.
- Historical replay measures early *identification* only. It cannot show that the alerts actually prevented overdue pickups; proving that needs an intervention experiment.
- **This folder is not self-contained for re-running.** It ships D's models, scores and metrics, but not A's parquet tables nor C's `train_classifier.py`; those must be supplied through `--a-dir` and `--c-dir`. The Test run also needs A's `DS4023_test_A` (its five view folders plus `code/pickup_benchmark.py`). The demo page, by contrast, opens with no external data at all.
- Every deliverable is in English and no file in this folder contains CJK characters: script comments, console logs, the text inside the json files, the UI, the READMEs. Folders arrive as command-line arguments rather than as hard-coded paths. (The Chinese working copies `README_zh.md` and `combined_demo_zh.html` were kept out of the delivered zip.)

## Files

| File | Contents | Size |
|---|---|---|
| `run_c_ablation.py` | Main experiment: two trainings + scoring + replay + weekly buckets + region-candidate-volume buckets + boundary sensitivity + metrics | 25,455 B |
| `run_eta_ablation.py` | Supplementary experiment (ETA regression) | 6,736 B |
| `run_test_ablation.py` | Held-out run: scores both frozen models on A's five Test views and grades them with A's `pickup_benchmark.py --split test` | 7,195 B |
| `verify_test_submission.py` | Audit of the ten score tables: interface, key order, 1,000-row re-prediction, SHA-256, quantiles | 8,080 B |
| `run_test_bucket_ablation.py` | Test-window bucket ablation: A's replay, hits attributed by region candidate volume / clock / first eligible week | 9,531 B |
| `results/D_metrics.json` | Main result: both runs × three quotas × seven fields, C's replay, deltas, metric definitions, **weekly buckets, two-week windows, region-candidate-volume buckets (K=5/10/20), the mechanism check and the region-candidate-volume boundary sensitivity**, parameters, features, split, replay rule | 52,763 B |
| `results/D_two_week.json` | Two-week comparison for all three quotas: three contiguous blocks that tile the 36 validation days, plus the stored first-two-weeks / last-two-weeks pair | 5,355 B |
| `results/D_supplemental_eta.json` | Supplementary numbers and B's replay | 2,684 B |
| `test_results/D_test_metrics.json` | Held-out result: five Test views × both models × K=5/10/20, B0's and C's published rows, per-view deltas, weekly bucket blocks | 115,365 B |
| `test_results/D_test_weekly.csv` | The 180 weekly records behind the same numbers, one row per view / model / quota / week | 14,496 B |
| `test_results/D_test_audit.json` | Per-file SHA-256, key order, re-prediction residual, score quantiles; model and input hashes | 11,408 B |
| `test_results/D_test_qa.json` | Pass/fail summary of the ten checks (10 files, 30 summaries, 180 weekly records, no failures) | 251 B |
| `test_results/D_test_buckets.json` | Test-window bucket ablation: region-candidate-volume four buckets, clock five buckets and first-eligible weeks × five views × both models, with gaps and alert volume per bucket | 45,345 B |
| `results/D_scores_with_workload.parquet` | 2,568,244 rows × 4 columns (with-feature scores) | 17,548,578 B |
| `results/D_scores_without_workload.parquet` | Same (without-feature scores) | 11,671,324 B |
| `test_results/D_{with,without}_test_{clean,noise_only,missing_only,outage_only,mixed}_scores.parquet` | Ten score tables handed to A: 2,600,831 rows × 4 columns each, keys in A's order (21.2 MB each for the with-model, 11.5-12.2 MB for the without-model) | 139,045,000 B |
| `test_results/D_{with,without}_test_<view>_metrics.json` | A's grader output for each view and each model, untouched (ten files) | ~5,000 B each |
| `test_results/D_test_report.md` | Read-me-first summary of the Test half: five-view table, clean-to-view drift, region-candidate-volume / clock / week bucket tables, reproduce commands | 5,806 B |
| `results/model_with_workload/D_model.txt` / `D_model.joblib` | LightGBM text format / joblib model, 7 features | 844,845 / 846,950 B |
| `results/model_with_workload/D_training_record.json` | Feature list, 30 region categories, hyper-parameters, row counts | 1,961 B |
| `results/model_without_workload/D_model.txt` / `D_model.joblib` | Same, 6 features | 843,774 / 845,878 B |
| `results/model_without_workload/D_training_record.json` | Same | 1,959 B |

Both models were produced by C's `train_classifier.py` (original filenames `C_model.*`) and are **renamed to `D_model.*` inside this folder** to make ownership unambiguous; only the names changed, the contents and checksums did not. `D_model.joblib` reports `n_features_in_` = 7 and 6 respectively, matching the feature list in each training record. Re-running the script still writes `C_model.*`.

## Reproducing

1. Have A's validation bundle (`train_snapshots.parquet`, `validation_snapshots.parquet`, `validation_outcomes.parquet`, `A_metrics.json`) and C's folder (`train_classifier.py`, `results/C_scores.parquet`).
2. Point `--c-dir` at C's folder and `--a-dir` at A's bundle (see "Environment and how to run"); no line inside the script needs editing.
3. Run it to regenerate both models, both score tables and `d_ablation_official.json` (shipped here as `D_metrics.json`).
4. To verify without retraining: `joblib.load("D_model.joblib")`, read `features` from `D_training_record.json`, run `predict_proba` over the snapshot table — that returns 94.50% and 91.95%.
5. For the held-out run: `run_test_ablation.py` with the arguments listed under "Independent Test set". Both models ship with the folder, so this needs no training - only A's `DS4023_test_A` folder (five views plus `code/`).
6. To audit what came out: `python verify_test_submission.py --a-dir "<A folder>" --score-dir "<the --out folder from step 5>" --model-dir "results" --out "test_results"`. It rewrites `test_results/D_test_audit.json` and `test_results/D_test_qa.json`, and prints one line per score file; the expected ending is `QA passed: True`.
7. For the region-candidate-volume / clock / week split on Test: `python run_test_bucket_ablation.py --a-dir "<A folder>" --score-dir "<the --out folder from step 5>" --out "test_results"`. It rewrites `test_results/D_test_buckets.json` and prints the clean-view check, which must read 7,601 hits and 93.04% for D_with.
