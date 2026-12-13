"""Independently audit B's validation-only ETA and controlled-budget experiments."""

import argparse
import hashlib
import json
from pathlib import Path
import re

import lightgbm as lgb
import numpy as np
import pandas as pd


HERE = Path(__file__).resolve().parent
KEYS = ["region_id", "snapshot", "order_id"]
FEATURES = ["remaining", "waiting", "clock_sin", "clock_cos", "window_minutes", "region_id", "courier_open_orders"]
VALIDATION_START = pd.Timestamp("2022-08-20")
VALIDATION_END = pd.Timestamp("2022-09-25")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def fingerprint(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def equal_numbers(observed, expected, description):
    if observed is None or expected is None:
        require(observed is expected, description)
    elif isinstance(expected, (float, np.floating)):
        require(np.isclose(observed, expected, rtol=1e-10, atol=1e-10),
                f"{description}: saved {observed!r}, recomputed {expected!r}")
    else:
        require(observed == expected, f"{description}: saved {observed!r}, recomputed {expected!r}")


def check_metric_tree(observed, expected, description):
    if isinstance(expected, dict):
        require(set(observed) == set(expected), f"{description} field names differ")
        for key, value in expected.items():
            check_metric_tree(observed[key], value, f"{description}.{key}")
    elif isinstance(expected, list):
        require(len(observed) == len(expected), f"{description} length differs")
        for position, (left, right) in enumerate(zip(observed, expected)):
            check_metric_tree(left, right, f"{description}[{position}]")
    else:
        equal_numbers(observed, expected, description)


def source_truth(raw_path, candidates, outcomes):
    fields = ["order_id", "region_id", "accept_time", "pickup_time", "time_window_start", "time_window_end"]
    raw = pd.read_parquet(raw_path, columns=fields)
    require(raw.order_id.is_unique and raw.notna().all().all(), "Source keys or required fields are invalid")
    for column in fields[2:]:
        raw[column] = pd.to_datetime("2022-" + raw[column], format="%Y-%m-%d %H:%M:%S", errors="raise")
    raw = raw.set_index("order_id")
    aligned = raw.reindex(candidates.order_id).reset_index()
    require(aligned.notna().all().all(), "A candidate has no raw truth")
    snapshot = pd.to_datetime(candidates.snapshot, unit="s")
    np.testing.assert_array_equal(candidates.region_id, aligned.region_id)
    np.testing.assert_array_equal(candidates.remaining,
                                  (aligned.time_window_end.to_numpy() - snapshot.to_numpy()) / np.timedelta64(1, "m"))
    np.testing.assert_array_equal(candidates.waiting,
                                  (snapshot.to_numpy() - aligned.accept_time.to_numpy()) / np.timedelta64(1, "m"))
    np.testing.assert_array_equal(candidates.window_minutes,
                                  (aligned.time_window_end.to_numpy() - aligned.time_window_start.to_numpy()) / np.timedelta64(1, "m"))
    require(((aligned.accept_time.to_numpy() <= snapshot.to_numpy()) &
             (snapshot.to_numpy() < aligned.pickup_time.to_numpy())).all(), "A candidate has not arrived or is completed")
    require(candidates.remaining.ge(15).all(), "A candidate violates the lead-time cutoff")
    require(candidates.snapshot.mod(1800).eq(0).all(), "A candidate snapshot is off the half-hour grid")
    require(snapshot.between(VALIDATION_START, VALIDATION_END, inclusive="left").all(), "Candidate outside validation")

    eta_mask = aligned.pickup_time.lt(VALIDATION_END).to_numpy()
    actual_eta = (aligned.pickup_time.to_numpy() - snapshot.to_numpy()) / np.timedelta64(1, "m")
    require(int(eta_mask.sum()) == 2_544_658, "Known-ETA snapshot count differs from the independently established cohort")
    require(candidates.loc[eta_mask, "order_id"].nunique() == 323_164, "Known-ETA order count differs")
    require((actual_eta[eta_mask] > 0).all(), "Known ETA truth must be positive")
    actual_known = raw.pickup_time.lt(VALIDATION_END) | raw.time_window_end.lt(VALIDATION_END)
    np.testing.assert_array_equal(outcomes.label_known, actual_known.reindex(outcomes.index))
    known_orders = outcomes.index[outcomes.label_known]
    np.testing.assert_array_equal(outcomes.loc[known_orders, "late"],
                                  (raw.pickup_time > raw.time_window_end).reindex(known_orders))
    require(outcomes.late.notna().equals(outcomes.label_known.rename("late")), "Unknown labels must remain null")
    first = candidates.groupby("order_id").snapshot.min().reindex(outcomes.index)
    np.testing.assert_array_equal(first, outcomes.first_snapshot)
    return raw, eta_mask, actual_eta


def check_submission(candidates, path, model_path):
    submitted = pd.read_parquet(path)
    require(submitted.columns.tolist() == KEYS + ["score"], "Submission columns differ from the shared interface")
    require(all(submitted[key].dtype == np.int64 for key in KEYS), "Submission keys must be int64")
    require(submitted.score.dtype == np.float64 and np.isfinite(submitted.score).all(), "Submission scores must be finite float64")
    require(submitted[KEYS].equals(candidates[KEYS]), "Submission does not match every candidate key in order")
    require(not submitted.duplicated(KEYS).any(), "Duplicate submission keys")
    model = lgb.Booster(model_str=model_path.read_text(encoding="utf-8"))
    require(model.feature_name() == FEATURES, "Model feature names/order differ from the common seven-feature set")
    require(len(model.pandas_categorical) == 1, "Expected one region category mapping")
    categories = pd.CategoricalDtype(categories=model.pandas_categorical[0])
    design = candidates[FEATURES].assign(region_id=candidates.region_id.astype(categories))
    predicted_eta = model.predict(design, num_threads=4, validate_features=True)
    require(np.isfinite(predicted_eta).all(), "Non-finite model ETA predictions")
    np.testing.assert_array_equal(submitted.score.to_numpy(), predicted_eta - candidates.remaining.to_numpy())
    return model, predicted_eta, submitted.score.to_numpy()


def independent_alerts(candidates, scores, budget):
    """Use NumPy ordering and a separate globally deduplicated replay."""
    snapshot = candidates.snapshot.to_numpy()
    region = candidates.region_id.to_numpy()
    order = candidates.order_id.to_numpy()
    ranking = np.lexsort((order, -scores, region, snapshot))
    instant, area = snapshot[ranking], region[ranking]
    breaks = np.r_[0, np.flatnonzero((instant[1:] != instant[:-1]) | (area[1:] != area[:-1])) + 1, len(ranking)]
    issued = set()
    chosen = []
    for left, right in zip(breaks[:-1], breaks[1:]):
        count = 0
        for row in ranking[left:right]:
            identity = order[row]
            if identity in issued:
                continue
            issued.add(identity)
            chosen.append(row)
            count += 1
            if count == budget:
                break
    alerts = candidates.iloc[chosen]
    group_sizes = alerts.groupby(["snapshot", "region_id"]).size()
    require(alerts.order_id.is_unique, "Replay repeated an order")
    require(group_sizes.le(budget).all(), "Replay exceeded the region-round budget")
    return alerts, int(group_sizes.eq(budget).sum())


def alert_numbers(alerts):
    hit = alerts[alerts.late.eq(True).fillna(False)]
    unknown = int((~alerts.label_known).sum())
    known = len(alerts) - unknown
    return {
        "alerts": len(alerts), "alerts_with_unknown_outcome": unknown,
        "identified_late": len(hit), "known_alert_precision": len(hit) / known if known else None,
        "median_lead_minutes": float(hit.remaining.median()) if len(hit) else None,
    }


def independent_metrics(candidates, outcomes, scores, budget):
    alerts, complete = independent_alerts(candidates, scores, budget)
    alerts = alerts.join(outcomes[["first_snapshot", "label_known", "late"]], on="order_id", validate="one_to_one")
    late_truth = outcomes[outcomes.late.eq(True).fillna(False)]
    total = alert_numbers(alerts)
    total["known_late_coverage"] = total["identified_late"] / len(late_truth)
    total["rounds_using_all_slots"] = complete
    late_alerts = alerts[alerts.late.eq(True).fillna(False)]
    total["weekly"] = []
    for start in pd.date_range(VALIDATION_START, VALIDATION_END, freq="7D", inclusive="left"):
        stop = min(start + pd.Timedelta(days=7), VALIDATION_END)
        low, high = start.value // 10**9, stop.value // 10**9 - 1
        denominator = int(late_truth.first_snapshot.between(low, high).sum())
        numerator = int(late_alerts.first_snapshot.between(low, high).sum())
        total["weekly"].append({
            "start_inclusive": start.date().isoformat(), "end_exclusive": stop.date().isoformat(),
            **alert_numbers(alerts[alerts.snapshot.between(low, high)]),
            "known_late_first_eligible_this_week": denominator,
            "identified_late_from_these_orders": numerator,
            "known_late_coverage_by_first_eligible_week": numerator / denominator if denominator else None,
        })
    require(sum(row["alerts"] for row in total["weekly"]) == total["alerts"], "Weekly alerts do not conserve")
    require(sum(row["identified_late_from_these_orders"] for row in total["weekly"]) == total["identified_late"], "Weekly cohort hits do not conserve")
    require(sum(row["known_late_first_eligible_this_week"] for row in total["weekly"]) == len(late_truth), "Weekly denominators do not conserve")
    return total


def error_numbers(predicted, truth):
    error = predicted - truth
    absolute = np.abs(error)
    return {
        "mae_minutes": float(absolute.mean()),
        "rmse_minutes": float(np.sqrt(np.square(error).mean())),
        "median_ae_minutes": float(np.median(absolute)),
        "mean_error_minutes": float(error.mean()),
        "p90_ae_minutes": float(np.quantile(absolute, 0.9)),
        "p95_ae_minutes": float(np.quantile(absolute, 0.95)),
    }


def check_error_row(row, order_ids, predicted, truth, description):
    expected = {"snapshot_count": len(truth), "order_count": len(np.unique(order_ids)), **error_numbers(predicted, truth)}
    for field, value in expected.items():
        equal_numbers(row[field], value, f"{description}.{field}")


def audit_eta(candidates, predicted, actual, known, model, rows, segments):
    pop = candidates.loc[known].reset_index(drop=True)
    estimate, truth = predicted[known], actual[known]
    errors = estimate - truth
    order_ids = pop.order_id.to_numpy()
    error_table = pd.DataFrame({"order_id": order_ids, "ae": np.abs(errors), "se": errors ** 2, "e": errors})
    per_order = error_table.groupby("order_id").agg(mean_ae=("ae", "mean"), mean_se=("se", "mean"),
                                                   median_ae=("ae", "median"), mean_error=("e", "mean"))
    first_order = np.lexsort((pop.snapshot.to_numpy(), order_ids))
    first_indices = first_order[np.r_[True, order_ids[first_order][1:] != order_ids[first_order][:-1]]]
    subset = rows[rows.model.eq(model)].set_index("level")
    require(subset.index.is_unique and set(subset.index) == {"snapshot", "first_eligible_snapshot_per_order", "order_equal_weight_aggregated"},
            f"{model} ETA summary levels differ")
    check_error_row(subset.loc["snapshot"], order_ids, estimate, truth, f"{model}.snapshot")
    check_error_row(subset.loc["first_eligible_snapshot_per_order"], order_ids[first_indices], estimate[first_indices], truth[first_indices],
                    f"{model}.first_snapshot")
    expected_macro = {
        "snapshot_count": len(pop), "order_count": len(per_order),
        "mae_minutes": float(per_order.mean_ae.mean()), "rmse_minutes": float(np.sqrt(per_order.mean_se.mean())),
        "median_ae_minutes": float(per_order.median_ae.median()), "mean_error_minutes": float(per_order.mean_error.mean()),
        "p90_ae_minutes": float(per_order.mean_ae.quantile(0.9)), "p95_ae_minutes": float(per_order.mean_ae.quantile(0.95)),
    }
    for field, value in expected_macro.items():
        equal_numbers(subset.loc["order_equal_weight_aggregated", field], value, f"{model}.macro.{field}")

    edges = {
        "waiting": [-np.inf, 60, 180, 540, np.inf],
        "remaining": [-np.inf, 60, 180, 720, np.inf],
        "courier_open_orders": [-np.inf, 5, 11, 18, np.inf],
        "actual_eta_min": [-np.inf, 60, 180, 720, 1440, np.inf],
        "time_of_day": [0, 6, 10, 16, 20, 24],
    }
    columns = {"actual_eta_min": truth, "time_of_day": (pop.snapshot.to_numpy() % 86400) / 3600}
    dimensions = {}
    for name, boundaries in edges.items():
        values = columns[name] if name in columns else pop[name].to_numpy()
        bins = np.asarray(boundaries, dtype=float)
        locations = np.searchsorted(bins, values, side="right") - 1
        require(((locations >= 0) & (locations < len(bins) - 1)).all(), f"Unassigned {name} segment")
        # Match the published CSV labels after independently locating each bin with NumPy.
        labels = np.array([str(pd.Interval(left, right, closed="left")) for left, right in zip(bins[:-1], bins[1:])])
        if name == "time_of_day":
            labels = np.array([f"[{int(left)}, {int(right)})" for left, right in zip(bins[:-1], bins[1:])])
        dimensions[name] = labels[locations]
    dimensions["region_id"] = pop.region_id.to_numpy().astype(str)
    dimensions["predicted_late"] = (estimate > pop.remaining.to_numpy()).astype(str)
    recorded = segments[segments.model.eq(model)]
    require(set(recorded.dimension) == set(dimensions), f"{model} segment dimensions differ")
    checked = 0
    for dimension, group_labels in dimensions.items():
        saved = recorded[recorded.dimension.eq(dimension)].set_index("segment")
        require(saved.index.is_unique and set(saved.index) == set(np.unique(group_labels)), f"{model} {dimension} labels differ")
        equal_numbers(int(saved.snapshot_count.sum()), len(pop), f"{model} {dimension} snapshot conservation")
        weighted_ae = np.average(saved.mae_minutes, weights=saved.snapshot_count)
        weighted_se = np.average(np.square(saved.rmse_minutes), weights=saved.snapshot_count)
        equal_numbers(weighted_ae, float(np.abs(errors).mean()), f"{model} {dimension} MAE conservation")
        equal_numbers(weighted_se, float(np.square(errors).mean()), f"{model} {dimension} MSE conservation")
        for label, row in saved.iterrows():
            mask = group_labels == label
            check_error_row(row, order_ids[mask], estimate[mask], truth[mask], f"{model}.{dimension}.{label}")
            checked += 1
    return checked, first_indices, pop


def audit_training(raw, candidates, data, manifest, record):
    train = pd.read_parquet(data / "train_snapshots.parquet", columns=KEYS + ["remaining", "waiting", "pickup_eta_target", "late"])
    require(len(train) == 5_453_640 == record["train_rows"] == manifest["train"]["snapshot_rows"], "Training row count differs")
    require(not train.duplicated(KEYS).any(), "Training key duplicates")
    require(not train.order_id.isin(candidates.order_id.unique()).any(), "Training/validation order overlap")
    train_start = pd.Timestamp("2022-05-03").value // 10**9
    train_end = VALIDATION_START.value // 10**9
    require(train.snapshot.between(train_start, train_end, inclusive="left").all(), "Training snapshot outside split")
    truth = raw.reindex(train.order_id).reset_index()
    require(truth.accept_time.ge(pd.Timestamp("2022-05-03")).all() and truth.pickup_time.lt(VALIDATION_START).all(),
            "Training acceptance or known label cutoff violated")
    pickup_seconds = truth.pickup_time.to_numpy(dtype="datetime64[s]").astype(np.int64)
    accept_seconds = truth.accept_time.to_numpy(dtype="datetime64[s]").astype(np.int64)
    deadline_seconds = truth.time_window_end.to_numpy(dtype="datetime64[s]").astype(np.int64)
    np.testing.assert_array_equal((pickup_seconds - train.snapshot.to_numpy()) / 60, train.pickup_eta_target)
    np.testing.assert_array_equal((train.snapshot.to_numpy() - accept_seconds) / 60, train.waiting)
    np.testing.assert_array_equal((deadline_seconds - train.snapshot.to_numpy()) / 60, train.remaining)
    np.testing.assert_array_equal(train.late.to_numpy(), truth.pickup_time.gt(truth.time_window_end).to_numpy())
    require(train.remaining.ge(15).all() and train.waiting.ge(0).all() and train.pickup_eta_target.gt(0).all(), "Training candidate eligibility violated")
    require(train.region_id.drop_duplicates().tolist() == record["region_categories"], "Recorded region order differs")
    require(record["features"] == FEATURES and record["seed"] == 42, "Recorded feature list or seed differs")
    require(record["formal_test_scored"] is False and record["outcomes_used_for_fit_or_prediction"] is False, "Recorded validation-only boundaries differ")
    require(record["training_period"] == manifest["training_period"] and record["validation_period"] == manifest["validation_period"], "Recorded split differs")
    return len(train)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--raw-data", "--raw", dest="raw", type=Path, default=HERE.parents[1] / "0000 (1).parquet")
    parser.add_argument("--results", type=Path, default=HERE / "results")
    args = parser.parse_args()
    data = args.bundle / "outputs" / "pickup_benchmark"
    manifest = json.loads((data / "A_metrics.json").read_text(encoding="utf-8"))
    record = json.loads((args.results / "training_record.json").read_text(encoding="utf-8"))
    plan = json.loads((args.results / "B_experiment_plan.json").read_text(encoding="utf-8"))
    require(record["protocol"] == manifest["protocol"] == "lade-p-sh-pickup-alert-v1", "Protocol differs")
    require(plan["formal_test_scored"] is False and plan["features"] == FEATURES, "Experiment plan differs")
    for file, digest in record["fingerprints"].items():
        require(fingerprint(data / file) == digest, f"Input fingerprint differs: {file}")
    require(fingerprint(args.raw) == record["raw_data_sha256"], "Raw-data fingerprint differs")
    require(record["versions"]["lightgbm"] == lgb.__version__, "LightGBM version differs")

    candidates = pd.read_parquet(data / "validation_snapshots.parquet")
    require(len(candidates) == 2_568_244 == record["validation_rows"], "Validation row count differs")
    require(not candidates.duplicated(KEYS).any(), "Validation key duplicates")
    outcomes = pd.read_parquet(data / "validation_outcomes.parquet").set_index("order_id")
    require(outcomes.index.is_unique and len(outcomes) == 323_731 and int(outcomes.late.sum()) == 7218, "Outcome population differs")
    raw, known, truth = source_truth(args.raw, candidates, outcomes)
    training_count = audit_training(raw, candidates, data, manifest, record)
    population = json.loads((args.results / "B_eta_population.json").read_text(encoding="utf-8"))
    expected_population = {
        "all_candidate_snapshots": len(candidates), "all_candidate_orders": len(outcomes),
        "exact_eta_snapshots": int(known.sum()), "exact_eta_orders": candidates.loc[known, "order_id"].nunique(),
        "excluded_snapshots": int((~known).sum()), "excluded_orders": candidates.loc[~known, "order_id"].nunique(),
        "excluded_but_known_late_orders": int(outcomes.loc[candidates.loc[~known, "order_id"].unique(), "late"].sum()),
    }
    for field, value in expected_population.items():
        equal_numbers(population[field], value, f"ETA population {field}")
    require(population["cutoff_exclusive"] == "2022-09-25 00:00:00", "ETA truth cutoff differs")
    stored_predictions = pd.read_parquet(args.results / "B_validation_predictions.parquet")
    require(stored_predictions[KEYS].equals(candidates[KEYS]), "ETA prediction keys differ")
    error_rows = pd.read_csv(args.results / "B_eta_errors.csv")
    segments = pd.read_csv(args.results / "B_error_by_segment.csv", dtype={"segment": str})
    grid_table = pd.read_csv(args.results / "B_parameter_grid.csv")
    cost_table = pd.read_csv(args.results / "B_C_budget_points.csv")
    for row in cost_table.itertuples():
        dominators = []
        for other in cost_table.itertuples():
            if (other.alerts <= row.alerts and other.known_late_coverage >= row.known_late_coverage
                    and (other.alerts < row.alerts or other.known_late_coverage > row.known_late_coverage)):
                dominators.append(f"{other.model}_K{other.K}")
        recorded = getattr(row, "dominated_by_on_alerts_and_coverage")
        require(("" if pd.isna(recorded) else recorded) == ", ".join(dominators), "Cost-coverage dominance flag differs")
    attempts = record["attempts"]
    require(len(attempts) == 2 and {row["model"] for row in attempts} == {"B120", "B240"}, "Training attempts differ from planned two-model grid")
    audit = {
        "status": "passed", "formal_test_scored": False,
        "source_sha256": record["raw_data_sha256"], "training_snapshots_checked": training_count,
        "candidate_snapshots_checked_per_model": len(candidates), "eta_population": expected_population,
        "checks": [
            "Raw labels, exact ETA cutoff, candidate times and first eligible rounds",
            "All training targets and split boundaries, input hashes, parameter record and seven-feature model interface",
            "Every saved model prediction and priority score, including original B120 score parity",
            "Snapshot, first-snapshot and order-equal-weight ETA errors, all segment errors and count/error conservation",
            "Independent K5/K10/K20 replay with whole-period deduplication, capacity and overall/weekly metrics",
            "Validation selection rule and cost-grid metric conservation",
            "Measured-point dominance flags use actual alerts and coverage",
        ], "models": {},
    }
    summaries = {}
    selected = json.loads((args.results / "B_selected_config.json").read_text(encoding="utf-8"))
    for name, trees, rate in [("B120", 120, 0.08), ("B240", 240, 0.05)]:
        attempt = next(row for row in attempts if row["model"] == name)
        require(attempt["status"] == "passed" and attempt["fit_and_predict_seconds"] > 0, f"{name} attempt did not complete")
        expected_params = {"n_estimators": trees, "learning_rate": rate, "num_leaves": 31, "min_child_samples": 20,
                           "n_jobs": 4, "random_state": 42, "verbosity": -1}
        require(attempt["params"] == expected_params, f"{name} parameter record differs")
        model, predicted, scores = check_submission(candidates, args.results / f"{name}_scores.parquet", args.results / f"{name}_model.txt")
        require(model.num_trees() == trees and model.pandas_categorical[0] == record["region_categories"], f"{name} exported structure differs")
        native = dict(re.findall(r"^\[([^:]+): (.*)\]$", (args.results / f"{name}_model.txt").read_text(encoding="utf-8"), flags=re.MULTILINE))
        for key, expected in {"num_iterations": trees, "learning_rate": rate, "num_leaves": 31, "num_threads": 4, "seed": 42, "min_data_in_leaf": 20}.items():
            equal_numbers(float(native[key]), float(expected), f"{name} native parameter {key}")
        require(native["objective"] == "regression", f"{name} objective differs")
        np.testing.assert_array_equal(predicted, stored_predictions[f"{name}_eta_minutes"].to_numpy())
        equal_numbers(attempt["negative_eta_predictions"], int((predicted < 0).sum()), f"{name} negative predictions")
        segment_count, first_indices, pop = audit_eta(candidates, predicted, truth, known, name, error_rows, segments)
        metrics = json.loads((args.results / f"{name}_metrics.json").read_text(encoding="utf-8"))
        require(metrics["protocol"] == manifest["protocol"] and metrics["primary_budget"] == 10, f"{name} replay protocol differs")
        summaries[name] = {}
        for budget in (5, 10, 20):
            summary = independent_metrics(candidates, outcomes, scores, budget)
            check_metric_tree(metrics["results"][str(budget)], summary, f"{name}.K{budget}")
            summaries[name][str(budget)] = summary
            for table in [grid_table, cost_table]:
                row = table[table.model.eq(name) & table.K.eq(budget)]
                require(len(row) == 1, f"{name} K{budget} cost-grid row differs")
                for field, value in summary.items():
                    if field != "weekly":
                        equal_numbers(row.iloc[0][field], value, f"{name}.K{budget}.table.{field}")
            print(f"{name} K{budget}: independent metrics passed", flush=True)
        original_parity = None
        if name == "B120":
            original = pd.read_parquet(HERE.parent / "group_validation" / "results" / "B_scores.parquet")
            require(original[KEYS].equals(candidates[KEYS]), "Original B candidate keys differ")
            np.testing.assert_array_equal(scores, original.score.to_numpy())
            original_parity = True
        if name == selected["selected_model"]:
            sample = pd.read_csv(args.results / "B_eta_plot_sample.csv")
            require(sample.order_id.is_unique and len(sample) == min(20000, len(first_indices)), "Plot sample size/order uniqueness differs")
            first = pd.DataFrame({"order_id": pop.iloc[first_indices].order_id.to_numpy(), "actual_eta_min": truth[known][first_indices],
                                  "predicted_eta_min": predicted[known][first_indices]}).set_index("order_id")
            matched = first.reindex(sample.order_id)
            require(matched.notna().all().all(), "Plot sample contains an ineligible order")
            np.testing.assert_allclose(sample.actual_eta_min, matched.actual_eta_min, rtol=1e-12, atol=1e-12)
            np.testing.assert_allclose(sample.predicted_eta_min, matched.predicted_eta_min, rtol=1e-12, atol=1e-12)
        audit["models"][name] = {"trees": trees, "negative_eta_predictions": int((predicted < 0).sum()),
                                   "eta_summary_rows_checked": 3, "eta_segment_rows_checked": segment_count,
                                   "original_B_score_parity": original_parity,
                                   "budgets": {key: {field: value for field, value in summary.items() if field != "weekly"}
                                               for key, summary in summaries[name].items()}}
    chosen = max(summaries, key=lambda name: (summaries[name]["10"]["known_late_coverage"], -summaries[name]["10"]["alerts"],
                                            summaries[name]["10"]["median_lead_minutes"], -int(name[1:])))
    require(selected["selected_model"] == chosen and selected["formal_test_scored"] is False, "Selection rule differs")
    require(selected["params"] == next(row["params"] for row in attempts if row["model"] == chosen), "Selected parameter record differs")
    audit["selected_model"] = chosen
    if (args.results / "C_reference_metrics.json").exists():
        c_report = json.loads((args.results / "C_reference_metrics.json").read_text(encoding="utf-8"))
        for budget, summary in c_report["results"].items():
            row = cost_table[cost_table.model.eq("C_existing240") & cost_table.K.eq(int(budget))]
            require(len(row) == 1, "C reference cost row missing")
            for field, value in summary.items():
                if field != "weekly":
                    equal_numbers(row.iloc[0][field], value, f"C reference K{budget} {field}")
        audit["C_reference_cost_rows_checked"] = len(c_report["results"])
    (args.results / "B_improvement_audit.json").write_text(json.dumps(audit, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print("B improvement audit passed", flush=True)


if __name__ == "__main__":
    main()
