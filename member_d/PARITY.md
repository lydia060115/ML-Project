# Procedure parity: how D's Test run matches B's and C's

D's Test run follows the route B and C took, step by step. This page exists so a reader can check
that without opening four different reports: left column is the step, then what B did, what C did,
what D does, and the file in this package that proves it.

| # | Step | B (`B_test_report.md`) | C (`C_C_test_report.md`) | D | Evidence in this package |
|---|---|---|---|---|---|
| 1 | Input | A's `DS4023_test_A.zip`, passed as `$aBundle` | A's `DS4023_test_A`, sole input | A's `DS4023_test_A`, `--a-dir` | `test_ablation.py`, `test_results/D_test_metrics.json` -> `test_input` |
| 2 | Five views, same keys | clean / noise / missing / outage / mixed, 2,600,831 rows, 332,319 orders | same, keys identical row by row, outcomes byte-identical | same, keys verified elementwise against A's snapshots | `D_test_audit.json` -> `files.*.keys_in_order_of_test_snapshots`, `D_test_qa.json` -> `key_order: true` |
| 3 | Frozen models | B0 and B2_c75, locked before Test | `C_model.txt`, no retrain, no retune | `D_model.txt` for both runs, no retrain | `results/model_*/D_model.txt`, hash in `D_test_audit.json` -> `models` |
| 4 | Blind scoring | scores frozen (SHA-256) **before** outcomes are loaded | prediction stage reads `test_snapshots.parquet` only | scorer reads `test_snapshots.parquet` only; outcomes are read afterwards, by A's grader | `run_test_ablation.py` (never opens `test_outcomes.parquet`) |
| 5 | Interface | `region_id, snapshot, order_id, score` | `int64, int64, int64, float64` | identical, checked on all ten files | `D_test_qa.json` -> `interface: true`, `D_test_audit.json` -> `interface` |
| 6 | Grader | A's code, `--split test` | `pickup_benchmark.py score ... --split test` | same command, called from the script | `D_test_metrics.json` -> `evaluation_split: "test"` in all ten metrics files |
| 7 | Quotas | K=5/10/20 | K=5/10/20 | K=5/10/20, K=10 headline | `D_test_metrics.json` -> `results.*.{5,10,20}` |
| 8 | Weekly | per-week replay table | six weekly values in every metrics json | six weekly values, plus a flat CSV | `D_test_weekly.csv`, `D_test_metrics.json` -> `weekly` |
| 9 | Hash audit | `B_score_audit.json`: model, input and score hashes, score quantiles | `C_test_scoring_record.json`: model SHA-256 and input protocol | `D_test_audit.json`: SHA-256 of ten score files, both models, five views' snapshots and outcomes, quantiles | `test_results/D_test_audit.json` |
| 10 | Independent check | 680 rows per file re-predicted with LightGBM; keys compared row by row | not reported in C's write-up | 1,000 rows per file re-predicted, largest absolute difference 0 on all ten | `D_test_audit.json` -> `max_abs_difference`, `D_test_qa.json` -> `provenance: true` |
| 11 | QA counts | 30 summary rows, 180 weekly records, 5 outcome hashes | 11 delivered files | 30 summary rows, 180 weekly records, 10 metrics files, no failures | `D_test_qa.json` -> `passed: true` |
| 12 | Reproduce | `pip install` pins + three scripts + one command block | one scoring script + one grader command | one scoring script + one audit script, commands in the README | `ABLATION.md` -> Reproducing, steps 5-7 |
| 13 | Report | md with tables, reading, limits (Chinese + English summary) | md with table, reading, limits | `README.md` section + `ABLATION.md` section + the demo page block | `README.md`, `ABLATION.md`, `combined_demo.html` |

## Definitions: the same word carries the same formula

Numbers are only comparable when the words behind them match, so every quantity D reports was traced
back to B's report and C's own json before it was used.

