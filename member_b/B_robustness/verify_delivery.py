"""Check that the validation deliverables are complete and mutually consistent."""

import argparse
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pandas as pd
from PIL import Image
import pyarrow as pa
import pyarrow.parquet as pq

from models import HERE, INPUT_COLUMNS, KEYS, ORIGINAL_RESULTS, load_model, predict_eta


BUDGETS = [5, 10, 20]
VIEWS = ["clean", "corrupted"]
CORE_MODELS = ["B0", "B1", "B2", "B3"]
VARIANTS = ["B0", "B1", "B2_c25", "B2_c50", "B2_c75", "B3"]
WEEKS = ["2022-08-20", "2022-08-27", "2022-09-03", "2022-09-10", "2022-09-17", "2022-09-24"]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def load_json(name):
    return json.loads((HERE / name).read_text(encoding="utf-8"))


def digest(handle):
    return hashlib.file_digest(handle, "sha256").hexdigest()


def verify_table_grid(table, mapping):
    expected = pd.MultiIndex.from_product(mapping.values(), names=list(mapping))
    actual = table.set_index(list(mapping)).index
    require(actual.is_unique and expected.difference(actual).empty and actual.difference(expected).empty,
            f"Table has an incomplete or duplicate grid for {list(mapping)}")


def verify_ranking(table, known_late):
    np.testing.assert_allclose(table.known_late_coverage, table.identified_late / known_late, atol=1e-12, rtol=0)
    np.testing.assert_allclose(table.known_alert_precision,
                               table.identified_late / (table.alerts - table.alerts_with_unknown_outcome),
                               atol=1e-12, rtol=0)
    require(table.eta_snapshot_count.nunique() == 1 and table.eta_order_count.nunique() == 1,
            "Models use different populations for ETA error")
    eta = table[["mae_minutes", "rmse_minutes"]].to_numpy()
    require(np.isfinite(eta).all() and (eta[:, 0] >= 0).all() and (eta[:, 1] >= eta[:, 0]).all(),
            "Invalid ETA error")


def verify_main_tables(audit, record):
    table = pd.read_csv(HERE / "B_robustness_comparison.csv")
    core = {"variant": VARIANTS, "environment": VIEWS, "K": BUDGETS}
    verify_table_grid(table, core)
    known_late = audit["validation_outcomes"]["known_late_orders"]
    verify_ranking(table, known_late)
    weekly = pd.read_csv(HERE / "B_robustness_weekly.csv")
    verify_table_grid(weekly, {**core, "start_inclusive": WEEKS})
    summaries = weekly.groupby(list(core)).sum(numeric_only=True).reindex(table.set_index(list(core)).index)
    for name in ["alerts", "identified_late", "alerts_with_unknown_outcome"]:
        np.testing.assert_array_equal(summaries[name], table[name])
    np.testing.assert_array_equal(summaries.identified_late_from_these_orders, table.identified_late)
    np.testing.assert_array_equal(summaries.known_late_first_eligible_this_week, known_late)
    verify_table_grid(pd.read_csv(HERE / "B_robustness_outage.csv"), core)

    coverage = table.pivot(index=["variant", "K"], columns="environment", values="known_late_coverage")
    metrics = table.set_index(["variant", "K"])
    b0 = coverage.loc["B0"].reindex(metrics.index.get_level_values("K"))
    paired = coverage.loc[metrics.index]
    deltas = {
        "baseline_clean_minus_corrupted_pp": b0.clean.to_numpy() - b0.corrupted.to_numpy(),
        "model_clean_minus_corrupted_pp": paired.clean - paired.corrupted,
        "corrupted_coverage_gain_vs_B0_pp": paired.corrupted - b0.corrupted.to_numpy(),
        "clean_coverage_change_vs_B0_pp": paired.clean - b0.clean.to_numpy(),
    }
    for name, delta in deltas.items():
        np.testing.assert_allclose(metrics[name], delta * 100, atol=1e-12, rtol=0)

    saved = json.loads((ORIGINAL_RESULTS / "B_metrics.json").read_text(encoding="utf-8"))["results"]
    baseline = table.loc[table.variant.eq("B0") & table.environment.eq("clean")].set_index("K")
    checks = load_json("B0_verification.json")
    require(checks["all_group_ranking_and_weekly_metrics_exact"] and
            checks["candidate_scores_compared"] == audit["splits"]["validation"]["rows"],
            "Original model verification is incomplete")
    for k in BUDGETS:
        saved_row = {metric: value for metric, value in saved[str(k)].items() if metric != "weekly"}
        np.testing.assert_allclose(baseline.loc[k, list(saved_row)].astype(float), list(saved_row.values()),
                                   atol=1e-12, rtol=0)
    require(record["training_rows"] == audit["splits"]["train"]["rows"] and
            record["validation_rows"] == audit["splits"]["validation"]["rows"], "Run population differs from audit")
    require(all(fit["training_rows"] == record["training_rows"] for fit in record["fit"].values()),
            "Models do not share the full training row budget")

    ablation = pd.read_csv(HERE / "B_robustness_ablation.csv")
    verify_table_grid(ablation, {
        "component": ["corruption_aware_training", "mixed_vs_corrupted_training", "mixed_vs_clean_training",
                      "missing_indicators"], "environment": VIEWS, "K": BUDGETS,
    })
    for metric, factor, suffix in [("known_late_coverage", 100, "_pp"), ("known_alert_precision", 100, "_pp"),
                                   ("identified_late", 1, ""), ("alerts", 1, ""), ("median_lead_minutes", 1, ""),
                                   ("mae_minutes", 1, ""), ("rmse_minutes", 1, "")]:
        np.testing.assert_allclose(ablation[f"delta_{metric}{suffix}"],
                                   factor * (ablation[f"treatment_{metric}"] - ablation[f"control_{metric}"]),
                                   atol=1e-12, rtol=0)
    print(f"Main results verified for {len(table)} rows, {len(weekly)} weekly rows, and {len(ablation)} contrasts")


