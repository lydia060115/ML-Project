"""Train Member C's direct overtime classifier on A's fixed 2022 snapshots.

This stage only fits and saves a model. It never reads validation outcomes.
"""

import argparse
import json
from pathlib import Path

import joblib
import lightgbm as lgb
import numpy as np
import pandas as pd


KEYS = ["region_id", "snapshot", "order_id"]
FEATURES = [
    "remaining", "waiting", "clock_sin", "clock_cos", "window_minutes",
    "region_id", "courier_open_orders",
]
PARAMS = {
    "n_estimators": 120,
    "learning_rate": 0.08,
    "num_leaves": 31,
    "n_jobs": 4,
    "random_state": 42,
    "verbosity": -1,
}
PROTOCOL = "lade-p-sh-pickup-alert-v1"


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--bundle",
        type=Path,
        default=Path(__file__).resolve().parents[1]
        / "DS4023_A_validation_bundle" / "outputs" / "pickup_benchmark",
    )
    parser.add_argument(
        "--output", type=Path, default=Path(__file__).resolve().parent / "results"
    )
    parser.add_argument(
        "--exclude-feature", action="append", choices=FEATURES,
        help="Optional feature removal for later ablation; repeat for multiple features.",
    )
    parser.add_argument("--n-estimators", type=int, default=PARAMS["n_estimators"])
    parser.add_argument("--learning-rate", type=float, default=PARAMS["learning_rate"])
    parser.add_argument("--num-leaves", type=int, default=PARAMS["num_leaves"])
    parser.add_argument("--min-child-samples", type=int, default=20)
    return parser.parse_args()


def check_frame(frame, features, name):
    if frame[KEYS].isna().any().any() or frame[KEYS].duplicated().any():
        raise ValueError(f"{name}: missing or duplicate snapshot keys")
    if not np.isfinite(frame[features].to_numpy()).all():
        raise ValueError(f"{name}: non-finite features")
    if not (frame.remaining.ge(15) & frame.waiting.ge(0)).all():
        raise ValueError(f"{name}: ineligible snapshot")
    if "courier_open_orders" in features and not frame.courier_open_orders.ge(1).all():
        raise ValueError(f"{name}: invalid courier workload")


def main():
    args = parse_args()
    if args.n_estimators < 1 or args.learning_rate <= 0 or args.num_leaves < 2 or args.min_child_samples < 1:
        raise ValueError("Invalid LightGBM parameter")
    parameters = {**PARAMS, "n_estimators": args.n_estimators,
                  "learning_rate": args.learning_rate, "num_leaves": args.num_leaves,
                  "min_child_samples": args.min_child_samples}
    excluded = set(args.exclude_feature or [])
    features = [name for name in FEATURES if name not in excluded]
    if not features or "region_id" not in features:
        raise ValueError("Keep at least one feature and region_id for this protocol")

    manifest = json.loads((args.bundle / "A_metrics.json").read_text(encoding="utf-8"))
    if manifest["protocol"] != PROTOCOL or manifest["formal_test_scored"]:
        raise ValueError("Expected A's fixed validation benchmark")
    if manifest["validation_period"]["start_inclusive"] != "2022-08-20":
        raise ValueError("Unexpected validation boundary")

    # Keep eligibility checks available even when a model feature is removed.
    columns = list(dict.fromkeys(KEYS + ["remaining", "waiting"] + features))
    train = pd.read_parquet(args.bundle / "train_snapshots.parquet", columns=columns + ["late"])
    validation = pd.read_parquet(args.bundle / "validation_snapshots.parquet", columns=columns)
    if len(train) != manifest["train"]["snapshot_rows"]:
        raise ValueError("Training row count differs from A's manifest")
    if len(validation) != manifest["validation"]["candidate_rows"]:
        raise ValueError("Validation row count differs from A's manifest")
    check_frame(train, features, "training")
    check_frame(validation, features, "validation")
    if train.late.isna().any() or train.late.dtype != bool or train.late.nunique() != 2:
        raise ValueError("Training label late must be a complete binary boolean")
    if np.intersect1d(train.order_id.unique(), validation.order_id.unique()).size:
        raise ValueError("Training and validation orders overlap")
    cutoff = pd.Timestamp("2022-08-20").value // 10**9
    if not train.snapshot.lt(cutoff).all() or not validation.snapshot.ge(cutoff).all():
        raise ValueError("A snapshot crosses the training/validation boundary")

    # Match B's training-derived category order exactly. No validation outcome is loaded.
    region_dtype = pd.CategoricalDtype(categories=train.region_id.unique())
    if validation.region_id.astype(region_dtype).isna().any():
        raise ValueError("Validation contains a region unseen in training")
    x_train = train[features].assign(region_id=train.region_id.astype(region_dtype))
    x_validation = validation[features].assign(
        region_id=validation.region_id.astype(region_dtype)
    )
    model = lgb.LGBMClassifier(**parameters)
    model.fit(x_train, train.late)
    probability = model.predict_proba(x_validation)[:, 1]
    if not np.isfinite(probability).all() or not ((probability >= 0) & (probability <= 1)).all():
        raise ValueError("Invalid positive-class probabilities")

    args.output.mkdir(parents=True, exist_ok=True)
    model_path = args.output / "C_model.txt"
    model.booster_.save_model(str(model_path))
    joblib_path = args.output / "C_model.joblib"
    joblib.dump(model, joblib_path)
    record = {
        "protocol": PROTOCOL,
        "stage": "phase_2_training",
        "data_year": 2022,
        "training_period": manifest["training_period"],
        "validation_period": manifest["validation_period"],
        "formal_test_scored": False,
        "train_rows": len(train),
        "validation_candidate_rows": len(validation),
        "train_late_rows": int(train.late.sum()),
        "train_late_fraction": float(train.late.mean()),
        "features": features,
        "excluded_features": sorted(excluded),
        "region_categories": [int(x) for x in region_dtype.categories],
        "model_class": "lightgbm.LGBMClassifier",
        "model_params": parameters,
        "class_weight": None,
        "validation_probability_quantiles": {
            str(q): float(np.quantile(probability, q))
            for q in (0, 0.01, 0.1, 0.5, 0.9, 0.99, 1)
        },
        "boundary_orders": {
            "policy": "Retain A/B's 566 orders accepted before 2022-08-20 and still pending at that boundary",
            "training_overlap": 0,
            "sensitivity_analysis": "Planned for evaluation; main replay keeps the original candidate pool",
        },
        "outcomes_used_for_training_or_prediction": False,
        "environment": {
            "python": __import__("sys").version.split()[0],
            "lightgbm": lgb.__version__,
            "pandas": pd.__version__,
            "numpy": np.__version__,
        },
    }
    record_path = args.output / "C_training_record.json"
    record_path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"model": str(model_path), "joblib_model": str(joblib_path),
                      "record": str(record_path),
                      "train_rows": len(train), "validation_rows": len(validation),
                      "late_fraction": record["train_late_fraction"],
                      "probability_quantiles": record["validation_probability_quantiles"]}, indent=2))


if __name__ == "__main__":
    main()
