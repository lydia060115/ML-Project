# -*- coding: utf-8 -*-
"""Score D's two frozen models on member A's shipped Test views and grade them with A's own code.

This is the route B and C took: A publishes the five Test views once, each member only
scores them with a frozen model, A's grader decides the numbers.

What it produces
-------------
- submissions/D_with_test_<view>_scores.parquet    region_id, snapshot, order_id, score
- submissions/D_without_test_<view>_scores.parquet
- metrics/D_<model>_test_<view>_metrics.json       A's grader output, all three quotas + weekly
- summary.json                                     one row per view and model

Nothing is retrained, retuned or selected here.

Example
-----
    python run_test_ablation.py ^
        --a-dir     "<folder DS4023_test_A: clean/ noise_only/ missing_only/ outage_only/ mixed/ code/>" ^
        --model-dir "results" ^
        --out       "%TEMP%\\lade_test_scoring"

A folder per view must hold test_snapshots.parquet and test_outcomes.parquet; A's
code/pickup_benchmark.py must sit in <a-dir>/code/. Every path is an argument.
"""
import argparse
import importlib.util
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import lightgbm as lgb

KEYS = ["region_id", "snapshot", "order_id"]
VIEWS = ("clean", "noise_only", "missing_only", "outage_only", "mixed")
MODELS = {"D_with": "model_with_workload", "D_without": "model_without_workload"}

# A's Test snapshots carry a repetition-level histogram that some pyarrow builds reject
# ("Repetition level histogram size mismatch"); duckdb reads the same files without complaint.
_original_read_parquet = pd.read_parquet


def read_parquet_any(path, columns=None, **kwargs):
    try:
        return _original_read_parquet(path, columns=columns, **kwargs)
    except OSError:
        if kwargs.get("filters"):
            raise
        import duckdb
        frame = duckdb.sql("SELECT * FROM read_parquet(?)", params=[str(path)]).df()
        return frame.loc[:, columns] if columns else frame


def stage_text_model(model_path, staging, name, encoding="utf-8"):
    """Copy a text booster into an ASCII path and normalise CRLF -> LF.

    LightGBM indexes the trees of a text model by byte offsets taken from
    ``tree_sizes=``, so a file that picked up CRLF line endings in transit cannot be
    loaded: every CR byte shifts every later offset and the loader reports
    ``Model format error, expect a tree here``.
    """
    staging.mkdir(parents=True, exist_ok=True)
    local = staging / (name + ".txt")
    raw = Path(model_path).read_bytes()
    if b"\r\n" in raw:
        raw = raw.replace(b"\r\n", b"\n")
    local.write_bytes(raw)
    return local


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--a-dir", type=Path, required=True, help="member A's DS4023_test_A folder")
    ap.add_argument("--model-dir", type=Path, required=True,
                    help="folder holding model_with_workload/ and model_without_workload/")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--views", default=",".join(VIEWS))
    args = ap.parse_args()

    code_dir = args.a_dir / "code"
    if not (code_dir / "pickup_benchmark.py").exists():
        raise SystemExit("A's code/pickup_benchmark.py not found under --a-dir")
    sys.path.insert(0, str(code_dir))
    spec = importlib.util.spec_from_file_location("a_benchmark", str(code_dir / "pickup_benchmark.py"))
    bm = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bm)
    bm.pd.read_parquet = read_parquet_any  # let A's grader read A's own files too

    args.out.mkdir(parents=True, exist_ok=True)
    subs = args.out / "submissions"
    subs.mkdir(exist_ok=True)
    (args.out / "metrics").mkdir(exist_ok=True)

    scorers = {}
    for model, folder in MODELS.items():
        record = json.loads((args.model_dir / folder / "D_training_record.json").read_text(encoding="utf-8"))
        booster = lgb.Booster(model_file=str(stage_text_model(args.model_dir / folder / "D_model.txt",
                                                             args.out / "_models", model)))
        scorers[model] = (booster, list(record["features"]), list(record["region_categories"]))
        print("{}: {} features, {} region categories".format(model, len(record["features"]),
                                                             len(record["region_categories"])), flush=True)

    summary = {}
    for view in [v.strip() for v in args.views.split(",") if v.strip()]:
        candidates = read_parquet_any(args.a_dir / view / "test_snapshots.parquet")
        print("{}: {:,} candidates".format(view, len(candidates)), flush=True)
        summary[view] = {}
        for model, (booster, features, regions) in scorers.items():
            x = candidates[features].assign(region_id=candidates.region_id.astype(
                pd.CategoricalDtype(categories=regions)))
            if x.region_id.isna().any():
                raise SystemExit(model + ": Test contains a region unseen in training")
            score = np.asarray(booster.predict(x, num_threads=4), dtype=np.float64)
            if not np.isfinite(score).all():
                raise SystemExit(model + ": non-finite score")
            submission = candidates[KEYS].assign(score=score)
            submission_path = subs / "{}_test_{}_scores.parquet".format(model, view)
            submission.to_parquet(submission_path, index=False)
            metrics_path = args.out / "metrics" / "{}_test_{}_metrics.json".format(model, view)
            bm.score_submission(args.a_dir / view, submission_path, metrics_path, "score", "test")
            payload = json.loads(Path(metrics_path).read_text(encoding="utf-8"))
            row = payload["results"]["10"]
            summary[view][model] = {
                "coverage": round(row["known_late_coverage"] * 100, 2),
                "hits": row["identified_late"],
                "alerts": row["alerts"],
                "unknown_alerts": row.get("unknown_alerts"),
                "precision": round(row["known_alert_precision"] * 100, 2),
                "share_all_alerts": round(row.get("confirmed_hit_share_all_alerts", float("nan")) * 100, 2),
                "median_lead_minutes": row["median_lead_minutes"],
                "k5_coverage": round(payload["results"]["5"]["known_late_coverage"] * 100, 2),
                "k20_coverage": round(payload["results"]["20"]["known_late_coverage"] * 100, 2),
                "evaluation_split": payload.get("evaluation_split"),
            }
            print("  {:<10} K=10 {:6.2f}%  hits {:>5}  alerts {:>7}".format(
                model, row["known_late_coverage"] * 100, row["identified_late"], row["alerts"]), flush=True)

    for view, row in summary.items():
        with_gap = round(row["D_with"]["coverage"] - row["D_without"]["coverage"], 2)
        row["gap_pp_at_k10"] = with_gap
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print("written " + str(args.out / "summary.json"), flush=True)


if __name__ == "__main__":
    main()
