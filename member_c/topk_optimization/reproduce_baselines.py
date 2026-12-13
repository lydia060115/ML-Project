"""Rescore the original C models on the complete archived Mixed validation pool."""

import argparse
import logging
from pathlib import Path
import subprocess
import sys

import lightgbm as lgb
import numpy as np
import pandas as pd

from audit_support import KEYS, check_plan, environment, fingerprint, inventory, ordered_key_hash, read_json, write_json


MODELS = ("original", "enhanced")
METRICS = ("identified_late", "alerts", "known_late_coverage", "known_alert_precision",
           "median_lead_minutes", "alerts_with_unknown_outcome")


def model_score(candidates, name, paths, plan):
    record = read_json(paths[f"{name}_record"])
    features = plan["layout"]["features"]
    params = plan["training"]["common_params"]
    if record["features"] != features or record["model_params"] != params:
        raise ValueError(f"{name}: historical configuration differs from the frozen plan")
    path = paths[f"{name}_model"]
    artifact = fingerprint(path)
    if name == "enhanced" and (artifact["sha256"] != record["model_sha256"]
                               or fingerprint(paths["mixed_train"])["sha256"] != record["training_source_sha256"]):
        raise ValueError("Enhanced model or source differs from its training record")
    booster = lgb.Booster(model_file=str(path))
    categories = record["region_categories"]
    expected_params = {
        "objective": "binary", "num_iterations": params["n_estimators"],
        "learning_rate": params["learning_rate"], "num_leaves": params["num_leaves"],
        "min_data_in_leaf": params["min_child_samples"], "num_threads": params["n_jobs"],
        "seed": params["random_state"], "use_missing": True, "zero_as_missing": False,
    }
    stored_params = {key: booster.params.get(key) for key in expected_params}
    if (booster.feature_name() != features or booster.pandas_categorical != [categories]
            or booster.num_trees() != params["n_estimators"] or stored_params != expected_params):
        raise ValueError(f"{name}: model metadata differs from training record: {stored_params}")

    x = candidates[features].copy()
    x["region_id"] = x.region_id.astype(pd.CategoricalDtype(categories=categories))
    missing = {field: int(count) for field, count in x.isna().sum().items()}
    if np.isinf(x.to_numpy(dtype=float)).any() or any(
        count for field, count in missing.items() if field not in ("waiting", "courier_open_orders")
    ):
        raise ValueError(f"{name}: unknown region, infinite input or an unexpected missing field")
    values = np.asarray(booster.predict(x, num_threads=params["n_jobs"], validate_features=True), dtype=np.float64)
    if values.shape != (len(candidates),) or not (np.isfinite(values) & (values >= 0) & (values <= 1)).all():
        raise ValueError(f"{name}: invalid binary classification scores")
    return values, {"file": artifact, "feature_order": features, "region_categories": categories,
                    "stored_parameters": stored_params, "missing_values": missing, "trees": booster.num_trees()}


def compare_scores(new_path, archived_path, candidate_keys):
    new = pd.read_parquet(new_path)
    old = pd.read_parquet(archived_path)
    for frame in (new, old):
        if list(frame.columns) != KEYS + ["score"] or len(frame) != len(candidate_keys):
            raise ValueError("Prediction file has an incorrect schema or candidate count")
        if frame[KEYS].isna().any().any() or frame.duplicated(KEYS).any() or not np.isfinite(frame.score).all():
            raise ValueError("Prediction file has invalid keys or scores")
    if not new[KEYS].equals(candidate_keys):
        raise ValueError("New predictions did not preserve the candidate keys and order")
    order_equal = old[KEYS].equals(candidate_keys)
    if not order_equal:
        old = candidate_keys.merge(old, how="left", on=KEYS, validate="one_to_one", sort=False)
        if old.score.isna().any():
            raise ValueError("Archived predictions cover a different candidate pool")

    new_values = new.score.to_numpy(dtype=np.float64)
    old_values = old.score.to_numpy(dtype=np.float64)
    difference = new_values != old_values
    rank_rows_changed = 0
    if difference.any():
        keys = [candidate_keys[key].to_numpy() for key in KEYS]
        ranks_new = np.lexsort((keys[2], -new_values, keys[0], keys[1]))
        ranks_old = np.lexsort((keys[2], -old_values, keys[0], keys[1]))
        rank_rows_changed = int(np.count_nonzero(ranks_new != ranks_old))
    comparison = {
        "archived_key_order_equal": order_equal,
        "complete_unique_finite_keys": True,
        "score_rows_changed": int(difference.sum()),
        "float64_bit_patterns_changed": int(np.count_nonzero(new_values.view("uint64") != old_values.view("uint64"))),
        "max_absolute_error": float(np.max(np.abs(new_values - old_values))),
        "round_rank_positions_changed": rank_rows_changed,
        "parquet_bytes_equal": fingerprint(new_path)["sha256"] == fingerprint(archived_path)["sha256"],
    }
    return new_values, old_values, comparison


