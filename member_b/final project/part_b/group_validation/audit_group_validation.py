"""Independently verify the B submission with the supplied snapshots and outcomes."""

import argparse
import json
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd


KEYS = ["region_id", "snapshot", "order_id"]
FEATURES = ["remaining", "waiting", "clock_sin", "clock_cos", "window_minutes", "region_id", "courier_open_orders"]


def replay(candidates, scores, budget):
    snapshot = candidates.snapshot.to_numpy()
    region = candidates.region_id.to_numpy()
    orders = candidates.order_id.to_numpy()
    ranked = np.lexsort((orders, -scores, region, snapshot))
    s, r = snapshot[ranked], region[ranked]
    bounds = np.r_[0, np.flatnonzero((s[1:] != s[:-1]) | (r[1:] != r[:-1])) + 1, len(ranked)]
    alerted = set()
    selected = []
    for left, right in zip(bounds[:-1], bounds[1:]):
        count = 0
        for row in ranked[left:right]:
            order = orders[row]
            if order in alerted:
                continue
            alerted.add(order)
            selected.append(row)
            count += 1
            if count == budget:
                break
    alerts = candidates.iloc[selected]
    group_counts = alerts.groupby(["snapshot", "region_id"]).size()
    assert alerts.order_id.is_unique and group_counts.le(budget).all()
    return alerts, int(group_counts.eq(budget).sum())


def alert_stats(alerts):
    hits = alerts[alerts.late.eq(True).fillna(False)]
    unknown = int((~alerts.label_known).sum())
    known = len(alerts) - unknown
    return {
        "alerts": len(alerts), "alerts_with_unknown_outcome": unknown,
        "identified_late": len(hits), "known_alert_precision": len(hits) / known if known else None,
        "median_lead_minutes": float(hits.remaining.median()) if len(hits) else None,
    }


def evaluate(candidates, outcomes, scores, budget, window):
    alerts, full_rounds = replay(candidates, scores, budget)
    alerts = alerts.join(outcomes, on="order_id", validate="one_to_one")
    known_late = outcomes[outcomes.late.eq(True).fillna(False)]
    overall = alert_stats(alerts)
    overall["known_late_coverage"] = overall["identified_late"] / len(known_late)
    overall["rounds_using_all_slots"] = full_rounds
    weekly = []
    end = pd.Timestamp(window["end_exclusive"])
    alerted_late = alerts[alerts.late.eq(True).fillna(False)]
    for start in pd.date_range(window["start_inclusive"], end, freq="7D", inclusive="left"):
        stop = min(start + pd.Timedelta(days=7), end)
        first, last = start.value // 10**9, stop.value // 10**9 - 1
        late_count = int(known_late.first_snapshot.between(first, last).sum())
        hit_count = int(alerted_late.first_snapshot.between(first, last).sum())
        weekly.append({
            "start_inclusive": start.date().isoformat(), "end_exclusive": stop.date().isoformat(),
            **alert_stats(alerts[alerts.snapshot.between(first, last)]),
            "known_late_first_eligible_this_week": late_count,
            "identified_late_from_these_orders": hit_count,
            "known_late_coverage_by_first_eligible_week": hit_count / late_count if late_count else None,
        })
    return {**overall, "weekly": weekly}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", required=True, type=Path, help="Root of the extracted A validation ZIP")
    parser.add_argument("--results", type=Path, default=Path(__file__).resolve().parent / "results")
    args = parser.parse_args()
    data = args.bundle / "outputs" / "pickup_benchmark"
    manifest = json.loads((data / "A_metrics.json").read_text(encoding="utf-8"))
    saved = json.loads((args.results / "B_metrics.json").read_text(encoding="utf-8"))
    assert saved["protocol"] == manifest["protocol"] and saved["primary_budget"] == manifest["primary_budget"]
    candidates = pd.read_parquet(data / "validation_snapshots.parquet")
    submitted = pd.read_parquet(args.results / "B_scores.parquet")
    assert submitted.columns.tolist() == KEYS + ["score"]
    assert all(submitted[key].dtype == np.int64 for key in KEYS)
    assert submitted.score.dtype == np.float64 and np.isfinite(submitted.score).all()
    assert submitted[KEYS].equals(candidates[KEYS]) and not submitted[KEYS].duplicated().any()
    assert candidates.remaining.ge(15).all() and candidates.snapshot.mod(1800).eq(0).all()
    outcomes = pd.read_parquet(data / "validation_outcomes.parquet").set_index("order_id")
    assert outcomes.index.is_unique
    first_snapshot = candidates.groupby("order_id").snapshot.min()
    assert first_snapshot.equals(outcomes.first_snapshot.reindex(first_snapshot.index).rename("snapshot"))
    assert outcomes.label_known.equals(outcomes.late.notna().rename("label_known"))
    assert len(outcomes) == manifest["validation"]["eligible_orders"]
    assert int(outcomes.late.sum()) == manifest["validation"]["eligible_late_orders"]

    model = lgb.Booster(model_str=(args.results / "B_model.txt").read_text(encoding="utf-8"))
    assert model.feature_name() == FEATURES and model.num_trees() == 120
    region_dtype = pd.CategoricalDtype(categories=model.pandas_categorical[0])
    x = candidates[FEATURES].assign(region_id=candidates.region_id.astype(region_dtype))
    expected = model.predict(x, validate_features=True, num_threads=4) - candidates.remaining.to_numpy()
    np.testing.assert_array_equal(expected, submitted.score.to_numpy())

    audit = {
        "status": "passed", "candidates_checked": len(submitted), "eligible_orders": len(outcomes),
        "known_eligible_late_orders": int(outcomes.late.sum()), "unknown_outcomes": int(outcomes.late.isna().sum()),
        "checks": ["Exact candidate key coverage and dtypes", "All scores match the saved model",
                   "Independent full-period ordering, deduplication, budget and overall and weekly metrics"],
        "budgets": {},
    }
    labels = outcomes[["first_snapshot", "label_known", "late"]]
    for budget in (5, 10, 20):
        key = str(budget)
        summary = evaluate(candidates, labels, expected, budget, manifest["validation_period"])
        if summary != saved["results"][key]:
            raise ValueError(f"Independent metrics differ for budget {budget}")
        audit["budgets"][key] = {
            "alerts_checked": summary["alerts"], "identified_late": summary["identified_late"],
            "weekly_rows_checked": len(summary["weekly"]),
        }
        print(f"Budget {budget}: verified {summary['alerts']:,} alerts and all weekly metrics", flush=True)
    (args.results / "B_audit.json").write_text(json.dumps(audit, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
