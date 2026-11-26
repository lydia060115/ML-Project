# latest_c — the same ablation on C's latest model

C's `topk_optimization` (branch `c`, `4e84430`) replaced the classifier the main tables ablate
with an order-weighted refit: 240 trees, learning rate 0.05, 31 leaves, `min_child_samples` 20,
seed 42, trained on the corrupted (mixed) training view, one row-order rank per
`region_id, snapshot, order_id`, and per-order equal total weight. This folder repeats D's
two-arm comparison under that recipe, so the column is measured on the model the group actually
ships and not only on the baseline underneath it.

**The with arm is C's model, not a lookalike.** Trained from C's script and plan, its predictions
equal C's shipped `delivery/models/order_weighted.txt` on every clean Test candidate — 2,600,831
rows, max absolute difference **0.0** — and A's grader returns C's headline numbers to four
decimals: K=10 clean **94.0514 %**, mixed **93.6475 %**. The without arm differs from it by one
column.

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
all three are stacked. The gap also grows at K=10 (+2.05 → +2.66 pp clean, +1.16 → +2.35 pp
mixed): the refit lifts the arm that keeps the column and leaves the one without it at 91.4 /
91.3 %, so the column's contribution is a property of the feature rather than of the older
baseline model.

C's branch keeps both versions side by side: the baseline it replaced is still there
(`test_results/C_test_report.md` at 93.04 / 92.40 %, `delivery/models/original.txt`,
`04_historical/historical_test_archived_reference.csv`), next to
`delivery/models/{enhanced,order_weighted,lambdarank}.txt` and its own
`FINAL_REPORT.md`. `PARITY.md` names which of the two each of D's tables ablates.

Files:

| file | content |
|---|---|
| `run_order_weighted_ablation.py` | trains both arms from C's recipe, checks the with arm against C's model, scores seven views with member A's grader |
| `D_order_weighted_sync.json` | params, features, replication check, per-view coverage / hits / alerts / median lead for both arms, gaps and deltas, model SHA-256 |
| `order_weighted_with.txt` | the with arm, 7 inputs |
| `order_weighted_without.txt` | the without arm, 6 inputs |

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
readings, keys and replay rules are A's untouched code.
