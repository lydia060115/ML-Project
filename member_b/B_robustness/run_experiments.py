"""Run validation-only baseline replay, equal-budget training, and controlled ablations."""

import argparse
import gc
import hashlib
import json
import logging
from pathlib import Path
import platform
import shutil
import time

import lightgbm as lgb
import numpy as np
import pandas as pd
import pyarrow
import pyarrow.parquet as pq
import sklearn

from evaluation import ValidationEvaluator
from models import (FEATURES, HERE, INDICATORS, INPUT_COLUMNS, KEYS, MUTABLE_FEATURES,
                    ORIGINAL_MODEL, ORIGINAL_RESULTS, PARAMETERS, RAW_DATA, TARGET,
                    align_to_clean, check_snapshots, fit_model, load_model, predict_eta,
                    write_scores)


CLEAN = HERE / "inputs" / "clean"
CORRUPTED = HERE / "inputs" / "corrupted"
K_VALUES = (5, 10, 20)
RATIOS = {"B2_c25": .25, "B2_c50": .50, "B2_c75": .75}
MIX_SEED = 42
CLEAN_LIMIT_PP = 1.0
SMOKE_PERIODS = {"train": ("2022-07-01", "2022-07-03"), "validation": ("2022-08-20", "2022-08-22")}
EXPERIMENT_PLAN = {
    "candidate_models": {"B0": "Existing clean-trained model, loaded only",
                         "B1": "100% corrupted training view",
                         **RATIOS, "B3": "Selected B2 mix plus three missing indicators"},
    "B2_ratios_are_corrupted_fractions": True,
    "B2_assignment": "Use exact-size nested prefixes of one seeded permutation of aligned candidate keys in original A row order",
    "B2_seed": MIX_SEED,
    "fit_parameters": PARAMETERS,
    "primary_ranking_budget": 10,
    "clean_K10_coverage_max_loss_pp": CLEAN_LIMIT_PP,
    "selection_data": "One finite comparison on the existing Validation split; no scenario scores used for tuning",
    "B2_choice": "Among the three predeclared ratios, maximize the selection tuple under the clean loss limit. If none pass, first maximize clean K10 coverage.",
    "deployment_choice": "Compare B0, B1, the chosen B2, and B3 under the clean loss limit",
    "selection_tuple_descending": ["corrupted K10 coverage", "corrupted K5 coverage",
                                    "corrupted K10 known precision", "corrupted K10 median lead",
                                    "lower corrupted MAE", "lower corrupted RMSE",
                                    "fewer corrupted K10 alerts", "clean K10 coverage"],
    "exact_ties": "Fixed candidate order B0, B1, B2, B3 and 25%, 50%, 75% within B2",
    "formal_test_scored": False,
}


