"""Shared LightGBM feature, training, and scoring contract for Member B."""

from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd


HERE = Path(__file__).resolve().parent
ORIGINAL_RESULTS = HERE.parent / "final project" / "part_b" / "group_validation" / "results"
ORIGINAL_MODEL = ORIGINAL_RESULTS / "B_model.txt"
RAW_DATA = HERE.parent / "final project" / "0000 (1).parquet"
KEYS = ["region_id", "snapshot", "order_id"]
FEATURES = ["remaining", "waiting", "clock_sin", "clock_cos", "window_minutes", "region_id",
            "courier_open_orders"]
INPUT_COLUMNS = KEYS + [column for column in FEATURES if column not in KEYS]
MUTABLE_FEATURES = ["waiting", "courier_open_orders"]
INDICATORS = ["waiting_is_missing", "workload_is_missing", "both_features_missing"]
TARGET = "pickup_eta_target"
PARAMETERS = {"n_estimators": 120, "learning_rate": 0.08, "num_leaves": 31,
              "n_jobs": 4, "random_state": 42, "verbosity": -1}


def check_snapshots(frame, *, allow_missing=False):
    absent = set(INPUT_COLUMNS).difference(frame.columns)
    if absent:
        raise ValueError(f"Missing input columns: {sorted(absent)}")
    if frame.empty or frame[KEYS].isna().any().any() or frame.duplicated(KEYS).any():
        raise ValueError("Snapshot frame is empty or has null or duplicate candidate keys")
    for column in INPUT_COLUMNS:
        feature = frame[column]
        if not pd.api.types.is_numeric_dtype(feature):
            raise ValueError(f"Expected numeric {column}; got {feature.dtype}")
        values = feature.to_numpy(dtype=np.float64, na_value=np.nan)
        if np.isinf(values).any() or (
            (column not in MUTABLE_FEATURES or not allow_missing) and np.isnan(values).any()
        ):
            raise ValueError(f"Non-finite values in {column}")
    if any(not pd.api.types.is_integer_dtype(frame[column]) for column in KEYS):
        raise ValueError("Expected integer region_id, snapshot (epoch seconds), and order_id")
    for column, lower in {"remaining": 15, "waiting": 0, "courier_open_orders": 1}.items():
        if frame[column].lt(lower).any():
            raise ValueError(f"{column} has values below {lower}")


def align_to_clean(clean, corrupted):
    """Use the same candidate key exactly once in both views, in clean file order."""
    if len(clean) != len(corrupted):
        raise ValueError("Clean and corrupted row counts differ")
    if all(clean[column].equals(corrupted[column]) for column in KEYS):
        return corrupted
    order = corrupted[KEYS].assign(_position=np.arange(len(corrupted)))
    matched = clean[KEYS].merge(order, on=KEYS, how="left", sort=False, validate="one_to_one")
    if matched._position.isna().any():
        raise ValueError("Clean and corrupted candidate keys differ")
    return corrupted.iloc[matched._position.to_numpy(dtype=np.int64)].reset_index(drop=True)


def add_indicators(features):
    waiting = features.waiting.isna()
    workload = features.courier_open_orders.isna()
    features[INDICATORS[0]] = waiting.astype(np.uint8)
    features[INDICATORS[1]] = workload.astype(np.uint8)
    features[INDICATORS[2]] = (waiting & workload).astype(np.uint8)


def feature_frame(frame, categories, *, indicators):
    features = frame[FEATURES].assign(
        region_id=pd.Categorical(frame.region_id, categories=categories)
    )
    if features.region_id.isna().any():
        raise ValueError("Candidate has a region_id outside the model's training categories")
    if indicators:
        add_indicators(features)
    return features


def fit_model(matrix, target, categories, *, indicators=False):
    """Fit the original LightGBM representation without a duplicate pandas-to-NumPy matrix."""
    names = FEATURES + INDICATORS if indicators else FEATURES
    booster = lgb.LGBMRegressor(**PARAMETERS).fit(
        matrix, target, feature_name=names, categorical_feature=["region_id"]
    ).booster_
    booster.pandas_categorical = [categories.tolist()]
    return booster


def load_model(path):
    booster = lgb.Booster(model_str=Path(path).read_text(encoding="utf-8"))
    if booster.feature_name() not in (FEATURES, FEATURES + INDICATORS):
        raise ValueError("Unexpected LightGBM feature names or order")
    if not booster.pandas_categorical or len(booster.pandas_categorical) != 1:
        raise ValueError("Expected the serialized region category mapping")
    return booster


def predict_eta(booster, frame, *, validate=True):
    if validate:
        check_snapshots(frame, allow_missing=True)
    features = feature_frame(frame, booster.pandas_categorical[0],
                             indicators=booster.feature_name() == FEATURES + INDICATORS)
    eta = booster.predict(features, num_threads=PARAMETERS["n_jobs"], validate_features=True)
    if not np.isfinite(eta).all():
        raise ValueError("Non-finite LightGBM prediction")
    return eta


def write_scores(frame, eta, output):
    scores = frame[KEYS].assign(score=eta - frame.remaining.to_numpy())
    if not np.isfinite(scores.score.to_numpy()).all():
        raise ValueError("Non-finite prioritization score")
    scores.to_parquet(output, index=False)
