"""Run the pinned A corruption generator in the independently pinned environment."""

import argparse
import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pandas as pd

from audit_support import check_plan, environment, inventory, write_json
from optimization_support import EXPECTED_PLAN_SHA256


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--environment", action="store_true")
    p.add_argument("--source", type=Path)
    p.add_argument("--output", type=Path)
    p.add_argument("--split", choices=("train", "validation"))
    p.add_argument("--scenario", choices=("mixed_corruption", "noise_only"))
    p.add_argument("--seed", type=int)
    args = p.parse_args()
    plan, seal = check_plan()
    if seal != EXPECTED_PLAN_SHA256:
        raise ValueError("Unexpected locked plan")
    env = environment(plan, "corruption")
    if args.environment:
        import json
        print(json.dumps(env))
        return
    paths = inventory(seal, "raw_shanghai", "corruption_generator")
    config = {**plan["stress_test"]["severity"][plan["selection"]["severity"]],
              **plan["stress_test"]["noise_scales"], "seed": args.seed}
    if args.scenario == "noise_only":
        config.update(missing_rate=0.0, outage_rate=0.0, outage_minutes=60)
    spec = importlib.util.spec_from_file_location("released_a_corruption_generator", paths["corruption_generator"])
    generator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(generator)
    raw = pd.read_parquet(paths["raw_shanghai"], columns=["order_id", "courier_id"])
    if raw.order_id.isna().any() or not raw.order_id.is_unique:
        raise ValueError("Expected one courier mapping for each order")
    counts = generator.corrupt_split(args.source, raw.set_index("order_id").courier_id,
                                     args.output, args.split, SimpleNamespace(**config))
    write_json(args.output / "corruption.json", {
        "environment": env, "scenario": args.scenario, "config": config,
        "seed_split": int(args.split == "validation"), "statistics": counts,
    })


if __name__ == "__main__":
    main()