def dump_json(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def smoke_filter(name, smoke):
    if not smoke:
        return None
    lo, hi = (pd.Timestamp(date).value // 1_000_000_000 for date in SMOKE_PERIODS[name])
    return [("snapshot", ">=", lo), ("snapshot", "<", hi)]


def read_validation(smoke):
    name = "validation"
    filters = smoke_filter(name, smoke)
    columns = INPUT_COLUMNS
    clean = pd.read_parquet(CLEAN / f"{name}_snapshots.parquet", columns=columns, filters=filters)
    corrupted = pd.read_parquet(CORRUPTED / f"{name}_snapshots.parquet", columns=columns, filters=filters)
    check_snapshots(clean)
    check_snapshots(corrupted, allow_missing=True)
    corrupted = align_to_clean(clean, corrupted)
    for field in set(columns).difference(MUTABLE_FEATURES):
        if not clean[field].equals(corrupted[field]):
            raise ValueError(f"Protected field differs in {name}: {field}")
    logging.info("Checked %s inputs (%s rows per view)", name, f"{len(clean):,}")
    return {"clean": clean, "corrupted": corrupted}


def load_training(smoke, *, indicators=False):
    """Read audited, key-aligned Parquet columns into one float64 column-major matrix."""
    clean_file = CLEAN / "train_snapshots.parquet"
    corrupt_file = CORRUPTED / "train_snapshots.parquet"
    audit = json.loads((HERE / "B_robustness_audit.json").read_text(encoding="utf-8"))
    training_audit = audit["splits"]["train"]
    if (audit["status"] != "passed" or not training_audit["exact_ordered_key_match"] or
            sha256(clean_file) != training_audit["source_sha256"] or
            sha256(corrupt_file) != training_audit["output_sha256"]):
        raise ValueError("Run data_audit.py to verify unchanged and key-aligned training inputs")
    filters = smoke_filter("train", smoke)

    def read_column(path, name):
        return pq.read_table(path, columns=[name], filters=filters)[name].to_numpy()

    regions = read_column(clean_file, "region_id")
    categories = pd.unique(regions)
    names = FEATURES + INDICATORS if indicators else FEATURES
    matrix = np.empty((len(regions), len(names)), dtype=np.float64, order="F")
    original, corrupted = {}, {}
    for col, field in enumerate(FEATURES):
        if field == "region_id":
            matrix[:, col] = pd.Categorical(regions, categories=categories).codes
        else:
            values = read_column(clean_file, field)
            matrix[:, col] = values
            if field in MUTABLE_FEATURES:
                original[field] = values
                corrupted[field] = read_column(corrupt_file, field)
    target = read_column(clean_file, TARGET)
    if (len(regions) != training_audit["rows"] and not smoke) or not np.isfinite(target).all() or (target <= 0).any():
        raise ValueError("Unexpected training size or invalid positive training ETA target")
    logging.info("Loaded audited aligned training views (%s candidates, %s matrix columns)", f"{len(target):,}", len(names))
    return matrix, target, categories, original, corrupted


def load_replay(smoke, raw_data):
    validation = read_validation(smoke)
    clean = validation["clean"]
    outcomes = pd.read_parquet(CLEAN / "validation_outcomes.parquet")
    flags = pd.read_parquet(CORRUPTED / "validation_corruption_flags.parquet", columns=KEYS + ["continuous_outage"],
                            filters=smoke_filter("validation", smoke))
    if smoke:
        outcomes = outcomes.loc[outcomes.order_id.isin(clean.order_id)]
    flags = align_to_clean(clean, flags)
    outage = flags.continuous_outage.to_numpy(dtype=bool)
    evaluator = ValidationEvaluator(CLEAN / "pickup_benchmark.py", clean, outcomes, raw_data)
    return validation, evaluator, outage


def verify_baseline(frame, eta, result, output):
    published = json.loads((ORIGINAL_RESULTS / "B_metrics.json").read_text(encoding="utf-8"))["results"]
    if result["ranking"] != published:
        raise ValueError("Original clean baseline replay differs from the saved A ranking metrics")
    previous = pd.read_parquet(ORIGINAL_RESULTS / "B_scores.parquet")
    previous = align_to_clean(frame, previous)
    score = eta - frame.remaining.to_numpy()
    error = np.abs(score - previous.score.to_numpy())
    if not np.isfinite(error).all() or float(error.max()) > 1e-9:
        raise ValueError("Original model scores differ from the saved B scores")
    verification = {"candidate_scores_compared": len(score), "bit_exact_scores": bool((error == 0).all()),
                    "max_score_absolute_difference": float(error.max()), "allowed_absolute_tolerance": 1e-9,
                    "all_group_ranking_and_weekly_metrics_exact": True,
                    "original_model_sha256": sha256(ORIGINAL_MODEL),
                    "original_scores_sha256": sha256(ORIGINAL_RESULTS / "B_scores.parquet")}
    dump_json(output, verification)
    logging.info("Verified saved B0 scores and all published A replay metrics: %s", verification)


def evaluate_model(name, booster, validation, evaluator, outage):
    results, predictions = {}, {}
    for environment, frame in validation.items():
        started = time.perf_counter()
        predictions[environment] = predict_eta(booster, frame, validate=False)
        result = evaluator.evaluate(predictions[environment], outage_mask=outage)
        results[environment] = result
        ranking = result["ranking"]
        logging.info("%s %-9s coverages K5/K10/K20: %s in %.1fs", name, environment,
                     "/".join(f"{ranking[str(k)]['known_late_coverage']:.4%}" for k in K_VALUES),
                     time.perf_counter() - started)
    return results, predictions


def choose(names, reports, *, fallback_to_clean=False):
    baseline = reports["B0"]["clean"]["ranking"]["10"]["known_late_coverage"]

    def clean_coverage(name):
        return reports[name]["clean"]["ranking"]["10"]["known_late_coverage"]

    def order(name):
        result = reports[name]["corrupted"]
        k10 = result["ranking"]["10"]
        lead = k10["median_lead_minutes"]
        return (k10["known_late_coverage"], result["ranking"]["5"]["known_late_coverage"],
                k10["known_alert_precision"], lead if lead is not None else -np.inf,
                -result["eta"]["mae_minutes"], -result["eta"]["rmse_minutes"], -k10["alerts"],
                clean_coverage(name))

    allowed = [name for name in names if (baseline - clean_coverage(name)) * 100 <= CLEAN_LIMIT_PP]
    if not allowed and fallback_to_clean:
        return max(names, key=lambda name: (clean_coverage(name), *order(name)))
    return max(allowed, key=order)


def train_candidate(name, fraction, mask, train, models_dir, *, indicators=False):
    started = time.perf_counter()
    matrix, target, categories, original, corrupted = train
    logging.info("Fitting %s (%s rows, %s corrupted-view rows, indicators=%s)", name,
                 f"{len(mask):,}", f"{mask.sum():,}", indicators)
    for field in MUTABLE_FEATURES:
        values = matrix[:, FEATURES.index(field)]
        np.copyto(values, original[field])
        np.copyto(values, corrupted[field], where=mask)
    if indicators:
        waiting = np.isnan(matrix[:, FEATURES.index("waiting")])
        workload = np.isnan(matrix[:, FEATURES.index("courier_open_orders")])
        matrix[:, len(FEATURES)] = waiting
        matrix[:, len(FEATURES) + 1] = workload
        matrix[:, len(FEATURES) + 2] = waiting & workload
    booster = fit_model(matrix, target, categories, indicators=indicators)
    if booster.current_iteration() != PARAMETERS["n_estimators"]:
        raise ValueError(f"{name} did not reach the common tree budget")
    path = models_dir / f"{name}.txt"
    path.write_text(booster.model_to_string(), encoding="utf-8")
    fit_record = {"fit_seconds": time.perf_counter() - started, "training_rows": len(mask),
                  "corrupted_view_rows": int(mask.sum()), "corrupted_view_target_fraction": fraction,
                  "feature_order": booster.feature_name(), "model_sha256": sha256(path)}
    logging.info("%s fit and saved in %.1fs", name, fit_record["fit_seconds"])
    return load_model(path), fit_record


def deltas(reports, name, k):
    def coverage(model, environment):
        return reports[model][environment]["ranking"][str(k)]["known_late_coverage"]

    b0_clean, b0_corrupt = coverage("B0", "clean"), coverage("B0", "corrupted")
    clean, corrupt = coverage(name, "clean"), coverage(name, "corrupted")
    return {"baseline_clean_minus_corrupted_pp": 100 * (b0_clean - b0_corrupt),
            "model_clean_minus_corrupted_pp": 100 * (clean - corrupt),
            "corrupted_coverage_gain_vs_B0_pp": 100 * (corrupt - b0_corrupt),
            "clean_coverage_change_vs_B0_pp": 100 * (clean - b0_clean)}


def export_metrics(reports, b2):
    rows, weekly, outage, contrasts = [], [], [], []
    alias = {b2: "B2"}
    for name, environments in reports.items():
        for environment, result in environments.items():
            for k in K_VALUES:
                row = {"model": alias.get(name, name), "variant": name, "environment": environment, "K": k}
                ranking = result["ranking"][str(k)]
                rows.append({**row, **{a: b for a, b in ranking.items() if a != "weekly"},
                             **result["eta"], **deltas(reports, name, k)})
                weekly.extend({**row, **week} for week in ranking["weekly"])
                outage.append({**row, **result["outage"][str(k)]})
    comparison = pd.DataFrame(rows)
    comparison.to_csv(HERE / "B_robustness_comparison.csv", index=False)
    pd.DataFrame(weekly).to_csv(HERE / "B_robustness_weekly.csv", index=False)
    pd.DataFrame(outage).to_csv(HERE / "B_robustness_outage.csv", index=False)
    comparisons = [("corruption_aware_training", "B0", "B1"),
                   ("mixed_vs_corrupted_training", "B1", "B2"),
                   ("mixed_vs_clean_training", "B0", "B2"),
                   ("missing_indicators", "B2", "B3")]
    metrics = ["known_late_coverage", "known_alert_precision", "identified_late", "alerts", "median_lead_minutes",
               "mae_minutes", "rmse_minutes"]
    for component, control, treatment in comparisons:
        for environment in ("clean", "corrupted"):
            for k in K_VALUES:
                block = comparison.loc[(comparison.environment == environment) & (comparison.K == k)].set_index("model")
                row = {"component": component, "control": control, "treatment": treatment,
                       "environment": environment, "K": k}
                for metric in metrics:
                    left, right = block.loc[[control, treatment], metric]
                    row[f"control_{metric}"] = left
                    row[f"treatment_{metric}"] = right
                    unit = "_pp" if metric in ("known_late_coverage", "known_alert_precision") else ""
                    row[f"delta_{metric}{unit}"] = (right - left) * (100 if unit else 1)
                contrasts.append(row)
    pd.DataFrame(contrasts).to_csv(HERE / "B_robustness_ablation.csv", index=False)


def run(smoke, raw_data):
    logs = HERE / "logs"
    logs.mkdir(exist_ok=True)
    output = logs / "smoke" if smoke else HERE
    output.mkdir(exist_ok=True)
    models_dir = output / "models"
    models_dir.mkdir(exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.StreamHandler(), logging.FileHandler(logs / ("smoke.log" if smoke else "main.log"), encoding="utf-8")])
    dump_json(output / "experiment_plan.json", EXPERIMENT_PLAN)
    validation, evaluator, outage = load_replay(smoke, raw_data)
    record = {"smoke": smoke, "formal_test_scored": False,
              "versions": {"python": platform.python_version(), "lightgbm": lgb.__version__, "pandas": pd.__version__,
                           "numpy": np.__version__, "pyarrow": pyarrow.__version__, "scikit-learn": sklearn.__version__},
              "validation_rows": len(validation["clean"]), "eta_population": evaluator.eta_population,
              "fit": {}}
    dump_json(output / "training_record.json", record)

    logging.info("Phase 1: replay the unchanged B0 LightGBM model")
    b0 = load_model(ORIGINAL_MODEL)
    baseline, predictions = evaluate_model("B0", b0, validation, evaluator, outage)
    dump_json(output / "B0_validation.json", baseline)
    if not smoke:
        verify_baseline(validation["clean"], predictions["clean"], baseline["clean"], output / "B0_verification.json")
    del predictions, b0, validation, evaluator, outage
    gc.collect()
    reports = {"B0": baseline}

    logging.info("Phases 2 and 3: train same-budget feature corruption controls and run A replay")
    train = load_training(smoke)
    n = len(train[1])
    record["training_rows"] = n
    permutation = np.random.default_rng(MIX_SEED).permutation(n)
    ratios = {"B2_c50": .5} if smoke else RATIOS
    for name, fraction in {"B1": 1.0, **ratios}.items():
        mask = np.zeros(n, dtype=bool)
        mask[permutation[:round(n * fraction)]] = True
        booster, attempt = train_candidate(name, fraction, mask, train, models_dir)
        record["fit"][name] = attempt
        dump_json(output / "training_record.json", record)
    del train, booster
    gc.collect()
    validation, evaluator, outage = load_replay(smoke, raw_data)
    for name in ["B1", *ratios]:
        booster = load_model(models_dir / f"{name}.txt")
        reports[name], predictions = evaluate_model(name, booster, validation, evaluator, outage)
        del predictions
        dump_json(output / "validation_metrics.json", reports)
    b2 = choose(list(ratios), reports, fallback_to_clean=True)
    mask = np.zeros(n, dtype=bool)
    mask[permutation[:round(n * ratios[b2])]] = True
    del validation, evaluator, outage
    gc.collect()
    train = load_training(smoke, indicators=True)
    booster, attempt = train_candidate("B3", ratios[b2], mask, train, models_dir, indicators=True)
    del train, permutation, mask
    gc.collect()
    validation, evaluator, outage = load_replay(smoke, raw_data)
    record["fit"]["B3"] = attempt
    reports["B3"], predictions = evaluate_model("B3", booster, validation, evaluator, outage)
    del predictions
    shutil.copyfile(models_dir / f"{b2}.txt", models_dir / "B2.txt")
    chosen = choose(["B0", "B1", b2, "B3"], reports)
    label = "B2" if chosen == b2 else chosen
    logging.info("Selection: B2=%s. Deployment candidate %s (%s)", b2, label, chosen)
    record.update(selected_model=label, selected_variant=chosen, B2_variant=b2, status="passed")
    dump_json(output / "validation_metrics.json", reports)
    dump_json(output / "training_record.json", record)
    if smoke:
        logging.info("Smoke test passed")
        return

    winner_path = output / "B_robust_model.txt"
    shutil.copyfile(ORIGINAL_MODEL if chosen == "B0" else models_dir / f"{chosen}.txt", winner_path)
    winner = load_model(winner_path)
    for environment, frame in validation.items():
        write_scores(frame, predict_eta(winner, frame, validate=False), output / f"B_robust_scores_{environment}.parquet")
    dump_json(output / "model_config.json", {
        "selected_model": label, "selected_variant": chosen, "selected_B2_variant": b2,
        "model_file": winner_path.name, "model_sha256": sha256(winner_path),
        "feature_order": winner.feature_name(), "region_categories": winner.pandas_categorical[0],
        "base_features": FEATURES, "candidate_key": KEYS,
        "allowed_nan_features": MUTABLE_FEATURES, "unknown_region_policy": "Reject outside the frozen region categories",
        "missing_strategy": "Native LightGBM NaN handling", "missing_indicators": INDICATORS if chosen == "B3" else [],
        "target": TARGET, "prediction_unit": "minutes", "score_formula": "predicted_pickup_eta - remaining",
        "fit_parameters": PARAMETERS, "corrupted_training_fraction": 0.0 if chosen == "B0" else record["fit"][chosen]["corrupted_view_target_fraction"],
        "formal_test_scored": False,
    })
    export_metrics(reports, b2)
    logging.info("Saved frozen scores, full comparisons, weekly results, and controlled ablations")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--smoke", action="store_true", help="Use a two-day slice per development split")
    parser.add_argument("--raw-data", default=RAW_DATA, type=Path)
    args = parser.parse_args()
    try:
        run(args.smoke, args.raw_data)
    except Exception:
        logging.exception("Experiment failed")
        raise


if __name__ == "__main__":
    main()
