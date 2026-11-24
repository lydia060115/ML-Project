"""Train the B pickup ETA regressor and replay a fixed alert budget."""

import argparse
import hashlib
import json
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd
import pyarrow


HERE = Path(__file__).resolve().parent
ORIGIN = pd.Timestamp("2022-01-01")  # source wall-clock time (China Standard Time)
ROUND = 30
BUDGET = 5
MIN_LEAD = 15
TRAIN = ("2022-06-03", "2022-06-17")
TESTS = {
    "june": ("2022-06-17", "2022-06-24"),
    "july": ("2022-07-08", "2022-07-15"),
}
CATEGORICAL = ["region_id", "courier_id", "aoi_type"]
MODEL_PARAMS = dict(
    objective="regression", metric="rmse", learning_rate=0.05,
    num_leaves=31, min_data_in_leaf=100, seed=42, deterministic=True,
    force_col_wise=True, num_threads=4, verbosity=-1,
)
TREES = 200
TIMES = dict(accept="accept_time", pickup="pickup_time", start="time_window_start", end="time_window_end")
COLUMNS = ["order_id", *CATEGORICAL, "city", "lng", "lat", *TIMES.values()]


def minute(value):
    return int((pd.Timestamp(value) - ORIGIN) / pd.Timedelta(minutes=1))


def read_orders(path):
    orders = pd.read_parquet(path, columns=COLUMNS)
    if orders[COLUMNS].isna().any().any() or not orders.order_id.is_unique:
        raise ValueError("Missing required fields or duplicate order IDs in source")
    if orders.city.unique().tolist() != ["Shanghai"]:
        raise ValueError("Expected the Shanghai subset of LaDe-P")
    for name, source in TIMES.items():
        t = pd.to_datetime("2022-" + orders.pop(source), format="%Y-%m-%d %H:%M:%S", errors="raise")
        if (t.dt.second != 0).any():
            raise ValueError(f"The source field {source} is not minute-aligned")
        orders[name] = ((t - ORIGIN) / pd.Timedelta(minutes=1)).astype(np.int32)
    if (orders.pickup < orders.accept).any() or (orders.end < orders.start).any():
        raise ValueError("Pickup before acceptance or reversed service window")
    return orders.drop(columns="city")


