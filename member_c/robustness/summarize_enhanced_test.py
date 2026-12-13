"""Summarize the saved Original and Enhanced C 2022 Test replay results.

This script reads scored metrics only. It does not fit or select a model.
"""

import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
OUT = HERE / "enhanced_test_results"
SCENARIOS = ("clean", "noise_only", "missing_only", "outage_only", "mixed")
BUDGETS = (5, 10, 20)
PROTOCOL = "lade-p-sh-pickup-alert-v1"
PERIOD = {"start_inclusive": "2022-09-25", "end_exclusive": "2022-11-01"}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def percent(value):
    return f"{100 * value:.4f}%"


def main():
    report_path = OUT / "Enhanced_C_test_report.md"
    summary_path = OUT / "Enhanced_C_test_comparison.json"
    if report_path.exists() or summary_path.exists():
        raise FileExistsError("Refusing to overwrite an existing Test report")

    original_record = read_json(ROOT / "member_c/results/C_training_record.json")
    original_test_record = read_json(ROOT / "member_c/test_results/C_test_scoring_record.json")
    enhanced_record = read_json(HERE / "Improved_C_training_record.json")
    original_model = ROOT / "member_c/results/C_model.txt"
    enhanced_model = HERE / "Improved_C_model.txt"
    if digest(original_model) != original_test_record["model_sha256"]:
        raise ValueError("Original model differs from prior Test scoring record")
    if digest(enhanced_model) != enhanced_record["model_sha256"]:
        raise ValueError("Enhanced model differs from frozen training record")
    if original_record["features"] != enhanced_record["features"]:
        raise ValueError("Model feature sets differ")
    if original_record["model_params"] != enhanced_record["model_params"]:
        raise ValueError("Model parameters differ")

    manifest = read_json(ROOT / "DS4023_test_A/clean/test_manifest.json")
    if manifest["protocol"] != PROTOCOL or manifest["test_period"] != PERIOD:
        raise ValueError("Unexpected A Test protocol or period")

    results = {}
    for scenario in SCENARIOS:
        old = read_json(ROOT / f"member_c/test_results/C_test_{scenario}_metrics.json")
        current_old = read_json(OUT / f"Original_C_test_{scenario}_rescored_metrics.json")
        new = read_json(OUT / f"Enhanced_C_test_{scenario}_metrics.json")
        if old != current_old:
            raise ValueError(f"Original metrics no longer match current A scorer: {scenario}")
        for result in (old, new):
            if (result["protocol"] != PROTOCOL or result["evaluation_split"] != "test"
                    or result["test_period"] != PERIOD or result["primary_budget"] != 10
                    or set(result["results"]) != {"5", "10", "20"}):
                raise ValueError(f"Different scoring protocol: {scenario}")
        results[scenario] = {"Original C": old["results"], "Enhanced C": new["results"]}

    rows = []
    for scenario in SCENARIOS:
        for budget in BUDGETS:
            row = {"scenario": scenario, "K": budget}
            for model in ("Original C", "Enhanced C"):
                metrics = results[scenario][model][str(budget)]
                row[model] = {
                    "coverage": metrics["known_late_coverage"],
                    "precision_known_alerts": metrics["known_alert_precision"],
                    "alert_count": metrics["alerts"],
                    "identified_late": metrics["identified_late"],
                    "median_lead_minutes": metrics["median_lead_minutes"],
                    "unknown_alert_count": metrics["alerts_with_unknown_outcome"],
                }
            rows.append(row)

    declines = {}
    for budget in BUDGETS:
        declines[str(budget)] = {}
        for model in ("Original C", "Enhanced C"):
            clean = results["clean"][model][str(budget)]["known_late_coverage"]
            mixed = results["mixed"][model][str(budget)]["known_late_coverage"]
            declines[str(budget)][model] = {
                "clean_coverage": clean,
                "mixed_coverage": mixed,
                "decline_percentage_points": 100 * (clean - mixed),
                "relative_decline_percent": 100 * (clean - mixed) / clean,
            }

    summary = {
        "protocol": PROTOCOL,
        "split": "test",
        "test_period": PERIOD,
        "candidate_rows_per_scenario": manifest["test"]["candidate_rows"],
        "eligible_orders": manifest["test"]["eligible_orders"],
        "known_late_orders": manifest["test"]["eligible_late_orders"],
        "unknown_outcomes": manifest["test"]["unknown_outcomes"],
        "scenarios": list(SCENARIOS),
        "budgets": list(BUDGETS),
        "features": enhanced_record["features"],
        "model_params_equal": True,
        "original_model_sha256": digest(original_model),
        "enhanced_model_sha256": digest(enhanced_model),
        "a_scorer_sha256": digest(ROOT / "DS4023_test_A/code/pickup_benchmark.py"),
        "original_metrics_match_current_a_scorer": True,
        "rows": rows,
        "clean_to_mixed_coverage_decline": declines,
        "interpretation_limit": (
            "Original C formal Test results were inspected before this Enhanced C Test comparison. "
            "Enhanced C was trained on corrupted Train data and evaluated on Validation before this run; "
            "no Test labels were used to train or tune it. This is not an independent blind test."
        ),
    }

    lines = [
        "# Original C vs Enhanced C — 2022 formal Test",
        "",
        "## Protocol and development order",
        "",
        f"- A's protocol: `{PROTOCOL}`; Test period: 2022-09-25 through 2022-10-31; K=10 is primary, K=5/20 supplemental.",
        f"- Each scenario has {summary['candidate_rows_per_scenario']:,} candidate snapshots, {summary['eligible_orders']:,} eligible orders and {summary['known_late_orders']:,} known late orders.",
        "- The five scenarios use identical candidate keys and byte-identical outcome files. Both models use the same seven features, LightGBM algorithm, hyperparameters, and A's unmodified `code/pickup_benchmark.py score --split test` replay.",
        "- Enhanced C was trained only on A's corrupted **Training** snapshots. Model choice and settings were settled using Validation; neither model was retrained or tuned on Test data. Test labels were not used for prediction; A's scorer used them for evaluation.",
        "- **Development-order limitation:** Original C's formal Test results had already been viewed before this Enhanced C Test comparison. Therefore this is a supplementary, non-blind Test comparison, even though the Enhanced model was trained without Test labels. It should not be described as a fully independent blind confirmation.",
        "- The existing Original C scores were rescored with the current A script in this directory; all five metric JSON files exactly match the earlier saved results.",
        "",
        "## Five-scenario comparison",
        "",
        "Coverage and Precision are percentages. Precision uses alerts with known outcomes; all ten scenario/model results have zero unknown-outcome alerts. Lead is the median lead time in minutes.",
        "",
        "| Scenario | K | Original Coverage | Enhanced Coverage | Original Precision | Enhanced Precision | Original Alerts | Enhanced Alerts | Original Hits | Enhanced Hits | Original Lead | Enhanced Lead |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in rows:
        old, new = row["Original C"], row["Enhanced C"]
        lines.append(
            f"| {row['scenario']} | {row['K']} | {percent(old['coverage'])} | {percent(new['coverage'])} "
            f"| {percent(old['precision_known_alerts'])} | {percent(new['precision_known_alerts'])} "
            f"| {old['alert_count']:,} | {new['alert_count']:,} | {old['identified_late']:,} "
            f"| {new['identified_late']:,} | {old['median_lead_minutes']:g} | {new['median_lead_minutes']:g} |"
        )
    lines += [
        "",
        "## Clean-to-Mixed Coverage decline",
        "",
        "A positive decline means Mixed Coverage is lower than Clean Coverage. Percentage points compare the two coverage percentages; relative decline divides by Clean Coverage.",
        "",
        "| K | Original decline (pp) | Enhanced decline (pp) | Original relative decline | Enhanced relative decline |",
        "|---:|---:|---:|---:|---:|",
    ]
    for budget in BUDGETS:
        old = declines[str(budget)]["Original C"]
        new = declines[str(budget)]["Enhanced C"]
        lines.append(
            f"| {budget} | {old['decline_percentage_points']:.4f} | {new['decline_percentage_points']:.4f} "
            f"| {old['relative_decline_percent']:.4f}% | {new['relative_decline_percent']:.4f}% |"
        )

    old_mixed = results["mixed"]["Original C"]["10"]
    new_mixed = results["mixed"]["Enhanced C"]["10"]
    old_clean = results["clean"]["Original C"]["10"]
    new_clean = results["clean"]["Enhanced C"]["10"]
    lines += [
        "",
        "## Interpretation",
        "",
        f"- At primary K=10, Mixed Coverage rises by {100 * (new_mixed['known_late_coverage'] - old_mixed['known_late_coverage']):.4f} percentage points ({new_mixed['identified_late'] - old_mixed['identified_late']:+d} late orders). Precision rises by {100 * (new_mixed['known_alert_precision'] - old_mixed['known_alert_precision']):.4f} points, alerts change by {new_mixed['alerts'] - old_mixed['alerts']:+d}, and median lead remains {new_mixed['median_lead_minutes']:g} minutes.",
        f"- At K=10 on Clean, Coverage changes by {100 * (new_clean['known_late_coverage'] - old_clean['known_late_coverage']):+.4f} points ({new_clean['identified_late'] - old_clean['identified_late']:+d} late orders). At K=5 Clean Coverage is slightly lower for Enhanced C, while K=20 Clean Coverage is equal.",
        "- Enhanced C improves Mixed Coverage at all three K values, but gains are small in absolute terms and are not uniform across all scenarios and K values. The fixed single corruption intensity and random seed do not establish statistical stability or broad robustness.",
        "",
        "## Artifacts and reproduction",
        "",
        "- `Enhanced_C_test_<scenario>_scores.parquet`: four-column (`region_id`, `snapshot`, `order_id`, `score`) predictions for all five Test scenarios.",
        "- `Enhanced_C_test_<scenario>_metrics.json`: A's complete replay results, including weekly metrics and K=5/10/20.",
        "- `Original_C_test_<scenario>_rescored_metrics.json`: audit replay of the already saved Original C predictions.",
        "- `Enhanced_C_test_scoring_record.json`: Enhanced model hash, features, Test period and prediction-stage provenance.",
        "- `Enhanced_C_test_comparison.json`: machine-readable combined comparison and Clean-to-Mixed declines.",
        "- Prediction command used `member_c/score_a_test_scenarios.py --test-root DS4023_test_A --model member_c/robustness/Improved_C_model.txt --record member_c/robustness/Improved_C_training_record.json --output member_c/robustness/enhanced_test_results`; the generated `C_test_*` names were renamed to `Enhanced_C_test_*` within the new output directory.",
        "- Example scoring command: `python DS4023_test_A/code/pickup_benchmark.py score DS4023_test_A/mixed member_c/robustness/enhanced_test_results/Enhanced_C_test_mixed_scores.parquet member_c/robustness/enhanced_test_results/Enhanced_C_test_mixed_metrics.json --split test`.",
        "- The original models, Validation outputs, earlier Test outputs, A data and A scoring code remain unchanged. Publishing this report does not alter the scored experiment artifacts.",
        "",
    ]

    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    report_path.write_text("\n".join(lines), encoding="utf-8")
    print(summary_path)
    print(report_path)


if __name__ == "__main__":
    main()
