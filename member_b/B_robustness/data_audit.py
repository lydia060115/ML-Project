"""Validate the supplied clean and corrupted Train/Validation files without loading Test."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq


HERE = Path(__file__).resolve().parent
KEYS = ["region_id", "snapshot", "order_id"]
FEATURES = [
    "remaining", "waiting", "clock_sin", "clock_cos", "window_minutes",
    "region_id", "courier_open_orders",
]
CORRUPTIBLE = ["waiting", "courier_open_orders"]
TARGET = "pickup_eta_target"
STEP = 1800
DAY = 86400
BATCH_SIZE = 262144


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha256(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def seconds(value):
    return int(pd.Timestamp(value).value // 1_000_000_000)


def assert_equal_frames(actual, expected, context, *, exact=True):
    try:
        pd.testing.assert_frame_equal(
            actual, expected, check_exact=exact, rtol=1e-12, atol=1e-12,
            check_dtype=exact,
        )
    except AssertionError as error:
        raise ValueError(f"{context}: {error}") from error


def read_windows(path, period, duration):
    """Return every declared courier/half-hour slot with a half-open window."""
    windows = pd.read_parquet(path)
    cols = ["courier_id", "start_snapshot", "end_snapshot_exclusive", "start_local", "end_local_exclusive"]
    require(list(windows.columns) == cols and not windows.isna().any().any(), f"Invalid schema or null in {path.name}")
    courier = windows.courier_id.to_numpy(dtype=np.int64)
    start = windows.start_snapshot.to_numpy(dtype=np.int64)
    end = windows.end_snapshot_exclusive.to_numpy(dtype=np.int64)
    require((end - start == duration * 60).all(), f"Incorrect duration in {path.name}")
    require((start % STEP == 0).all() and (start // DAY == (end - 1) // DAY).all(), f"Off-grid or cross-day window in {path.name}")
    require(((start >= period[0]) & (end <= period[1])).all(), f"Out-of-period window in {path.name}")
    np.testing.assert_array_equal(pd.to_datetime(start, unit="s").to_numpy(), windows.start_local.to_numpy())
    np.testing.assert_array_equal(pd.to_datetime(end, unit="s").to_numpy(), windows.end_local_exclusive.to_numpy())
    courier_days = pd.MultiIndex.from_arrays([courier, start // DAY])
    require(courier_days.is_unique, f"Multiple windows for a courier-day in {path.name}")
    step_count = duration // 30
    period_steps = (period[1] - period[0]) // STEP
    slots = (courier * period_steps + (start - period[0]) // STEP)[:, None] + np.arange(step_count)
    return windows, slots.ravel(), period_steps


def check_snapshot_values(clean, corrupt, period, split):
    snapshots = clean.snapshot.to_numpy()
    require(((snapshots >= period[0]) & (snapshots < period[1]) & (snapshots % STEP == 0)).all(),
            f"{split}: snapshot outside its period or off the half-hour grid")
    require(np.isfinite(clean[FEATURES].to_numpy()).all(), f"{split}: non-finite clean feature")
    require(np.isfinite(corrupt[[f for f in FEATURES if f not in CORRUPTIBLE]].to_numpy()).all(),
            f"{split}: non-finite protected feature")
    require(clean.remaining.ge(15).all() and clean.window_minutes.ge(0).all(), f"{split}: ineligible candidate")
    for feature, minimum in [("waiting", 0), ("courier_open_orders", 1)]:
        observed = corrupt[feature].dropna().to_numpy()
        require(clean[feature].ge(minimum).all(), f"{split}: invalid clean {feature}")
        require((np.isfinite(observed) & (observed >= minimum)).all(), f"{split}: invalid observed {feature}")
        if feature == "courier_open_orders":
            require((observed == np.floor(observed)).all(), f"{split}: non-integral workload count")
    if split == "train":
        eta = clean[TARGET].to_numpy()
        require((np.isfinite(eta) & (eta > 0) & (snapshots + eta * 60 < period[1])).all(),
                "train: ETA label outside training cutoff")
        require(not clean.late.isna().any() and clean.late.eq(clean[TARGET].gt(clean.remaining)).all(),
                "train: late label disagrees with pickup ETA and remaining time")


def verify_examples(examples_path, observed_examples):
    examples = pd.read_csv(examples_path, encoding="utf-8-sig", float_precision="round_trip")
    observed = pd.concat(observed_examples, ignore_index=True).head(40)
    assert_equal_frames(observed, examples, examples_path.name, exact=False)
    return len(examples)


def audit_split(clean_root, corrupt_root, split, period, declared, duration, expected_rows):
    clean_path = clean_root / f"{split}_snapshots.parquet"
    corrupt_path = corrupt_root / clean_path.name
    flags_path = corrupt_root / f"{split}_corruption_flags.parquet"
    windows_path = corrupt_root / f"{split}_outage_windows.parquet"
    examples_path = corrupt_root / f"{split}_examples.csv"
    clean_file, corrupt_file, flags_file = map(pq.ParquetFile, [clean_path, corrupt_path, flags_path])
    rows = clean_file.metadata.num_rows
    require(all(f.metadata.num_rows == rows for f in [corrupt_file, flags_file]) and rows == expected_rows,
            f"{split}: row counts differ")

    schema = clean_file.schema_arrow
    protected = [name for name in schema.names if name not in CORRUPTIBLE]
    expected = set(KEYS + FEATURES)
    if split == "train":
        expected.update(["late", TARGET])
        require(schema.field("late").type == pa.bool_(), "Unexpected dtype for late label")
    require(set(schema.names) == expected and schema.names == corrupt_file.schema_arrow.names,
            f"{split}: shape or column contract differs")
    require(protected == declared["protected_columns_verified_equal"], f"{split}: protected columns differ from manifest")
    for key in KEYS:
        require(schema.field(key).type == pa.int64(), f"{split}: {key} is not int64")
    flags_schema = flags_file.schema_arrow
    flag_cols = ["continuous_outage"] + [f"{f}_{suffix}" for f in CORRUPTIBLE for suffix in ["noise", "random_missing"]]
    require(flags_schema.names == KEYS + ["courier_id"] + flag_cols, f"{split}: invalid audit flags schema")
    require(all(flags_schema.field(x).type == pa.int64() for x in KEYS + ["courier_id"]) and
            all(flags_schema.field(x).type == pa.bool_() for x in flag_cols), f"{split}: invalid audit flags dtypes")

    source_hash, result_hash = sha256(clean_path), sha256(corrupt_path)
    require(source_hash == declared["source_sha256"] and result_hash == declared["output_sha256"],
            f"{split}: snapshot hash differs from corruption manifest")

    windows, declared_slots, max_steps = read_windows(windows_path, period, duration)
    observed_slots = set()
    observed_examples = []
    example_count = 0
    counts = {f: dict(visible_noisy_rows=0, random_missing_rows_before_overlap=0, final_missing_rows=0) for f in CORRUPTIBLE}
    outage_rows = affected_rows = both_missing_rows = late_rows = 0
    snapshot_min, snapshot_max = period[1], period[0]
    batches = [f.iter_batches(batch_size=BATCH_SIZE) for f in [clean_file, corrupt_file, flags_file]]
    for clean_batch, corrupt_batch, flag_batch in zip(*batches, strict=True):
        clean, corrupt, flags = clean_batch.to_pandas(), corrupt_batch.to_pandas(), flag_batch.to_pandas()
        assert_equal_frames(clean[protected], corrupt[protected], f"{split}: protected columns")
        assert_equal_frames(clean[KEYS], flags[KEYS], f"{split}: audit flag keys")
        require(not flags.isna().any().any(), f"{split}: missing audit flag or courier ID")
        check_snapshot_values(clean, corrupt, period, split)
        snapshot_min = min(snapshot_min, int(clean.snapshot.min()))
        snapshot_max = max(snapshot_max, int(clean.snapshot.max()))
        if split == "train":
            late_rows += int(clean.late.sum())

        slot_key = flags.courier_id.to_numpy() * max_steps + (clean.snapshot.to_numpy() - period[0]) // STEP
        outage = flags.continuous_outage.to_numpy()
        np.testing.assert_array_equal(outage, np.isin(slot_key, declared_slots))
        observed_slots.update(np.unique(slot_key[outage]).tolist())
        outage_rows += int(outage.sum())
        changed = np.zeros(len(clean), dtype=bool)
        for feature in CORRUPTIBLE:
            before = clean[feature].to_numpy()
            after = corrupt[feature].to_numpy()
            missing = np.isnan(after)
            noise = flags[f"{feature}_noise"].to_numpy()
            random_missing = flags[f"{feature}_random_missing"].to_numpy()
            np.testing.assert_array_equal(missing, random_missing | outage)
            np.testing.assert_array_equal(noise, ~missing & (after != before))
            counts[feature]["visible_noisy_rows"] += int(noise.sum())
            counts[feature]["random_missing_rows_before_overlap"] += int(random_missing.sum())
            counts[feature]["final_missing_rows"] += int(missing.sum())
            changed |= noise | missing
        affected_rows += int(changed.sum())
        both_missing_rows += int(corrupt[CORRUPTIBLE].isna().all(axis=1).sum())
        if example_count < 40 and changed.any():
            positions = np.flatnonzero(changed)[:40 - example_count]
            observed_examples.append(pd.concat([
                flags.iloc[positions][KEYS + ["courier_id", "continuous_outage"]],
                clean.iloc[positions][CORRUPTIBLE].add_suffix("_clean"),
                corrupt.iloc[positions][CORRUPTIBLE].add_suffix("_corrupted"),
            ], axis=1))
            example_count += len(positions)

    require(observed_slots == set(declared_slots.tolist()), f"{split}: declared outage slot had no candidate")
    checked_examples = verify_examples(examples_path, observed_examples)
    keys = pd.read_parquet(clean_path, columns=KEYS)
    require(not keys.duplicated().any(), f"{split}: duplicate candidate keys")
    first_candidates = keys.groupby("order_id", sort=False).agg(
        region_id=("region_id", "first"), first_snapshot=("snapshot", "min"),
        regions=("region_id", "nunique"),
    )
    require(first_candidates.regions.eq(1).all(), f"{split}: order seen in multiple regions")
    first_candidates = first_candidates.drop(columns="regions")
    for values in counts.values():
        values["final_missing_fraction"] = values["final_missing_rows"] / rows
    summary = dict(
        rows=rows, unique_orders=len(first_candidates), affected_rows=affected_rows,
        affected_fraction=affected_rows / rows, outage_windows=len(windows), outage_rows=outage_rows,
        features=counts, protected_columns_verified_equal=protected,
        source_sha256=source_hash, output_sha256=result_hash,
    )
    for name, observed in summary.items():
        require(observed == declared[name], f"{split}: {name} does not match corruption manifest")
    summary.update({
        "candidate_key_columns": KEYS,
        "key_dtypes": {name: str(schema.field(name).type) for name in KEYS},
        "exact_ordered_key_match": True,
        "duplicate_candidate_keys": 0,
        "snapshot_min_local": pd.Timestamp(snapshot_min, unit="s").isoformat(),
        "snapshot_max_local": pd.Timestamp(snapshot_max, unit="s").isoformat(),
        "both_features_missing_rows": both_missing_rows,
        "outage_slots": len(declared_slots),
        "example_rows_verified": checked_examples,
        "flags_sha256": sha256(flags_path),
        "outage_windows_sha256": sha256(windows_path),
        "examples_sha256": sha256(examples_path),
        "clean_workload_dtype": str(schema.field("courier_open_orders").type),
        "corrupted_workload_dtype": str(corrupt_file.schema_arrow.field("courier_open_orders").type),
    })
    if split == "train":
        summary["late_snapshot_rows"] = late_rows
    print(f"{split}: {rows:,} unique aligned keys, {affected_rows:,} affected rows, {len(windows):,} verified outages", flush=True)
    return summary, first_candidates


def audit_outcomes(clean_root, corrupt_root, expected_hash, first_candidates, a_summary):
    clean_path = clean_root / "validation_outcomes.parquet"
    corrupt_path = corrupt_root / clean_path.name
    require(sha256(clean_path) == sha256(corrupt_path) == expected_hash, "Outcome file hashes differ")
    outcomes = pd.read_parquet(clean_path)
    assert_equal_frames(pd.read_parquet(corrupt_path), outcomes, "Validation outcomes")
    require(list(outcomes.columns) == ["order_id", "region_id", "first_snapshot", "label_known", "late"],
            "Unexpected outcome columns")
    required = ["order_id", "region_id", "first_snapshot", "label_known"]
    require(not outcomes[required].isna().any().any() and outcomes.order_id.is_unique,
            "Missing identity/status or duplicate outcomes")
    require(outcomes.late.notna().eq(outcomes.label_known).all(),
            "Late label must be available exactly for known outcomes")
    orders_in_outcomes = outcomes.set_index("order_id")
    require(len(orders_in_outcomes) == len(first_candidates) and orders_in_outcomes.index.isin(first_candidates.index).all(),
            "Outcome and candidate orders differ")
    assert_equal_frames(orders_in_outcomes[first_candidates.columns], first_candidates.loc[orders_in_outcomes.index],
                        "Outcome region and first snapshot")
    known_late = int((outcomes.label_known & outcomes.late).sum())
    unknown = int((~outcomes.label_known).sum())
    require((len(outcomes), known_late, unknown) == (a_summary["eligible_orders"], a_summary["eligible_late_orders"],
                                                    a_summary["unknown_outcomes"]), "Outcome counts differ from A")
    print(f"validation outcomes: {len(outcomes):,} byte-identical orders, {known_late:,} known late, {unknown:,} unknown", flush=True)
    return {"orders": len(outcomes), "known_late_orders": known_late, "unknown_outcomes": unknown,
            "byte_identical": True, "first_snapshot_and_region_verified": True, "sha256": expected_hash}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clean", type=Path, default=HERE / "inputs" / "clean")
    parser.add_argument("--corrupted", type=Path, default=HERE / "inputs" / "corrupted")
    parser.add_argument("--out", type=Path, default=HERE / "B_robustness_audit.json")
    args = parser.parse_args()
    benchmark = read_json(args.clean / "A_metrics.json")
    manifest = read_json(args.corrupted / "corruption_manifest.json")
    require(benchmark["protocol"] == "lade-p-sh-pickup-alert-v1" and not benchmark["formal_test_scored"],
            "Expected A's unscored Test and shared validation protocol")
    require(manifest["dataset"] == "lade-p-sh-feature-corruption-v1", "Unexpected corruption dataset version")
    for name in ["training_period", "validation_period", "reserved_test_period"]:
        require(benchmark[name] == manifest["periods"][name], f"Manifest periods differ for {name}")
    report = {
        "status": "passed", "protocol": benchmark["protocol"], "corruption_dataset": manifest["dataset"],
        "formal_test_opened_or_scored": False, "periods": manifest["periods"],
        "corruption_parameters": {k: v for k, v in manifest["config"].items() if k not in {"bundle", "raw", "out"}},
        "model_feature_columns_may_contain_nan": CORRUPTIBLE,
        "audit_tables_used_for": "Integrity checks and identifying courier slots for shared sensitivity simulation and post-hoc analysis",
        "files_reviewed_sha256": {name: sha256(args.corrupted / name) for name in
                                  ["使用说明.txt", "corruption_manifest.json", "make_corrupted_pickup_dataset.py"]},
        "a_replay_sha256": sha256(args.clean / "pickup_benchmark.py"),
        "splits": {},
    }
    split_a = {
        "train": ("training_period", benchmark["train"]["snapshot_rows"]),
        "validation": ("validation_period", benchmark["validation"]["candidate_rows"]),
    }
    orders = {}
    for split, (period_name, rows) in split_a.items():
        period_info = benchmark[period_name]
        period = (seconds(period_info["start_inclusive"]), seconds(period_info["end_exclusive"]))
        report["splits"][split], orders[split] = audit_split(
            args.clean, args.corrupted, split, period, manifest["splits"][split],
            manifest["config"]["outage_minutes"], rows,
        )
    require(orders["train"].index.intersection(orders["validation"].index).empty, "Training and validation orders overlap")
    require(report["splits"]["train"]["late_snapshot_rows"] == benchmark["train"]["late_snapshot_rows"],
            "Training late row count differs from A")
    report["train_validation_order_overlap"] = 0
    report["validation_outcomes"] = audit_outcomes(
        args.clean, args.corrupted, manifest["validation_outcomes_sha256"],
        orders["validation"], benchmark["validation"],
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Data integrity audit passed. Wrote {args.out}", flush=True)


if __name__ == "__main__":
    main()
