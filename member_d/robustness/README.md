# Robustness: does `courier_open_orders` survive corrupted telemetry, and can retraining recover it?

This folder is a separate experiment from `results/` and `test_results/`. It answers one question that
the five Test views cannot answer on their own: if the two telemetry inputs are noisy, partially
missing and interrupted, does the model merely score worse, or is the damage something retraining can
fix? The layout follows member C's `robustness/` folder so the two can be read side by side.

Only the validation period (2022-08-20 -> 2022-09-24) is used for the four-cell design. The Test views
are used afterwards, with the retrained models, exactly as C did it.

**Naming.** Two different quantities appear below and are never interchanged. `courier_open_orders` is
the courier's **own** open-order count at decision time - the column the `without` arm drops. *Region
candidate volume* is the number of candidate orders competing in the same region at the same half-hour;
no model consumes it, so a cut on it cannot re-import the dropped column. Internal names
`with_workload` / `without_workload` and the `workload` bucket block are shorthand: the first pair means
the column, the bucket block means the region candidate volume.

## 1. Inputs

| | |
|---|---|
| Clean bundle | `train_snapshots.parquet` (5,453,640 rows), `validation_snapshots.parquet` (2,568,244 rows), `validation_outcomes.parquet` |
| Corrupted bundle | `pickup_corrupted_v1`: same keys, same rows, same labels; only `waiting` and `courier_open_orders` are perturbed |
| Corruption | noise on **20% of rows per input** (`noise_rate` 0.2 and `workload_noise_fraction` 0.2: Gaussian sd 5 min for `waiting`, a shared rounded count error with sd max(1, 0.2 x count) for `courier_open_orders`), 10% missing per input, a 60-minute outage on 10% of courier workdays hitting both inputs, seed 20261124 |
| Labels used for training | `late` only; the corruption flags, windows and examples are audit material and never enter the model |
| Rows set to missing (train) | 575,219 (`waiting`) / 577,591 (`courier_open_orders`) |
| Rows set to missing (validation) | 269,117 (10.5%) / 265,385 (10.3%) |
| Rows carrying visible noise (validation) | 454,689 `waiting` (17.7%) / 355,805 `courier_open_orders` (13.9%) |
| Rows inside an outage window (validation) | 13,552 rows, in 1,821 courier-day windows of 60 minutes |

The 20% density and the 17.7% visible share differ for two reasons: a row that is afterwards set to missing
or falls inside an outage block is no longer a visibly noisy row, and for the integer `courier_open_orders`
a perturbation that rounds back to the same count leaves no visible change.
`pickup_corrupted_v1/corruption_manifest.json` is the authority for every count in this table.

Key checks run before anything else: the clean and corrupted views have identical candidate counts,
identical `region_id` / `snapshot` / `order_id`, and identical `remaining`. So the only thing that
differs between the two evaluation views is the pair of telemetry columns.

## 2. Design: four cells per feature set

| | trained on clean data (shipped model) | trained on corrupted data (retrained here) |
|---|---|---|
| evaluated on clean validation | Original x Clean | Improved x Clean |
| evaluated on corrupted validation | Original x Corrupted | Improved x Corrupted |

`Improved` is trained **only** on the corrupted training rows, never on clean rows and never on a mix,
so there is no double counting. It keeps the shipped model's structure and budget: 240 trees,
learning rate 0.05, 31 leaves, `min_child_samples` 20, seed 42, no class weights. Missing values are
left to LightGBM's native handling instead of being filled, which is exactly what makes the
corrupted training view usable.

The whole grid is run twice, once with `courier_open_orders` in the feature set and once without, so
the result can be read against D's own ablation.

## 3. Validation result (A's grader, `--split validation`, denominator 7,218 known overdue orders)

K = 10, coverage / hits / alerts / precision:

| Model x eval | with `courier_open_orders` | without `courier_open_orders` |
|---|---|---|
| Original x Clean | 94.50% / 6,821 / 173,334 / 3.95% | 91.95% / 6,637 / 174,501 / 3.82% |
| Original x Corrupted | 93.61% / 6,757 / 173,581 / 3.91% | 91.83% / 6,628 / 175,398 / 3.79% |
| Improved x Clean | 94.75% / 6,839 / 173,290 / 3.96% | 92.01% / 6,641 / 174,658 / 3.81% |
| Improved x Corrupted | 94.39% / 6,813 / 173,562 / 3.94% | 91.59% / 6,611 / 174,756 / 3.80% |

K = 5 and K = 20, coverage:

| Model x eval | with: K=5 / K=10 / K=20 | without: K=5 / K=10 / K=20 |
|---|---|---|
| Original x Clean | 77.94 / 94.50 / 99.52 | 74.05 / 91.95 / 98.97 |
| Original x Corrupted | 77.13 / 93.61 / 99.27 | 73.86 / 91.83 / 99.03 |
| Improved x Clean | 78.54 / 94.75 / 99.47 | 73.91 / 92.01 / 98.86 |
| Improved x Corrupted | 77.78 / 94.39 / 99.39 | 73.22 / 91.59 / 99.00 |

Median lead time at K=10: 150 min for every `with` cell, 120 min for every `without` cell.

### What the four cells say

