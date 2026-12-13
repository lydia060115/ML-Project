# Where the order-weighted held-out tables live

The ten row-level tables behind `latest_c/D_test_metrics_ow.json` — both order-weighted arms on
all five held-out views — are 177.4 MB, so they are not in this repository. They ship as the
release asset **`D_test_scores_ow.zip`** (133.4 MB compressed) on
[`v1.3`](https://github.com/lydia060115/ML-Project/releases/tag/v1.3), and the repository keeps
the index instead: this file and the metrics in `latest_c/`.

What the archive holds:

- `with_test_{clean,noise_only,missing_only,outage_only,mixed}_scores.parquet` — the seven-input arm
- `without_test_{clean,noise_only,missing_only,outage_only,mixed}_scores.parquet` — the six-input arm
- `MANIFEST.md` — byte size and SHA-256 of every table, the model hashes, the graded table and the
  commands that rebuild it

Every table has 2,600,831 rows on the held-out candidate keys (`region_id`, `snapshot`,
`order_id`), in the key order the grader merges on, one `score` column. Re-grading them with A's
own `pickup_benchmark.score_submission` returns the shipped figures exactly — checked on `clean`
and `mixed`, both arms: 94.0514 / 91.3953 and 93.6475 / 91.2974.

The tables in this folder (`D_with_test_*_scores.parquet`, `D_without_test_*_scores.parquet`,
171 MB) are the same ten cells on the two refitted pairs and stay where they are; the pair in
`v1.3` is the order-weighted one. Both sets carry the same keys and row order, so a view's two
versions can be compared row by row.

Regenerate:

```bash
python member_d/latest_c/run_order_weighted_ablation.py \
  --data-root <raw + bundles> --test-dir DS4023_test_A \
  --out <ascii_dir> --with-from-c --c-model <C>/delivery/models/order_weighted.txt
```

The script patches `pd.read_parquet` with duckdb before loading A's grader, because the grader's
own pyarrow path fails on some of these tables; it then writes the ten score tables, the per-view
metrics and `latest_c/D_order_weighted_sync.json`.