def verify_sensitivity(audit):
    config = load_json("corruption_sensitivity_config.json")
    require(config["formal_test_scored"] is False and len(set(config["seeds"])) == 3,
            "Sensitivity requires three distinct validation seeds")
    plan = config["planned_scenarios"]
    scenarios = sorted({case["scenario"] for case in plan})
    severity = sorted({case["severity"] for case in plan})
    require(len(scenarios) == 4 and len(severity) == 3 and len(plan) == 12, "Sensitivity grid is incomplete")
    core = {"scenario": scenarios, "severity": severity, "seed": config["seeds"]}
    grid = {**core, "model": CORE_MODELS, "budget": BUDGETS}
    results = pd.read_csv(HERE / "B_corruption_sensitivity.csv")
    weekly = pd.read_csv(HERE / "B_corruption_sensitivity_weekly.csv")
    verify_table_grid(results, grid)
    verify_table_grid(weekly, {**grid, "start_inclusive": WEEKS})
    verify_ranking(results, audit["validation_outcomes"]["known_late_orders"])
    val = audit["splits"]["validation"]
    require(results.candidate_rows.eq(val["rows"]).all(), "Sensitivity lost validation candidates")
    realization = ["affected_rows", "outage_windows", "outage_rows", "waiting_final_missing_rows",
                   "workload_final_missing_rows", "waiting_visible_noisy_rows", "workload_visible_noisy_rows"]
    require(results.groupby(list(core))[realization].nunique().eq(1).all().all(),
            "Severity instances differ across models or budgets")
    original_mixed = results.loc[results.scenario.eq("mixed_corruption") & results.severity.eq("moderate") &
                                 results.seed.eq(audit["corruption_parameters"]["seed"])]
    require(original_mixed.affected_rows.eq(val["affected_rows"]).all() and
            original_mixed.outage_rows.eq(val["outage_rows"]).all(), "Supplied mixed case does not reproduce")
    main = pd.read_csv(HERE / "B_robustness_comparison.csv")
    official = main.loc[main.environment.eq("corrupted") & main.model.isin(CORE_MODELS)].set_index(["model", "K"])
    repeated = original_mixed.set_index(["model", "budget"]).loc[official.index]
    metrics = ["alerts", "alerts_with_unknown_outcome", "identified_late", "known_late_coverage",
               "known_alert_precision", "median_lead_minutes", "rounds_using_all_slots", "mae_minutes", "rmse_minutes"]
    np.testing.assert_allclose(repeated[metrics], official[metrics], atol=1e-12, rtol=0)
    print("The repeated supplied scenario matches A's full main replay for all four models")
    print(f"Sensitivity verified for {len(results)} rows and {len(weekly)} weekly rows on shared scenario inputs")


