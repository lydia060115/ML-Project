# Where the window-1 score tables live

The 16 row-level score tables behind `D_window_2022-07-16_2022-08-20_*` are 201.8 MB, so they
are not in this repository. They ship as the release asset **`D_column_scores.zip`** (169.2 MB
compressed) on
[`v1.1`](https://github.com/lydia060115/ML-Project/releases/tag/v1.1), and the repository keeps
the index instead: this file, the 16 metrics files next to it, and the two scripts that
regenerate the tables from raw data.

What the archive holds:

- `scores/` — sixteen parquet files, `D_window_2022-07-16_2022-08-20_{Original,Improved}_{with,without}_d_{clean,wait_corrupted,orders_corrupted,both_corrupted}_scores.parquet`
- `MANIFEST.md` — byte size and SHA-256 of every table, plus the reproduction command

Every table has 2,237,927 rows on the window's candidate keys (`region_id`, `snapshot`,
`order_id`), in the key order the grader merges on, one `score` column. They pair with
`D_window_2022-07-16_2022-08-20_{record,cells,gaps,invariance}.json` and the thirty-two
`*_metrics.json` files in this folder: the metrics are A's grader output on exactly these
tables.

Why a second window exists at all: the task book asks the paired direction to be checked on
two windows aligned with B's, 2022-07-16 → 08-19 and 08-20 → 09-24. The second window's tables
are smaller and already in the repository under `test_results/`; the first window had to be
rebuilt from the raw order file with A's construction, retrained per arm, corrupted with A's
generator, and then scored in sixteen cells. The result is quoted in `README.md` and in
`single_column/README.md`: clean +0.77 pp, and +0.10 to +1.20 pp under corruption, with the
workload column carrying the damage again.

Regenerate, from the raw file and the shared bundles:

```bash
python member_d/single_column/build_window_bundle.py \
  --raw <0000.parquet> --clean <A_clean_bundle> --dirty <pickup_corrupted_v1> \
  --start 2022-07-16 --end 2022-08-20 --out <window 1 bundle dir>
python member_d/single_column/run_window_matrix.py \
  --bundle <window 1 bundle dir> --pkg member_d --out <work dir> \
  --label window_2022-07-16_2022-08-20
```

The second command writes the 16 metrics files and the four json summaries; the score tables
are the intermediate it leaves behind, and they are what the archive carries.

## The order-weighted tables for the same window

The eight row-level tables behind `latest_c/D_order_weighted_single_column_window1.json`
(both order-weighted arms on the same four views, 108.9 MB raw) also stay out of the repository.
They ship as **`D_column_scores_ow.zip`** (90.6 MB compressed) on
[`v1.2`](https://github.com/lydia060115/ML-Project/releases/tag/v1.2), with the same
`MANIFEST.md` treatment: byte size, SHA-256 and the three commands that rebuild the window.
`member_d/latest_c/score_window1_single_column.py` is the scorer, and a rerun from it reproduced
those eight tables byte for byte.
