"""Independently verify the frozen Member B Test submissions and A replay outputs."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
from datetime import date, timedelta
from pathlib import Path
from zipfile import ZipFile

import lightgbm as lgb
import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq


HERE = Path(__file__).resolve().parent
ROBUSTNESS = HERE.parent
BASELINE = ROBUSTNESS.parent / "final project" / "part_b" / "group_validation" / "results" / "B_model.txt"
KEYS = ["region_id", "snapshot", "order_id"]
FEATURES = ["remaining", "waiting", "clock_sin", "clock_cos", "window_minutes", "region_id", "courier_open_orders"]
PROTECTED = KEYS + ["remaining", "clock_sin", "clock_cos", "window_minutes"]
SCENARIOS = ("clean", "noise_only", "missing_only", "outage_only", "mixed")
MODELS = ("B0", "B2")
BUDGETS = (5, 10, 20)
BATCH_SIZE = 65_536


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def file_sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def load_frozen_models():
    config = read_json(ROBUSTNESS / "model_config.json")
    reference = read_json(ROBUSTNESS / "B0_verification.json")
    paths = {"B0": BASELINE, "B2": ROBUSTNESS / config["model_file"]}
    hashes = {name: file_sha256(path) for name, path in paths.items()}
    require(config["selected_variant"] == "B2_c75" and config["formal_test_scored"] is False,
            "Validation freeze record did not select B2_c75 before Test")
    require(hashes["B0"] == reference["original_model_sha256"] and hashes["B2"] == config["model_sha256"],
            "A frozen model does not match its validation hash")
    boosters = {name: lgb.Booster(model_str=path.read_text(encoding="utf-8")) for name, path in paths.items()}
    for name, booster in boosters.items():
        require(booster.feature_name() == FEATURES and booster.pandas_categorical == [config["region_categories"]],
                f"{name}: features or categorical mapping differ from the validation freeze")
    return boosters, hashes


def expected_score_file(delivery, model, scenario):
    file_name = "B_test_scores.parquet" if (model, scenario) == ("B0", "clean") else f"{model}_test_{scenario}_scores.parquet"
    return delivery / "submissions" / file_name


def independent_predictions(booster, rows):
    features = rows.loc[:, FEATURES].copy()
    features["region_id"] = pd.Categorical(features.region_id, categories=booster.pandas_categorical[0])
    require(features.region_id.notna().all(), "Test uses a region outside the frozen category mapping")
    return booster.predict(features, num_threads=4, validate_features=True) - rows.remaining.to_numpy()


def verify_scenario(archive, clean, scenario, runs, delivery, boosters, row_count):
    snapshot_bytes = archive.read(f"{scenario}/test_snapshots.parquet") if scenario != "clean" else clean
    snapshot_hash = hashlib.sha256(snapshot_bytes).hexdigest()
    candidate_file = pq.ParquetFile(pa.BufferReader(snapshot_bytes))
    reference = pq.ParquetFile(pa.BufferReader(clean))
    inputs = [candidate_file.iter_batches(batch_size=BATCH_SIZE),
              reference.iter_batches(batch_size=BATCH_SIZE, columns=PROTECTED)]
    hashes = {}
    for model in MODELS:
        run = runs[model, scenario]
        path = expected_score_file(delivery, model, scenario)
        require((delivery / run["score_file"]).resolve() == path.resolve(), f"{model} {scenario}: wrong score file")
        require(snapshot_hash == run["snapshot_sha256"], f"{model} {scenario}: snapshot digest differs")
        hashes[model] = file_sha256(path)
        require(hashes[model] == run["score_sha256"], f"{model} {scenario}: score digest differs")
        parquet = pq.ParquetFile(path)
        require(parquet.schema_arrow.names == KEYS + ["score"] and
                parquet.schema_arrow.field("score").type == pa.float64(), f"{model} {scenario}: wrong score schema")
        require(parquet.metadata.num_rows == row_count, f"{model} {scenario}: wrong number of candidates")
        inputs.append(parquet.iter_batches(batch_size=BATCH_SIZE))

    observed_rows = 0
    checked_predictions = 0
    for batch, clean_batch, *score_batches in zip(*inputs, strict=True):
        observed_rows += batch.num_rows
        require(all(batch[name].equals(clean_batch[name]) for name in PROTECTED),
                f"{scenario}: keys or protected inputs differ from clean candidates")
        positions = np.linspace(0, batch.num_rows - 1, num=min(17, batch.num_rows), dtype=np.int64)
        checked_predictions += len(positions)
        sample = batch.take(pa.array(positions)).to_pandas()
        for model, score_batch in zip(MODELS, score_batches, strict=True):
            require(all(score_batch[name].equals(batch[name]) for name in KEYS),
                    f"{model} {scenario}: submission keys do not equal the candidate keys")
            scores = score_batch["score"].to_numpy()
            require(np.isfinite(scores).all(), f"{model} {scenario}: score file contains non-finite values")
            np.testing.assert_allclose(scores[positions], independent_predictions(boosters[model], sample),
                                       rtol=0, atol=1e-9, err_msg=f"{model} {scenario}: independent scores differ")
    require(observed_rows == row_count, f"{scenario}: candidate stream did not match manifest count")
    print(f"{scenario}: {observed_rows:,} exact candidate keys and {checked_predictions:,} re-predictions per model", flush=True)
    return {"candidate_rows": observed_rows, "independent_predictions_per_model": checked_predictions,
            "snapshot_sha256": snapshot_hash, "score_sha256": hashes}


def keyed_runs(report):
    records = report["runs"]
    runs = {(item["model"], item["scenario"]): item for item in records}
    require(len(records) == len(runs) and set(runs) == {(model, scenario) for model in MODELS for scenario in SCENARIOS},
            "Run grid must contain each frozen model under each of the five A scenarios")
    return runs


def read_csv_by(path, keys):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    indexed = {tuple(row[key] for key in keys): row for row in rows}
    require(len(rows) == len(indexed), f"Duplicate result row in {path.name}")
    return indexed


def match_csv(row, expected):
    for name, value in expected.items():
        if value is None:
            if row[name] != "":
                return False
        elif isinstance(value, (int, float)):
            if not math.isclose(float(row[name]), value, abs_tol=1e-10, rel_tol=0):
                return False
        elif row[name] != value:
            return False
    return True


def verify_rankings(delivery, aggregate, score_runs, manifest):
    aggregate_runs = keyed_runs(aggregate)
    period = manifest["test_period"]
    start, end = (date.fromisoformat(period[key]) for key in ("start_inclusive", "end_exclusive"))
    weeks = [(start + timedelta(days=offset), min(start + timedelta(days=offset + 7), end))
             for offset in range(0, (end - start).days, 7)]
    late_orders = manifest["test"]["eligible_late_orders"]
    eligible_orders = manifest["test"]["eligible_orders"]
    rounds = manifest["test"]["region_rounds_with_candidates"]
    eta_population = aggregate["eta_population"]
    require(eta_population["candidate_snapshot_count"] == manifest["test"]["candidate_rows"] and
            eta_population["candidate_order_count"] == eligible_orders and
            eta_population["eta_snapshot_count"] + eta_population["excluded_snapshot_count"] == eta_population["candidate_snapshot_count"] and
            eta_population["eta_order_count"] + eta_population["excluded_order_count"] == eta_population["candidate_order_count"] and
            eta_population["cutoff_exclusive"].split()[0] == end.isoformat(), "ETA population does not reconcile with Test")
    key_names = ("model", "scenario", "K")
    comparison = read_csv_by(delivery / "B_test_comparison.csv", key_names)
    weekly_csv = read_csv_by(delivery / "B_test_weekly.csv", (*key_names, "start_inclusive"))
    outage_csv = read_csv_by(delivery / "B_test_outage.csv", key_names)
    ranking_rows = len(aggregate_runs) * len(BUDGETS)
    require(len(comparison) == ranking_rows and len(weekly_csv) == ranking_rows * len(weeks) and
            len(outage_csv) == len(BUDGETS) * len(MODELS) * 2, "Wrong Test output table sizes")

    def coverage(model, scenario, budget):
        return aggregate_runs[model, scenario]["results"][budget]["known_late_coverage"]

    for (model, scenario), run in aggregate_runs.items():
        score_run = score_runs[model, scenario]
        require(run["score_file"] == score_run["score_file"] and run["score_sha256"] == score_run["score_sha256"],
                f"{model} {scenario}: metrics point to a different submission")
        path = delivery / run["metrics_file"]
        official = read_json(path)
        require(official["protocol"] == manifest["protocol"] and official["evaluation_split"] == "test" and
                official["test_period"] == period and official["primary_budget"] == 10 and
                all(official[name] == run[name] for name in ("model", "scenario", "results", "eta_metrics", "outage_results")),
                f"{model} {scenario}: native replay metadata or metrics differ")
        require(set(official["results"]) == {str(k) for k in BUDGETS}, f"{model} {scenario}: wrong budgets")
        eta = run["eta_metrics"]
        require(eta["eta_snapshot_count"] == eta_population["eta_snapshot_count"] and
                eta["eta_order_count"] == eta_population["eta_order_count"] and
                0 <= eta["mae_minutes"] <= eta["rmse_minutes"], f"{model} {scenario}: invalid ETA metrics or population")
        for k in BUDGETS:
            budget = str(k)
            metrics = official["results"][budget]
            key = (model, scenario, budget)
            row = comparison[key]
            label = f"{model} {scenario} K={budget}"
            deltas = {
                "baseline_clean_minus_scenario_pp": coverage("B0", "clean", budget) - coverage("B0", scenario, budget),
                "model_clean_minus_scenario_pp": coverage(model, "clean", budget) - coverage(model, scenario, budget),
                "scenario_coverage_gain_vs_B0_pp": coverage(model, scenario, budget) - coverage("B0", scenario, budget),
                "clean_coverage_change_vs_B0_pp": coverage(model, "clean", budget) - coverage("B0", "clean", budget),
            }
            require(match_csv(row, {name: value for name, value in metrics.items() if name != "weekly"}) and
                    match_csv(row, eta) and match_csv(row, {name: 100 * value for name, value in deltas.items()}),
                    f"{label}: CSV and A metrics or calculated deltas differ")
            alerts, hits, unknown = (metrics[key] for key in ("alerts", "identified_late", "alerts_with_unknown_outcome"))
            require(unknown == 0 and 0 <= hits <= late_orders and 0 < alerts <= min(eligible_orders, rounds * k) and
                    0 <= metrics["rounds_using_all_slots"] * k <= alerts and
                    math.isclose(metrics["known_late_coverage"], hits / late_orders, abs_tol=1e-12) and
                    math.isclose(metrics["known_alert_precision"], hits / (alerts - unknown), abs_tol=1e-12),
                    f"{label}: ranking counts or rates do not reconcile")
            weekly = metrics["weekly"]
            require([(row["start_inclusive"], row["end_exclusive"]) for row in weekly] ==
                    [(lo.isoformat(), hi.isoformat()) for lo, hi in weeks], f"{label}: wrong weekly intervals")
            require(all(match_csv(weekly_csv[(*key, week["start_inclusive"])], week) for week in weekly),
                    f"{label}: weekly CSV and A metrics differ")
            for column, total in (("alerts", alerts), ("alerts_with_unknown_outcome", unknown), ("identified_late", hits),
                                  ("identified_late_from_these_orders", hits), ("known_late_first_eligible_this_week", late_orders)):
                require(sum(row[column] for row in weekly) == total, f"{label}: weekly {column} do not reconcile")
            outage = run["outage_results"].get(budget)
            if scenario in ("outage_only", "mixed"):
                require(outage is not None and match_csv(outage_csv[key], outage), f"{label}: outage CSV and replay differ")
                require(0 <= outage["outage_identified_late_during_outage"] <= outage["outage_cohort_identified_late"] <=
                        min(outage["outage_known_late_orders"], hits), f"{label}: inconsistent outage hit counts")
            else:
                require(outage is None, f"{label}: outage metrics exist for a non-outage scenario")
    return {"overall": len(comparison), "weekly": len(weekly_csv), "outage": len(outage_csv)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("a_test_zip", type=Path)
    parser.add_argument("--delivery", type=Path, default=HERE)
    args = parser.parse_args()
    delivery = args.delivery
    boosters, model_hashes = load_frozen_models()
    score_audit_path = delivery / "B_score_audit.json"
    score_runs = keyed_runs(read_json(score_audit_path))
    aggregate = read_json(delivery / "B_test_metrics.json")
    require(aggregate["a_archive_sha256"] == file_sha256(args.a_test_zip) and
            aggregate["score_audit_sha256"] == file_sha256(score_audit_path) and aggregate["score_seal_verified_before_outcomes"],
            "Test archive or score seal differs from the replay record")
    with ZipFile(args.a_test_zip) as archive:
        manifest = json.loads(archive.read("clean/test_manifest.json"))
        clean = archive.read("clean/test_snapshots.parquet")
        row_count = manifest["test"]["candidate_rows"]
        outcomes = {hashlib.sha256(archive.read(f"{scenario}/test_outcomes.parquet")).hexdigest()
                    for scenario in SCENARIOS}
        require(outcomes == {aggregate["test_outcomes_sha256"]}, "A outcomes differ across scenarios or from replay")
        scenarios = {scenario: verify_scenario(archive, clean, scenario, score_runs, delivery, boosters, row_count)
                     for scenario in SCENARIOS}
    require(aggregate["status"] == "complete" and aggregate["evaluation_split"] == "test" and
            aggregate["test_period"] == manifest["test_period"],
            "Aggregate results are outside A's Test split")
    ranking_rows = verify_rankings(delivery, aggregate, score_runs, manifest)
    report = {"evaluation_split": "test", "status": "passed", "test_period": manifest["test_period"],
              "frozen_model_sha256": model_hashes, "test_outcomes_sha256": next(iter(outcomes)),
              "verified_ranking_rows": ranking_rows, "scenario_checks": scenarios}
    (delivery / "B_test_qa.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Test QA passed: {ranking_rows}, 10 submissions; original model hashes rechecked.", flush=True)


if __name__ == "__main__":
    main()