def verify_frozen_model(audit, record, recompute):
    config = load_json("model_config.json")
    require(config["formal_test_scored"] is False and config["selected_variant"] == record["selected_variant"],
            "Frozen model differs from the training record")
    model_path = HERE / config["model_file"]
    with model_path.open("rb") as handle:
        require(digest(handle) == config["model_sha256"], "Frozen model hash differs")
    booster = load_model(model_path)
    require(booster.feature_name() == config["feature_order"] and
            booster.pandas_categorical[0] == config["region_categories"], "Frozen preprocessing differs")
    for view in VIEWS:
        source = HERE / "inputs" / view / "validation_snapshots.parquet"
        deliverable = HERE / f"B_robust_scores_{view}.parquet"
        file = pq.ParquetFile(deliverable)
        schema = file.schema_arrow
        require(schema.names == KEYS + ["score"] and all(schema.field(key).type == pa.int64() for key in KEYS) and
                schema.field("score").type == pa.float64(), f"Unexpected {view} score schema")
        require(file.metadata.num_rows == audit["splits"]["validation"]["rows"], f"Wrong {view} score count")
        scores = file.read().to_pandas()
        columns = INPUT_COLUMNS if recompute else KEYS
        snapshots = pd.read_parquet(source, columns=columns)
        pd.testing.assert_frame_equal(scores[KEYS], snapshots[KEYS], check_exact=True)
        require(np.isfinite(scores.score).all(), f"Non-finite {view} scores")
        if recompute:
            expected = predict_eta(booster, snapshots) - snapshots.remaining.to_numpy()
            np.testing.assert_allclose(scores.score, expected, atol=1e-9, rtol=0)
    print(f"Frozen model {config['selected_variant']} and both {len(scores):,}-row group score files verified")


def verify_original_archive():
    original_root = ORIGINAL_RESULTS.parents[1]
    archive = original_root / "B_组内验证结果.zip"
    with ZipFile(archive) as historical:
        for name in ["B_model.txt", "B_scores.parquet", "B_metrics.json", "B_audit.json"]:
            with historical.open(f"group_validation/results/{name}") as archived, (ORIGINAL_RESULTS / name).open("rb") as current:
                require(digest(archived) == digest(current), f"Existing original result differs from delivery archive: {name}")
    print("All four existing B baseline artifacts match their original archive")


def verify_figures():
    figures = ["validation_coverage.png", "coverage_ablation.png", "eta_and_alert_outcomes.png", "corruption_sensitivity.png"]
    for name in figures:
        with Image.open(HERE / "figures" / name) as figure:
            require(figure.width >= 640 and figure.height >= 400, f"Figure is too small: {name}")
            figure.verify()
    print(f"Verified {len(figures)} report figures")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--recompute-scores", action="store_true", help="Independently score both Validation inputs")
    args = parser.parse_args()
    files = ["README.md", "B_robustness_report.md", "requirements.txt", "logs/00_data_audit.log",
             "logs/smoke.log", "logs/main.log", "logs/04_sensitivity.log"]
    for name in files:
        path = HERE / name
        require(path.is_file() and path.stat().st_size > 0, f"Missing or empty delivery file: {name}")
    audit = load_json("B_robustness_audit.json")
    record = load_json("training_record.json")
    require(audit["status"] == record["status"] == "passed" and record["formal_test_scored"] is False,
            "Validation run/audit was incomplete or loaded formal Test")
    verify_main_tables(audit, record)
    verify_sensitivity(audit)
    verify_frozen_model(audit, record, args.recompute_scores)
    verify_original_archive()
    verify_figures()
    print("Delivery verification passed")


if __name__ == "__main__":
    main()
