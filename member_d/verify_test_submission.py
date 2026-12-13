# -*- coding: utf-8 -*-
"""Audit D's Test submission the way member B audits his: hash, interface, keys, provenance.

Checks, for each of the ten score tables:

1. interface - exactly region_id, snapshot, order_id, score; int64/int64/int64/float64
2. row count and key order - identical to A's test_snapshots.parquet for that view
3. provenance - 1,000 sampled rows re-predicted from the frozen model, largest absolute
   difference reported (should be 0)
4. SHA-256 of every score file, of both models, and of A's input tables
5. score distribution quantiles, so a reader can see the ranking shape without the file

It also re-reads A's ten metrics files and counts the rows they contain (five views x two
models x three quotas = 30 summaries, and 2 x 3 x 6 x 5 = 180 weekly records) so the same
audit covers the numbers that end up in the report.

Example
-----
    python verify_test_submission.py ^
        --a-dir     "<folder DS4023_test_A>" ^
        --score-dir "<folder with submissions/ and metrics/>" ^
        --model-dir "results" ^
        --out       "test_results"
"""
import argparse
import hashlib
import importlib.util
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import lightgbm as lgb

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_test_ablation import MODELS, VIEWS, KEYS, read_parquet_any, stage_text_model

QUANTILES = (0.01, 0.05, 0.25, 0.5, 0.75, 0.95, 0.99)
SAMPLE_ROWS = 1000
SAMPLE_SEED = 20261125


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--a-dir", type=Path, required=True)
    ap.add_argument("--score-dir", type=Path, required=True)
    ap.add_argument("--model-dir", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()

    audit = {"protocol": "DS4023 independent Test, member A's DS4023_test_A, A's pickup_benchmark.py --split test",
             "split": "test", "period": {"start": "2022-09-25", "end": "2022-11-01"},
             "interface": {"columns": KEYS + ["score"], "dtypes": ["int64", "int64", "int64", "float64"],
                           "rows_per_file": 2600831},
             "models": {}, "inputs": {}, "files": {}, "checks": []}
    qa = {"interface": True, "rows": True, "key_order": True, "provenance": True,
          "metrics_files": 0, "summary_rows": 0, "weekly_records": 0, "failures": []}

    scorers = {}
    for model, folder in MODELS.items():
        model_path = args.model_dir / folder / "D_model.txt"
        record = json.loads((args.model_dir / folder / "D_training_record.json").read_text(encoding="utf-8"))
        audit["models"][model] = {
            "model_txt": str(model_path.relative_to(args.model_dir)),
            "sha256_model_txt": sha256(model_path),
            "sha256_model_joblib": sha256(args.model_dir / folder / "D_model.joblib"),
            "features": list(record["features"]),
            "feature_count": len(record["features"]),
            "region_categories": len(record["region_categories"]),
            "objective": record.get("objective"),
            "num_trees": record.get("num_trees") or record.get("n_estimators"),
        }
        scorers[model] = (lgb.Booster(model_file=str(stage_text_model(model_path, args.out / "_audit_models", model))),
                          list(record["features"]), list(record["region_categories"]))

    for view in VIEWS:
        snap_path = args.a_dir / view / "test_snapshots.parquet"
        out_path = args.a_dir / view / "test_outcomes.parquet"
        audit["inputs"][view] = {"sha256_test_snapshots": sha256(snap_path),
                                  "sha256_test_outcomes": sha256(out_path)}
        candidates = read_parquet_any(snap_path)
        for model, (booster, features, regions) in scorers.items():
            name = "{}_test_{}_scores.parquet".format(model, view)
            score_path = args.score_dir / "submissions" / name
            sub = pd.read_parquet(score_path)
            entry = {"sha256": sha256(score_path), "rows": int(len(sub)),
                     "columns": list(sub.columns), "dtypes": [str(d) for d in sub.dtypes]}

            if list(sub.columns) != KEYS + ["score"] or [str(d) for d in sub.dtypes] != audit["interface"]["dtypes"]:
                qa["interface"] = False
                qa["failures"].append(name + ": interface")
            if len(sub) != len(candidates) or len(sub) != 2600831:
                qa["rows"] = False
                qa["failures"].append(name + ": rows")
            same_keys = all(np.array_equal(sub[c].to_numpy(), candidates[c].to_numpy()) for c in KEYS)
            if not same_keys:
                qa["key_order"] = False
                qa["failures"].append(name + ": key order")
            entry["keys_in_order_of_test_snapshots"] = bool(same_keys)
            entry["unique_keys"] = bool(not sub.duplicated(KEYS).any())

            rng = np.random.default_rng(SAMPLE_SEED)
            rows = rng.choice(len(sub), size=min(SAMPLE_ROWS, len(sub)), replace=False)
            x = candidates.iloc[rows][features].assign(
                region_id=candidates.iloc[rows].region_id.astype(pd.CategoricalDtype(categories=regions)))
            recomputed = np.asarray(booster.predict(x, num_threads=4), dtype=np.float64)
            max_abs = float(np.max(np.abs(recomputed - sub.score.to_numpy()[rows])))
            entry["recomputed_rows"] = int(len(rows))
            entry["max_abs_difference"] = max_abs
            if max_abs > 1e-9:
                qa["provenance"] = False
                qa["failures"].append(name + ": provenance {:.3g}".format(max_abs))

            values = sub.score.to_numpy()
            entry["score_distribution"] = {"min": round(float(values.min()), 6), "max": round(float(values.max()), 6),
                                           "mean": round(float(values.mean()), 6)}
            entry["score_quantiles"] = {str(q): round(float(np.quantile(values, q)), 6) for q in QUANTILES}
            audit["files"][name] = entry
            print("{:<44} rows {:,}  dtypes ok  keys {}  max|diff| {:.3g}".format(
                name, len(sub), "same" if same_keys else "DIFF", max_abs), flush=True)

    for model in MODELS:
        for view in VIEWS:
            metrics_path = args.score_dir / "metrics" / "{}_test_{}_metrics.json".format(model, view)
            if not metrics_path.exists():
                qa["failures"].append(str(metrics_path.name) + ": missing")
                continue
            payload = json.loads(metrics_path.read_text(encoding="utf-8"))
            qa["metrics_files"] += 1
            if payload.get("evaluation_split") != "test":
                qa["failures"].append(str(metrics_path.name) + ": split")
            qa["summary_rows"] += len(payload["results"])
            qa["weekly_records"] += sum(len(payload["results"][k].get("weekly", [])) for k in payload["results"])

    qa["score_files"] = len(audit["files"])
    qa["score_bytes"] = int(sum((args.score_dir / "submissions" / n).stat().st_size for n in audit["files"]))
    qa["passed"] = (qa["interface"] and qa["rows"] and qa["key_order"] and qa["provenance"]
                    and not qa["failures"] and qa["metrics_files"] == 10
                    and qa["summary_rows"] == 30 and qa["weekly_records"] == 180)

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "D_test_audit.json").write_text(json.dumps(audit, indent=2) + "\n", encoding="utf-8")
    (args.out / "D_test_qa.json").write_text(json.dumps(qa, indent=2) + "\n", encoding="utf-8")
    print("\nQA passed: {}  files {}  summaries {}  weekly {}  failures {}".format(
        qa["passed"], qa["score_files"], qa["summary_rows"], qa["weekly_records"], qa["failures"]))


if __name__ == "__main__":
    main()
