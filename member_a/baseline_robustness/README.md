# Median-imputed logistic baseline: evidence and frozen replay

All 62 original entries of the 2026-12-12 supplement were checked locally. This public export retains 49 text and aggregate technical entries, omitting its internal cover note and 12 binary presentation copies. Figure links use the retained SVGs. SHA256SUMS.txt describes the exported bytes; the original full bundle remains a separate local provenance record. The original complete bundle and manifest remain private. The subsequent **LR-v2** handoff supplies the frozen fitted model, seven score tables and four per-order Historical Mixed alert tables. All 79 v2 manifest entries were verified. Identifier-bearing v2 data stay external; this repository adds a portable verifier and aggregate receipts rather than publishing those records.

## Method and evidence

- The original `speaker3_baseline_robustness/scripts/run.py` fits training medians, standardization, region one-hot encoding and `LogisticRegression(max_iter=300)` on 5,453,640 snapshots. Inputs are `remaining`, `waiting`, clock sine/cosine and region. It excludes workload and appointment duration. Missing waiting is filled with the training median of 159 minutes. The training script has historical workspace assumptions; use the read-only verifier below for frozen replay.
- `work3/02_New_Baselines/` contains the five-view aggregate results, source metadata and figures. `verify/check_intervals.py` retains the aggregate-only interval check.
- In the external v2 root, `speaker3_baseline_robustness/source_data/lr.joblib` contains medians and the fitted Pipeline. SHA-256: `64217fffc04a288afb5cccb3e23f41dcb8497b9a72a61fca9fed9d79553a78b9`.
- The same directory contains `test_{clean,noise_only,missing_only,outage_only,mixed}.parquet`, `validation_{clean,mixed}.parquet`, and `LR_alerts.parquet`, `EDF_alerts.parquet`, `B4_alerts.parquet`, `order_weighted_alerts.parquet`.

## Read-only reproduction

Use trusted local v2 artifacts and the exact original A Test ZIP. Only load joblib from the trusted handoff; the verifier checks the pinned model hash first. Run from the repository root in B's pinned environment:

```powershell
python -X utf8 -B tools/check_lr_evidence.py --evidence-root 'D:/inputs/ML-Project-LR-Evidence-v2' --test-zip 'D:/inputs/DS4023_test_A.zip' --out ../fresh-lr-v2-receipt.json
python -B tools/check_paper_evidence.py --lr-receipt ../fresh-lr-v2-receipt.json --out ../fresh-paper-receipt.json
```

The verifier writes only a new aggregate receipt; it does not fit, modify the handoff or publish data. Recorded source runtime: Python 3.13.14, NumPy 2.5.3, pandas 3.0.5, scikit-learn 1.9.1, PyArrow 25.0.1, joblib 1.6.0 and threadpoolctl 3.6.0. Independent verification used Python 3.14.4, NumPy 2.5.5 and threadpoolctl 3.8.0 with the same pandas/scikit-learn/PyArrow/joblib versions; Mixed probabilities nevertheless matched exactly.

## Observed results

Historical Mixed: **2,600,831** frozen probabilities, maximum absolute difference **0**. A's canonical chronological grader reproduced all **185,841** ordered LR alert rows, including scores and labels, with **7,547 / 8,170** late hits. Coverage is **92.3745%**, known precision **4.0610%**. No model was retrained.

The four saved alert tables were checked against historical outcomes. They independently reconstruct all 37 daily count rows and all four published paired New/Lost sets and bootstrap intervals. B4 vs LR has **454** added and **243** lost hits, net **211**, gain **2.5826 pp**, 95% interval **[1.51945, 3.49561] pp**. See [the receipt](../../docs/verification/lr_v2.json) and [paper map](../../docs/PAPER_EVIDENCE.md).

The other six saved score tables passed hashes, row counts, key uniqueness and score-validity checks; frozen inference was repeated only for Historical Mixed. Training reproducibility and calibration were not re-evaluated. Group-local completeness does not mean public reviewer access: arrange authorized access to v2 and the exact input ZIP separately. Keep A's original LR and this median-imputed refit distinct.
