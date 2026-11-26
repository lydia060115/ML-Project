"""Run one frozen 36-grid corruption case with the original A generator."""

import argparse
import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pandas as pd

from audit_support import check_plan, environment, inventory, write_json
from optimization_support import EXPECTED_PLAN_SHA256


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("scenario")
    p.add_argument("severity")
    p.add_argument("seed", type=int)
    args = p.parse_args()
    plan, seal = check_plan()
    if seal != EXPECTED_PLAN_SHA256:
        raise ValueError("Frozen plan changed")
    env = environment(plan, "corruption")
    grid = plan["stress_test"]
    if args.scenario not in grid["scenarios"] or args.severity not in grid["severity"] or args.seed not in grid["seeds"]:
        raise ValueError("Requested case is outside the audited grid")
    params = dict(grid["severity"][args.severity], **grid["noise_scales"], seed=args.seed)
    if args.scenario not in ("noise_only", "mixed_corruption"):
        params["noise_rate"] = 0.0
    if args.scenario not in ("random_missing_only", "mixed_corruption"):
        params["missing_rate"] = 0.0
    if args.scenario not in ("continuous_outage_only", "mixed_corruption"):
        params.update(outage_rate=0.0, outage_minutes=60)
    paths = inventory(seal, "raw_shanghai", "corruption_generator")
    spec = importlib.util.spec_from_file_location("released_a_generator", paths["corruption_generator"])
    generator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(generator)
    raw = pd.read_parquet(paths["raw_shanghai"], columns=["order_id", "courier_id"])
    if raw.order_id.isna().any() or not raw.order_id.is_unique:
        raise ValueError("Raw order ID is missing or duplicated")
    stats = generator.corrupt_split(args.source, raw.set_index("order_id").courier_id,
                                     args.output, "validation", SimpleNamespace(**params))
    write_json(args.output / "corruption.json", {
        "config": params, "environment": env, "scenario": args.scenario,
        "severity": args.severity, "seed": args.seed, "seed_split": 1, "statistics": stats,
    })


if __name__ == "__main__":
    main()
