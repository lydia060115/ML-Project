# Member Hybrid · LaDe-P Shanghai

Run the percentile-rank fusion experiment on the local `hybrid` branch. The source pins belong to **lydia060115/ML-Project**. Model configurations, package versions and local overrides are recorded below. All scores and selections refer to historical pickup alerts. This project has no routing inputs.

## Read the results

- `FINAL_REPORT.md` and `GROUP_PRESENTATION_SUMMARY.md` give the conclusions and presentation figures.
- `experiment_protocol.md`, `audit_report.md`, `input_audit.json` and `model_config.json` give the pre-run decision rule, source revisions, audit and frozen weight. `model_config.sha256` authenticates the freeze.
- `validation_results.csv` contains the full K=10 grid. `alpha_selection.csv` gives the four-cell comparison. `validation_sensitivity.csv` tests the fixed alpha at the three budgets and at light/moderate/heavy Mixed severity.
- `evaluation_results.csv`, `paired_comparison.csv`, `weekly_results.csv` and `ablation_results.csv` contain the held-out retrospective comparisons. All coverage and precision columns are fractions unless labeled pp. Times in seconds. `mixed_order_errors.csv` gives one row per known late order, including first alert time (epoch s) and diagnostic exposures. Large candidate-level files are regenerated under ignored `cache/`.
- `historical_score_seal.json` fingerprints all five prediction tables before outcomes are opened. Matched candidate counts and exact model-endpoint alert sequences are fail-fast checks. Archived B0/B2 and Mixed B4 predictions are verified rowwise. Original and Enhanced use C’s latest refits.
- `scores/Hybrid1_historical_mixed.parquet` is the frozen diagnostic submission, with 2,600,831 unique A keys. A fresh K=10 replay of the exported four-column file reproduced 7,768 hits and 185,019 alerts. Its SHA-256 is `7879b672e3cb11d735e41799b46ffbc74e85a7233e67be392c866963252e7406`.

## Reproduce

To fuse two existing per-candidate submissions, run `python -B score_hybrid.py candidates.parquet B4_scores.parquet weighted_C_scores.parquet hybrid_scores.parquet`. Supply the complete canonical candidate pool for that view. The script aligns both submissions by key, rejects missing or duplicate rows and returns the four A submission columns in canonical order. `--b-column` and `--c-column` select score columns if needed.

Use Python 3.13, LightGBM 4.6.0, NumPy 2.5.3, pandas 3.0.5, PyArrow 25.0.1, scikit-learn 1.9.1, matplotlib and psutil. Use the original Windows LightGBM runtime for byte-for-byte serialization of C’s early model. The SHA checks detect runtime differences. Write outputs only in a dedicated copy of this directory for a fresh run.

From `member_hybrid`, execute:

```powershell
python -B -u prepare.py
python -B -u experiment.py
python -B -u historical.py
python -B -u stress.py
python -B benchmark.py
python -B summarize.py
python -B figures.py
python -B verify.py
```

- `HYBRID_SOURCE_REPO` points at a Git clone with the pinned A/B/C/D commits. The integrated checkout is the default; it must contain the pinned commits.
- `HYBRID_WORKSPACE` contains `final project/0000 (1).parquet` and `B_robustness/inputs/{clean,corrupted}`. See `prepare.py` and `input_audit.json` for exact files and hashes.
- `models/window_1` packages the four verified B checkpoints and the reproduced weighted-C checkpoint. A fresh run reuses all five. The B cache override `HYBRID_B_EARLY` supplies missing B components if needed. This host originally recovered them from `%TEMP%/b_top10_01a20d64_fit`. C’s fixed fit runs only when both its packaged and prepared checkpoints are absent.
- `HYBRID_TEST_A` points to the original `DS4023_test_A.zip`. Set this explicitly; private chat attachment folders are no longer searched. It must match the hash in the audit.
- On this host the existing wheel directory can be exposed with `$env:PYTHONPATH="$env:TEMP/b_eta_wheel_01a20d64/pythonlibs"`. No package installation is needed.
- For interruption after preparation, resume the interrupted command. Historical and validation steps reuse completed per-view checkpoints. Retain all cache files for inspection. To reproduce from scratch on a different dataset or with a changed protocol use a fresh run directory and re-audit it.

## Portable explicit inputs

From the integrated repository root, set these before the full workflow:

```powershell
$env:HYBRID_SOURCE_REPO = (Get-Location).Path
$env:HYBRID_WORKSPACE = 'D:/path/dedicated-hybrid-inputs'
$env:HYBRID_TEST_A = 'D:/path/DS4023_test_A.zip'
$env:HYBRID_RAW = 'D:/path/Shanghai.parquet'
```

The workspace still requires `B_robustness/inputs/clean` and `B_robustness/inputs/corrupted`; preparation can fit missing components, so do not run it against archived result folders. For inference-only verification use the root README's `score_hybrid.py` example with the public v1.3 score ZIP. That path requires no private workspace layout or training. See [data access](../DATA_ACCESS.md).
