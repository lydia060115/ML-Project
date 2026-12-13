"""Run the independent B regression grid and validation-only ETA diagnostics."""

import argparse
import hashlib
import importlib
import json
from pathlib import Path
import platform
import sys
import time
from zipfile import ZipFile

import lightgbm as lgb
import numpy as np
import pandas as pd
import pyarrow
import sklearn


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "group_validation"))
from run_group_validation import FEATURES, KEYS, read_snapshots

GRID = [("B120", 120, 0.08), ("B240", 240, 0.05)]
BINS = {
    "waiting": [-np.inf, 60, 180, 540, np.inf],
    "remaining": [-np.inf, 60, 180, 720, np.inf],
    "courier_open_orders": [-np.inf, 5, 11, 18, np.inf],
    "actual_eta_min": [-np.inf, 60, 180, 720, 1440, np.inf],
}


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")


def fingerprint(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def eta_truth(raw_data, validation):
    raw = pd.read_parquet(raw_data, columns=["order_id", "pickup_time"])
    if not raw.order_id.is_unique:
        raise ValueError("Raw source order IDs are not unique")
    pickup = pd.to_datetime("2022-" + raw.pickup_time, format="%Y-%m-%d %H:%M:%S")
    # Finish times beyond this boundary are hidden, including for already-known late orders.
    observed = pickup.where(pickup < pd.Timestamp("2022-09-25"))
    seconds = pd.Series(observed.astype("datetime64[s]").astype(np.int64).to_numpy(), index=raw.order_id)
    observed_ids = pd.Index(raw.loc[observed.notna(), "order_id"])
    known = validation.order_id.isin(observed_ids)
    eta = np.full(len(validation), np.nan)
    eta[known] = (validation.loc[known, "order_id"].map(seconds).to_numpy() - validation.loc[known, "snapshot"].to_numpy()) / 60
    if not np.isfinite(eta[known]).all() or (eta[known] <= 0).any():
        raise ValueError("Invalid exact ETA truth")
    return eta, known.to_numpy()


def metrics(frame):
    error = frame.predicted_eta_min - frame.actual_eta_min
    absolute = error.abs()
    return {
        "snapshot_count": len(frame), "order_count": frame.order_id.nunique(),
        "mae_minutes": float(absolute.mean()), "rmse_minutes": float(np.sqrt(np.square(error).mean())),
        "median_ae_minutes": float(absolute.median()), "mean_error_minutes": float(error.mean()),
        "p90_ae_minutes": float(absolute.quantile(0.9)), "p95_ae_minutes": float(absolute.quantile(0.95)),
    }


def diagnostics(validation, predicted, truth, known, name):
    frame = validation.loc[known, ["order_id", "snapshot", *[v for v in FEATURES if v not in KEYS], "region_id"]].copy()
    frame["actual_eta_min"] = truth[known]
    frame["predicted_eta_min"] = predicted[known]
    frame["error"] = frame.predicted_eta_min - frame.actual_eta_min
    frame["absolute"] = frame.error.abs()
    frame["squared"] = np.square(frame.error)
    groups = frame.groupby("order_id", sort=False).agg(
        mean_ae=("absolute", "mean"), mean_se=("squared", "mean"),
        median_ae=("absolute", "median"), mean_error=("error", "mean"),
    )
    first = frame.sort_values("snapshot").drop_duplicates("order_id")
    rows = [{"model": name, "level": "snapshot", **metrics(frame)},
            {"model": name, "level": "first_eligible_snapshot_per_order", **metrics(first)},
            {"model": name, "level": "order_equal_weight_aggregated",
             "snapshot_count": len(frame), "order_count": len(groups),
             "mae_minutes": float(groups.mean_ae.mean()),
             "rmse_minutes": float(np.sqrt(groups.mean_se.mean())),
             "median_ae_minutes": float(groups.median_ae.median()),
             "mean_error_minutes": float(groups.mean_error.mean()),
             "p90_ae_minutes": float(groups.mean_ae.quantile(0.9)),
             "p95_ae_minutes": float(groups.mean_ae.quantile(0.95))}]
    segments = []
    dimensions = {
        key: pd.cut(frame[key], edges, right=False,
                    labels=[f"[{float(left)}, {float(right)})" for left, right in zip(edges[:-1], edges[1:])])
        for key, edges in BINS.items()
    }
    hour = (frame.snapshot % 86400) / 3600
    dimensions["time_of_day"] = pd.cut(hour, [0, 6, 10, 16, 20, 24], right=False,
                                      labels=["[0, 6)", "[6, 10)", "[10, 16)", "[16, 20)", "[20, 24)"])
    dimensions["region_id"] = frame.region_id.astype(str)
    dimensions["predicted_late"] = (frame.predicted_eta_min > frame.remaining).astype(str)
    # All rows in a dimension partition the same evaluable snapshots.
    for dimension, bucket in dimensions.items():
        for segment, group in frame.groupby(bucket, observed=True, sort=True):
            segments.append({"model": name, "dimension": dimension, "segment": segment, **metrics(group)})
    return rows, segments, first


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", required=True, type=Path, help="Root of the extracted A validation bundle")
    parser.add_argument("--raw-data", required=True, type=Path, help="Original Shanghai Parquet, used only for ETA diagnostics")
    parser.add_argument("--c-bundle", type=Path, help="Optional original C delivery ZIP for existing-version cost comparisons")
    parser.add_argument("--output", type=Path, default=HERE / "results")
    args = parser.parse_args()
    out = args.output
    out.mkdir(parents=True, exist_ok=True)
    data = args.bundle / "outputs" / "pickup_benchmark"
    sys.path.insert(0, str(args.bundle / "work"))
    evaluator = importlib.import_module("pickup_benchmark")
    manifest = json.loads((data / "A_metrics.json").read_text(encoding="utf-8"))
    train, validation = read_snapshots(data, manifest)
    train_hashes = {f: fingerprint(data / f) for f in ["train_snapshots.parquet", "validation_snapshots.parquet", "validation_outcomes.parquet", "A_metrics.json"]}
    plan = {
        "grid": [{"model": name, "n_estimators": trees, "learning_rate": rate, "num_leaves": 31, "min_child_samples": 20} for name, trees, rate in GRID],
        "selection": "Maximum validation K10 known_late_coverage; ties: fewer alerts, longer median lead, then smaller model",
        "features": FEATURES, "raw_prediction_score": "predicted_eta_remaining_minutes - remaining",
        "segment_bins_left_closed": {key: [str(v) for v in values] for key, values in BINS.items()},
        "formal_test_scored": False,
    }
    write_json(out / "B_experiment_plan.json", plan)
    record = {
        "protocol": manifest["protocol"], "training_period": manifest["training_period"],
        "validation_period": manifest["validation_period"], "formal_test_scored": False,
        "features": FEATURES, "seed": 42, "train_rows": len(train), "validation_rows": len(validation),
        "fingerprints": train_hashes, "raw_data_sha256": fingerprint(args.raw_data),
        "versions": {"python": platform.python_version(), "lightgbm": lgb.__version__, "numpy": np.__version__, "pandas": pd.__version__, "pyarrow": pyarrow.__version__, "scikit-learn": sklearn.__version__},
        "outcomes_used_for_fit_or_prediction": False, "attempts": [],
    }
    region_type = pd.CategoricalDtype(categories=train.region_id.unique())
    x_train = train[FEATURES].assign(region_id=train.region_id.astype(region_type))
    x_valid = validation[FEATURES].assign(region_id=validation.region_id.astype(region_type))
    record["region_categories"] = [int(value) for value in region_type.categories]
    predictions = validation[KEYS].copy()
    reports = {}
    for name, trees, rate in GRID:
        parameters = dict(n_estimators=trees, learning_rate=rate, num_leaves=31, min_child_samples=20, n_jobs=4, random_state=42, verbosity=-1)
        attempt = {"model": name, "params": parameters, "status": "running"}
        record["attempts"].append(attempt)
        write_json(out / "training_record.json", record)
        started = time.perf_counter()
        print(f"Training {name}", flush=True)
        try:
            model = lgb.LGBMRegressor(**parameters).fit(x_train, train.pickup_eta_target)
            predicted = model.predict(x_valid)
            if not np.isfinite(predicted).all():
                raise ValueError("Non-finite predictions")
            predictions[f"{name}_eta_minutes"] = predicted
            score = predicted - validation.remaining.to_numpy()
            validation[KEYS].assign(score=score).to_parquet(out / f"{name}_scores.parquet", index=False)
            (out / f"{name}_model.txt").write_text(model.booster_.model_to_string(), encoding="utf-8")
            attempt.update(status="passed", fit_and_predict_seconds=time.perf_counter() - started,
                           negative_eta_predictions=int((predicted < 0).sum()))
        except Exception as error:
            attempt.update(status="failed", error=f"{type(error).__name__}: {error}")
            raise
        finally:
            write_json(out / "training_record.json", record)
    # Outcome tables are first read after all model scores have been written.
    labels = pd.read_parquet(data / "validation_outcomes.parquet")
    context = evaluator.score_context(validation, labels)
    budget_rows = []
    for name, _, _ in GRID:
        score = predictions[f"{name}_eta_minutes"].to_numpy() - validation.remaining.to_numpy()
        reports[name] = evaluator.evaluate(context, labels, score)
        write_json(out / f"{name}_metrics.json", {"protocol": manifest["protocol"], "primary_budget": 10, "results": reports[name]})
        for budget, summary in reports[name].items():
            budget_rows.append({"model": name, "K": int(budget), **{key: value for key, value in summary.items() if key != "weekly"}})
    chosen = max([name for name, _, _ in GRID], key=lambda name: (reports[name]["10"]["known_late_coverage"], -reports[name]["10"]["alerts"], reports[name]["10"]["median_lead_minutes"], -int(name[1:])))
    write_json(out / "B_selected_config.json", {
        "selected_model": chosen, "selection_rule": plan["selection"],
        "formal_test_scored": False, "joint_B_C_grid_confirmation": "pending",
        "params": next(row["params"] for row in record["attempts"] if row["model"] == chosen),
    })
    predictions.to_parquet(out / "B_validation_predictions.parquet", index=False)
    pd.DataFrame(budget_rows).to_csv(out / "B_parameter_grid.csv", index=False)

    actual_eta, exact_known = eta_truth(args.raw_data, validation)
    eta_rows, segment_rows = [], []
    for name, _, _ in GRID:
        overall, segments, first = diagnostics(validation, predictions[f"{name}_eta_minutes"].to_numpy(), actual_eta, exact_known, name)
        eta_rows.extend(overall)
        segment_rows.extend(segments)
        if name == chosen:
            # One record per order prevents frequent snapshots dominating the plotted sample.
            first.sample(n=min(20000, len(first)), random_state=42)[["order_id", "actual_eta_min", "predicted_eta_min"]].to_csv(out / "B_eta_plot_sample.csv", index=False)
    pd.DataFrame(eta_rows).to_csv(out / "B_eta_errors.csv", index=False)
    pd.DataFrame(segment_rows).to_csv(out / "B_error_by_segment.csv", index=False)
    write_json(out / "B_eta_population.json", {
        "all_candidate_snapshots": len(validation), "all_candidate_orders": validation.order_id.nunique(),
        "exact_eta_snapshots": int(exact_known.sum()), "exact_eta_orders": validation.loc[exact_known, "order_id"].nunique(),
        "excluded_snapshots": int((~exact_known).sum()), "excluded_orders": validation.loc[~exact_known, "order_id"].nunique(),
        "excluded_but_known_late_orders": int(labels.loc[labels.order_id.isin(validation.loc[~exact_known, "order_id"]) & labels.late.fillna(False)].shape[0]),
        "cutoff_exclusive": "2022-09-25 00:00:00", "time_units": "minutes, source local wall clock, anchor year 2022",
    })
    # Use C's delivered version as a fixed reference, with no new C training.
    if args.c_bundle:
        with ZipFile(args.c_bundle) as archive:
            c_metrics = json.loads(archive.read("member_c/results/C_metrics.json"))
            c_record = json.loads(archive.read("member_c/results/C_training_record.json"))
        write_json(out / "C_reference_metrics.json", c_metrics)
        write_json(out / "C_reference_training_record.json", c_record)
        record["c_bundle_sha256"] = fingerprint(args.c_bundle)
        write_json(out / "training_record.json", record)
        for budget, summary in c_metrics["results"].items():
            budget_rows.append({"model": "C_existing240", "K": int(budget), **{key: value for key, value in summary.items() if key != "weekly"}})
    points = pd.DataFrame(budget_rows)
    dominators = []
    for row in points.itertuples():
        better = points[(points.alerts <= row.alerts) & (points.known_late_coverage >= row.known_late_coverage)
                        & ((points.alerts < row.alerts) | (points.known_late_coverage > row.known_late_coverage))]
        dominators.append(", ".join(f"{other.model}_K{other.K}" for other in better.itertuples()))
    points["dominated_by_on_alerts_and_coverage"] = dominators
    points.to_csv(out / "B_C_budget_points.csv", index=False)
    print(f"Selected {chosen}; exact ETA available for {int(exact_known.sum()):,} snapshots", flush=True)


if __name__ == "__main__":
    main()
