"""Regenerate the archived moderate Mixed validation input with A's published simulator."""

import argparse
import importlib.util
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd

from audit_support import KEYS, check_plan, environment, fingerprint, inventory, ordered_key_hash, read_json, write_json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New directory for the regenerated view and report")
    args = parser.parse_args()
    plan, plan_hash = check_plan()
    env = environment(plan, "corruption")
    paths = inventory(plan_hash, "raw_shanghai", "clean_validation", "mixed_validation",
                      "mixed_flags", "mixed_outage_windows", "corruption_manifest", "corruption_generator")
    manifest = read_json(paths["corruption_manifest"])
    target = plan["phase_1"]["reference_view"]
    stress = plan["stress_test"]
    configuration = {
        **stress["severity"][target["severity"]],
        **stress["noise_scales"],
        "seed": target["seed"],
    }
    if any(manifest["config"][key] != value for key, value in configuration.items()):
        raise ValueError("Frozen regression scenario does not match the original generator manifest")
    spec = importlib.util.spec_from_file_location("released_a_corruption_generator", paths["corruption_generator"])
    generator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(generator)
    raw_ids = pd.read_parquet(paths["raw_shanghai"], columns=["order_id", "courier_id"])
    if raw_ids.order_id.isna().any() or not raw_ids.order_id.is_unique:
        raise ValueError("Expected one raw courier mapping per order ID")
    args.output.mkdir(parents=True, exist_ok=False)
    write_json(args.output / "environment.json", env)
    stats = generator.corrupt_split(paths["clean_validation"], raw_ids.set_index("order_id").courier_id,
                                    args.output, "validation", SimpleNamespace(**configuration))
    regenerated = args.output / "validation_snapshots.parquet"
    regenerated_flags = args.output / "validation_corruption_flags.parquet"
    regenerated_windows = args.output / "validation_outage_windows.parquet"
    view = pd.read_parquet(regenerated)
    archived = pd.read_parquet(paths["mixed_validation"])
    clean_keys = pd.read_parquet(paths["clean_validation"], columns=KEYS)
    flags = pd.read_parquet(regenerated_flags)
    archived_flags = pd.read_parquet(paths["mixed_flags"])
    windows = pd.read_parquet(regenerated_windows)
    archived_windows = pd.read_parquet(paths["mixed_outage_windows"])
    keys_match = all(clean_keys.equals(frame[KEYS]) for frame in (view, archived, flags, archived_flags))
    if clean_keys.isna().any().any() or clean_keys.duplicated().any():
        raise ValueError("Invalid keys in frozen Clean input")
    counts = {
        field: int(np.count_nonzero(~np.isclose(view[field], archived[field], rtol=0, atol=0, equal_nan=True)))
        for field in ("waiting", "courier_open_orders")
    }
    counts["continuous_outage"] = int(np.count_nonzero(flags.continuous_outage != archived_flags.continuous_outage))
    expected = manifest["splits"]["validation"]["outage_rows"]
    outage_counts = {"regenerated": int(flags.continuous_outage.sum()),
                     "archived": int(archived_flags.continuous_outage.sum()), "manifest": expected}
    passed = (keys_match and not any(counts.values()) and view.equals(archived)
              and flags.equals(archived_flags) and windows.equals(archived_windows)
              and outage_counts["regenerated"] == outage_counts["archived"] == expected)
    report = {
        "passed": passed,
        "experiment_plan_sha256": plan_hash,
        "environment": env,
        "generator": fingerprint(paths["corruption_generator"]),
        "scenario": target,
        "configuration": configuration,
        "seed_stream": stress["seed_stream"],
        "rows": len(view),
        "ordered_keys_match": keys_match,
        "ordered_key_sha256": ordered_key_hash(view),
        "different_rows_by_field": counts,
        "all_snapshot_values_equal": view.equals(archived),
        "all_flag_values_equal": flags.equals(archived_flags),
        "outage_windows_equal": windows.equals(archived_windows),
        "outage_rows": outage_counts,
        "archive": {key: fingerprint(paths[key]) for key in ("mixed_validation", "mixed_flags", "mixed_outage_windows")},
        "generated": {key: fingerprint(file) for key, file in
                      (("snapshots", regenerated), ("flags", regenerated_flags), ("windows", regenerated_windows))},
        "generated_statistics": stats,
        "dependency_attribution": "The dependency responsible for differences across environments has not been isolated.",
    }
    write_json(args.output / "regression.json", report)
    print(f"Corruption regression {'PASS' if passed else 'FAIL'}: {len(view):,} rows, "
          f"{outage_counts['regenerated']:,} outage rows, differences {counts}", flush=True)
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
