"""Train and score the C robustness experiment on 2022 Train/Validation only.

The original C model, its hyperparameters, and A's evaluation rule stay fixed.
Neither action opens validation outcomes or any formal Test data.
"""

import argparse
import hashlib
import json
from pathlib import Path

import joblib
import lightgbm as lgb
import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parents[2]
C = ROOT / "member_c"
HERE = Path(__file__).resolve().parent
A = ROOT / "DS4023_A_validation_bundle" / "outputs" / "pickup_benchmark"
CORRUPTED = next(ROOT.glob("*/pickup_corrupted_v1"))
KEYS = ["region_id", "snapshot", "order_id"]
CASES = [
    ("Original_C_clean", C / "results" / "C_model.txt", A),
    ("Original_C_corrupted", C / "results" / "C_model.txt", CORRUPTED),
    ("Improved_C_clean", HERE / "Improved_C_model.txt", A),
    ("Improved_C_corrupted", HERE / "Improved_C_model.txt", CORRUPTED),
]


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(4 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def frozen_record():
    record = json.loads((C / "results" / "C_training_record.json").read_text(encoding="utf-8"))
    if record["protocol"] != "lade-p-sh-pickup-alert-v1" or record["data_year"] != 2022:
        raise ValueError("Unexpected original C experiment record")
    return record


def make_features(frame, record):
    features = record["features"]
    if set(features) - set(frame.columns):
        raise ValueError("Missing original C model features")
    dtype = pd.CategoricalDtype(categories=record["region_categories"])
    x = frame[features].assign(region_id=frame.region_id.astype(dtype))
    if x.region_id.isna().any() or np.isinf(x.to_numpy(dtype=float)).any():
        raise ValueError("Unknown region or infinite input feature")
    return x


def train():
    record = frozen_record()
    manifest = json.loads((CORRUPTED / "corruption_manifest.json").read_text(encoding="utf-8"))
    source = CORRUPTED / "train_snapshots.parquet"
    if sha256(source) != manifest["splits"]["train"]["output_sha256"]:
        raise ValueError("Corrupted train file differs from A's manifest")
    train_data = pd.read_parquet(source, columns=KEYS + [
        c for c in record["features"] if c not in KEYS
    ] + ["late"])
    if len(train_data) != record["train_rows"] or train_data[KEYS].duplicated().any():
        raise ValueError("Corrupted train keys or row count differ from original C")
    if train_data.late.isna().any() or train_data.late.dtype != bool:
        raise ValueError("Missing or invalid original training label")
    x = make_features(train_data, record)
    model_path = HERE / "Improved_C_model.txt"
    joblib_path = HERE / "Improved_C_model.joblib"
    output_record = HERE / "Improved_C_training_record.json"
    if any(p.exists() for p in (model_path, joblib_path, output_record)):
        raise FileExistsError("Refusing to overwrite an existing robustness model or record")
    model = lgb.LGBMClassifier(**record["model_params"])
    model.fit(x, train_data.late)
    if list(model.classes_) != [False, True]:
        raise ValueError("Unexpected classifier class order")
    model.booster_.save_model(str(model_path))
    joblib.dump(model, joblib_path)
    result = {
        "protocol": record["protocol"],
        "data_year": 2022,
        "training_source": str(source),
        "training_source_sha256": sha256(source),
        "training_design": "corrupted_train_only; one row per original historical snapshot, no clean/corrupt concatenation",
        "rows": len(train_data),
        "unique_orders": int(train_data.order_id.nunique()),
        "late_rows": int(train_data.late.sum()),
        "features": record["features"],
        "region_categories": record["region_categories"],
        "model_params": record["model_params"],
        "missing_features": x.isna().sum().astype(int).to_dict(),
        "model_sha256": sha256(model_path),
        "validation_outcomes_used_for_training": False,
        "formal_test_used": False,
        "environment": {"python": __import__("sys").version.split()[0],
                        "lightgbm": lgb.__version__, "pandas": pd.__version__,
                        "numpy": np.__version__},
    }
    output_record.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Trained {len(train_data):,} corrupted snapshots; saved {model_path}")


def predict():
    record = frozen_record()
    if not (HERE / "Improved_C_model.txt").is_file():
        raise FileNotFoundError("Run train first")
    cached = {}
    for case, model_path, bundle in CASES:
        score_path = HERE / f"{case}_scores.parquet"
        if score_path.exists():
            raise FileExistsError(f"Refusing to overwrite {score_path}")
        if bundle not in cached:
            cached[bundle] = pd.read_parquet(bundle / "validation_snapshots.parquet")
        frame = cached[bundle]
        if len(frame) != record["validation_candidate_rows"] or frame[KEYS].duplicated().any():
            raise ValueError(f"{case}: validation candidate count or keys differ")
        booster = lgb.Booster(model_file=str(model_path))
        if booster.feature_name() != record["features"] or booster.num_trees() != record["model_params"]["n_estimators"]:
            raise ValueError(f"{case}: model differs from frozen C configuration")
        probability = np.asarray(booster.predict(make_features(frame, record), num_threads=4), dtype=np.float64)
        if not np.isfinite(probability).all() or not ((0 <= probability) & (probability <= 1)).all():
            raise ValueError(f"{case}: invalid probability")
        if case == "Original_C_clean":
            prior = pd.read_parquet(C / "results" / "C_scores.parquet", columns=["score"])
            if not np.array_equal(probability, prior.score.to_numpy()):
                raise ValueError("Original C clean validation scores changed")
        frame[KEYS].assign(score=probability).to_parquet(score_path, index=False)
        print(f"{case}: {len(frame):,} candidate scores -> {score_path}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["train", "predict"])
    action = parser.parse_args().action
    train() if action == "train" else predict()
