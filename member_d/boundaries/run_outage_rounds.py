"""Outage-round hits and post-outage recovery hits.

The task book asks the unified replay to report, separately, the hits that land while a
courier's feed is down and the hits that are recovered once the feed returns. This script
answers that question for one view, using the corruption flags and outage windows the
course ships beside the data - not a re-derived guess about which rows look missing.

Definitions (fixed before running):
  * outage round - an alert whose own row carries continuous_outage = True, i.e. it was
    issued while that courier's feed was inside a blackout block.
  * post-outage recovery - a hit for an order whose first eligible snapshot falls inside a
    courier blackout block, but whose alert is issued at or after the block ends.
  * outage first-look cohort - every known-late order whose first eligible snapshot falls
    inside a block; the denominator of the recovery question.

Both arms use the same alerts rule (A's select_alerts), the same rows, the same labels; only
the frozen scores differ.
"""
import argparse
import json
import os
import sys

import pandas as pd


def read_parquet_any(path, columns=None):
    try:
        return pd.read_parquet(path, columns=columns)
    except Exception:
        import duckdb
        con = duckdb.connect()
        cols = "*" if columns is None else ", ".join(columns)
        frame = con.execute(f"select {cols} from read_parquet('{path}')").df()
        con.close()
        return frame


def load_context(bundle, split, code_dir):
    if code_dir not in sys.path:
        sys.path.insert(0, code_dir)
    import pickup_benchmark as bench
    features = read_parquet_any(
        os.path.join(bundle, f"{split}_snapshots.parquet"),
        columns=bench.SNAPSHOT_KEYS + ["remaining"],
    )
    labels = read_parquet_any(os.path.join(bundle, f"{split}_outcomes.parquet"))
    ctx = bench.score_context(features, labels)
    return ctx, labels, bench


def scored_alerts(ctx, bench, score_path, budget, code_dir):
    import pickup_pilot as pilot
    submission = read_parquet_any(score_path)
    score_col = "score" if "score" in submission.columns else [
        c for c in submission.columns if c not in bench.SNAPSHOT_KEYS
    ][-1]
    matched = ctx[bench.SNAPSHOT_KEYS].merge(
        submission[bench.SNAPSHOT_KEYS + [score_col]], on=bench.SNAPSHOT_KEYS,
        how="left", validate="one_to_one", sort=False,
    )
    if matched[score_col].isna().any():
        raise ValueError("a candidate row has no score")
    alerts, full_rounds = pilot.select_alerts(ctx, matched[score_col], budget)
    return alerts, full_rounds, score_col


def outage_cohorts(labels, flags, windows):
    """Two cohorts, both fixed before running.

    first-look: the order's first eligible snapshot falls inside a block - the strictest reading.
    exposed:    the order has at least one eligible snapshot inside a block for its courier, i.e.
                it could have been alerted while the feed was down, whatever its first snapshot
                was. This is the cohort the recovery question needs: an order that was eligible
                during the blackout and only alerted afterwards is a recovery hit.
    """
    order_courier = flags[["order_id", "courier_id"]].drop_duplicates()
    if order_courier.order_id.duplicated().any():
        raise ValueError("an order maps to more than one courier")
    known_late = labels.loc[labels.late.fillna(False)]
    first = known_late[["order_id", "first_snapshot"]].merge(
        order_courier, on="order_id", how="left", validate="one_to_one"
    )
    inside = []
    for courier_id, group in windows.groupby("courier_id"):
        rows = first.loc[first.courier_id == courier_id]
        if rows.empty:
            continue
        mask = pd.Series(False, index=rows.index)
        for start, end in zip(group.start_snapshot, group.end_snapshot_exclusive):
            mask |= rows.first_snapshot.ge(start) & rows.first_snapshot.lt(end)
        inside.append(rows.loc[mask, "order_id"])
    first_look_ids = pd.Index(pd.concat(inside).unique()) if inside else pd.Index([])

    outage_rows = flags.loc[flags.continuous_outage.astype(bool), ["order_id"]]
    exposed_ids = pd.Index(outage_rows.order_id.unique()).intersection(
        pd.Index(known_late.order_id.unique())
    )
    return first_look_ids, exposed_ids


