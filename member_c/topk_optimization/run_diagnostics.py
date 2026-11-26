"""Run the locked slot-10 audit and full carry-in sensitivity analysis."""

import argparse
import logging
from pathlib import Path

import pandas as pd

from audit_support import HERE, sha256, write_json
from boundary_optimization import boundary_analysis
from case_optimization import case_analysis
from optimization_support import checkpoint, code_hashes
from stress_support import FIT, PHASE1, csv_out, load_grader, sealed_experiment


def boundary_summary(out, rows):
    data = pd.DataFrame(rows)
    keys = ["window", "scenario", "seed", "K", "pool"]
    if data.duplicated(keys + ["model"]).any():
        raise ValueError("Duplicate boundary outcomes")
    csv_out(out / "boundary_by_seed.csv", data)
    metrics = ["known_late_coverage", "early_coverage_60min", "known_alert_precision", "median_lead_minutes",
               "alerts", "identified_late", "early_hit_count"]
    groups = ["window", "scenario", "K", "pool", "model"]
    aggregated = data.groupby(groups, sort=False, as_index=False)[metrics+["known_late"]].mean()
    csv_out(out / "boundary_aggregate.csv", aggregated)
    pair_keys = keys[:-1] + ["pool", "known_late"]
    subset = data.loc[data.model.eq("order_weighted"), pair_keys+metrics].merge(
        data.loc[data.model.eq("enhanced"), pair_keys+metrics], on=pair_keys,
        suffixes=("_weighted", "_enhanced"), validate="one_to_one")
    if len(subset) != len(data)//4:
        raise ValueError("Boundary pairs do not share population denominators")
    for key in metrics:
        subset[f"{key}_delta"] = subset[f"{key}_weighted"] - subset[f"{key}_enhanced"]
    csv_out(out / "boundary_pair_by_seed.csv", subset)
    grouped = subset.groupby(["window", "scenario", "K", "pool", "known_late"], sort=False, as_index=False)[
        [f"{m}_delta" for m in metrics]].mean()
    csv_out(out / "boundary_pair_aggregate.csv", grouped)
    write_json(out / "boundary_summary.json", {
        "rows": len(data), "paired_rows": len(subset),
        "scenario_scope": "Both frozen windows, Clean and every seed of the predeclared moderate Noise and Mixed views.",
        "pools": data.drop_duplicates("window")[["window", "full_rows", "full_orders", "full_known_late",
                 "reduced_rows", "reduced_orders", "reduced_known_late", "removed_orders", "removed_rows",
                 "removed_known_late", "reduced_key_sha256"]].to_dict("records"),
        "pair_aggregate": grouped.to_dict("records"),
    })


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("run", type=Path)
    args = p.parse_args()
    run = args.run.resolve()
    if run.parent != HERE / "runs" or run in (FIT, PHASE1):
        raise ValueError("Use the independent stages 6–9 run directory")
    run.mkdir(exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.StreamHandler(), logging.FileHandler(run / "diagnostics.log", encoding="utf-8")])
    try:
        plan, h, paths, env, _, graders, models, selection = sealed_experiment()
        a = load_grader(paths["a_grader"])
        case_analysis(run, plan, h, paths, env, graders, a, models)
        rows = boundary_analysis(run, plan, h, paths, env, graders, models, a)
        filenames = sorted((run / "boundary").glob("window_*/*/*/boundary.json"))
        signature = {"plan": h, "selection": selection, "environment": env, "grader": graders,
                     "code": code_hashes("run_diagnostics.py", "boundary_optimization.py", "stress_support.py"),
                     "records": {f.relative_to(run).as_posix(): sha256(f) for f in filenames}}
        checkpoint(run / "boundary_summary", signature, lambda out: boundary_summary(out, rows))
        logging.info("Slot-10, mechanism, and carry-in diagnostics complete.")
    except Exception:
        logging.exception("Diagnostics interrupted; valid checkpoints were preserved")
        raise


if __name__ == "__main__":
    main()
