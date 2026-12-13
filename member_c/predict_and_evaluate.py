"""Score A's fixed validation queue and replay C alongside A and B.

The principal metrics use A's evaluator unchanged. An additional replay removes
only the 566 carry-in orders from every strategy's shared candidate pool.
"""

import argparse
import json
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BUNDLE = ROOT / "DS4023_A_validation_bundle" / "outputs" / "pickup_benchmark"
DEFAULT_B = ROOT / "B_组内验证结果" / "group_validation" / "results"
DEFAULT_RAW = ROOT / "final project" / "final project" / "0000 (1).parquet"
KEYS = ["region_id", "snapshot", "order_id"]


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, default=DEFAULT_BUNDLE)
    parser.add_argument("--b-results", type=Path, default=DEFAULT_B)
    parser.add_argument("--raw", type=Path, default=DEFAULT_RAW)
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parent / "results")
    parser.add_argument("--skip-sensitivity", action="store_true", help="Use for parameter trials only")
    return parser.parse_args()


def exact_keys(candidates, scores, name):
    if not candidates[KEYS].equals(scores[KEYS]):
        raise ValueError(f"{name}: candidate keys/order differ from A")


def boundary_ids(raw_path, eligible_ids):
    raw = pd.read_parquet(raw_path, columns=["order_id", "accept_time", "pickup_time"])
    raw = raw.loc[raw.order_id.isin(eligible_ids)].copy()
    raw["accept"] = pd.to_datetime(
        "2022-" + raw.accept_time.astype("string"),
        format="%Y-%m-%d %H:%M:%S", errors="coerce",
    )
    carry = raw.loc[raw["accept"].lt(pd.Timestamp("2022-08-20"))].copy()
    carry["pickup"] = pd.to_datetime(
        "2022-" + carry.pickup_time.astype("string"),
        format="%Y-%m-%d %H:%M:%S", errors="coerce",
    )
    if len(carry) != 566 or carry.order_id.duplicated().any():
        raise ValueError("Carry-in order count/IDs differ from A's manifest")
    if not (carry.pickup.gt(pd.Timestamp("2022-08-20")) | carry.pickup.isna()).all():
        raise ValueError("A carry-in order had already been picked up at the boundary")
    return carry.order_id