def compare_alerts(grader, ctx, new, older, budget, known_late, early_minutes):
    picked, _ = grader.select_alerts(ctx, new, budget)
    if np.array_equal(new, older):
        old_picked = picked
    else:
        old_picked, _ = grader.select_alerts(ctx, older, budget)
    picked_keys = pd.MultiIndex.from_frame(picked[KEYS])
    older_keys = pd.MultiIndex.from_frame(old_picked[KEYS])
    early_count = int((picked.late & picked.remaining.ge(early_minutes)).sum())
    old_early_count = int((old_picked.late & old_picked.remaining.ge(early_minutes)).sum())
    return {
        "ordered_alert_keys_equal": picked_keys.equals(older_keys),
        "new_alert_events": len(picked_keys.difference(older_keys)),
        "lost_alert_events": len(older_keys.difference(picked_keys)),
        "picked_alert_count": len(picked),
        "picked_hit_count": int(picked.late.sum()),
        "early_hit_count": early_count,
        "early_coverage_60min": early_count / known_late,
        "archive_early_hit_count_reconstructed": old_early_count,
        "archive_early_coverage_60min_reconstructed": old_early_count / known_late,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New directory for the score files and replay report")
    args = parser.parse_args()
    plan, plan_hash = check_plan()
    env = environment(plan, "model")
    paths = inventory(plan_hash, "a_grader", "a_helper", "mixed_validation", "clean_validation",
                      "clean_metadata", "mixed_outcomes", "clean_outcomes", "mixed_train",
                      *(f"{name}_{kind}" for name in MODELS for kind in ("model", "record", "scores", "metrics")))
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    write_json(output / "environment.json", env)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.StreamHandler(),
                                  logging.FileHandler(output / "baseline.log", mode="x", encoding="utf-8")])
    log = logging.getLogger(__name__)
    log.info("Phase 1 Mixed validation. Plan SHA-256 %s", plan_hash)
    if fingerprint(paths["mixed_outcomes"])["sha256"] != fingerprint(paths["clean_outcomes"])["sha256"]:
        raise ValueError("Mixed and Clean outcome files are not byte-identical")
    metadata = read_json(paths["clean_metadata"])
    candidates = pd.read_parquet(paths["mixed_validation"])
    candidate_keys = candidates[KEYS]
    clean_keys = pd.read_parquet(paths["clean_validation"], columns=KEYS)
    if (len(candidates) != metadata["validation"]["candidate_rows"] or not candidate_keys.equals(clean_keys)
            or candidate_keys.isna().any().any() or candidate_keys.duplicated().any()):
        raise ValueError("Frozen Mixed candidate keys or counts differ from A's Clean pool")
    key_hash = ordered_key_hash(candidate_keys)
    log.info("Validated %s candidate keys", f"{len(candidates):,}")
    results, scores = {}, {}
    for name in MODELS:
        values, model_info = model_score(candidates, name, paths, plan)
        new_path = output / f"{name}_mixed_scores.parquet"
        candidate_keys.assign(score=values).to_parquet(new_path, index=False)
        new, older, comparison = compare_scores(new_path, paths[f"{name}_scores"], candidate_keys)
        scores[name] = (new, older, new_path)
        results[name] = {
            "model": model_info, "regenerated_scores": fingerprint(new_path),
            "archived_scores": fingerprint(paths[f"{name}_scores"]), "score_comparison": comparison,
        }
        log.info("%s scores generated and compared: %s", name, comparison)

    # Outcome data enters only the grader and the first-alert audit.
    sys.path.insert(0, str(paths["a_grader"].parent))
    import pickup_benchmark as grader

    if Path(grader.__file__).resolve() != paths["a_grader"].resolve():
        raise ValueError("Loaded a different grader than the frozen official version")
    labels = pd.read_parquet(paths["mixed_outcomes"])
    if labels.order_id.isna().any() or not labels.order_id.is_unique:
        raise ValueError("Expected one outcome per candidate order")
    if not pd.Index(candidate_keys.order_id.unique()).sort_values().equals(pd.Index(labels.order_id).sort_values()):
        raise ValueError("Candidate and outcome order populations differ")
    known_late = int((labels.label_known & labels.late.fillna(False)).sum())
    if known_late != metadata["validation"]["eligible_late_orders"]:
        raise ValueError("Known-late denominator differs from A's validation manifest")
    ctx = grader.score_context(candidates, labels)
    if not ctx[KEYS].equals(candidate_keys):
        raise ValueError("A's context changed the candidate order")
    early_minutes = plan["selection"]["constraints"]["early_lead_minutes_inclusive"]
    all_match = True
    for name, (new, older, new_path) in scores.items():
        metric_path = output / f"{name}_a_metrics.json"
        command = [sys.executable, "-X", "utf8", "-B", str(paths["a_grader"]), "score",
                   str(paths["mixed_validation"].parent), str(new_path), str(metric_path), "--split", "validation"]
        log.info("Invoking unmodified A Grader for %s: %s", name, subprocess.list2cmdline(command))
        completed = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", check=False)
        if completed.stdout.strip():
            log.info("A Grader: %s", completed.stdout.strip())
        if completed.stderr.strip():
            log.warning("A Grader stderr: %s", completed.stderr.strip())
        completed.check_returncode()
        official = read_json(metric_path)
        archived = read_json(paths[f"{name}_metrics"])
        by_budget = {}
        for budget in sorted(grader.BUDGETS):
            replay = official["results"][str(budget)]
            reference = archived["results"][str(budget)]
            audit = compare_alerts(grader, ctx, new, older, budget, known_late, early_minutes)
            changes = {key: {"archived": reference[key], "reproduced": replay[key]}
                       for key in METRICS if replay[key] != reference[key]}
            if audit["picked_alert_count"] != replay["alerts"] or audit["picked_hit_count"] != replay["identified_late"]:
                raise ValueError(f"{name} K={budget}: selected events disagree with official aggregate counts")
            by_budget[str(budget)] = {
                **{key: replay[key] for key in METRICS},
                "archive_metric_differences": changes,
                **audit,
            }
            all_match &= (not changes and audit["ordered_alert_keys_equal"])
            log.info("%s K=%d: %s", name, budget, by_budget[str(budget)])
        results[name].update({"a_metrics_file": fingerprint(metric_path),
                              "archived_metrics_file": fingerprint(paths[f"{name}_metrics"]),
                              "complete_grader_json_matches_archive": official == archived,
                              "budgets": by_budget})
    write_json(output / "reproduction.json", {
        "passed": bool(all_match), "experiment_plan_sha256": plan_hash,
        "protocol": plan["protocol"], "split": plan["windows"][1],
        "candidate_rows": len(candidates), "candidate_orders": len(labels), "known_late_orders": known_late,
        "unknown_outcomes": int((~labels.label_known).sum()), "ordered_key_sha256": key_hash,
        "clean_and_mixed_outcomes_identical": True, "outcome_sha256": fingerprint(paths["mixed_outcomes"])["sha256"],
        "environment": env, "grader": fingerprint(paths["a_grader"]), "grader_helper": fingerprint(paths["a_helper"]),
        "models": results,
    })
    log.info("Baseline reproduction %s", "PASS" if all_match else "FAIL")
    return 0 if all_match else 1


if __name__ == "__main__":
    raise SystemExit(main())
