# Cost, and how to reproduce every number in this folder

Two things live here: what the deliverable costs to run, measured on the machine that
produced the results, and the commands, dependencies, file locations and hashes needed
to rebuild the tables from the shipped artefacts.

## What it costs

Measured with `measure_scoring_cost.py` on the Test `mixed` view (2,600,831 candidate
rows, 332,319 orders). One process, LightGBM with its four threads as shipped in the
model record, two warm-up passes then five timed passes, median reported.

| Measurement | Value |
| --- | --- |
| 100,000 rows, median of 5 timed passes | **334.8 ms** (min 314.2, max 343.4) |
| 100,000 rows, throughput | 298,723 rows/s |
| Whole view, scoring only | **7.7 s** (337,001 rows/s) |
| Whole view, grading (replay + weekly blocks) | **7.4 s** |
| Whole view, score then grade | **15.1 s** |

So a full evaluation view costs about fifteen seconds and a four-view Test sweep about a
minute; the 36-view stress grid in `stress/` takes about half an hour end to end,
most of it in dataset generation and grading rather than in the model.

Machine: 13th Gen Intel Core i7-13620H, 16 logical cores, 15.7 GB RAM, Windows 11
(10.0.26200), Python 3.13.5, LightGBM 4.7.0, pandas 2.2.3, numpy 2.1.3. The raw record is
`D_cost_measurement.json`.

The 100,000-row sample is deterministic: rows are taken every 26th row of the key-sorted
view (2,600,831 // 100,000), so a rerun measures the same rows. Sampling does not change
per-row cost - the whole-view figure of 337,001 rows/s agrees with the sampled 298,723
rows/s within the noise of a warm cache.

What is deliberately not measured: training (about 90 s per model with 400 trees on the
3.2 M-row training split, see `robustness/README.md`), dataset corruption generation
(5 s for the validation split), and the browser page, which has no server component.

## Dependencies

```
python 3.13.5
pandas 2.2.3        pyarrow (parquet)        duckdb 2.0.1     (fallback reader)
numpy 2.1.3         lightgbm 4.7.0           scikit-learn 1.6.1
joblib              (ships with scikit-learn)
```

Everything else is the standard library. There is no GPU requirement, no service to start,
and no environment variable to set.

## Where the data comes from

| Input | What it is | Location used here |
| --- | --- | --- |
| `A_跑分结果/train_snapshots.parquet` | 3,216,535 training candidates | shared course bundle |
| `A_跑分结果/validation_snapshots.parquet` | 2,568,244 validation candidates | shared course bundle |
| `A_跑分结果/validation_outcomes.parquet` | 323,731 orders, 7,218 known late | shared course bundle |
| `pickup_corrupted_v1/validation_snapshots.parquet` | the supplied 20 % / 10 % / 10 % corruption | shared course bundle |
| `DS4023_test_A/{clean,noise_only,missing_only,outage_only,mixed}/` | the five Test views | shared course bundle |
| `DS4023_test_A/code/` | `pickup_benchmark.py`, `pickup_pilot.py`, `make_corrupted_pickup_dataset.py` | shared course bundle |
| `0000.parquet` | raw Shanghai orders, 1,424,406 rows, used only for courier and outage lookup | course-provided download |

Hashes (SHA-256) of the copies actually used, so a rerun can prove it read the same bytes:

```
9c9575d8eb4c95316937534844de61e3f621a39b760aee898f68516927d8982f  train_snapshots.parquet
7b06ca4ad20338a80fb471280463eea3cce7a9604bacd0fed0ca131da2c70ed4  validation_snapshots.parquet
02724b47d1234e21fc2e2e929e7375d89be360c32bd827e7308771ae6a0e2e1a  validation_outcomes.parquet
6130c1eb8b2ed07b2414eaba8dbaf13fba12335f17e54020b6e599ea890068b4  pickup_corrupted_v1/validation_snapshots.parquet
1e96c018c4d6a610f451d2ec299a229586bcfbef943105e87f3bd374361ab6d5  mixed/test_snapshots.parquet
ab97750fa0d5a767c30eb7aa7d2b2d190ed69b48f6fa4cd5db36b6bf40fcdf0b  mixed/test_outcomes.parquet
b2e52986c9e3f9c9b62bf966cfa54db2034337922a9b6baa2aede12a663179a2  0000.parquet
3f855d7385a799999d25e5f5261f896fbcaa3bab8a9fe75030aaf42072b05067  D_Improved_with_model.joblib
300bd9b78daa4668507c414ea7e91bccb6be9efe88f5a9e31dbf84133391e00f  D_Improved_without_model.joblib
```

The two `.joblib` files are in `robustness/`; their training records carry the feature
list, the region category order and the LightGBM parameters, so a reload does not depend
on any external config file.

## Reproducing a table

Every script takes explicit paths; nothing is read from a hidden default. Run from the
folder that contains `member_d/`, with `PKG` pointing at it.

Cost, as measured above:

```bash
python member_d/cost/measure_scoring_cost.py \
  --test-dir <DS4023_test_A> --view <DS4023_test_A>/mixed \
  --model member_d/robustness/D_Improved_with_model.joblib \
  --record member_d/robustness/D_Improved_with_training_record.json \
  --out <ascii work dir>
```

Single-column attribution, both windows:

```bash
python member_d/single_column/run_single_column.py \
  --clean-dir <A_跑分结果> --dirty-dir <pickup_corrupted_v1> \
  --test-dir <DS4023_test_A> --pkg <member_d> --out <ascii work dir>
```

Window 1 is rebuilt from raw first (`build_window_bundle.py`), then corrupted with the same
seed and rates, then scored by `run_window_matrix.py`; the exact three commands are in
`single_column/README.md`.

Grouping cross-tab and boundary checks:

```bash
python member_d/grouping/run_group_cross.py \
  --view-dir <DS4023_test_A>/mixed --test-dir <DS4023_test_A> \
  --with-scores <dir>/with.parquet --without-scores <dir>/without.parquet \
  --out <dir> --label test_mixed --pkg <member_d>

python member_d/boundaries/run_boundary_checks.py \
  --view-dir <A_跑分结果 or mixed> --test-dir <DS4023_test_A> \
  --with-scores <...> --without-scores <...> --out <dir> \
  --label validation_both_corrupted --pkg <member_d> \
  --weekly "window2_both|<with metrics json>|<without metrics json>"
```

The 36-view grid in one call:

```bash
python member_d/stress/run_stress_36.py \
  --clean-dir <validation bundle> --raw <0000.parquet> \
  --test-dir <DS4023_test_A> --pkg <member_d> --out <ascii work dir>
```

Scoring and grading always go through the shared grader:

```python
score_submission(bundle_dir, submission_parquet, out_json, "score", "validation")
```

which enforces one row per candidate, finite scores and timestamps inside the split window.
The window-1 scripts widen `VALIDATION_START` / `VALIDATION_END` to the rebuilt window
before calling it; they do not touch the replay or the metric code.

## Two operational notes

Parquet files written by older pandas can fail pyarrow with
`Repetition level histogram size mismatch`. Every reader here retries through duckdb, and
`cost/measure_scoring_cost.py` and `stress/run_stress_36.py` drop duplicated column labels
after the retry, since the duckdb frame carries the index column.

LightGBM's `save_model` refuses non-ASCII paths, so models are written to a temporary
ASCII directory and copied into `robustness/`. The `.joblib` files shipped here are the
final copies, not intermediate ones.
