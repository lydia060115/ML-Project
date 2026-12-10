# D — Quota Control, `courier_open_orders` Ablation, Result Reveal

**DS4023 · LaDe-P pickup data · validation window 2022-08-20 → 09-24 (36 days) · test window 2022-09-25 → 11-01**

**Naming.** Two different quantities appear below and are never interchanged. `courier_open_orders` is
the courier's **own** open-order count at decision time - the column the `without` arm drops. *Region
candidate volume* is the number of candidate orders competing in the same region at the same half-hour;
no model consumes it, so a cut on it cannot re-import the dropped column. Internal names
`with_workload` / `without_workload` and the `workload` bucket block are shorthand: the first pair means
the column, the bucket block means the region candidate volume.

## Open it

Double-click `demo/combined_demo.html`. It is a single file: no install, no network, no data folder to keep next to it — the numbers are embedded in the page itself.

- Drop-down at the top right switches between models **A / B / C / D**.
- Inside the "Alerts vs …" chart, three buttons switch the metric: **coverage / hit rate / lead time**.
- Press **Reveal results** in C's panel; the block below shows hits, missed, lead time and out-of-pool orders.
- The ablation section carries six tables: the validation result, where in the calendar the gain sits, where in the region's candidate volume it sits, an **Independent Test** block with the held-out result on 2022-09-25 → 11-01, and two Test bucket tables - where the Test gain sits by region candidate volume and by week.
- The page is entirely in English, including the comments in its source.

The paper and the deck are not shipped in this repository; the write-up they were printed from is `ABLATION.md`.

## What is in the folder

Laid out the way member C's folder is (`member_c/`): one member folder at the repo root, scripts at
the top, and `results/` / `test_results/` / `demo/` underneath.

