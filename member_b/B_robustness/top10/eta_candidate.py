"""ETA models for the Top-10 experiment. All inputs are available at scoring time."""

import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import lightgbm as lgb
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from models import FEATURES, PARAMETERS, check_snapshots, feature_frame


SCHEDULE = ["until_window_start", "accept_to_window_start", "window_start_clock",
            "window_end_clock", "accepted_after_window_start"]

# Entries specify the training target, the feature representation, and the
# boundary weighting. One validation-selected recipe is frozen before Test.
RECIPES = {
    "edge_mean": ("eta_l2", False, True),
    "edge_median": ("residual_l1", False, True),
    "schedule_median": ("residual_l1", True, False),
    "edge_schedule_median": ("residual_l1", True, True),
    "edge_schedule_asinh": ("residual_asinh", True, True),
    "edge_schedule_q70": ("residual_q70", True, True),
}
BLEND = "edge_blend"
BLEND_PARTS = ("edge_mean", "edge_schedule_median")
FORMAT = "top10_window_eta_v1"


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def schedule_columns(remaining, waiting, window, sine, cosine):
    until_start = remaining - window
    booking_lead = waiting + until_start
    clock = np.rint(np.arctan2(sine, cosine) * (1440 / (2 * np.pi))) % 1440
    after_start = np.where(np.isnan(booking_lead), np.nan, booking_lead < 0)
    return until_start, booking_lead, (clock + until_start) % 1440, (clock + remaining) % 1440, after_start


def fit_candidate(name, matrix, target, origin, categories, weights):
    transform, schedule, weighted = RECIPES[name]
    names = FEATURES + SCHEDULE if schedule else FEATURES
    response = target if transform == "eta_l2" else target - origin
    objective = {"eta_l2": "regression", "residual_l1": "regression_l1",
                 "residual_asinh": "regression", "residual_q70": "quantile"}[transform]
    params = dict(PARAMETERS, objective=objective)
    if transform == "residual_q70":
        params["alpha"] = 0.70
    if transform == "residual_asinh":
        response = np.arcsinh(response / 60.0)
    model = lgb.LGBMRegressor(**params).fit(
        matrix, response, sample_weight=weights if weighted else None,
        feature_name=names, categorical_feature=["region_id"],
    ).booster_
    model.pandas_categorical = [categories.tolist()]
    return model


def component_eta(model, name, frame):
    transform, schedule, _ = RECIPES[name]
    features = feature_frame(frame, model.pandas_categorical[0], indicators=False)
    if schedule:
        extra = schedule_columns(*(frame[k].to_numpy() for k in
                                   ("remaining", "waiting", "window_minutes", "clock_sin", "clock_cos")))
        for key, values in zip(SCHEDULE, extra, strict=True):
            features[key] = values
    prediction = model.predict(features, validate_features=True, num_threads=PARAMETERS["n_jobs"])
    if transform == "residual_asinh":
        prediction = 60.0 * np.sinh(prediction)
    if transform != "eta_l2":
        prediction += np.maximum(0.0, frame.remaining.to_numpy() - frame.window_minutes.to_numpy())
    if not np.isfinite(prediction).all():
        raise ValueError("Predicted ETA contains non-finite values")
    return np.maximum(0.0, prediction)


def batched_eta(frame, predictor, batch_size=150_000):
    if len(frame) <= batch_size:
        return predictor(frame)
    eta = np.empty(len(frame), dtype=np.float64)
    for start in range(0, len(frame), batch_size):
        sl = slice(start, start + batch_size)
        eta[sl] = predictor(frame.iloc[sl])
    return eta


def save_booster(model, path):
    # LightGBM's C++ file API can fail on non-ASCII Windows paths.
    path = Path(path)
    with TemporaryDirectory(dir=path.parent) as temporary:
        staged = Path(temporary) / path.name
        staged.write_text(model.model_to_string(), encoding="utf-8")
        staged.replace(path)


def read_booster(path):
    return lgb.Booster(model_str=Path(path).read_text(encoding="utf-8"))


def load_frozen(config_path):
    path = Path(config_path)
    config = json.loads(path.read_text(encoding="utf-8"))
    if config.get("format") != FORMAT:
        raise ValueError("Unrecognized Top-10 model configuration")
    chosen = config["selected"]
    expected = BLEND_PARTS if chosen == BLEND else (chosen,)
    if tuple(c["recipe"] for c in config["components"]) != expected:
        raise ValueError("Model components differ from the selected recipe")
    components = []
    for entry in config["components"]:
        model_path = path.parent / entry["file"]
        if digest(model_path) != entry["sha256"]:
            raise ValueError(f"Frozen component hash changed: {model_path.name}")
        model = read_booster(model_path)
        name = entry["recipe"]
        expected_features = FEATURES + SCHEDULE if RECIPES[name][1] else FEATURES
        if model.feature_name() != expected_features or model.pandas_categorical != [config["region_categories"]]:
            raise ValueError("Unexpected frozen feature representation")
        components.append((name, model))
    return components


def frozen_eta(components, frame, *, validate=True):
    if validate:
        check_snapshots(frame, allow_missing=True)

    def predict(block):
        values = [component_eta(model, name, block) for name, model in components]
        return values[0] if len(values) == 1 else (values[0] + values[1]) * 0.5

    return batched_eta(frame, predict)
