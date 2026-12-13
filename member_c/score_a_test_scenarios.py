"""Score A's five frozen 2022 Test scenarios with Member C's saved model.

This program reads only test_snapshots.parquet. It never opens Test outcomes.
Use A's code/pickup_benchmark.py score --split test to evaluate the submissions.
"""

import argparse
import hashlib
import json
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd


SCENARIOS = ("clean", "noise_only", "missing_only", "outage_only", "mixed")
KEYS = ("region_id", "snapshot", "order_id")
ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test-root", type=Path, default=ROOT / "DS4023_test_A")
    parser.add_argument("--model", type=Path, default=Path(__file__).resolve().parent / "results" / "C_model.txt")
    parser.add_argument("--record", type=Path, default=Path(__file__).resolve().parent / "results" / "C_training_record.json")
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parent / "test_results")
    args = parser.parse_args()

    record = json.loads(args.record.read_text(encoding="utf-8"))
    manifest = json.loads((args.test_root / "clean" / "test_manifest.json").read_text(encoding="utf-8"))
    if record["protocol"] != manifest["protocol"] or record["data_year"] != 2022:
        raise ValueError("C model and A Test protocols differ")
    if manifest["test_period"] != {"start_inclusive": "2022-09-25", "end_exclusive": "2022-11-01"}:
        raise ValueError("Unexpected Test period")
    # Python opens Unicode paths and normalizes newlines before the native parser.
    # The archived model bytes and the recorded SHA-256 remain unchanged.
    booster = lgb.Booster(model_str=args.model.read_text(encoding="utf-8"))
    features = booster.feature_name()
    if features != record["features"] or booster.num_trees() != record["model_params"]["n_estimators"]:
        raise ValueError("C model features or tree count differ from its frozen record")
    region_dtype = pd.CategoricalDtype(categories=record["region_categories"])
    model_hash = hashlib.sha256(args.model.read_bytes()).hexdigest()

    args.output.mkdir(parents=True, exist_ok=True)
    for scenario in SCENARIOS:
        path = args.test_root / scenario / "test_snapshots.parquet"
        output = args.output / f"C_test_{scenario}_scores.parquet"
        if output.exists():
            raise FileExistsError(f"Will not overwrite an existing score file: {output}")
        frame = pd.read_parquet(path)
        if len(frame) != manifest["test"]["candidate_rows"]:
            raise ValueError(f"{scenario}: candidate count differs from clean manifest")
        if frame[list(KEYS)].isna().any().any() or frame[list(KEYS)].duplicated().any():
            raise ValueError(f"{scenario}: missing or duplicate candidate keys")
        missing = set(features) - set(frame.columns)
        if missing:
            raise ValueError(f"{scenario}: missing model features: {sorted(missing)}")
        x = frame[features].assign(region_id=frame.region_id.astype(region_dtype))
        if x.region_id.isna().any() or np.isinf(x.to_numpy(dtype=float)).any():
            raise ValueError(f"{scenario}: unknown region or infinite feature")
        probability = np.asarray(booster.predict(x, num_threads=4), dtype=np.float64)
        if probability.shape != (len(frame),) or not np.isfinite(probability).all():
            raise ValueError(f"{scenario}: invalid probability output")
        if not ((0 <= probability) & (probability <= 1)).all():
            raise ValueError(f"{scenario}: probability outside [0, 1]")
        frame[list(KEYS)].assign(score=probability).to_parquet(output, index=False)
        print(f"{scenario}: {len(frame):,} probabilities -> {output}", flush=True)

    (args.output / "C_test_scoring_record.json").write_text(json.dumps({
        "protocol": record["protocol"],
        "test_period": manifest["test_period"],
        "model_path": str(args.model),
        "model_sha256": model_hash,
        "features": features,
        "scenarios": list(SCENARIOS),
        "model_retrained": False,
        "test_outcomes_read_for_prediction": False,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