def run_window(label, bundle, split, with_scores, without_scores, code_dir, budgets, out_path):
    ctx, labels, bench = load_context(bundle, split, code_dir)
    flags = read_parquet_any(os.path.join(bundle, f"{split}_corruption_flags.parquet"))
    windows = read_parquet_any(os.path.join(bundle, f"{split}_outage_windows.parquet"))
    flags = flags[["region_id", "snapshot", "order_id", "courier_id", "continuous_outage"]]
    inside_ids, exposed_ids = outage_cohorts(labels, flags, windows)

    result = {
        "label": label,
        "split": split,
        "protocol": {
            "replay": "A's select_alerts, per (snapshot, region), score desc, order_id asc, one alert per order",
            "outage_round": "the alert row itself carries continuous_outage = True",
            "recovery_hit": "order first eligible inside a block, alert issued at or after the block end",
            "outage_first_look": "known-late orders whose first eligible snapshot falls inside a block",
            "align": "both arms share rows, labels and the same first-eligible snapshot",
        },
        "inputs": {
            "rows": int(len(ctx)),
            "known_late_orders": int(labels.late.fillna(False).sum()),
            "outage_windows": int(len(windows)),
            "outage_first_look_orders": int(len(inside_ids)),
            "outage_exposed_orders": int(len(exposed_ids)),
        },
        "budgets": {},
    }

    for budget in budgets:
        arm = {}
        for arm_name, score_path in (("with", with_scores), ("without", without_scores)):
            alerts, full_rounds, score_col = scored_alerts(ctx, bench, score_path, budget, code_dir)
            flagged = alerts.merge(
                flags, on=["region_id", "snapshot", "order_id"], how="left", validate="one_to_one"
            )
            if flagged.continuous_outage.isna().any():
                raise ValueError("an alert row has no corruption flag")
            during = flagged.loc[flagged.continuous_outage.astype(bool)]
            hits_during = int(during.late.sum())
            hits_after = int(flagged.loc[flagged.late].shape[0]) - hits_during
            in_cohort = flagged.loc[flagged.order_id.isin(inside_ids)]
            cohort_hits = int(in_cohort.late.sum())
            cohort_hits_during = int(
                in_cohort.loc[in_cohort.late & in_cohort.continuous_outage.astype(bool)].shape[0]
            )
            cohort_hits_recovered = cohort_hits - cohort_hits_during
            missing_cohort = int(len(inside_ids) - flagged.order_id.isin(inside_ids).sum())

            exposed = flagged.loc[flagged.order_id.isin(exposed_ids)]
            exposed_hits = int(exposed.late.sum())
            exposed_during = int(
                exposed.loc[exposed.late & exposed.continuous_outage.astype(bool)].shape[0]
            )
            exposed_recovered = exposed_hits - exposed_during
            exposed_never = int(len(exposed_ids) - flagged.order_id.isin(exposed_ids).sum())
            arm[arm_name] = {
                "score_column": score_col,
                "alerts": int(len(alerts)),
                "alerts_during_outage": int(len(during)),
                "hits_during_outage": hits_during,
                "hits_outside_outage": hits_after,
                "precision_during_outage_pct": round(100.0 * hits_during / len(during), 4) if len(during) else None,
                "cohort_alerts": int(len(in_cohort)),
                "cohort_hits": cohort_hits,
                "cohort_hits_during_block": cohort_hits_during,
                "cohort_hits_after_block": cohort_hits_recovered,
                "cohort_never_alerted": missing_cohort,
                "exposed_hits": exposed_hits,
                "exposed_hits_during_block": exposed_during,
                "exposed_hits_after_block": exposed_recovered,
                "exposed_never_alerted": exposed_never,
            }
        denom = len(inside_ids)
        with_arm, without_arm = arm["with"], arm["without"]
        arm["cohort"] = {
            "denominator": denom,
            "with_hits": with_arm["cohort_hits"],
            "without_hits": without_arm["cohort_hits"],
            "with_coverage_pct": round(100.0 * with_arm["cohort_hits"] / denom, 4) if denom else None,
            "without_coverage_pct": round(100.0 * without_arm["cohort_hits"] / denom, 4) if denom else None,
            "net": with_arm["cohort_hits"] - without_arm["cohort_hits"],
            "gap_pp": round(
                100.0 * (with_arm["cohort_hits"] - without_arm["cohort_hits"]) / denom, 4
            ) if denom else None,
            "during_block_net": with_arm["cohort_hits_during_block"] - without_arm["cohort_hits_during_block"],
            "after_block_net": with_arm["cohort_hits_after_block"] - without_arm["cohort_hits_after_block"],
        }
        arm["during_outage_gap_precision_pp"] = round(
            (with_arm["precision_during_outage_pct"] or 0.0)
            - (without_arm["precision_during_outage_pct"] or 0.0), 4
        )
        exposed_denom = len(exposed_ids)
        arm["cohort_exposed"] = {
            "denominator": exposed_denom,
            "with_hits": with_arm["exposed_hits"],
            "without_hits": without_arm["exposed_hits"],
            "with_coverage_pct": round(100.0 * with_arm["exposed_hits"] / exposed_denom, 4) if exposed_denom else None,
            "without_coverage_pct": round(100.0 * without_arm["exposed_hits"] / exposed_denom, 4) if exposed_denom else None,
            "net": with_arm["exposed_hits"] - without_arm["exposed_hits"],
            "gap_pp": round(
                100.0 * (with_arm["exposed_hits"] - without_arm["exposed_hits"]) / exposed_denom, 4
            ) if exposed_denom else None,
            "during_block_net": with_arm["exposed_hits_during_block"] - without_arm["exposed_hits_during_block"],
            "after_block_net": with_arm["exposed_hits_after_block"] - without_arm["exposed_hits_after_block"],
        }
        result["budgets"][str(budget)] = arm

    with open(out_path, "w", encoding="utf-8") as handle:
        json.dump(result, handle, ensure_ascii=False, indent=2)
    print(f"wrote {out_path}")
    for budget in budgets:
        block = result["budgets"][str(budget)]
        print(
            f"K={budget}: outage-first-look orders {block['cohort']['denominator']}, "
            f"with {block['cohort']['with_hits']} / without {block['cohort']['without_hits']} "
            f"({block['cohort']['gap_pp']:+.2f} pp); exposed {block['cohort_exposed']['denominator']}, "
            f"with {block['cohort_exposed']['with_hits']} / without {block['cohort_exposed']['without_hits']} "
            f"({block['cohort_exposed']['gap_pp']:+.2f} pp, during {block['cohort_exposed']['during_block_net']:+d}, "
            f"after {block['cohort_exposed']['after_block_net']:+d}); alerts during outage "
            f"{block['with']['alerts_during_outage']} vs {block['without']['alerts_during_outage']}"
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--window", choices=["validation", "test"], required=True)
    parser.add_argument("--bundle", required=True, help="bundle directory holding snapshots, outcomes and flags")
    parser.add_argument("--with-scores", required=True)
    parser.add_argument("--without-scores", required=True)
    parser.add_argument("--code-dir", required=True, help="directory holding pickup_benchmark.py and pickup_pilot.py")
    parser.add_argument("--label", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--budgets", default="5,10,20")
    args = parser.parse_args()
    budgets = [int(x) for x in args.budgets.split(",")]
    run_window(
        args.label, args.bundle, "validation" if args.window == "validation" else "test",
        args.with_scores, args.without_scores, args.code_dir, budgets, args.out,
    )


if __name__ == "__main__":
    main()
