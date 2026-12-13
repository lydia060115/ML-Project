# -*- coding: utf-8 -*-
"""Where on the Test window does the courier_open_orders gain sit: by region candidate volume and by clock.

The main Test table (five views x two models x three quotas) comes out of A's grader. This script
answers the follow-up the group asked D for - "different time periods, different workload" - on the
same Test data, with no retraining.

Replay is A's own: `pickup_pilot.select_alerts` (per region half-hour, budget slots, one alert per
order per strategy). What this script adds is attribution:

- region candidate volume: candidates in the order's first eligible region half-hour (not the courier's own
  open-order count), cut at 20 / 50 / 100, the
  same cuts as the validation region-candidate-volume table;
- clock: local hour of that first eligible snapshot (snapshot is UTC, so +8 h), cut into
  night 22-06 / morning 06-10 / midday 10-14 / afternoon 14-18 / evening 18-22;
- week: first eligible week, six buckets, which also reproduces A's weekly numbers and is the
  check that this is the same replay.

Coverage is attributed to the cohort (the order's first eligible bucket), so no bucket can exceed
100%; `alerts_issued` is reported separately because that is what a bucket actually costs.

Example
-----
    python run_test_bucket_ablation.py ^
        --a-dir     "<folder DS4023_test_A>" ^
        --score-dir "<folder with submissions/ and metrics/>" ^
        --out       "test_results"
"""
import argparse
import importlib.util
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from run_test_ablation import MODELS, VIEWS, read_parquet_any

BUDGET = 10
VOLUME_BUCKETS = ("1-20", "21-50", "51-100", "101+")
CLOCK_BUCKETS = ("22-06 night", "06-10 morning", "10-14 midday", "14-18 afternoon", "18-22 evening")
LOCAL_OFFSET_HOURS = 8
WEEK_START = pd.Timestamp("2022-09-25")
WEEK_END = pd.Timestamp("2022-11-01")


def load_a_pilot(a_dir):
    code_dir = a_dir / "code"
    sys.path.insert(0, str(code_dir))
    spec = importlib.util.spec_from_file_location("a_pilot", str(code_dir / "pickup_pilot.py"))
    module = importlib.util.module_from_spec(spec)
    loader = spec.loader
    loader.exec_module(module)
    return module


def volume_label(count):
    if count <= 20:
        return VOLUME_BUCKETS[0]
    if count <= 50:
        return VOLUME_BUCKETS[1]
    if count <= 100:
        return VOLUME_BUCKETS[2]
    return VOLUME_BUCKETS[3]


def clock_label(hour):
    if hour >= 22 or hour < 6:
        return CLOCK_BUCKETS[0]
    if hour < 10:
        return CLOCK_BUCKETS[1]
    if hour < 14:
        return CLOCK_BUCKETS[2]
    if hour < 18:
        return CLOCK_BUCKETS[3]
    return CLOCK_BUCKETS[4]