def candidate_rows(orders, dates, training=False):
    lo, hi = map(minute, dates)
    if training:
        cohort = orders[(orders.accept >= lo) & (orders.accept < hi) & (orders.pickup < hi)]
    else:
        cohort = orders[(orders.accept < hi) & (orders.pickup >= lo)]
    first = np.maximum((cohort.accept.to_numpy() + ROUND - 1) // ROUND * ROUND, lo)
    # Exclusive bound: an order is eligible exactly 15 minutes before its deadline.
    stop = np.minimum(np.minimum(cohort.pickup.to_numpy(), cohort.end.to_numpy() - MIN_LEAD + 1), hi)
    counts = np.maximum((stop - first + ROUND - 1) // ROUND, 0)
    idx = np.repeat(np.arange(len(cohort)), counts)
    offsets = np.arange(int(counts.sum())) - np.repeat(np.cumsum(counts) - counts, counts)
    rows = cohort.iloc[idx].reset_index(drop=True)
    rows["snapshot"] = (first[idx] + offsets * ROUND).astype(np.int32)
    rows["late"] = rows.pickup > rows.end
    assert ((rows.accept <= rows.snapshot) & (rows.snapshot < rows.pickup) & (rows.end - rows.snapshot >= MIN_LEAD)).all()
    assert rows.snapshot.between(lo, hi - 1).all() and (rows.snapshot % ROUND == 0).all()
    assert not rows.duplicated(["order_id", "snapshot"]).any()
    if training:
        assert (rows.accept >= lo).all() and (rows.pickup < hi).all()
    eligible = rows.drop_duplicates("order_id")
    info = {
        "orders_in_cohort": len(cohort),
        "late_orders_in_cohort": int((cohort.pickup > cohort.end).sum()),
        "carry_in_orders": int((cohort.accept < lo).sum()),
        "orders_picked_up_at_or_after_end": int((cohort.pickup >= hi).sum()),
        "candidate_rows": len(rows),
        "region_rounds_with_candidates": len(rows[["region_id", "snapshot"]].drop_duplicates()),
        "eligible_orders": len(eligible),
        "eligible_late": int(eligible.late.sum()),
    }
    return rows, info


class Workload:
    """Historical event counter; includes still-open orders whose deadline has passed."""

    STRIDE = 1_000_000

    def __init__(self, orders):
        base = orders.courier_id.to_numpy(dtype=np.int64) * self.STRIDE
        assert (orders.courier_id >= 0).all() and (orders.accept >= 0).all() and (orders.pickup < self.STRIDE).all()
        self.accepts = np.sort(base + orders.accept.to_numpy())
        self.pickups = np.sort(base + orders.pickup.to_numpy())

    def pending(self, courier_id, snapshot):
        query = courier_id.to_numpy(dtype=np.int64) * self.STRIDE + snapshot.to_numpy()
        # Each preceding courier has the same total accept and pickup count, so its prefix cancels.
        return np.searchsorted(self.accepts, query, side="right") - np.searchsorted(self.pickups, query, side="right")


def features(rows, load):
    x = rows[[*CATEGORICAL, "lng", "lat"]].copy()
    x["snapshot_minute_of_day"] = rows.snapshot % 1440
    x["weekday"] = (rows.snapshot // 1440 + ORIGIN.weekday()) % 7
    x["accept_minute_of_day"] = rows.accept % 1440
    x["minutes_since_accept"] = rows.snapshot - rows.accept
    x["minutes_to_window_start"] = rows.start - rows.snapshot
    x["minutes_to_deadline"] = rows.end - rows.snapshot
    x["window_length_minutes"] = rows.end - rows.start
    x["courier_pending"] = load.pending(rows.courier_id, rows.snapshot)
    assert (x.courier_pending >= 1).all()
    return x.astype(np.float32)


def replay(rows, score=None):
    """Emit alerts in time order; each order takes at most one slot across the week."""
    cols = ["order_id", "region_id", "snapshot", "accept", "end", "pickup", "late"]
    ranked = rows[cols].copy()
    keys, ascending = ["snapshot", "region_id"], [True, True]
    if score is not None:
        assert len(score) == len(ranked) and np.isfinite(score).all()
        ranked["predicted_lateness_min"] = score
        keys += ["predicted_lateness_min"]
        ascending += [False]
    if score is None:
        keys += ["end"]
        ascending += [True]
    ranked = ranked.sort_values(keys + ["order_id"], ascending=ascending + [True])
    if ranked.empty:
        return ranked

    groups = ranked[["snapshot", "region_id"]].to_numpy()
    boundaries = np.flatnonzero(np.any(groups[1:] != groups[:-1], axis=1)) + 1
    orders = ranked.order_id.to_numpy()
    seen = set()
    selected = []
    for first, stop in zip(np.r_[0, boundaries], np.r_[boundaries, len(ranked)]):
        used = 0
        for pos in range(first, stop):
            order = orders[pos]
            if order in seen:
                continue
            seen.add(order)
            selected.append(pos)
            used += 1
            if used == BUDGET:
                break
    alerts = ranked.iloc[selected].reset_index(drop=True)
    assert alerts.order_id.is_unique
    assert alerts.groupby(["region_id", "snapshot"]).size().le(BUDGET).all()
    return alerts


def summarize(rows, alerts):
    # Daily order cohort uses first eligible snapshot, so cross-midnight orders count once.
    cohort = rows.sort_values("snapshot").drop_duplicates("order_id").set_index("order_id")
    late_cohort = cohort[cohort.late]
    hits = alerts[alerts.late]
    lead = hits.end - hits.snapshot
    n, eligible, count = len(alerts), len(late_cohort), len(hits)
    assert count <= eligible and set(hits.order_id).issubset(late_cohort.index)
    assert (lead >= MIN_LEAD).all()
    daily = pd.DataFrame({
        "day": (cohort.snapshot.to_numpy() // 1440),
        "eligible_late": cohort.late.to_numpy(dtype=int),
        "identified_late": cohort.index.isin(hits.order_id).astype(int),
    }).groupby("day", as_index=False).sum()
    daily["date"] = [(ORIGIN + pd.Timedelta(days=int(day))).strftime("%m-%d") for day in daily.pop("day")]
    assert int(daily.eligible_late.sum()) == eligible and int(daily.identified_late.sum()) == count
    return {
        "alerts": n,
        "rounds_using_all_slots": int(alerts.groupby(["region_id", "snapshot"]).size().eq(BUDGET).sum()),
        "identified_late": count,
        "coverage": count / eligible if eligible else None,
        "precision": count / n if n else None,
        "median_lead_minutes": float(lead.median()) if count else None,
        "daily": daily[["date", "eligible_late", "identified_late"]].to_dict(orient="records"),
    }


def eta_metrics(rows, remaining):
    error = remaining - (rows.pickup - rows.snapshot).to_numpy()
    return dict(
        count=len(error), mae_minutes=float(np.abs(error).mean()),
        rmse_minutes=float(np.sqrt(np.square(error).mean())),
        mean_error_minutes=float(error.mean()),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=HERE.parent / "0000 (1).parquet")
    parser.add_argument("--output", type=Path, default=HERE / "results")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    with args.data.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()

    orders = read_orders(args.data)
    load = Workload(orders)
    train, train_info = candidate_rows(orders, TRAIN, training=True)
    x_train = features(train, load)
    target = train.pickup - train.snapshot
    print(f"Training LightGBM on {len(train):,} snapshots", flush=True)
    model = lgb.train(MODEL_PARAMS, lgb.Dataset(x_train, label=target, categorical_feature=CATEGORICAL), num_boost_round=TREES)
    # Use Python's Unicode path handling on Windows.
    (args.output / "lightgbm_eta.txt").write_text(model.model_to_string(), encoding="utf-8")
    report = {
        "data_file": args.data.name, "data_sha256": digest, "source_orders": len(orders),
        "dependency_versions": {"lightgbm": lgb.__version__, "numpy": np.__version__, "pandas": pd.__version__, "pyarrow": pyarrow.__version__},
        "budget_per_region_round": BUDGET, "snapshot_minutes": ROUND, "minimum_lead_minutes": MIN_LEAD,
        "train": {"dates_start_inclusive_end_exclusive": TRAIN, **train_info},
        "model": {"feature_names": model.feature_name(), "params": MODEL_PARAMS, "trees": model.current_iteration()},
        "weeks": {},
    }
    train_ids = pd.Index(train.order_id.unique())
    del train, x_train, target

    for name, dates in TESTS.items():
        rows, info = candidate_rows(orders, dates)
        assert not rows.order_id.isin(train_ids).any()
        print(f"{name}: {len(rows):,} candidate snapshots", flush=True)
        remaining = np.maximum(model.predict(features(rows, load)), 0)
        score = remaining - (rows.end - rows.snapshot).to_numpy()
        week = {"dates_start_inclusive_end_exclusive": dates, **info, "eta_error_on_candidate_snapshots": eta_metrics(rows, remaining)}
        for method, scores in (("earliest_deadline", None), ("lightgbm_eta_regressor", score)):
            alerts = replay(rows, scores)
            week[method] = summarize(rows, alerts)
            alerts.to_parquet(args.output / f"{name}_{method}_alerts.parquet", index=False)
        report["weeks"][name] = week
    (args.output / "metrics.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(f"Wrote {args.output / 'metrics.json'}", flush=True)


if __name__ == "__main__":
    main()