```
member_d/
├─ README.md                    this file
├─ requirements.txt             what a re-run needs (pandas / numpy / pyarrow / lightgbm / scikit-learn / duckdb); the page needs none
├─ METRICS.md                   the group's metric definitions on one page (coverage, the two alert ratios, weeks, region candidate volume, clock)
├─ PARITY.md                    step-by-step table: what B did, what C did, what D does, and the file that proves each step
├─ ABLATION.md                  the full experiment write-up: question, data flow, result, checks, limits, reproduction
├─ run_c_ablation.py            retrains both runs through C's own trainer, then replays and splits by week and by region candidate volume
├─ run_eta_ablation.py          supplementary ETA ablation
├─ run_test_ablation.py         held-out run: scores both frozen models on A's five Test views, graded by A's grader
├─ verify_test_submission.py    audit: interface, key order, 1,000-row re-prediction, SHA-256, quantiles
├─ run_test_bucket_ablation.py  Test split by region candidate volume / clock / first eligible week, on A's own replay
├─ results/                     validation numbers and both frozen models
│  ├─ D_metrics.json            official D numbers, features, params, split, replay rule, weekly buckets, region-candidate-volume buckets, cut-point sensitivity
│  ├─ D_supplemental_eta.json   supplementary numbers and B's replay
│  ├─ D_two_week.json           three contiguous two-week blocks that tile the 36 validation days, plus the stored first/last pair
│  ├─ D_scores_with_workload.parquet     17.5 MB - one score per validation candidate, keys in A's order
│  ├─ D_scores_without_workload.parquet  11.7 MB - the same rows, feature dropped
│  ├─ model_with_workload/      D_model.txt, D_model.joblib, D_training_record.json
│  └─ model_without_workload/   the same three files, with courier_open_orders dropped
├─ test_results/                held-out Test numbers, and the score tables A collects
│  ├─ D_{with,without}_test_{clean,noise_only,missing_only,outage_only,mixed}_scores.parquet
│  │                            ten tables, 2,600,831 rows x 4 columns each (21 MB for the with-model, 11 MB for the without-model)
│  ├─ D_{with,without}_test_<view>_metrics.json   A's grader output, one per view and model, untouched (ten files)
│  ├─ D_test_report.md          the read-me-first summary: five views, clean-to-view drift, three bucket tables
│  ├─ D_test_metrics.json       five Test views × both models × three quotas, with B0's published row and C's rows
│  ├─ D_test_weekly.csv         the 180 weekly records behind those numbers, flattened
│  ├─ D_test_buckets.json       the same Test run split by region candidate volume (4), clock (5) and week (6)
│  ├─ SCORES_OW.md              where the ten order-weighted held-out tables live (release v1.3)
│  ├─ D_test_audit.json         per-file SHA-256, key order, re-prediction residual, score quantiles
│  └─ D_test_qa.json            the ten checks that passed
├─ robustness/                  corrupted-telemetry experiment, laid out like member_c/robustness/
│  ├─ README.md                 design, four cells, the eight validation rows, the Test rows, the caveats
│  ├─ D_{Original,Improved}_{with,without}_{clean,corrupted}_metrics.json   eight grader outputs
│  ├─ D_Improved_{with,without}_test_<view>_metrics.json                    ten grader outputs
│  ├─ D_Improved_{with,without}_model.txt / .joblib                         models retrained on corrupted data
│  ├─ D_Improved_{with,without}_training_record.json                       rows, labels, features, parameters
│  ├─ D_robustness_summary.json                                            all eighteen metric blocks in one file
│  ├─ D_robustness_test_comparison.json                                   the ten Test rows against the shipped models
│  ├─ D_robustness_scoring_record.json                                    SHA-256 of models, records, inputs and all score tables
│  └─ run_robustness.py                                                    trains, scores, grades, files the results
├─ single_column/               the two telemetry columns separated, on two windows
│  ├─ README.md                 sixteen cells per window, the invariance check, the caveats
│  ├─ run_single_column.py      window 2022-08-20 -> 2022-09-25, the four frozen models, four views
│  ├─ build_window_bundle.py    rebuilds an earlier window's clean bundle from the raw file
│  ├─ run_window_matrix.py      fits the four models on one window and runs its sixteen cells
│  ├─ count_boundary_orders.py  counts the orders accepted before each window's start, from the raw file
│  ├─ D_column_record|cells|gaps|invariance.json            window 2022-08-20 -> 2022-09-25
│  ├─ D_window_2022-07-16_2022-08-20_record|cells|gaps|invariance.json   window 2022-07-16 -> 2022-08-20
│  └─ *_metrics.json            the raw grader output for every cell, sixteen per window
├─ grouping/                    region competition x the courier's own load, two attribution rules
│  ├─ README.md                 the cross tables, the reconciliation, the limits of the bins
│  ├─ run_group_cross.py        builds the cross table for any view and checks the cell totals
│  ├─ D_group_cross_test_mixed.json / .csv                     Test mixed, K=10 paired
│  ├─ D_group_cross_validation_both_corrupted.json / .csv      validation double-corrupted, K=10 paired
**Five views at three budgets.** `results/D_five_view_three_budget.md` puts the five supplied Test views side by side at K=5, 10 and 20. The paired gap is +4.03 to +4.82 pp at K=5, +1.16 to +2.04 at K=10 and +0.13 to +0.38 at K=20: as the budget widens, twenty slots per round start covering the late orders regardless of ranking, so the input choice matters most exactly where it is cheapest to act, and least where the queue is already wide. The mixed view gives the smallest gain at every budget, which is what a feed that is noisy, incomplete and interrupted at once should do.

├─ figures/                     the two figures, drawn from the shipped JSON: the load gain by region volume and courier load, and the single-column contrast
│  ├─ README.md                 what each panel shows
│  ├─ make_figures.py           regenerates both PNGs
│  ├─ fig1_group_panel.png      gap over region competition x courier load, every cell with its denominator
│  └─ fig2_column_panel.png     four single-column views plus the outage case
├─ stress/                      thirty-six degraded feeds: four corruption classes, three intensities, three seeds
│  ├─ README.md                 the grid, the per-class tables, the per-week split, and what the reversal means
│  ├─ run_stress_36.py          one call: generate, score both arms, grade, summarise
│  ├─ gen_views.py              generation only, resumable
│  ├─ score_views.py            scoring and grading only, resumable
│  ├─ rebuild_weekly.py         attaches the six per-week blocks to every cell, no rescoring
│  └─ D_stress_36_validation.json                              the 36 cells, weekly included
├─ intervals/                   the paired difference with a 95 % interval, six seven-day blocks
│  ├─ README.md                 method, the six-row result table, the hit identity, what history can and cannot say
│  ├─ run_interval_bootstrap.py one call per view and quota, 5,000 week-block resamples, identity asserted
│  └─ D_intervals_*.json        gap, CI, per-week table, four-way hit split, input SHA-256
├─ cost/                        what the deliverable costs to run
│  ├─ README.md                 measurement, dependencies, data locations, hashes, every command
│  ├─ D_cost_measurement.json   the timing record
│  └─ measure_scoring_cost.py   the measurement itself
├─ boundaries/                  the edges of the conclusion: weeks, blackout rounds, boundary orders, two cases
│  ├─ README.md                 the checks with their tables and what they do not establish
│  ├─ run_boundary_checks.py    weekly blocks, first-look cohort, boundary replay, case traces
│  ├─ run_outage_rounds.py      hits during a blackout and the recovery after it, from the shipped flags
│  ├─ D_boundary_checks_test_mixed.json                        Test mixed
│  ├─ D_boundary_checks_validation_both_corrupted.json         validation double-corrupted
│  ├─ D_outage_rounds_test_mixed.json                          Test mixed, outage rounds
│  └─ D_outage_rounds_validation_both_corrupted.json           validation, outage rounds
├─ latest_c/                    the same ablation on C's latest order-weighted model
│  ├─ README.md                 recipe, replication check, coverage / single column / intervals / cross / weekly
│  ├─ run_order_weighted_ablation.py   trains both arms, checks against C's model, scores seven views
│  ├─ D_order_weighted_sync.json       params, features, replication, per-view coverage and gaps
│  ├─ order_weighted_with.txt   7 inputs; predictions equal C's shipped model on every Test candidate
│  ├─ order_weighted_without.txt       6 inputs
│  ├─ D_order_weighted_single_column.json   four column mixes, both arms, invariance assertion
│  ├─ D_order_weighted_single_column_window1.json   the same four mixes on 2022-07-16 → 08-20
│  ├─ D_intervals_*_ow_k{5,10,20}.json      six interval runs (Test mixed, validation both corrupted)
│  ├─ D_group_cross_*_ow.json / .csv        two cross tables at the new recipe
│  ├─ D_stress_36_validation_ow.json        36 stress cells, both arms
│  ├─ D_boundary_checks_*_ow.json           weekly direction, blackout cohort, replay, two cases
│  ├─ D_outage_rounds_*_ow.json             first-look cohort, exposed cohort, inside / after the block
│  ├─ D_cost_order_weighted.json            timing runs, machine, rows per second
│  ├─ D_metrics_ow.json / D_two_week_ow.json   the validation numbers the page and summary tables read
│  ├─ D_test_metrics_ow.json / D_test_buckets_ow.json   held-out views, and their clock and week buckets
│  ├─ cells/                    A's grader output for the eight single-column cells
│  └─ cells_win1/               A's grader output for the earlier window's eight cells
└─ demo/                        what the page is built from
   ├─ combined_demo.html        the demo page (English UI, data embedded)
   ├─ build_combined.py         rebuilds the page from the files beside it
   ├─ c_module_en.*             C's quota module (JS/CSS) and its data, English
   ├─ reveal_module_en.*        my reveal module (JS/CSS), English
   ├─ rounds.json               per-round pool / lists / outcomes
   ├─ strategy_compare.json     full-period and per-round metrics, five strategies
   ├─ model_lists.json          4 models × 4 rounds × 3 quotas, every shortlist entry
   └─ case_round.json, case_candidates.json   the case I picked, and the pool behind it
```

