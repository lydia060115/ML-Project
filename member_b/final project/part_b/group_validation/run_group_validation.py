"""Train the B regressor and score every candidate in the shared A validation bundle."""

import argparse
import json
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd


HERE = Path(__file__).resolve().parent
NANOSECONDS_PER_SECOND = 1_000_000_000
KEYS = ["region_id", "snapshot", "order_id"]
FEATURES = [
    "remaining", "waiting", "clock_sin", "clock_cos", "window_minutes", "region_id",
    "courier_open_orders",
]
TARGET = "pickup_eta_target"
MODEL_PARAMS = {
    "n_estimators": 120, "learning_rate": 0.08, "num_leaves": 31,
    "n_jobs": 4, "random_state": 42, "verbosity": -1,
}


def read_snapshots(folder, metadata):
    columns = KEYS + [name for name in FEATURES if name not in KEYS]
    train = pd.read_parquet(folder / "train_snapshots.parquet", columns=columns + [TARGET])
    validation = pd.read_parquet(folder / "validation_snapshots.parquet", columns=columns)
    cutoff = pd.Timestamp(metadata["validation_period"]["start_inclusive"]).value // NANOSECONDS_PER_SECOND
    finish = pd.Timestamp(metadata["validation_period"]["end_exclusive"]).value // NANOSECONDS_PER_SECOND
    train_start = pd.Timestamp(metadata["training_period"]["start_inclusive"]).value // NANOSECONDS_PER_SECOND

    if len(train) != metadata["train"]["snapshot_rows"] or len(validation) != metadata["validation"]["candidate_rows"]:
        raise ValueError("Snapshot counts differ from the A manifest")
    if train[KEYS].duplicated().any() or validation[KEYS].duplicated().any():
        raise ValueError("Duplicate snapshot keys")
    if np.intersect1d(train.order_id.unique(), validation.order_id.unique()).size:
        raise ValueError("Training and validation orders overlap")
    if not (train.snapshot.ge(train_start) & train[TARGET].gt(0) & (train.snapshot + train[TARGET] * 60).lt(cutoff)).all():
        raise ValueError("Training snapshot or ETA label is outside the training period")
    if not (validation.snapshot.ge(cutoff) & validation.snapshot.lt(finish)).all():
        raise ValueError("Validation snapshot is outside the validation period")
    for subset in (train, validation):
        if not np.isfinite(subset[FEATURES].to_numpy()).all():
            raise ValueError("Missing or non-finite model features")
        if not (subset.remaining.ge(15) & subset.waiting.ge(0) & subset.courier_open_orders.ge(1)).all():
            raise ValueError("Ineligible candidate or invalid workload")
    return train, validation


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle_data", type=Path, help="Extracted A bundle's outputs/pickup_benchmark directory")
    parser.add_argument("--output", type=Path, default=HERE / "results")
    args = parser.parse_args()
    manifest = json.loads((args.bundle_data / "A_metrics.json").read_text(encoding="utf-8"))
    if manifest["protocol"] != "lade-p-sh-pickup-alert-v1" or manifest["formal_test_scored"]:
        raise ValueError("Expected A's shared validation benchmark")

    train, validation = read_snapshots(args.bundle_data, manifest)
    regions = pd.CategoricalDtype(categories=train.region_id.unique())
    x_train = train[FEATURES].assign(region_id=train.region_id.astype(regions))
    x_validation = validation[FEATURES].assign(region_id=validation.region_id.astype(regions))
    print(f"Fitting LightGBM ETA on {len(x_train):,} group training snapshots", flush=True)
    model = lgb.LGBMRegressor(**MODEL_PARAMS).fit(x_train, train[TARGET])
    score = model.predict(x_validation) - validation.remaining.to_numpy()
    if not np.isfinite(score).all():
        raise ValueError("Non-finite scores")
    submission = validation[KEYS].assign(score=score)

    args.output.mkdir(parents=True, exist_ok=True)
    # Write the text from Python for Windows directories containing non-ASCII characters.
    (args.output / "B_model.txt").write_text(model.booster_.model_to_string(), encoding="utf-8")
    output_path = args.output / "B_scores.parquet"
    submission.to_parquet(output_path, index=False)
    print(f"Wrote {len(submission):,} scores to {output_path}", flush=True)


if __name__ == "__main__":
    main()
