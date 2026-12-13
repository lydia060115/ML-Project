"""Build and audit the two frozen windows and generate only their selection views."""

import logging
import subprocess

import numpy as np
import pandas as pd

from audit_support import HERE, KEYS, ordered_key_hash, read_json, sha256, write_json
from optimization_support import cases, case_name, check_keys, checkpoint, check_views, code_hashes


# Independent audit counts from the approved stage 0 report. The output uses
# measured values, and any disagreement with these counts stops the run.
AUDIT = {
    "window_1": dict(train_rows=3216535, train_orders=430426, train_positive_rows=157350,
                     train_positive_orders=16830, validation_rows=2237927, candidate_orders=284225,
                     known_late=4006, unknown=566, carry_in=549, open_at_end=573,
                     train_last_pickup="2022-07-15 23:32:00"),
    "window_2": dict(train_rows=5453640, train_orders=714095, train_positive_rows=202690,
                     train_positive_orders=20846, validation_rows=2568244, candidate_orders=323731,
                     known_late=7218, unknown=560, carry_in=566, open_at_end=567,
                     train_last_pickup="2022-08-19 21:56:00"),
}


def check_temporal_orders(train_ids, validation_ids, pickup, cutoff):
    overlap = len(train_ids.intersection(validation_ids))
    if overlap or not pickup.lt(cutoff).all():
        raise ValueError("Training and evaluation population or label cutoff conflict")
    return overlap


def write_window(out, raw, identities, a, w, plan, paths):
    train_start = pd.Timestamp(w["train_start_inclusive"])
    cutoff = pd.Timestamp(w["train_cutoff_exclusive"])
    start = pd.Timestamp(w["validation_start_inclusive"])
    end = pd.Timestamp(w["validation_end_exclusive"])
    if start != cutoff:
        raise ValueError("Training cutoff and validation start do not coincide")

    before = raw.loc[raw.accept_time.lt(cutoff)].copy()
    eligible, train_audit = a.prepare_period(before, train_start, cutoff)
    before["pickup_time"] = before.pickup_time.where(before.pickup_time.lt(cutoff))
    train = a.snapshots(eligible, (train_start, cutoff))
    a.attach_workload(train, before, train_start, cutoff)
    future_cut = raw.loc[raw.accept_time.lt(end)].copy()
    future_cut["pickup_time"] = future_cut.pickup_time.where(future_cut.pickup_time.lt(end))
    valid, outcomes, val_audit = a.build_candidates(future_cut, start, end)
    a.attach_workload(valid, future_cut, start, end)
    del before, future_cut, eligible

    all_columns = list(dict.fromkeys(KEYS + plan["layout"]["features"]))
    train = train[all_columns + ["late", "pickup_eta_target"]]
    valid = valid[all_columns]
    clean_reference = pd.read_parquet(paths["clean_train"])
    cutoff_seconds = cutoff.value // 10**9
    known_at = clean_reference.snapshot + np.rint(clean_reference.pickup_eta_target * 60).astype("int64")
    projection = clean_reference.loc[known_at.lt(cutoff_seconds), train.columns].reset_index(drop=True)
    if not train.equals(projection):
        raise ValueError("Clean reconstruction disagrees with A's cutoff-aligned training table")
    del clean_reference, projection
    if w["id"] == "window_2":
        if (not valid.equals(pd.read_parquet(paths["clean_validation"], columns=all_columns))
                or not outcomes.equals(pd.read_parquet(paths["clean_outcomes"]))):
            raise ValueError("Shared validation reconstruction differs from A's release")

    check_keys(train)
    check_keys(valid)
    train_dates = pd.to_datetime(train.snapshot, unit="s")
    valid_dates = pd.to_datetime(valid.snapshot, unit="s")
    first = valid.groupby("order_id", sort=False).snapshot.min()
    if (not (train_dates.ge(train_start) & train_dates.lt(cutoff)).all()
            or not (valid_dates.ge(start) & valid_dates.lt(end)).all()
            or outcomes.order_id.isna().any() or not outcomes.order_id.is_unique
            or not first.reindex(outcomes.order_id).eq(outcomes.set_index("order_id").first_snapshot).all()):
        raise ValueError("Out-of-period rows or inconsistent order cohorts")
    if not (train.remaining.ge(15).all() and valid.remaining.ge(15).all()):
        raise ValueError("Candidate failed A's minimum lead rule")
    if (not train.region_id.eq(train.order_id.map(identities.region_id)).all()
            or not valid.region_id.eq(valid.order_id.map(identities.region_id)).all()):
        raise ValueError("Order identity does not map to a single canonical region")
    if (not train.late.isin([False, True]).all()
            or not outcomes.late.notna().eq(outcomes.label_known).all()):
        raise ValueError("Invalid training label or unknown outcome encoding")
    train_ids = pd.Index(train.order_id.unique())
    pickup = identities.pickup_time.reindex(train_ids)
    overlap = check_temporal_orders(train_ids, outcomes.order_id, pickup, cutoff)
    if len(first) != len(outcomes):
        raise ValueError("Validation candidates and outcomes cover different orders")
    late_by_order = identities.pickup_time.gt(identities.time_window_end)
    if not train.late.eq(train.order_id.map(late_by_order)).all():
        raise ValueError("Training labels disagree with raw pickup and deadline")
    measured = dict(train_rows=len(train), train_orders=len(train_ids),
                    train_positive_rows=int(train.late.sum()), train_positive_orders=train.loc[train.late, "order_id"].nunique(),
                    validation_rows=len(valid), candidate_orders=len(outcomes), known_late=int(outcomes.late.sum()),
                    unknown=int((~outcomes.label_known).sum()), carry_in=val_audit["eligible_orders_accepted_before_start"],
                    open_at_end=val_audit["eligible_orders_without_pickup_observed_before_end"],
                    train_last_pickup=str(pickup.max()))
    if measured != AUDIT[w["id"]]:
        raise ValueError(f"Window disagrees with the approved stage 0 data audit: {measured}")
    categories = train.region_id.unique().tolist()
    if not valid.region_id.isin(categories).all():
        raise ValueError("Validation contains a region absent from the current training window")
    train.to_parquet(out / "train_snapshots.parquet", index=False)
    valid.to_parquet(out / "validation_snapshots.parquet", index=False)
    outcomes.to_parquet(out / "validation_outcomes.parquet", index=False)
    write_json(out / "audit.json", {
        "period": w, **measured, "train_negative_rows": len(train)-measured["train_positive_rows"],
        "validation_known_nonlate": len(outcomes)-measured["known_late"]-measured["unknown"],
        "train_dates": [str(train_dates.min()), str(train_dates.max())],
        "validation_dates": [str(valid_dates.min()), str(valid_dates.max())],
        "first_training_pickup": str(pickup.min()), "train_validation_order_overlap": overlap,
        "region_categories": categories, "training_population": train_audit, "validation_population": val_audit,
        "train_key_sha256": ordered_key_hash(train), "validation_key_sha256": ordered_key_hash(valid),
        "raw_duplicate_order_rows": 0, "feature_allowlist": plan["layout"]["features"],
    })