| quantity | B (`B_test_report.md`) | C (`C_C_test_report.md` / `C_metrics.json`) | D (this package) | How it was checked |
|---|---|---|---|---|
| Test window | 2022-09-25 00:00 → 2022-11-01 00:00, end exclusive | 2022-09-25 → 2022-10-31 (same span, inclusive wording) | `["2022-09-25","2022-11-01")`, end exclusive on the page | same 2,600,831 candidates and the same 8,170 known late orders |
| Coverage denominator | known late orders that entered the pool: 8,170 | 8,170 | 8,170 on Test, 7,218 on validation | buckets sum to the headline denominator exactly (1,512+1,327+2,233+1,841+1,092+165 = 8,170) |
| Precision | hits ÷ alerts **with a known outcome** | same; field `known_alert_precision` | same; same field name | 7,601 / 176,302 = 4.31% on clean K=10, digit-identical to C |
| Supplementary ratio | not reported | `confirmed_hit_share_all_alerts` in `C_supplemental_metrics.json`, explicitly "not standard precision" | same field name, same caveat, never in a Precision column | name copied from C verbatim; validation K=10 reads 3.94% vs Precision 3.95% |
| Lead time | median remaining minutes at the alert instant, over hit orders | same (`median_lead_minutes`) | same; on Test it is A's grader's own number | 120 min clean K=10 for both B0-class and C-class rows |
| Alert count | all alerts issued, unknown-outcome included | same (`alerts`, `alerts_with_unknown_outcome`) | same | 176,302 on clean K=10 for D_with = C |
| Replay | per region per half-hour ≤ K, one alert per order per strategy, A's code | same | same, A's code, `--split test` | replay returns the grader's ten figures exactly (7,601 / 7,434 / … / 7,454) |
| Quotas | K=5/10/20, K=10 headline | same | same | every table reports all three |
| Week buckets | six week groups, cohort by first eligible week | six groups, `start_inclusive` / `end_exclusive`, `known_late_first_eligible_this_week`, `known_late_coverage_by_first_eligible_week` | identical: Sunday→Saturday, half-open, order assigned to the week its first eligible snapshot falls in, last group two days | validation denominators 1,131 / 1,176 / 1,527 / 1,954 / 1,172 / 258 and coverage 99.12 / 96.09 / 96.01 / 90.28 / 94.45 / 90.31 are C's values, not approximations; on Test D_with returns C's 94.84 / 97.36 / 92.97 / 90.11 / 89.93 / 95.76 |
| Two-week blocks | not published | not published | three contiguous blocks that tile the 36 validation days | pure sums of C's weekly buckets (1,131+1,176 = 2,307; 1,527+1,954 = 3,481; 1,172+258 = 1,430): no extra replay, so no definition drift |
| Clock buckets | not published; nearest analogue is the outage subgroup (14,457 snapshots, 209 late orders) | not published | five local-hour windows, order assigned by its first eligible snapshot | D-only axis, declared as such; denominators sum to 8,170 and never compared with a B or C figure |
| Region candidate volume buckets | not published | not published | four buckets by candidates in the order's first eligible half-hour | D-only axis, declared as such; sums to 8,170; the mechanism check by `courier_open_orders` is reported separately as illustration only |
| Model version ablated | B0 the ETA baseline, B2/B4 later variants | C's baseline classifier (`C_test_report.md`, clean K=10 93.04%) | `D_with` is that same baseline classifier, retrained from C's recipe | 93.04% / 92.40% digit for digit against `C_test_report.md`; C's later refit and order-weighted models are a separate layer, not the model ablated here |
| Model version ablated in `latest_c/` | not applicable | C's order-weighted refit (`topk_optimization/delivery/FINAL_REPORT.md` at `4e84430`, clean K=10 94.05%) | the refit retrained from C's script and plan, 7 inputs | predictions equal C's shipped `order_weighted.txt` on all 2,600,831 clean Test candidates (max |difference| 0.0); 94.0514% / 93.6475% at K=10 reproduce C's report to four decimals |
| Deep checks at the new recipe | not applicable | five-view K=10, three-budget means, 15 intervals, cost, two cases | every D check repeated on the refit: seven views, single column, six intervals, two cross tables, weekly, 36-cell stress, blackout cohort, boundary replay, cost | `latest_c/README.md`; the same scripts as the main tables, pointed at the new score tables |
| Pool-boundary variant | not reported | `C_boundary_sensitivity.json`: drops 566 orders accepted before validation start | main numbers stay on C's **main** configuration (boundary orders included), which is why they match C's delivered digits; this ablation keeps that pool fixed | `README.md` caveat states that the pool geometry is a fixed input of the shared pipeline |

**What may be set side by side with B or C:** coverage, `known_alert_precision`, alert count and median
lead time, on the same view and the same quota. **What may not:** the clock, region candidate volume and two-week
numbers, because B and C publish no such cut - those are only ever compared D-with against D-without,
inside the same cohort.

## The three places where D is deliberately not identical

0. **Five of the ten files are C's, and that is on purpose.** `D_with` is C's classifier: the two
   serialised models differ as files, but on the full clean Test view (all 2,600,831 candidates)
   they return **bit-identical predictions** (max absolute difference 0.0, `array_equal` true; 240
   trees each). So `D_with_test_*_scores.parquet` carries C's five rows, and it is shipped as the
   calibration row - the proof that D's run and C's run sit on the same pool, the same features and
   the same replay - not as new evidence. The new information in this handoff is the five
   `D_without_test_*_scores.parquet` files and the gap between the two rows. If A prefers a lighter
   handoff, the five `D_without` files plus the metrics are sufficient; the `D_with` files only
   re-derive C.

1. **Two models instead of one.** B compares B0 with B2_c75 and C reports one model; D's assignment
   *is* the ablation, so D scores both runs (with and without `courier_open_orders`) on every view.
   That is why D delivers ten score tables where C delivers five - and five of those ten are the
   reproduced C row described in point 0.
2. **No ETA error.** B reports MAE / RMSE and an outage subgroup because B's model is a regressor
   for pickup time. D's models are classifiers for overdue risk, where an ETA error is undefined;
   the analogue of B's subgroup table in D is the region-candidate-volume / clock / week split.
3. **One extra split.** The group asked D for "different time periods, different workload"; that
   split is `run_test_bucket_ablation.py` and `D_test_buckets.json`. It does not replace anything
   above - it replays A's `select_alerts` and first proves it returns A's grader's ten figures
   exactly, then attributes them.

## Checklist a reader can run in two minutes

- `D_test_qa.json` says `passed: true`, `key_order: true`, `provenance: true`, `failures: []`.
- `D_test_audit.json` has 10 entries under `files`, each with `sha256` and `max_abs_difference: 0.0`.
- `D_test_metrics.json` has five views, each with `D_with` and `D_without`, each with quotas 5/10/20;
  its `split` reads `test`, and each of the ten grader files carries `evaluation_split: "test"`
  (counted in `D_test_qa.json` -> `metrics_files: 10`).
- `D_test_weekly.csv` has 180 rows (5 views x 2 models x 3 quotas x 6 weeks).
- `D_with` reproduces C's published rows digit for digit: 93.04 / 7,601 / 176,302 clean,
  92.40 / 7,549 / 176,514 mixed.
