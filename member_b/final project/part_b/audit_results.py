"""Check the saved B experiment against the raw data and the saved model, without training."""

import argparse
import hashlib
import json
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd


HERE = Path(__file__).resolve().parent
ORIGIN = pd.Timestamp("2022-01-01")
CADENCE, MIN_LEAD, CAPACITY = 30, 15, 5
TRAIN = ("2022-06-03", "2022-06-17")
WEEKS = {"june": ("2022-06-17", "2022-06-24"), "july": ("2022-07-08", "2022-07-15")}
REFERENCE = {"june": (4930, 2400, 2690), "july": (1046, 832, 898)}
SOURCE_TIMES = {"accept_time": "accept", "pickup_time": "pickup", "time_window_start": "start", "time_window_end": "end"}
SAVED_FIELDS = ["order_id", "region_id", "snapshot", "accept", "end", "pickup", "late"]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def as_minutes(times):
    return ((times - ORIGIN) // pd.Timedelta(minutes=1)).astype(np.int32)


def raw_orders(path):
    fields = ["order_id", "region_id", "courier_id", "aoi_type", "lng", "lat"]
    data = pd.read_parquet(path, columns=fields + list(SOURCE_TIMES)).rename(columns=SOURCE_TIMES)
    require(data.order_id.is_unique and not data.isna().any().any(), "Raw order ID or null check failed")
    for field in SOURCE_TIMES.values():
        times = pd.to_datetime("2022-" + data[field], format="%Y-%m-%d %H:%M:%S")
        require((times.dt.second == 0).all(), f"{field} is not minute-aligned")
        data[field] = as_minutes(times)
    require(((data.accept <= data.pickup) & (data.start <= data.end)).all(), "Invalid raw time ordering")
    data["late"] = data.pickup > data.end
    return data


def scan_snapshots(orders, rounds):
    """Apply the eligibility conditions directly at each decision time."""
    snapshots = []
    for instant in rounds:
        eligible = (orders.accept <= instant) & (orders.pickup > instant) & (orders.end >= instant + MIN_LEAD)
        if eligible.any():
            snapshots.append(orders.loc[eligible].assign(snapshot=np.int32(instant)))
    return pd.concat(snapshots, ignore_index=True)


def pending_count(orders, rows, rounds):
    """Aggregate each order's arrival and completion on the first round at or after the event."""
    couriers, indices = np.unique(orders.courier_id.to_numpy(), return_inverse=True)
    accepted = np.searchsorted(rounds, orders.accept.to_numpy(), side="left")
    completed = np.searchsorted(rounds, orders.pickup.to_numpy(), side="left")
    delta = np.zeros((len(couriers), len(rounds) + 1), dtype=np.int32)
    np.add.at(delta, (indices, accepted), 1)
    np.add.at(delta, (indices, completed), -1)
    counts = delta.cumsum(axis=1)
    courier = np.searchsorted(couriers, rows.courier_id.to_numpy())
    at_round = np.searchsorted(rounds, rows.snapshot.to_numpy())
    result = counts[courier, at_round]
    require((result >= 1).all(), "A candidate must be present in the courier workload")
    return result


def predict_remaining(model, orders, rows, rounds):
    snapshot_day = (ORIGIN + pd.to_timedelta(rows.snapshot, unit="min")).dt
    features = pd.DataFrame({
        "region_id": rows.region_id,
        "courier_id": rows.courier_id,
        "aoi_type": rows.aoi_type,
        "lng": rows.lng,
        "lat": rows.lat,
        "snapshot_minute_of_day": snapshot_day.hour * 60 + snapshot_day.minute,
        "weekday": snapshot_day.day_of_week,
        "accept_minute_of_day": rows.accept % (24 * 60),
        "minutes_since_accept": rows.snapshot - rows.accept,
        "minutes_to_window_start": rows.start - rows.snapshot,
        "minutes_to_deadline": rows.end - rows.snapshot,
        "window_length_minutes": rows.end - rows.start,
        "courier_pending": pending_count(orders, rows, rounds),
    }, dtype=np.float32)
    require(set(model.feature_name()) == set(features), "Model contains unexpected or missing features")
    remaining = model.predict(features[model.feature_name()], num_threads=4, validate_features=True)
    require(np.isfinite(remaining).all(), "Invalid ETA predictions")
    return np.maximum(remaining, 0)


def expected_alerts(rows, priorities):
    """Replay independently using ordered region groups and an alerted-ID set."""
    alerted_ids = set()
    indexes = []
    for _, group in rows.groupby(["snapshot", "region_id"], sort=True):
        fresh = group[group.order_id.map(lambda order_id: order_id not in alerted_ids)]
        selected = fresh.sort_values([priorities, "order_id"]).head(CAPACITY)
        indexes.extend(selected.index)
        alerted_ids.update(selected.order_id)
    return rows.loc[indexes].reset_index(drop=True)


def check_numbers(actual, expected, label):
    for field, value in expected.items():
        saved = actual[field]
        matches = bool(np.isclose(saved, value, rtol=1e-12, atol=1e-12)) if isinstance(value, float) else saved == value
        require(matches, f"{label} {field}: saved {saved!r}, recomputed {value!r}")


def check_alerts(rows, saved, expected, result, label):
    pd.testing.assert_frame_equal(saved[SAVED_FIELDS], expected[SAVED_FIELDS], check_dtype=False)
    require(saved.order_id.is_unique, f"{label} repeated an alert")
    group_sizes = saved.groupby(["snapshot", "region_id"]).size()
    require(group_sizes.le(CAPACITY).all(), f"{label} exceeded capacity")
    require(((saved.accept <= saved.snapshot) & (saved.snapshot < saved.pickup) & (saved.end >= saved.snapshot + MIN_LEAD)).all(),
            f"{label} alerted an ineligible order")
    if "predicted_lateness_min" in saved:
        np.testing.assert_allclose(saved.predicted_lateness_min, -expected.eta_rank, rtol=1e-12, atol=1e-12)

    cohort = rows.drop_duplicates("order_id").set_index("order_id")
    hit = saved.loc[saved.pickup > saved.end]
    check_numbers(result, {
        "alerts": len(saved),
        "rounds_using_all_slots": int(group_sizes.eq(CAPACITY).sum()),
        "identified_late": len(hit),
        "coverage": len(hit) / int(cohort.late.sum()),
        "precision": len(hit) / len(saved),
        "median_lead_minutes": float((hit.end - hit.snapshot).median()),
    }, label)
    day = (ORIGIN + pd.to_timedelta(cohort.snapshot, unit="min")).dt.strftime("%m-%d")
    denominators = day[cohort.late].value_counts()
    hits = day.loc[hit.order_id.to_numpy()].value_counts()
    daily = [dict(date=date, eligible_late=int(denominators.get(date, 0)), identified_late=int(hits.get(date, 0)))
             for date in sorted(day.unique())]
    require(result["daily"] == daily, f"{label} daily counts differ from raw-data recomputation")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=HERE.parent / "0000 (1).parquet")
    parser.add_argument("--results", type=Path, default=HERE / "results")
    args = parser.parse_args()
    report = json.loads((args.results / "metrics.json").read_text(encoding="utf-8"))
    with args.data.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    require(report["data_sha256"] == digest, "Parquet SHA-256 differs from the training run")
    check_numbers(report, {"budget_per_region_round": CAPACITY, "snapshot_minutes": CADENCE, "minimum_lead_minutes": MIN_LEAD}, "protocol")

    orders = raw_orders(args.data)
    require(len(orders) == report["source_orders"], "Source row count differs")
    train_lo, train_hi = as_minutes(pd.to_datetime(list(TRAIN)))
    train = orders[orders.accept.between(train_lo, train_hi - 1) & orders.pickup.lt(train_hi)]
    train_rows = scan_snapshots(train, np.arange(train_lo, train_hi, CADENCE))
    check_numbers(report["train"], {
        "dates_start_inclusive_end_exclusive": list(TRAIN),
        "orders_in_cohort": len(train),
        "candidate_rows": len(train_rows),
        "eligible_late": int(train_rows.drop_duplicates("order_id").late.sum()),
    }, "training cohort")
    train_ids = pd.Index(train_rows.order_id.unique())
    del train_rows
    model_text = (args.results / "lightgbm_eta.txt").read_text(encoding="utf-8")
    model = lgb.Booster(model_str=model_text)
    require(model.num_trees() == report["model"]["trees"], "Exported tree count differs")
    require(model.feature_name() == report["model"]["feature_names"], "Exported model features differ")

    audit = {"status": "passed", "data_sha256": digest, "checks": [
        "Raw source SHA-256, order ID uniqueness, full-minute timestamps and time ordering",
        "Train snapshot count and label cutoff, with no order overlap with either evaluation week",
        "All candidate windows, all saved model predictions used for ranking, and both complete alert histories",
        "Alert capacity, order deduplication, daily counts, coverage, precision and deadline lead time",
        "Reference eligible-late and EDF hit counts match both weeks",
    ], "weeks": {}}
    for week, dates in WEEKS.items():
        recorded = report["weeks"][week]
        start, stop = as_minutes(pd.to_datetime(list(dates)))
        rounds = np.arange(start, stop, CADENCE)
        cohort = orders[(orders.accept < stop) & (orders.pickup >= start)]
        rows = scan_snapshots(cohort, rounds)
        require(not rows.order_id.isin(train_ids).any(), f"{week} shares training order IDs")
        eligible = rows.drop_duplicates("order_id")
        check_numbers(recorded, {
            "dates_start_inclusive_end_exclusive": list(dates),
            "orders_in_cohort": len(cohort),
            "late_orders_in_cohort": int(cohort.late.sum()),
            "carry_in_orders": int((cohort.accept < start).sum()),
            "orders_picked_up_at_or_after_end": int((cohort.pickup >= stop).sum()),
            "candidate_rows": len(rows),
            "region_rounds_with_candidates": rows.groupby(["snapshot", "region_id"]).ngroups,
            "eligible_orders": len(eligible),
            "eligible_late": int(eligible.late.sum()),
        }, week)
        remaining = predict_remaining(model, cohort, rows, rounds)
        error = remaining - (rows.pickup.to_numpy() - rows.snapshot.to_numpy())
        check_numbers(recorded["eta_error_on_candidate_snapshots"], {
            "count": len(rows), "mae_minutes": float(np.abs(error).mean()),
            "rmse_minutes": float(np.sqrt(np.square(error).mean())), "mean_error_minutes": float(error.mean()),
        }, f"{week} ETA errors")
        rows["eta_rank"] = rows.end - rows.snapshot - remaining
        for method, priority in [("earliest_deadline", "end"), ("lightgbm_eta_regressor", "eta_rank")]:
            saved = pd.read_parquet(args.results / f"{week}_{method}_alerts.parquet")
            require(("predicted_lateness_min" in saved.columns) == (priority == "eta_rank"), f"{week} {method} score field differs")
            check_alerts(rows, saved, expected_alerts(rows, priority), recorded[method], f"{week} {method}")

        eligible_ref, edf_ref, eta_ref = REFERENCE[week]
        edf = recorded["earliest_deadline"]
        eta = recorded["lightgbm_eta_regressor"]
        require((recorded["eligible_late"], edf["identified_late"]) == (eligible_ref, edf_ref), f"{week} reference cohort or EDF hits differ")
        audit["weeks"][week] = {
            "candidate_snapshots_checked": len(rows),
            "edf_alert_rows_checked": edf["alerts"],
            "eta_alert_rows_checked": eta["alerts"],
            "eta_additional_hits_vs_edf": eta["identified_late"] - edf["identified_late"],
            "eta_coverage_change_vs_edf_percentage_points": (eta["coverage"] - edf["coverage"]) * 100,
            "eta_hit_count_difference_from_reference": eta["identified_late"] - eta_ref,
        }
        print(f"{week}: checked {len(rows):,} predictions and {edf['alerts'] + eta['alerts']:,} alerts", flush=True)
    (args.results / "audit.json").write_text(json.dumps(audit, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print("Audit passed.")


if __name__ == "__main__":
    main()