def week_starts():
    edges = pd.date_range(WEEK_START, WEEK_END, freq="7D", inclusive="left")
    return edges, np.array([ts.value // 1_000_000_000 for ts in edges])


def week_label(seconds, week_lo, edges):
    index = int(np.searchsorted(week_lo, seconds, side="right")) - 1
    index = min(max(index, 0), len(edges) - 1)
    return edges[index].date().isoformat()


def bucket_table(cohort, hit_ids, denominators, issued, labels):
    rows = []
    hits = cohort.loc[cohort.order_id.isin(hit_ids)]
    for label in labels:
        d = int(denominators.get(label, 0))
        h = int((hits.bucket == label).sum())
        rows.append({"bucket": label, "known_late_orders": d, "hits": h,
                     "coverage": round(h / d * 100, 4) if d else None,
                     "alerts_issued": int(issued.get(label, 0))})
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--a-dir", type=Path, required=True)
    ap.add_argument("--score-dir", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--views", default=",".join(VIEWS))
    args = ap.parse_args()

    pilot = load_a_pilot(args.a_dir)
    edges, week_lo = week_starts()
    week_keys = [ts.date().isoformat() for ts in edges]

    out = {"protocol": "lade-p-sh-pickup-alert-v1", "split": "test", "budget": BUDGET,
           "period": {"start": WEEK_START.date().isoformat(), "end": WEEK_END.date().isoformat()},
           "replay": "A's pickup_pilot.select_alerts: per region half-hour, one alert per order per strategy",
           "attribution": "coverage by cohort (order's first eligible bucket); alerts_issued by issuing bucket",
           "volume_buckets": list(VOLUME_BUCKETS), "clock_buckets": list(CLOCK_BUCKETS),
           "weeks": week_keys, "views": {}}

    for view in [v.strip() for v in args.views.split(",") if v.strip()]:
        candidates = read_parquet_any(args.a_dir / view / "test_snapshots.parquet")
        labels = read_parquet_any(args.a_dir / view / "test_outcomes.parquet")
        ctx = candidates.merge(labels[["order_id", "label_known", "late"]], on="order_id",
                               how="left", validate="many_to_one", sort=False)
        if ctx.label_known.isna().any():
            raise SystemExit(view + ": a candidate order has no outcome entry")
        ctx["late"] = ctx.late.fillna(False).astype(bool)

        rounds = (ctx.groupby(["snapshot", "region_id"], sort=False).size()
                  .rename("round_size").reset_index())
        ctx = ctx.merge(rounds, on=["snapshot", "region_id"], how="left", validate="many_to_one", sort=False)

        known_late = labels.loc[labels.late.fillna(False)].copy()
        known_late = known_late.merge(rounds, left_on=["first_snapshot", "region_id"],
                                      right_on=["snapshot", "region_id"], how="left",
                                      validate="many_to_one", sort=False)
        if known_late.round_size.isna().any():
            raise SystemExit(view + ": a late order has no first eligible round")
        cohort = known_late.assign(
            volume=known_late.round_size.map(volume_label),
            clock=((known_late.first_snapshot // 3600 + LOCAL_OFFSET_HOURS) % 24).astype(int).map(clock_label),
            week=[week_label(s, week_lo, edges) for s in known_late.first_snapshot.to_numpy()],
        )
        denom_volume = cohort.volume.value_counts()
        denom_clock = cohort.clock.value_counts()
        denom_week = cohort.week.value_counts()

        out["views"][view] = {"known_late_orders": int(len(cohort))}
        for model in MODELS:
            score = pd.read_parquet(args.score_dir / "submissions" / "{}_test_{}_scores.parquet".format(model, view))
            if not np.array_equal(score.order_id.to_numpy(), ctx.order_id.to_numpy()):
                raise SystemExit("{} {}: scores are not in A's candidate order".format(model, view))
            alerts, full_rounds = pilot.select_alerts(ctx, score.score.to_numpy(), BUDGET)
            hit_ids = set(alerts.loc[alerts.late, "order_id"].tolist())

            issued = alerts.loc[:, ["snapshot", "region_id", "round_size"]]
            issue_volume = issued.round_size.map(volume_label).value_counts()
            issue_clock = (((issued.snapshot // 3600 + LOCAL_OFFSET_HOURS) % 24).astype(int)
                           .map(clock_label).value_counts())
            issue_week = pd.Series([week_label(s, week_lo, edges) for s in issued.snapshot.to_numpy()]).value_counts()

            block = {"identified_late": int(len(hit_ids)), "alerts": int(len(alerts)),
                     "rounds_using_all_slots": int(full_rounds),
                     "coverage": round(len(hit_ids) / len(cohort) * 100, 4),
                     "precision_known_alerts": round(len(hit_ids) / max(1, int(alerts.label_known.sum())) * 100, 4),
                     "workload": bucket_table(cohort.assign(bucket=cohort.volume), hit_ids, denom_volume, issue_volume, VOLUME_BUCKETS),
                     "clock": bucket_table(cohort.assign(bucket=cohort.clock), hit_ids, denom_clock, issue_clock, CLOCK_BUCKETS),
                     "week": bucket_table(cohort.assign(bucket=cohort.week), hit_ids, denom_week, issue_week, week_keys)}
            out["views"][view][model] = block
            print("{:<11} {:<9} K={} hits {:>5} alerts {:>7} coverage {:6.2f}%".format(
                view, model, BUDGET, block["identified_late"], block["alerts"], block["coverage"]), flush=True)

        def delta(key):
            with_rows = out["views"][view]["D_with"][key]
            without_rows = out["views"][view]["D_without"][key]
            return [{"bucket": a["bucket"],
                     "gap_pp": round(a["coverage"] - b["coverage"], 4) if a["coverage"] and b["coverage"] else None,
                     "hits": a["hits"] - b["hits"],
                     "alerts": a["alerts_issued"] - b["alerts_issued"]}
                    for a, b in zip(with_rows, without_rows)]

        out["views"][view]["delta"] = {key: delta(key) for key in ("workload", "clock", "week")}

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "D_test_buckets.json").write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    clean = out["views"]["clean"]
    print("\nclean check: D_with hits {} (A's grader 7,601) coverage {:.2f}% (93.04); "
          "D_without hits {} (7,434) coverage {:.2f}% (90.99)".format(
              clean["D_with"]["identified_late"], clean["D_with"]["coverage"],
              clean["D_without"]["identified_late"], clean["D_without"]["coverage"]))
    for row in clean["delta"]["workload"]:
        print("  workload {:<8} gap {:+.2f} pp  hits {:+d}".format(row["bucket"], row["gap_pp"] or 0, row["hits"]))


if __name__ == "__main__":
    main()
