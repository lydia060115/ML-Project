# Test results (K = 10)

This is the held-out half of D's work: both frozen models are scored on A's five Test views, and
A's own grader decides every number. Nothing here is a validation or demo number.

**Naming.** Two different quantities appear below and are never interchanged. `courier_open_orders` is
the courier's **own** open-order count at decision time - the column the `without` arm drops. *Region
candidate volume* is the number of candidate orders competing in the same region at the same half-hour;
no model consumes it, so a cut on it cannot re-import the dropped column. Internal names
`with_workload` / `without_workload` and the `workload` bucket block are shorthand: the first pair means
the column, the bucket block means the region candidate volume.

```bash
python "code/pickup_benchmark.py" score <view> <scores.parquet> <metrics.json> --split test
```

| Input | Value |
|---|---|
| Test period | 2022-09-25 -> 2022-11-01 (end exclusive) |
| Candidate rows per view | 2,600,831 |
| Orders eligible to be alerted | 332,319 |
| Overdue orders with a known outcome | 8,170 |
| Replay rule | at most K alerts per region per half-hour; one alert per order per strategy |
| Score interface | `region_id:int64, snapshot:int64, order_id:int64, score:float64` |

## 1. Five views at K = 10

`known_late_coverage` = overdue orders alerted / overdue orders with a known outcome.
`known_alert_precision` = overdue orders alerted / alerts whose outcome is already known.

| View | Model | Coverage | Hits | Alerts | Precision (known) | Median lead (min) |
|---|---|---|---|---|---|---|
| clean | with `courier_open_orders` | 93.04% | 7,601 | 176,302 | 4.31% | 120 |
| clean | without `courier_open_orders` | 90.99% | 7,434 | 177,261 | 4.19% | 120 |
| clean | **gap (with - without)** | **+2.05 pp** | **+167** | **-959** | **+0.12 pp** | **+0** |
| noise_only | with `courier_open_orders` | 92.99% | 7,597 | 176,268 | 4.31% | 120 |
| noise_only | without `courier_open_orders` | 90.99% | 7,434 | 177,255 | 4.19% | 120 |
| noise_only | **gap (with - without)** | **+2.00 pp** | **+163** | **-987** | **+0.12 pp** | **+0** |
| missing_only | with `courier_open_orders` | 93.02% | 7,600 | 176,584 | 4.30% | 120 |
| missing_only | without `courier_open_orders` | 91.13% | 7,445 | 178,048 | 4.18% | 120 |
| missing_only | **gap (with - without)** | **+1.89 pp** | **+155** | **-1464** | **+0.12 pp** | **+0** |
| outage_only | with `courier_open_orders` | 93.00% | 7,598 | 176,259 | 4.31% | 120 |
| outage_only | without `courier_open_orders` | 90.95% | 7,431 | 177,296 | 4.19% | 120 |
| outage_only | **gap (with - without)** | **+2.05 pp** | **+167** | **-1037** | **+0.12 pp** | **+0** |
| mixed | with `courier_open_orders` | 92.40% | 7,549 | 176,514 | 4.28% | 120 |
| mixed | without `courier_open_orders` | 91.24% | 7,454 | 178,173 | 4.18% | 120 |
| mixed | **gap (with - without)** | **+1.16 pp** | **+95** | **-1659** | **+0.09 pp** | **+0** |

## 2. Drift from clean to each simulated failure mode

| View | with (coverage) | without (coverage) | with: clean -> view | without: clean -> view |
|---|---|---|---|---|
| clean | 93.04% | 90.99% | +0.00 pp | +0.00 pp |
| noise_only | 92.99% | 90.99% | -0.05 pp | +0.00 pp |
| missing_only | 93.02% | 91.13% | -0.02 pp | +0.14 pp |
| outage_only | 93.00% | 90.95% | -0.04 pp | -0.04 pp |
| mixed | 92.40% | 91.24% | -0.64 pp | +0.25 pp |

The feature carries the same sign in every view; `mixed` is the hardest because it stacks all three
failures, and there the two models separate the least (see the gap row above).

## 3. Where the difference sits (K = 10, clean vs mixed)

Coverage per bucket, with and without the feature. A bucket with no overdue order prints n/a;
its alerts still exist, so it is a real bucket, only without a denominator. This axis is the region's
candidate volume, not the courier's own open-order count (`courier_open_orders`, the column removed in
the ablation); the two are different quantities and are never mixed in one table.

### Region candidate volume: candidate orders competing in the same region in the same half-hour

| Bucket | Overdue orders | with | without | gap |
|---|---|---|---|---|
| 1-20 | 487 | 100.00% | 100.00% | +0.00 pp |
| 21-50 | 1262 | 99.76% | 100.00% | -0.24 pp |
| 51-100 | 1868 | 98.18% | 99.63% | -1.45 pp |
| 101+ | 4553 | 88.32% | 83.99% | +4.33 pp |

### Clock: time of day of the decision

| Bucket | Overdue orders | with | without | gap |
|---|---|---|---|---|
| 22-06 night | 818 | 99.51% | 98.66% | +0.86 pp |
| 06-10 morning | 24 | 100.00% | 100.00% | +0.00 pp |
| 10-14 midday | 0 | n/a | n/a | n/a |
| 14-18 afternoon | 5586 | 91.55% | 90.78% | +0.77 pp |
| 18-22 evening | 1742 | 94.66% | 87.94% | +6.72 pp |

### Week: Test weeks, grouped by first eligible date

| Bucket | Overdue orders | with | without | gap |
|---|---|---|---|---|
| 2022-09-25 | 1512 | 94.84% | 92.86% | +1.98 pp |
| 2022-10-02 | 1327 | 97.36% | 95.18% | +2.19 pp |
| 2022-10-09 | 2233 | 92.97% | 88.85% | +4.12 pp |
| 2022-10-16 | 1841 | 90.11% | 89.46% | +0.65 pp |
| 2022-10-23 | 1092 | 89.93% | 90.02% | -0.09 pp |
| 2022-10-30 | 165 | 95.76% | 92.73% | +3.03 pp |

The full per-view version of these three tables, for all five views, is `D_test_buckets.json`;
the weekly series that the grader emits is `D_test_weekly.csv`.

## 4. Files in this folder

| File | What it is |
|---|---|
| `D_{with,without}_test_{clean,noise_only,missing_only,outage_only,mixed}_scores.parquet` | Ten score tables, 2,600,831 rows x 4 columns each, in A's key order. This is what goes to A. |
| `D_{with,without}_test_<view>_metrics.json` | A's grader output, one file per view and model, untouched. |
| `D_test_metrics.json` | The same results summarised, plus the delta block and the metric definitions. |
| `D_test_buckets.json` | Region candidate volume / clock / week breakdowns for every view. |
| `D_test_weekly.csv` | Weekly coverage and precision for every view and model. |
| `D_test_audit.json`, `D_test_qa.json` | Verification: 10/10 files, key order, re-prediction, SHA-256, quantiles. |

## 5. Reproduce

```bash
python run_test_ablation.py --a-dir "DS4023_test_A" --model-dir "results" --out "test_results/subscores"
python verify_test_submission.py --a-dir "DS4023_test_A" --model-dir "results" --score-dir "test_results/subscores" --out "test_results"
python run_test_bucket_ablation.py --a-dir "DS4023_test_A" --model-dir "results" --out "test_results"
```

Both models are frozen: `D_model.joblib` and `D_model.txt` under `results/model_with_workload/`
and `results/model_without_workload/`. Their SHA-256 is recorded in `D_test_audit.json`.