def make_corruption(stage, source, split, scenario, seed, python, paths, compare):
    command = [str(python), "-X", "utf8", "-B", str(HERE / "generate_window_view.py"),
               "--source", str(source), "--output", str(stage), "--split", split,
               "--scenario", scenario, "--seed", str(seed)]
    completed = subprocess.run(command, check=False, capture_output=True, text=True, encoding="utf-8")
    if completed.stdout.strip():
        logging.info("%s", completed.stdout.strip())
    if completed.stderr.strip():
        logging.warning("%s", completed.stderr.strip())
    completed.check_returncode()
    clean = pd.read_parquet(source)
    view = pd.read_parquet(stage / source.name)
    check_views(clean, view)
    flags = pd.read_parquet(stage / f"{split}_corruption_flags.parquet")
    if not flags[KEYS].equals(clean[KEYS]):
        raise ValueError("Corruption flags changed candidate keys")
    if compare:
        if (not view.equals(pd.read_parquet(paths["mixed_validation"], columns=list(clean.columns)))
                or not flags.equals(pd.read_parquet(paths["mixed_flags"]))):
            raise ValueError("Shared moderate Mixed input differs from stage 1")
    mask = flags.continuous_outage.to_numpy()
    if not view.loc[mask, ["waiting", "courier_open_orders"]].isna().all().all():
        raise ValueError("An outage did not blank both fields")
    if scenario == "noise_only" and view[["waiting", "courier_open_orders"]].isna().any().any():
        raise ValueError("Noise-only view contains missing values")
    write_json(stage / "validation.json", {
        "rows": len(view), "ordered_key_sha256": ordered_key_hash(view),
        "protected_fields_exact": True, "outage_rows": int(mask.sum()),
        "missing_waiting": int(view.waiting.isna().sum()), "missing_workload": int(view.courier_open_orders.isna().sum()),
        "same_as_historical_mixed": True if compare else None,
    })


def prepare(run, plan, plan_hash, paths, a, model_env, corruption_python, corruption_env):
    inputs = {key: sha256(paths[key]) for key in (
        "raw_shanghai", "a_grader", "a_helper", "clean_train", "clean_validation", "clean_outcomes")}
    clean_sig = {"plan": plan_hash, "environment": model_env, "inputs": inputs,
                 "code": code_hashes("prepare_windows.py", "audit_support.py", "optimization_support.py")}
    raw = a.load_orders(paths["raw_shanghai"], anchor_year=plan["data_year"])
    if raw.order_id.isna().any() or not raw.order_id.is_unique:
        raise ValueError("The source contains invalid order identities")
    identities = raw.set_index("order_id")
    for w in plan["windows"]:
        root = run / w["id"]
        clean = root / "data" / "clean"
        fixed = checkpoint(clean, {**clean_sig, "window": w},
                           lambda out: write_window(out, raw, identities, a, w, plan, paths))
        audit = read_json(clean / "audit.json")
        common = {"plan": plan_hash, "environment": corruption_env, "generator": sha256(paths["corruption_generator"]),
                  "raw": inputs["raw_shanghai"], "code": code_hashes(
                      "generate_window_view.py", "prepare_windows.py", "audit_support.py", "optimization_support.py")}
        if w["id"] == "window_1":
            source = clean / "train_snapshots.parquet"
            seed = plan["phase_1"]["reference_view"]["seed"]
            checkpoint(root / "data" / "mixed_train",
                       {**common, "split": "train", "seed": seed, "source": fixed["files"][source.name],
                        "keys": audit["train_key_sha256"]},
                       lambda out: make_corruption(out, source, "train", "mixed_corruption",
                                                   seed, corruption_python, paths, False))
        source = clean / "validation_snapshots.parquet"
        for scenario, seed in cases(plan, w["id"]):
            if scenario == "clean":
                continue
            reference = plan["phase_1"]["reference_view"]
            compare = w["id"] == "window_2" and scenario == reference["scenario"] and seed == reference["seed"]
            checkpoint(root / "views" / case_name(scenario, seed),
                       {**common, "split": "validation", "scenario": scenario, "seed": seed,
                        "source": fixed["files"][source.name], "keys": audit["validation_key_sha256"],
                        "reference": sha256(paths["mixed_validation"]) if compare else None},
                       lambda out: make_corruption(out, source, "validation", scenario,
                                                   seed, corruption_python, paths, compare))