`ABLATION.md` is the full experiment write-up: question, data flow, features and parameters, the three-quota result table, the weekly and two-week breakdowns, the region-candidate-volume breakdown with its boundary check, the comparability check against C's own scores, the metric definitions (two alert ratios kept strictly separate, only one of which is Precision), the held-out Test table with its five views, conclusions, limitations, a file-by-file table and the reproduction steps.

**Rebuilding the page** needs nothing but this folder:

```powershell
python demo\build_combined.py            # rewrites demo\combined_demo.html
```

The builder reads only the English module resources and the four data files shipped beside it, plus `results/D_metrics.json`, `results/D_two_week.json` and `test_results/D_test_*.json` for the tables and the red curve. No absolute path is hard-coded anywhere.

**Size.** The folder is 219 files / 202.5 MB, and the twelve score tables in it account for almost all of it: 139 MB for the ten Test tables and 28 MB for the two validation ones — plus 12 MB of robustness metrics, models and records, 2.1 MB of models and result files in `latest_c/`, and about 1 MB for `single_column/`, `grouping/`, `boundaries/` and `intervals/`. The largest single file is 21.2 MB, so every file stays under GitHub's 25 MB browser-upload limit.

**Everything that produced a number ships with the folder, scores included.** `D_training_record.json` carries the feature list, the region categories and the hyper-parameters, so a run can be re-scored *without retraining*: read `features` from the record, load `D_model.joblib` (`D_model.txt` is the same booster in LightGBM's own text format, readable with `Booster(model_file=...)`), and call `predict_proba` over the 2,568,244 validation snapshots — that reproduces 94.50% (with `courier_open_orders`) and 91.95% (without) exactly. The two intermediate validation score tables (`results/D_scores_*.parquet`, 27.9 MB together, `region_id, snapshot, order_id, score`) are committed next to the models, and the ten Test tables in `test_results/` are the exact files handed to A — so a reader can join key for key and check any number in this folder, not just trust it.

Inputs are course/group material, not mine to redistribute: `validation_snapshots.parquet` (2,568,244 rows), `validation_outcomes.parquet` (323,731 orders) and `train_snapshots.parquet`, all produced by member A from the shared LaDe-P dataset (`0000 (1).parquet`, 93.6 MB). They are kept in the group folder rather than in this repository — which is why the two `.py` scripts take the folders as `--c-dir` / `--a-dir` / `--b-dir` arguments instead of pointing at anyone's local disk.

## My two deliverables

**1. `courier_open_orders` ablation.** Same model, same data, same hyper-parameters (240 trees / 0.05 / 31 leaves / seed 42); the only change is dropping `courier_open_orders` (the courier's current open-order count) from the feature list, then replaying the validation set under identical rules.

| quota | coverage (with → without) | hits | alerts | median lead |
|---|---|---|---|---|
| K=5 | 77.94% → 74.05% (−3.89 pp) | 5,626 → 5,345 | 108,844 → 108,695 | 120 → 90 min |
| K=10 | 94.50% → 91.95% (−2.55 pp) | 6,821 → 6,637 | 173,334 → 174,501 (+1,167) | 150 → 120 min |
| K=20 | 99.52% → 98.97% (−0.55 pp) | 7,183 → 7,144 | 243,923 → 246,846 | 180 → 150 min |

Reading: the tighter the quota, the more the feature is worth; at K=20 the gain is essentially nil. At K=10 removing it costs 184 hits *and* issues 1,167 more alerts than before — coverage, alert hit rate, lead time and alert volume all degrade together, so there is no accuracy-for-volume trade-off. The feature is worth 2.55 pp at K=10, against 1.04 pp gained by switching to ETA regression.

**The same ablation on the model C now ships.** C replaced its classifier with the order-weighted refit at `4e84430` (240 trees, lr 0.05, 31 leaves, seed 42, trained on the corrupted view with per-order equal weight), so the two arms were retrained from that recipe as well (`latest_c/`). The with arm reproduces C's `delivery/models/order_weighted.txt` on all 2,600,831 clean Test candidates (max |difference| 0.0) and returns C's headline K=10 94.0514 % / 93.6475 % to four decimals. Validation, same rules:

| quota | coverage (with → without) | hits | alerts | median lead |
|---|---|---|---|---|
| K=5 | 79.73% → 74.29% (−5.44 pp) | 5,755 → 5,362 | 108,658 → 107,579 | 90 → 90 min |
| K=10 | 95.12% → 91.76% (−3.37 pp) | 6,866 → 6,623 | 172,335 → 172,633 (+298) | 120 → 120 min |
| K=20 | 99.58% → 98.91% (−0.68 pp) | 7,188 → 7,139 | 241,914 → 244,328 | 180 → 150 min |

The direction, the monotonicity in the quota and the pattern of the losses are unchanged, and the gap is wider at every budget (−3.37 pp against −2.55 at K=10), so the column's value is not a property of the older model. On Test the same recipe gives **+2.66 pp** clean, +2.50 noise, +2.59 missing, +2.72 outage and +2.35 mixed at K=10, and every deeper check was repeated there as well: single column (swapping `courier_open_orders` alone costs 0.32 pp and 23 hits, `waiting` alone gives 0.11 pp back, without-arm invariance 0.0), intervals (Test mixed K=10 +2.35 pp, **[+0.50, +3.68]**, which clears zero where the Original pair did not), the cross table (101+ candidates +210 on Test and +218 on validation, outside it −18 / −8), the weekly split (6/6 positive on both validation views, 4 of 6 on Test mixed), the 36-cell stress grid (**36/36 positive**, mean +3.19 pp, min +2.67 pp), the blackout and boundary replay (+209 / +192 net with the carry-in and unknown-outcome orders removed) and the cost of the column (+27.66 % median per 100,000 rows). The two figures in `figures/` and the demo page are drawn from these files, so the pictures, the page and the tables quote the same model; `PARITY.md` records which model version each table ablates.

Precision is quoted the way A, B and C quote it: **overdue hits ÷ alerts whose outcome is known** — 3.95% with the column and 3.82% without at K=10, with the 560 unknown-outcome alerts excluded from both sides. Using every alert as the denominator instead would read 3.94% / 3.80%; that ratio is kept in `D_metrics.json` as `confirmed_hit_share_all_alerts`, is labelled a *share* everywhere, and is never called precision in this package.

**Two-week blocks (K = 10).** The 36 validation days cut into three consecutive blocks, same orders in numerator and denominator, nothing dropped or double counted:

| block | days | overdue orders | with | without | Δ coverage |
|---|---:|---:|---:|---:|---:|
| 08-20 → 09-02 | 14 | 2,307 | 97.57% | 97.66% | −0.09 pp |
| 09-03 → 09-16 | 14 | 3,481 | 92.79% | 88.48% | **+4.31 pp** |
| 09-17 → 09-24 | 8 | 1,430 | 93.71% | 91.19% | **+2.52 pp** |

So the first fortnight is flat, the second carries the whole gain, and the closing eight days hold most of it. The stored pair (first two weeks −0.09 pp, last two weeks +3.62 pp) says the same thing from a different cut; both live in `results/D_two_week.json`.

**Where the gain comes from.** Splitting the window by the day an order first entered the pool (the same orders in the numerator and the denominator; the six buckets sum to 7,218): the column is neutral over the light first two weeks (−0.09 pp) and worth +3.62 pp over the last two weeks, peaking at +5.53 pp in the week with the largest overdue count (09-10..09-16) and +6.20 pp on 09-24. The gain is therefore **conditional on courier load**, not a flat improvement, and the report states it that way. The full table is in `ABLATION.md`; all three quotas are in `D_metrics.json` → `weekly`.

**Where in the region's competition, specifically (K = 10).** Region candidate volume here is the number of candidate orders competing in that region at that half-hour — a business quantity that no model consumes and that is *not* the column removed by the ablation (the courier's own open-order count is `courier_open_orders`, a different quantity). Each order is attributed to the half-hour it first entered the pool:

| open orders in the half-hour | overdue orders | with feature | without | Δ |
|---|---:|---:|---:|---:|
| 1–20 (quota covers the whole pool) | 431 | 100.00% | 100.00% | +0.00 pp |
| 21–50 | 894 | 99.78% | 100.00% | −0.22 pp |
| 51–100 | 2,116 | 98.58% | 99.91% | −1.32 pp |
| 101+ | 3,777 | 90.34% | 84.67% | **+5.67 pp** |

The reading is sharper than the weekly one: where the pool fits inside the quota both models find every overdue order, so the column cannot help; in the 21–100 range it is a few dozen orders *worse*; and the entire net +184 comes from the 101+ bucket (+214 there, −30 everywhere else). At K=5 the same bucket is worth +9.90 pp. Cut-point choice does not drive this — coarser, finer and quartile-based edges reproduce the same shape (up to +15.54 pp in the most crowded quarter), and the check ships in `D_metrics.json` → `workload` block's `boundary_sensitivity`. Bucketing by the dropped column itself (`courier_open_orders`, above 30 open orders) reaches +22.52 pp, which is consistent with the mechanism but reported only as an illustration, since that split is self-referential.

Scope of the claim: the ablation is run only on C's classifier. The with-feature row reproduces C's nine delivered numbers exactly, which is the evidence that the two runs are comparable.

**Held-out check on the Test window (2022-09-25 → 11-01).** Same two models, no retraining, on member A's shipped `DS4023_test_A`: five views over the same 2,600,831 candidate rows, 332,319 orders and 8,170 known overdue orders, differing only in `waiting` and `courier_open_orders`. Each score table was graded by A's own `pickup_benchmark.py score … --split test`.

| K=10 view | B0 (B's published row) | D with | D without | gap |
|---|---|---|---|---|
| clean | 95.25% / 7,782 | 93.04% / 7,601 | 90.99% / 7,434 | **+2.05 pp** |
| noise only | 95.23% / 7,780 | 92.99% / 7,597 | 90.99% / 7,434 | +2.00 pp |
| missing only | 95.25% / 7,782 | 93.02% / 7,600 | 91.13% / 7,445 | +1.89 pp |
| outage only | 95.18% / 7,776 | 93.00% / 7,598 | 90.95% / 7,431 | +2.05 pp |
| mixed | 94.90% / 7,753 | 92.40% / 7,549 | 91.24% / 7,454 | **+1.16 pp** |

Coverage / hits at K=10. Three things the table says: the +2.55 pp validation gap reappears as **+2.05 pp on clean Test orders** (167 more overdue orders, 959 fewer alerts than the same model without the column), so the result is not a validation artefact; the gap is still **+2.00 / +1.89 / +2.05 pp** under noise, missing and outage, but shrinks to **+1.16 pp** when all three hit at once, because the column that carries the signal is also the one that degrades — D with it loses 0.64 pp against its own clean row in the mixed view, D without it *gains* 0.25 pp; and the gap never reverses, so dropping the column is still the losing move on dirty data. D with the column is C's classifier retrained, so its rows reproduce C's published ones to the digit (93.04% clean, 92.40% mixed), and B0's row is quoted from B's own report on the same views.

That reproduction is exact, not approximate: the two serialised models differ as files, but on all 2,600,831 clean Test candidates they return bit-identical predictions (max absolute difference 0.0). So the five `D_with` score tables are C's row re-derived, shipped as the equal-footing check; the new information in the handoff is the five `D_without` tables and the gap between the rows. The rows reproduced here are C's baseline classifier (`test_results/C_test_report.md`); C's later refit and order-weighted models sit above that baseline, so the gap measured here is the column's effect at the baseline model. See `PARITY.md`.

**The same ablation on C's latest model (new).** `latest_c/` repeats the two-arm comparison on the order-weighted refit C shipped at `4e84430` (240 trees, lr 0.05, 31 leaves, seed 42, trained on the corrupted view with per-order equal weight), so the column is also measured on the model the group ships rather than only on the baseline beneath it. The with arm reproduces C's `delivery/models/order_weighted.txt` on all 2,600,831 clean Test candidates (max |difference| **0.0**) and returns C's headline numbers to four decimals (K=10 clean **94.0514 %**, mixed **93.6475 %**). Gap with − without at K=10: **+2.66 pp clean** (94.05 → 91.40 %, 217 more overdue orders), +2.50 noise, +2.59 missing, **+2.72 outage**, +2.35 mixed, **+3.37 pp on validation clean** and +2.91 pp on validation mixed. The shape of the main tables survives the switch — widest at K=5 (+4.92 to +5.44 pp), nearly closed at K=20 (+0.29 to +0.40 pp on Test), positive in all seven views — and the K=10 gap grows by about half a point, because the refit lifts the arm that keeps the column while the arm without it stays at 91.4 / 91.3 %. The deeper checks were redone at the same recipe: single column (0.32 pp and 23 hits for the column alone), intervals (+2.35 pp, [+0.50, +3.68]), the cross table (+210 / +218 inside 101+ candidates), the weekly split, the 36-cell stress grid (36/36 positive, mean +3.19 pp), the blackout cohort and boundary replay (+209 / +192 net after removing carry-in and unknown-outcome orders), and the cost (+27.66 % median, 0.194 s per 100,000 rows against 0.152 s). C's branch keeps the baseline it replaced (`test_results/C_test_report.md`, `delivery/models/original.txt`, `04_historical/historical_test_archived_reference.csv`) beside the new models, and `PARITY.md` names which of the two each table ablates. Files: everything under `latest_c/`, starting with `latest_c/README.md`.

The ten score tables (`D_with_test_*_scores.parquet`, `D_without_test_*_scores.parquet`) and A's ten metrics files are the deliverable to A; `run_test_ablation.py` regenerates them from the frozen models. `verify_test_submission.py` audits them the way member B audits his own: interface and dtypes, row count, key order against A's `test_snapshots.parquet`, a 1,000-row re-prediction from the frozen model (largest absolute difference **0** on all ten files), SHA-256 of every score file, of both models and of A's inputs, and score quantiles. Result: `test_results/D_test_audit.json` and `D_test_qa.json` (10/10 files, 30 summary rows, 180 weekly records, no failures).

The order-weighted pair's ten held-out tables are the same cells on the newer models: they ship as `D_test_scores_ow.zip` (133.4 MB compressed) on [`v1.3`](https://github.com/lydia060115/ML-Project/releases/tag/v1.3), with `test_results/SCORES_OW.md` as the index and a `MANIFEST.md` inside carrying each table's SHA-256. Re-grading them with A's grader returns 94.0514 / 91.3953 and 93.6475 / 91.2974 exactly.

**Where the gain sits on Test.** `run_test_bucket_ablation.py` replays A's own `select_alerts` on the five shipped views and attributes every hit to a cohort - by region candidate volume (candidates in the order's first half-hour), by clock, and by first eligible week. The replay returns the grader's ten figures exactly, so the attribution sits on the official replay. Two things come out: **4,553 of the 8,170 known late orders start in a half-hour holding more than 100 candidates, and that bucket alone is worth +4.33 pp clean and +3.14 pp under mixed**, while the 21-50 and 51-100 buckets are slightly *negative* because there the quota is not binding; and the gain is an **evening effect** - 18-22 carries 1,742 late orders and +6.72 pp clean, +4.82 mixed, against +0.77 afternoon. Weeks: five of six positive, 10-23 flat at -0.09 pp. The six week groups are C's own definition (half-open Sunday weeks, last group two days), and D_with returns C's published 94.84 / 97.36 / 92.97 / 90.11 / 89.93 / 95.76 there; the clock and region-candidate-volume cuts are D's declared extension because B and C publish neither. `PARITY.md` lists, quantity by quantity, which definitions were traced to B's report or C's json and which numbers may be quoted side by side. All three splits are printed as separate tables on the page and stored per view and per model in `D_test_buckets.json`. `METRICS.md` is the one-page definition sheet this all follows, so a number quoted by A, B, C or D means the same thing.

**Robustness under corrupted telemetry (new).** `robustness/` runs the experiment C ships there, in the same four-cell shape, and repeats it for both feature sets: Original × Clean, Original × Corrupted, Improved × Clean, Improved × Corrupted, all on the 2022-08-20 → 09-24 validation window and all graded by A's `--split validation`. The Improved models are trained only on `pickup_corrupted_v1`'s 5,453,640 rows (20% noise density and 10% missing per input, 60-minute outages on 10% of courier days), with the shipped budget and no clean rows mixed in. At K=10, with the column, corruption costs **0.89 pp** (94.50% → 93.61%) and retraining recovers **0.78 pp** (→ 94.39%, residual −0.11 pp), while the retrained model is **+0.25 pp better** on clean input; without the column, corruption costs only **0.12 pp** and retraining does **not** help (91.59%, i.e. 0.24 pp *below* the shipped model on the same input). The feature is therefore the only channel the corruption can damage and the only one retraining can repair. On Test the retrained models sit above the shipped ones (93.21% clean and 93.05% mixed with the column, against 93.04% and 92.40%). The eighteen score tables (270 MB) ship in the [`v1.0` release](https://github.com/lydia060115/ML-Project/releases/tag/v1.0) as `D_robustness_scores.zip`, the same arrangement the ten Test tables would need if the branch grew further; `robustness/README.md` carries the full tables and the caveats.

**Which of the two columns carries the gain (new).** The four-cell grid above corrupts `waiting` and `courier_open_orders` together, so it can only say "the two columns". `single_column/` separates them: one column is swapped for its corrupted value, the other is left clean, and keys, `remaining`, clock, window, labels, row count and row order are taken from the clean view, so the views differ in nothing else. Sixteen cells per window (4 models × 4 views), every cell graded by A's own `score_submission`; the two pools carry **549** orders accepted before 2022-07-16 and **566** accepted before 2022-08-20, counted from the raw file by `count_boundary_orders.py`, and the 566 is the set C's boundary check drops. On 2022-08-20 → 09-24 the with-minus-without gap is **+2.55 pp clean, +2.51 pp with `waiting` corrupted, +1.86 pp with `courier_open_orders` corrupted, +1.79 pp with both**, so swapping the workload column alone costs the with model **50 of the 64 lost hits**, while corrupting `waiting` alone costs **12 hits** and, on the retrained model, actually gains 10. The earlier window 2022-07-16 → 08-19, rebuilt from the raw file with A's construction and corrupted by A's generator, repeats the direction: **+0.77 pp clean against +0.10 to +1.20 pp under corruption**, with the same ordering of damage. Both `without` models return bit-identical scores on every row when only the workload column is corrupted (max |difference| 0.0 over 2,568,244 and 2,237,927 rows), which is the check that turns that column into a control rather than a result. `single_column/README.md` has both tables, the additivity limits (+184 against singles −12/−50) and what the design cannot say. The sixteen row-level score tables for the first window (201.8 MB) are not in the repository: they ship as `D_column_scores.zip` (169.2 MB) on [`v1.1`](https://github.com/lydia060115/ML-Project/releases/tag/v1.1), with `MANIFEST.md` carrying the SHA-256 of every table and the reproduction command, and `single_column/SCORES.md` as the in-repo index. The same sixteen cells on the order-weighted pair are in `latest_c/`: the shipped window reads **+3.37 / +3.48 / +3.05 / +2.91 pp**, and the earlier window, rebuilt from the raw file, reads **+0.95 / +1.22 / +0.42 / +0.65 pp** with the same ordering of damage; the earlier window's eight row-level tables ship as `D_column_scores_ow.zip` (90.6 MB) on [`v1.2`](https://github.com/lydia060115/ML-Project/releases/tag/v1.2), with `single_column/SCORES.md` as the index.

The four views and the two arms are drawn side by side in `figures/fig2_column_panel.png` (drawn from the order-weighted scores in `latest_c/`), with the Test-outage pair beside them; the left panel is the picture that says the workload column is the fragile one - the gap narrows from +3.37 pp to +3.05 pp when only that column is swapped.

**Where the gain sits, in two dimensions (new).** `grouping/` crosses region candidate volume with the courier's own open-order count at the same round, on the primary paired comparison (Improved with minus Improved without, K=10), with bins fixed before scoring and both attribution rules reported (`first_eligible` and `alert_round`). Every cell carries its denominator, the both-hit / with-only / without-only / both-missed split and the net difference, and the script asserts the cells add back to the whole view: Test `mixed` 8,170 = 7,108 + 441 + 346 + 275, net **+95**; validation double-corrupted 7,218 = 6,424 + 389 + 187 + 218, net **+202**. The gain is a joint condition, not a region effect: **101+ x 16+ is worth +181 on Test and +228 on validation**, while 101+ x 8-15 *loses* 74 and 23, and 51-100 loses 43 and 15 — the workload column pays above sixteen open orders and costs between eight and fifteen. Outside the high-competition group the gap is negative and small (-48 over 3,617 orders, -1.33 pp; validation -18 over 3,441, -0.52 pp), and a blanked load value behaves like a high-load order (+34 / +17) rather than like a row to drop.

The whole cross-table is drawn in `figures/fig1_group_panel.png` (Test mixed, order-weighted arms), one cell per gap, every cell labelled with its denominator, so the +9.14 pp cell on 2,550 orders and the −6.26 pp cell on 894 cannot be read as if they were the same size.

`boundaries/` then tests the four edges: the paired gap is positive on 5 of 6 and 4 of 5 weeks (worst -0.17, -0.37 and -1.37 pp), survives the hardest first-look cohort (765 and 877 orders whose load was blanked at the only moment that decides the shortlist, **+2.22 pp and +3.88 pp**), and is unchanged when the 575 and 16 boundary orders are removed and both sides replay (**+2.76 pp against +2.80 pp**, **+1.17 against +1.16**). Two traced cases show the mechanism: the rescued order rises 204 places in a loaded courier's queue and enters with 90-150 minutes of lead, while the crowded-out one sits in a heavy region with a *mid* load, falls 46 places, and is only reached 30 minutes before its deadline.

**When the feed is down, and how much comes back (new).** `boundaries/run_outage_rounds.py` reads the corruption flags and outage windows the course ships, so an alert is marked as issued inside a blackout by the flag file itself, not by inspecting NaNs. On validation the with model issues **1,847 alerts inside blackout blocks and converts 50 (2.71 %)**, the without model **1,605 and 64 (3.99 %)** - a 1.28 pp precision gap against the column while it is blind, and the same shape on Test (`mixed`: 2,674 / 54 = 2.02 % against 1,804 / 52 = 2.88 %). On the orders that were exposed to a blackout, the with arm is behind by **5 hits on 274 orders (96.72 % against 98.54 %)** on validation and by **2 on 209 orders** on Test; the hits split into during-block (-14 / +9 on validation, +2 / -4 on Test), so the block costs hits while it lasts and the model does not fully recover them afterwards. This is the one place the column visibly costs, it is local (10 % of courier-days), and it leaves the whole-period sign intact.

**How strong the difference is, and where it stops being provable (new).** `intervals/` puts a 95 % interval on the paired difference the way the task book asks: orders attributed to their first eligible week, whole seven-day blocks resampled 5,000 times, the grader's own week groups (which the per-week table reconciles to figure by figure), seed 20261126. **K=5 clears zero on both windows** - Test mixed +4.03 pp on 329 extra hits, [+1.87, +5.93]; validation both-corrupted +4.56 pp, [+0.73, +7.70]. **K=10 clears zero on validation** (+2.80 pp, [+0.52, +5.47]) **and does not on the historical Test window** (+1.16 pp, [−0.39, +2.61]): six blocks is a small sample and the week of 10-23 alone loses 1.65 pp on 1,092 orders, so the +95 hits there cannot be separated from week-to-week noise by this resample. **K=20 hugs zero on both** (+0.13 pp, [−0.08, +0.30]; +0.39 pp, [−0.32, +1.19]), which is the quota saturation the three-budget table already showed, now with an error bar around it. The honest headline is therefore: the column is worth a tight budget, worth about 2.8 pp at the primary quota where the mechanism replicates, and worth almost nothing once slots stop binding - and the historical Test window, being six weeks long, is consistent with that but too short to prove the K=10 step on its own. Each run also asserts the identity the task book names, **new hits minus lost hits equals the total hit difference** - 441 - 346 = 95 on Test at K=10, 389 - 187 = 202 on validation, 45 - 34 = 11 and 60 - 32 = 28 at K=20 - and the four-way split behind it (7,108 / 441 / 346 / 275 on Test) is the same split `grouping/` reports.

**Thirty-six degraded feeds (new).** `stress/` takes the four corruption classes the course supplies down three intensities each - noise 10/20/40 %, missing blocks 5/10/20 %, courier-day blackouts 30/60/120 minutes, mixed stacking all three - and repeats every cell under three seeds (20261124/25/26), against a shared validation window with both Improved models frozen at what `robustness/` trained. A zero-disturbance control view reproduces the shipped numbers to the digit (94.75 % with, 92.01 % without), which is the fingerprint that the harness reads the right columns in the right order. All **36 of 36** cells keep the gap: mean **+2.70 pp**, from +2.05 pp (noise, high intensity, seed 20261124) to +3.33 pp (mixed middle, seed 20261125), net hits +148 to +240. The seeds move the gap by a couple of tenths inside a cell; the intensity is what moves it. Noise is the one axis that erodes the column (+2.53 → +2.42 → +2.11 pp, a 0.42 pp fall from lowest to highest) because it perturbs the queue reading itself. Random missing blocks and blackouts instead hold or widen it (+2.92 and +2.75 pp), since there the column is absent for a stretch or partly removed, and the arm that still carries it in the surviving rounds wins by more. Stacking the three lands between those regimes, not below them (**+2.76 pp**): the blackout component takes the column away exactly for the loaded couriers while noise and missing pull in the same direction, so the gain narrows but does not close. **Week by week**, every cell now carries the grader's six blocks too: 216 week cells, **201 positive and 15 negative**, worst single week **-0.60 pp** on 1,176 orders (noise high, seed 20261125, week of 08-27), and no cell has a negative whole-period gap. The losses are always one or two weeks inside a positive cell, which is exactly what `boundaries/` reports for the two windows.

**2. Result reveal module.** Hits / missed / lead time / out-of-pool orders plus the priority list, replayed round by round. `DReveal.render(container, roundData, k, revealed)`; the implementation sits inside `combined_demo.html` and can be copied out as a whole.

## Data interfaces

- `rounds.json` — per round: `region, snapshot, pool, pool_late, day_known_late, out_of_pool_late, lists{5,10,20}`
- `model_lists.json` — 4 models × 4 rounds × 3 quotas; each entry `{rank, order_id, score_text, remain_min, outcome, lead_min}`
- `strategy_compare.json` — full-period and per-round metrics for all five ranking strategies

Verification: all 12 coverage values match the four delivered result files digit for digit, and C's per-order lists match `rounds.json` entry by entry. The 12 checks are re-runnable from `demo/`.

## Caveats

- The main table is on the **validation set**; the reserved test period (2022-09-25 → 11-01) is reported in the held-out section above. That section uses A's shipped `DS4023_test_A` five views and A's grader; B's published row is quoted for comparison.
- **The Test period is a historical replay, not a blind test.** All three members publish numbers on 2022-09-25 → 11-01, and that window had already been scored before this analysis was written, so nothing here is an independent confirmation on unseen data. D's with-column Test cells reproduce C's byte for byte (ten pairs of metrics objects, `PARITY.md` row by row); what D adds that no one had scored before the freeze is the without-column arm, the column isolation, the cross-table, the boundary checks, the 36 stress cells and the interval - and those are what the claims rest on. No further period is available in the shipped data: the clean bundle ends 2022-10-31 and the raw file covers the same span, so a genuinely unseen window cannot be manufactured from what the course supplies.
- The ten score tables that A needs (163.8 MB) are shipped in `test_results/`; `run_test_ablation.py` regenerates them and `verify_test_submission.py` re-checks them against A's grader.
- Member A's task panel and member B's side-by-side comparison are **not** wired into this page yet; the page contains C's module plus my additions.
- **The candidate pool is a fixed input of this ablation.** `boundaries/` covers the orders that sit on the decision edge of the shipped pool: the cohort whose load was blanked at the only moment that decides the shortlist (765 / 877 orders, still +2.22 / +3.88 pp), the rare orders whose status flips inside the replay (575 / 16 removed, +2.76 against +2.80 pp and +1.17 against +1.16), and the two traced cases. The pool itself - the half-hour snapshot grid and the region radius - comes from the shared pipeline this ablation runs on and stays fixed for it, so every effect reported here is conditional on that pool.
- Snapshot timestamps in the raw data need −8 h to read as local time.
- Everything in this folder is English: page UI and page source comments, every `README.md`, the scripts and their console output, and the text inside every json. Chinese working copies were kept out of the delivered material. The only non-ASCII characters left are typographic ones (dashes, `×`, `Δ`, the box-drawing tree above), plus the folder names of the course bundle that are Chinese as shipped on the shared drive (`A_跑分结果`, the folder the course ships the clean bundle in), quoted verbatim because a reader has to find those directories by the names they actually carry.