def main():
    args = parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    record = json.loads((args.output / "C_training_record.json").read_text(encoding="utf-8"))
    if record["protocol"] != "lade-p-sh-pickup-alert-v1" or record["data_year"] != 2022:
        raise ValueError("Unexpected C training record")
    features = record["features"]
    validation = pd.read_parquet(args.bundle / "validation_snapshots.parquet")
    model = joblib.load(args.output / "C_model.joblib")
    if list(model.classes_) != [False, True] or list(model.feature_name_) != features:
        raise ValueError("Saved model classes or features differ from training record")
    category = pd.CategoricalDtype(categories=record["region_categories"])
    x = validation[features].assign(region_id=validation.region_id.astype(category))
    if x.region_id.isna().any():
        raise ValueError("Unseen validation region")
    probability = model.predict_proba(x)[:, 1]
    if not np.isfinite(probability).all() or not ((0 <= probability) & (probability <= 1)).all():
        raise ValueError("Invalid overtime probabilities")
    scores = validation[KEYS].assign(score=probability)
    score_path = args.output / "C_scores.parquet"
    scores.to_parquet(score_path, index=False)

    # Reuse A's original replay and JSON format without changing its code.
    sys.path.insert(0, str(ROOT / "DS4023_A_validation_bundle" / "work"))
    import pickup_benchmark as benchmark

    metrics_path = args.output / "C_metrics.json"
    benchmark.score_submission(args.bundle, score_path, metrics_path, "score")
    metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
    supplemental = {
        "protocol": record["protocol"],
        "data_year": 2022,
        "metric_note": "known_alert_precision excludes alerts with unknown outcome; confirmed_hit_share_all_alerts includes them in the denominator and is a conservative supplemental ratio, not standard precision",
        "results": {
            k: {
                "unknown_alerts": v["alerts_with_unknown_outcome"],
                "unknown_alert_share": v["alerts_with_unknown_outcome"] / v["alerts"],
                "confirmed_hit_share_all_alerts": v["identified_late"] / v["alerts"],
            }
            for k, v in metrics["results"].items()
        },
    }
    write_json(args.output / "C_supplemental_metrics.json", supplemental)

    if args.skip_sensitivity:
        print(json.dumps({"scored_candidates": len(scores),
                          "main_K10": metrics["results"]["10"] | {"weekly": "omitted"}},
                         ensure_ascii=False, indent=2))
        return

    outcomes = pd.read_parquet(args.bundle / "validation_outcomes.parquet")
    carry = boundary_ids(args.raw, outcomes.order_id)
    if int(outcomes.order_id.isin(carry).sum()) != 566:
        raise ValueError("Boundary IDs do not match validation outcomes")
    a = pd.read_parquet(args.bundle / "A_scores.parquet")
    b = pd.read_parquet(args.b_results / "B_scores.parquet")
    for name, frame in [("A", a), ("B", b), ("C", scores)]:
        exact_keys(validation, frame, name)
    keep = ~validation.order_id.isin(carry)
    reduced = validation.loc[keep, KEYS + ["remaining"]].reset_index(drop=True)
    reduced_labels = outcomes.loc[~outcomes.order_id.isin(carry)].reset_index(drop=True)
    ctx = benchmark.score_context(reduced, reduced_labels)
    score_sets = {
        "A_earliest_deadline": a.loc[keep, "earliest_deadline_score"].to_numpy(),
        "A_logistic_regression": a.loc[keep, "logistic_regression_score"].to_numpy(),
        "B_eta_regression": b.loc[keep, "score"].to_numpy(),
        "C_direct_classification": scores.loc[keep, "score"].to_numpy(),
    }
    a_metrics = json.loads((args.bundle / "A_metrics.json").read_text(encoding="utf-8"))
    b_metrics = json.loads((args.b_results / "B_metrics.json").read_text(encoding="utf-8"))
    original = {
        "A_earliest_deadline": a_metrics["baselines"]["earliest_deadline"],
        "A_logistic_regression": a_metrics["baselines"]["logistic_regression"],
        "B_eta_regression": b_metrics["results"],
        "C_direct_classification": metrics["results"],
    }
    fields = ("alerts", "alerts_with_unknown_outcome", "identified_late",
              "known_late_coverage", "known_alert_precision", "median_lead_minutes")
    sensitivity = {
        "protocol": record["protocol"],
        "data_year": 2022,
        "policy": "Remove only the 566 orders accepted before validation start from all four strategies; rerun ranking and deduplication on the reduced common candidate pool",
        "removed_orders": len(carry),
        "removed_candidate_rows": int((~keep).sum()),
        "removed_known_late_orders": int(outcomes.loc[outcomes.order_id.isin(carry), "late"].sum()),
        "results": {},
    }
    for name, arr in score_sets.items():
        changed = benchmark.evaluate(ctx, reduced_labels, arr)
        sensitivity["results"][name] = {
            k: {
                "main": {field: original[name][k][field] for field in fields},
                "without_boundary_orders": {field: changed[k][field] for field in fields},
            }
            for k in ("5", "10", "20")
        }
    write_json(args.output / "C_boundary_sensitivity.json", sensitivity)
    print(json.dumps({
        "scored_candidates": len(scores),
        "boundary_orders": len(carry),
        "boundary_candidate_rows": sensitivity["removed_candidate_rows"],
        "main_K10": {field: metrics["results"]["10"][field] for field in fields},
        "supplemental_K10": supplemental["results"]["10"],
        "sensitivity_K10_C": sensitivity["results"]["C_direct_classification"]["10"],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
