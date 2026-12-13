"""Replay the ten sealed Member B submissions with Member A's official Test code."""

import argparse
import hashlib
from io import BytesIO
import json
import logging
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from evaluation import KEYS, PROTOCOL, load_a_replay, read_eligible_exact_eta


TEST_START = pd.Timestamp("2022-09-25")
TEST_END = pd.Timestamp("2022-11-01")
TEST_PERIOD = {"start_inclusive": str(TEST_START.date()), "end_exclusive": str(TEST_END.date())}
SCENARIOS = ("clean", "noise_only", "missing_only", "outage_only", "mixed")
MODELS = ("B0", "B2")
BUDGETS = (5, 10, 20)
OUTAGE_SCENARIOS = ("outage_only", "mixed")
DEFAULT_RAW = HERE.parents[1] / "final project" / "0000 (1).parquet"


def hash_file(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def archive_hash(archive, name):
    with archive.open(name) as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def archive_json(archive, name):
    return json.loads(archive.read(name))


def archive_parquet(archive, name, columns=None):
    return pd.read_parquet(BytesIO(archive.read(name)), columns=columns)


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")


def verify_score_seal(output):
    audit_file = output / "B_score_audit.json"
    audit = json.loads(audit_file.read_text(encoding="utf-8"))
    if (audit["status"] != "scores_frozen" or audit["evaluation_split"] != "test" or
            audit["protocol"] != PROTOCOL or audit["test_period"] != TEST_PERIOD or
            audit["test_outcomes_read_during_scoring"] is not False or audit["model_fit_performed"] is not False):
        raise ValueError("Expected a frozen Test scoring audit with no fitting or outcome access")
    runs = audit["runs"]
    expected_runs = {(model, scenario) for model in MODELS for scenario in SCENARIOS}
    if len(runs) != len(expected_runs) or {(r["model"], r["scenario"]) for r in runs} != expected_runs:
        raise ValueError("Score audit does not seal all ten frozen model and scenario pairs")
    resolved_paths = set()
    submission_root = (output / "submissions").resolve(strict=True)
    for run in runs:
        path = (output / run["score_file"]).resolve(strict=True)
        if not path.is_relative_to(submission_root) or path in resolved_paths:
            raise ValueError(f"Score audit must reference ten unique submissions: {path}")
        if hash_file(path) != run["score_sha256"]:
            raise ValueError(f"Submission differs from sealed score audit: {path}")
        resolved_paths.add(path)
    return audit, hash_file(audit_file)


def verify_archive_source(archive, audit):
    if archive_hash(archive, "clean/test_manifest.json") != audit["input_manifest_sha256"]:
        raise ValueError("A's clean Test manifest differs from the sealed scoring source")
    for scenario in SCENARIOS:
        scored_hashes = {run["snapshot_sha256"] for run in audit["runs"] if run["scenario"] == scenario}
        if scored_hashes != {archive_hash(archive, f"{scenario}/test_snapshots.parquet")}:
            raise ValueError(f"A's Test candidate source differs from the sealed score audit: {scenario}")


def load_test_pool(archive):
    manifest = archive_json(archive, "clean/test_manifest.json")
    if manifest["protocol"] != PROTOCOL or manifest["test_period"] != TEST_PERIOD:
        raise ValueError("A's archive does not declare the official holdout interval and replay protocol")
    outcome_sha = archive_hash(archive, "clean/test_outcomes.parquet")
    outcome_hashes = {"clean": outcome_sha}
    for scenario in SCENARIOS[1:]:
        corruption = archive_json(archive, f"{scenario}/corruption_manifest.json")
        actual_hash = archive_hash(archive, f"{scenario}/test_outcomes.parquet")
        if actual_hash != outcome_sha or actual_hash != corruption["test_outcomes_sha256"]:
            raise ValueError(f"Outcomes differ from the clean view or A's manifest in {scenario}")
        outcome_hashes[scenario] = actual_hash

    candidates = archive_parquet(archive, "clean/test_snapshots.parquet", KEYS + ["remaining"])
    labels = archive_parquet(archive, "clean/test_outcomes.parquet")
    population = manifest["test"]
    if len(candidates) != population["candidate_rows"] or len(labels) != population["eligible_orders"]:
        raise ValueError("A's Test population differs from its manifest")
    if candidates[KEYS].isna().any().any() or candidates.duplicated(KEYS).any() or not labels.order_id.is_unique:
        raise ValueError("Missing or duplicate Test candidate or outcome key")
    if not candidates.snapshot.between(TEST_START.value // 10**9, TEST_END.value // 10**9, inclusive="left").all():
        raise ValueError("Test candidate outside the official holdout period")
    order_ids = pd.Index(pd.unique(candidates.order_id))
    if len(order_ids) != len(labels) or not order_ids.difference(labels.order_id).empty:
        raise ValueError("A's Test outcomes do not match the complete candidate order population")
    if (int(labels.late.fillna(False).sum()) != population["eligible_late_orders"] or
            int((~labels.label_known).sum()) != population["unknown_outcomes"]):
        raise ValueError("A's Test label population differs from the manifest")
    return candidates, labels, manifest, outcome_hashes


def read_scores(path, candidates):
    file = pq.ParquetFile(path)
    schema = file.schema_arrow
    if (schema.names != KEYS + ["score"] or any(schema.field(key).type != pa.int64() for key in KEYS) or
            schema.field("score").type != pa.float64() or file.metadata.num_rows != len(candidates)):
        raise ValueError(f"Invalid submission schema or Test row count: {path}")
    table = file.read().to_pandas()
    if not table[KEYS].equals(candidates[KEYS]):
        raise ValueError(f"Submission does not retain every official Test candidate key in order: {path}")
    score = table["score"].to_numpy()
    if not np.isfinite(score).all():
        raise ValueError(f"Non-finite score in {path}")
    return score


def eta_errors(prediction, actual, known):
    error = prediction[known] - actual[known]
    return {"eta_snapshot_count": len(error),
            "mae_minutes": float(np.abs(error).mean()) if len(error) else None,
            "rmse_minutes": float(np.sqrt(np.square(error).mean())) if len(error) else None}


def outage_mask(archive, scenario, candidates):
    flags = archive_parquet(archive, f"{scenario}/test_corruption_flags.parquet", KEYS + ["continuous_outage"])
    if not flags[KEYS].equals(candidates[KEYS]) or flags.continuous_outage.isna().any():
        raise ValueError(f"Outage audit flags do not align with A's Test keys in {scenario}")
    mask = flags.continuous_outage.to_numpy(dtype=bool)
    manifest = archive_json(archive, f"{scenario}/corruption_manifest.json")
    if int(mask.sum()) != manifest["splits"]["test"]["outage_rows"]:
        raise ValueError(f"Outage count does not match A's manifest in {scenario}")
    return mask


def replay_run(benchmark, context, labels, score, prediction, actual, known, mask):
    """Run A unchanged for official metrics and observe its alert rows for the outage audit."""
    if mask is None:
        return benchmark.evaluate(context, labels, score, start=TEST_START, end=TEST_END), {}

    late_orders = pd.unique(context.loc[mask & context.late.to_numpy(), "order_id"])
    touched_orders = context.loc[mask, "order_id"].nunique()
    # Only the existing selector changes the queue state. The observer records its exact output.
    select_alerts = benchmark.select_alerts
    outage = {}
    outage_eta = {f"outage_{k}": v for k, v in eta_errors(prediction, actual, known & mask).items()}

    def capture_alerts(candidates, values, budget):
        alerts, full_rounds = select_alerts(candidates, values, budget)
        during = alerts.loc[mask[alerts.index.to_numpy()]]
        hits = int(alerts.order_id.isin(late_orders).sum())
        during_stats = benchmark.stats(during, len(late_orders))
        outage[str(budget)] = {
            "outage_snapshot_count": int(mask.sum()),
            "outage_order_count": touched_orders,
            "outage_known_late_orders": len(late_orders),
            "outage_cohort_identified_late": hits,
            "outage_cohort_coverage": hits / len(late_orders) if len(late_orders) else None,
            **{f"outage_{metric}_during_outage": value for metric, value in during_stats.items()},
            **outage_eta,
        }
        return alerts, full_rounds

    try:
        benchmark.select_alerts = capture_alerts
        result = benchmark.evaluate(context, labels, score, start=TEST_START, end=TEST_END)
    finally:
        benchmark.select_alerts = select_alerts
    return result, outage


def export_tables(output, runs):
    results = {(run["model"], run["scenario"]): run["results"] for run in runs}
    comparison, weekly, outages = [], [], []

    def coverage(model, scenario, budget):
        return results[model, scenario][budget]["known_late_coverage"]

    for run in runs:
        model, scenario = run["model"], run["scenario"]
        for k in BUDGETS:
            budget = str(k)
            ranking = run["results"][budget]
            meta = {"model": model, "scenario": scenario, "K": k}
            comparison.append({
                **meta, **{key: value for key, value in ranking.items() if key != "weekly"},
                **run["eta_metrics"],
                "baseline_clean_minus_scenario_pp": 100 * (coverage("B0", "clean", budget) - coverage("B0", scenario, budget)),
                "model_clean_minus_scenario_pp": 100 * (coverage(model, "clean", budget) - coverage(model, scenario, budget)),
                "scenario_coverage_gain_vs_B0_pp": 100 * (coverage(model, scenario, budget) - coverage("B0", scenario, budget)),
                "clean_coverage_change_vs_B0_pp": 100 * (coverage(model, "clean", budget) - coverage("B0", "clean", budget)),
            })
            weekly.extend({**meta, **row} for row in ranking["weekly"])
            if run["outage_results"]:
                outages.append({**meta, **run["outage_results"][budget]})
    weeks = len(pd.date_range(TEST_START, TEST_END, freq="7D", inclusive="left"))
    if (len(comparison), len(weekly), len(outages)) != (30, 30 * weeks, 12):
        raise ValueError("Unexpected Test result table geometry")
    pd.DataFrame(comparison).to_csv(output / "B_test_comparison.csv", index=False)
    pd.DataFrame(weekly).to_csv(output / "B_test_weekly.csv", index=False)
    pd.DataFrame(outages).to_csv(output / "B_test_outage.csv", index=False)


def evaluate(a_zip, output, raw_data):
    output = output.resolve(strict=True)
    logs = output / "logs"
    logs.mkdir(exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.StreamHandler(), logging.FileHandler(logs / "02_test_evaluation.log", encoding="utf-8")])
    audit, audit_hash = verify_score_seal(output)
    logging.info("Verified all ten score hashes before reading any Test outcomes")

    archive_sha = hash_file(a_zip)
    with ZipFile(a_zip) as archive, TemporaryDirectory(prefix="ds4023_b_test_replay_") as temp:
        verify_archive_source(archive, audit)
        candidates, labels, manifest, outcome_hashes = load_test_pool(archive)
        logging.info("Loaded A's Test pool: %s candidates, %s orders, %s known late",
                     f"{len(candidates):,}", f"{len(labels):,}", f"{manifest['test']['eligible_late_orders']:,}")
        stage = Path(temp)
        for name in ("pickup_benchmark.py", "pickup_pilot.py"):
            (stage / name).write_bytes(archive.read(f"code/{name}"))
        replay_path = stage / "pickup_benchmark.py"
        replay_sha = hash_file(replay_path)
        benchmark = load_a_replay(replay_path)
        if benchmark.VALIDATION_END != TEST_START or benchmark.TEST_END != TEST_END:
            raise ValueError("A's shipped scoring code uses a different Test interval")
        context = benchmark.score_context(candidates, labels)
        if not context[KEYS].equals(candidates[KEYS]):
            raise ValueError("A's scoring context unexpectedly changed candidate key order")
        actual, known = read_eligible_exact_eta(candidates, raw_data, TEST_END)
        exact_orders = candidates.loc[known, "order_id"].nunique()
        eta_population = {
            "candidate_snapshot_count": len(candidates), "candidate_order_count": len(labels),
            "eta_snapshot_count": int(known.sum()), "eta_order_count": exact_orders,
            "excluded_snapshot_count": int((~known).sum()), "excluded_order_count": len(labels) - exact_orders,
            "cutoff_exclusive": str(TEST_END), "error_units": "minutes",
            "prediction_recovery": "score + remaining, with only floating-point roundoff",
        }
        masks = {name: outage_mask(archive, name, candidates) for name in OUTAGE_SCENARIOS}
        remaining = candidates.remaining.to_numpy()
        runs = []
        for entry in audit["runs"]:
            model, scenario = entry["model"], entry["scenario"]
            score = read_scores(output / entry["score_file"], candidates)
            prediction = score + remaining
            ranking, outage = replay_run(benchmark, context, labels, score, prediction, actual, known,
                                         masks.get(scenario))
            errors = {**eta_errors(prediction, actual, known), "eta_order_count": exact_orders}
            per_run = {"protocol": PROTOCOL, "score_column": "score", "primary_budget": 10,
                       "results": ranking, "evaluation_split": "test", "test_period": manifest["test_period"],
                       "model": model, "scenario": scenario, "eta_metrics": errors, "outage_results": outage}
            metrics_rel = f"metrics/{model}_test_{scenario}_metrics.json"
            write_json(output / metrics_rel, per_run)
            runs.append({"model": model, "scenario": scenario, "score_file": entry["score_file"],
                         "score_sha256": entry["score_sha256"], "metrics_file": metrics_rel,
                         "results": ranking, "eta_metrics": errors, "outage_results": outage})
            logging.info("%s %s A replay complete: K=10 coverage %.4f%%, %s hits, %s alerts, MAE %.3f min",
                         model, scenario, 100 * ranking["10"]["known_late_coverage"],
                         f"{ranking['10']['identified_late']:,}", f"{ranking['10']['alerts']:,}", errors["mae_minutes"])

    export_tables(output, runs)
    write_json(output / "B_test_metrics.json", {
        "status": "complete", "protocol": PROTOCOL, "evaluation_split": "test", "primary_budget": 10,
        "test_period": manifest["test_period"], "test_population": manifest["test"], "eta_population": eta_population,
        "a_archive_sha256": archive_sha, "a_replay_sha256": replay_sha,
        "test_outcomes_sha256": outcome_hashes["clean"], "outcome_hashes_by_scenario": outcome_hashes,
        "score_audit_sha256": audit_hash, "score_seal_verified_before_outcomes": True,
        "official_replay": "A's shipped benchmark.evaluate with Test bounds and original select_alerts",
        "outage_analysis": "For outage_only and mixed, inspect the official selected alert rows against aligned audit masks",
        "runs": runs,
    })
    logging.info("Completed all ten frozen submissions and exported ranking, weekly and outage tables")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("a_zip", type=Path, help="A's original DS4023_test_A.zip")
    parser.add_argument("--output", type=Path, default=HERE)
    parser.add_argument("--raw-data", type=Path, default=DEFAULT_RAW,
                        help="Shanghai source Parquet used only to measure exact Test ETA")
    args = parser.parse_args()
    try:
        evaluate(args.a_zip, args.output, args.raw_data)
    except Exception:
        logging.exception("Test evaluation failed")
        raise


if __name__ == "__main__":
    main()