**With the feature.** Corruption costs the shipped model **0.89 pp** (94.50% -> 93.61%, 64 fewer
overdue orders found, 247 more alerts). Retraining on corrupted data gives back **0.78 pp**
(93.61% -> 94.39%, 56 orders recovered), leaving a residual gap of **0.11 pp** against the clean
baseline. The same retrained model is also **0.25 pp better** on clean validation than the shipped
one (94.75%), so the recovery is not paid for by a clean-input regression.

**Without the feature.** This control is *not* a clean input: the `without` arm still reads the corrupted
`waiting` column, and only `courier_open_orders` is dropped from its feature list. The 0.12 pp drop
(91.95% -> 91.83%, 9 orders) is therefore what corruption can still do through `waiting` alone - small,
but not zero. Retraining does **not** help here either: on corrupted input it lands at **91.59%**, i.e.
0.24 pp *below* the shipped model on the same input. Read against the cell above, the feature is the
channel corruption damages most and the only channel retraining can repair, while the `waiting` channel
is barely damaged and not repaired at all.

**What this grid cannot say.** The four cells vary training data and evaluation data together, so they
attribute the loss to *the pair of telemetry columns*, not to one column. A `waiting`-only view and an
`courier_open_orders`-only view on the same frozen models are a separate experiment and are not claimed
here; until that is run, the 0.89 pp and the Test difference between the shipped and retrained models
remain joint figures for the two columns.

**One honest anomaly.** Without the feature, K=20 corrupted coverage is 99.03% against 98.97% clean,
i.e. +0.06 pp in the "wrong" direction. At that quota the replayed alerts differ by only ~4,600 rows
(247,103 vs 246,846) and the metric is saturated; it is not evidence that corruption helps.

## 4. Test views, retrained models only (K = 10, coverage / hits / alerts / precision)

| View | Improved with | Improved without |
|---|---|---|
| clean | 93.21% / 7,615 / 176,267 / 4.32% | 90.98% / 7,433 / 177,389 / 4.19% |
| noise_only | 92.91% / 7,591 / 176,262 / 4.31% | 90.93% / 7,429 / 177,407 / 4.19% |
| missing_only | 93.40% / 7,631 / 176,536 / 4.32% | 91.20% / 7,451 / 177,494 / 4.20% |
| outage_only | 93.21% / 7,615 / 176,298 / 4.32% | 90.87% / 7,424 / 177,387 / 4.19% |
| mixed | 93.05% / 7,602 / 176,483 / 4.31% | 90.91% / 7,427 / 177,509 / 4.18% |

Read against the shipped models in `../test_results/`: the retrained `with` model is 0.17 pp above the
shipped model on clean Test (93.21% vs 93.04%) and **0.65 pp above it on the mixed view** (93.05% vs
92.40%). Nothing here is used for model selection - the Test rows are scored once, after the fact.

## 5. Cross-check with C

D's `with` model is numerically the same classifier as C's (bit-identical scores on all 2,600,831
clean Test candidates, see `../PARITY.md`), and it was retrained here with the same data, the same
features and the same budget. The four `with` rows above therefore reproduce C's published numbers
exactly: 94.50 / 94.75 / 93.61 / 94.39 at K=10, and 77.94 / 78.54 / 77.13 / 77.78 at K=5. The
`without` half is D's own addition.

## 6. Files

| File | What it is |
|---|---|
| `D_{Original,Improved}_{with,without}_{clean,corrupted}_metrics.json` | Eight grader outputs, `--split validation`, one per cell |
| `D_Improved_{with,without}_test_{clean,noise_only,missing_only,outage_only,mixed}_metrics.json` | Ten grader outputs, `--split test`, for the retrained models |
| `D_Improved_with_model.txt` / `D_Improved_with_model.joblib` | Retrained model, 7 features, corrupted training view |
| `D_Improved_without_model.txt` / `D_Improved_without_model.joblib` | Same, 6 features |
| `D_Improved_{with,without}_training_record.json` | Rows, labels, features, parameters and region categories |
| `D_robustness_summary.json` | All eighteen metric blocks in one file, for quick comparison |
| `D_robustness_test_comparison.json` | The ten Test rows set against the shipped models, view by view, with the deltas |
| `D_robustness_scoring_record.json` | SHA-256 of both retrained models, both training records, all five input tables and all eighteen score tables |
| `run_robustness.py` | The script that produced all of the above |

The eighteen score tables (270 MB) are **not** in this repository: the same reason the ten Test tables
travel as a Release asset applies here. They ship as `D_robustness_scores.zip` in the [`v1.0` release](https://github.com/lydia060115/ML-Project/releases/tag/v1.0),
with the same `region_id, snapshot, order_id, score` interface, and every metric JSON above can be
reproduced from them with the command below.

## 7. Reproduce

```bash
python robustness/run_robustness.py --clean-dir "<A clean bundle>" --dirty-dir "<pickup_corrupted_v1>" --test-dir "<DS4023_test_A>" --pkg "." --out "<scratch folder, ASCII path>"
```

The script trains the two retrained models, writes the eighteen score tables, calls A's
`pickup_benchmark.py` for every cell, and moves the JSON results into `robustness/`. It refuses to run
if the corrupted view changes the candidate keys or the `remaining` column, and it asserts that the
shipped `with` model still returns 94.50% and the `without` model 91.95% on clean validation before it
scores anything else.
