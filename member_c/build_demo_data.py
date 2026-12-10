"""Export a few authentic 2022 replay rounds for the standalone C quota module."""

import json
import sys
from pathlib import Path

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
BUNDLE = ROOT / "DS4023_A_validation_bundle" / "outputs" / "pickup_benchmark"
RESULTS = Path(__file__).resolve().parent / "results"
DEMO = Path(__file__).resolve().parent / "demo"


def main():
    sys.path.insert(0, str(ROOT / "DS4023_A_validation_bundle" / "work"))
    from pickup_pilot import select_alerts

    validation = pd.read_parquet(BUNDLE / "validation_snapshots.parquet")
    outcomes = pd.read_parquet(BUNDLE / "validation_outcomes.parquet")
    scores = pd.read_parquet(RESULTS / "C_scores.parquet")
    keys = ["region_id", "snapshot", "order_id"]
    if not validation[keys].equals(scores[keys]):
        raise ValueError("C scores do not align with A's validation candidates")
    selected = {}
    for budget in (5, 10, 20):
        alerts, _ = select_alerts(validation, scores.score.to_numpy(), budget)
        selected[budget] = alerts.merge(
            outcomes[["order_id", "label_known", "late"]],
            on="order_id", how="left", validate="one_to_one",
        )
    big = selected[20].groupby(["snapshot", "region_id"]).agg(
        alerts=("order_id", "size"), hits=("late", "sum")
    )
    mid = selected[10].groupby(["snapshot", "region_id"]).agg(
        alerts10=("order_id", "size"), hits10=("late", "sum")
    )
    small = selected[5].groupby(["snapshot", "region_id"]).agg(alerts5=("order_id", "size"))
    options = big.join(mid, how="inner").join(small, how="inner")
    options = options.loc[options.alerts.eq(20) & options.alerts10.eq(10) & options.alerts5.eq(5)]
    options["extra_hits"] = options.hits - options.hits10
    options = options.loc[options.extra_hits.ge(1)].sort_values(
        ["extra_hits", "hits", "alerts"], ascending=False
    )
    if len(options) < 3:
        raise ValueError("Could not find three replay rounds with additional hits at K=20")
    chosen = options.head(3).index.tolist()
    metrics = json.loads((RESULTS / "C_metrics.json").read_text(encoding="utf-8"))
    a = json.loads((BUNDLE / "A_metrics.json").read_text(encoding="utf-8"))
    b = json.loads((ROOT / "B_组内验证结果" / "group_validation" / "results" / "B_metrics.json").read_text(encoding="utf-8"))
    rounds = []
    for snapshot, region in chosen:
        item = {
            "snapshot": pd.Timestamp(snapshot, unit="s").strftime("2022-%m-%d %H:%M"),
            "region_id": int(region), "lists": {},
        }
        for budget, alerts in selected.items():
            rows = alerts.loc[alerts.snapshot.eq(snapshot) & alerts.region_id.eq(region)]
            item["lists"][str(budget)] = [
                {"order_id": int(row.order_id), "probability": round(float(row.score), 6),
                 "remaining_minutes": round(float(row.remaining), 1),
                 "outcome": "unknown" if not row.label_known else
                            ("late" if row.late else "on_time")}
                for row in rows.itertuples()
            ]
        rounds.append(item)
    data = {
        "protocol": "lade-p-sh-pickup-alert-v1",
        "data_year": 2022,
        "note": "Historical validation replay; reminders do not imply causal prevention of overtime.",
        "rounds": rounds,
        "curves": {
            name: {
                str(k): {"coverage": float(report[str(k)]["known_late_coverage"]),
                         "alerts": int(report[str(k)]["alerts"]),
                         "hits": int(report[str(k)]["identified_late"])}
                for k in (5, 10, 20)
            }
            for name, report in {
                "EDF": a["baselines"]["earliest_deadline"],
                "Logistic": a["baselines"]["logistic_regression"],
                "ETA": b["results"], "C": metrics["results"],
            }.items()
        },
    }
    DEMO.mkdir(exist_ok=True)
    (DEMO / "demo_data.js").write_text(
        "window.C_QUOTA_DEMO_DATA = " + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + ";\n",
        encoding="utf-8",
    )
    print("demo rounds", [(r["snapshot"], r["region_id"]) for r in rounds])


if __name__ == "__main__":
    main()
