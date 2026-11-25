"""Select a deployable ETA recipe using only the two pre-Test time periods."""

import argparse
import gc
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from eta_candidate import (BLEND, BLEND_PARTS, FORMAT, RECIPES, ROOT, batched_eta, component_eta, digest,
                           read_booster)
from evaluation import load_a_replay, read_eligible_exact_eta
from models import KEYS, ORIGINAL_MODEL, RAW_DATA, predict_eta
from run_experiments import CLEAN, CORRUPTED
from run_sensitivity import prepare_inputs
from train import EARLY, MODERATE, PLAN, RELEASE, live_period, save_json, second


def eta_metrics(eta, actual, known):
    error = eta[known] - actual[known]
    return {"eta_scored_rows": len(error), "mae_minutes": float(np.abs(error).mean()),
            "rmse_minutes": float(np.sqrt(np.square(error).mean()))}


def baseline_references():
    fixed = pd.read_csv(ROOT / "B_robustness_comparison.csv")
    fixed = fixed.loc[fixed.model.isin(["B0", "B2"]) & (fixed.K == 10) & (fixed.environment == "clean")]
    refs = {(r.model, "clean", 0): (r.identified_late, r.alerts) for r in fixed.itertuples()}
    simulated = pd.read_csv(ROOT / "B_corruption_sensitivity.csv")
    block = simulated.loc[simulated.model.isin(["B0", "B2"]) & (simulated.budget == 10) &
                          (simulated.severity == "moderate")]
    refs.update({(r.model, r.scenario, r.seed): (r.identified_late, r.alerts) for r in block.itertuples()})
    return refs


def validation_run(split, work, plan):
    replay = load_a_replay(CLEAN / "pickup_benchmark.py")
    seeds = plan["validation_seeds"][split]
    cases = [("clean", 0), *((s, seed) for s in plan["scenarios_for_selection"] for seed in seeds)]
    if split == "early":
        start, end = EARLY, RELEASE
        paths = {n: work / ("early_" + n + ".txt") for n in ("B0", "B2")}
    else:
        start, end = plan["original_validation"]
        paths = {"B0": ORIGINAL_MODEL, "B2": ROOT / "B_robust_model.txt"}
    paths.update({n: work / split / (n + ".txt") for n in RECIPES})
    cache = work / ("validation_" + split)
    cache.mkdir(exist_ok=True)
    inputs = [RAW_DATA, CLEAN / "pickup_benchmark.py", CLEAN / "pickup_pilot.py",
              CORRUPTED / "make_corrupted_pickup_dataset.py", Path(__file__),
              Path(__file__).with_name("eta_candidate.py"), work / "experiment_plan.json"]
    if split == "original":
        inputs += [CLEAN / "validation_snapshots.parquet", CLEAN / "validation_outcomes.parquet",
                   CORRUPTED / "validation_corruption_flags.parquet"]
    signature = {**{name: digest(path) for name, path in paths.items()},
                 **{path.name: digest(path) for path in inputs}}
    completed = {}
    for case, seed in cases:
        entry = cache / f"{case}_{seed}.json"
        if entry.exists():
            result = json.loads(entry.read_text(encoding="utf-8"))
            if result["signature"] == signature:
                completed[case, seed] = result["rows"]
    if len(completed) == len(cases):
        return [row for tag in cases for row in completed[tag]]
    if split == "early":
        sim, labels = live_period(start, end)
    else:
        sim, _ = prepare_inputs(CLEAN, CORRUPTED)
        labels = pd.read_parquet(CLEAN / "validation_outcomes.parquet")
    candidate_ids = pd.Index(labels.order_id)
    cutoff = second(start)
    for batch in pq.ParquetFile(CLEAN / "train_snapshots.parquet").iter_batches(
        columns=["snapshot", "pickup_eta_target", "order_id"], batch_size=160_000
    ):
        train_rows = batch.to_pandas()
        closed = train_rows.snapshot + np.rint(train_rows.pickup_eta_target * 60) < cutoff
        if train_rows.loc[closed, "order_id"].isin(candidate_ids).any():
            raise ValueError("A completed training order also occurs in the validation pool")
    models = {n: read_booster(path) for n, path in paths.items()}
    ctx = replay.score_context(sim.clean, labels)
    if not sim.clean[KEYS].equals(ctx[KEYS]):
        raise ValueError("A's replay did not retain the original validation keys")
    actual, known = read_eligible_exact_eta(ctx, RAW_DATA, end)
    remaining = ctx.remaining.to_numpy()
    late = int(labels.late.fillna(False).sum())
    rows = []
    references = baseline_references() if split == "original" else {}

    def score(name, frame):
        if name in ("B0", "B2"):
            return batched_eta(frame, lambda block: predict_eta(models[name], block, validate=False))
        return batched_eta(frame, lambda block: component_eta(models[name], name, block))

    def record(name, scenario, seed, eta):
        picked, full = replay.select_alerts(ctx, eta - remaining, 10)
        result = replay.stats(picked, late, full)
        if split == "original" and name in ("B0", "B2"):
            if (result["identified_late"], result["alerts"]) != references[(name, scenario, seed)]:
                raise ValueError(f"Baseline disagrees with the published validation replay: {name} {scenario}")
        rows.append({"period": split, "start": start, "end_exclusive": end, "scenario": scenario,
                     "seed": seed, "model": name, "eligible_late": late, "candidate_rows": len(ctx),
                     **result, **eta_metrics(eta, actual, known)})

    clean_eta = {name: score(name, sim.clean) for name in models}
    def checkpoint(scenario, seed):
        completed[scenario, seed] = rows.copy()
        save_json(cache / f"{scenario}_{seed}.json", {"signature": signature, "rows": rows})
        rows.clear()
        print("Validation", split, scenario, seed, "complete", flush=True)

    if ("clean", 0) not in completed:
        for name, eta in clean_eta.items():
            record(name, "clean", 0, eta)
        record(BLEND, "clean", 0, (clean_eta[BLEND_PARTS[0]] + clean_eta[BLEND_PARTS[1]]) * .5)
        checkpoint("clean", 0)
    for scenario in plan["scenarios_for_selection"]:
        for seed in plan["validation_seeds"][split]:
            if (scenario, seed) in completed:
                continue
            frame, changed, _, _ = sim.generate(MODERATE[scenario], seed)
            updates = frame.loc[changed]
            del frame
            parts = []
            for name in models:
                eta = clean_eta[name].copy()
                eta[changed] = score(name, updates)
                record(name, scenario, seed, eta)
                if name in BLEND_PARTS:
                    parts.append(eta)
            record(BLEND, scenario, seed, (parts[0] + parts[1]) * .5)
            del parts, updates, eta
            gc.collect()
            checkpoint(scenario, seed)
    return [row for tag in cases for row in completed[tag]]


def select(rows):
    data = pd.DataFrame(rows)
    clean = data.loc[data.scenario == "clean"].pivot(index="period", columns="model", values="known_late_coverage")
    core = data.loc[data.scenario != "clean"]
    coverage = core.pivot_table(index=["period", "scenario"], columns="model", values="known_late_coverage")
    best_control = coverage[["B0", "B2"]].max(axis=1)
    means = core.groupby(["period", "scenario", "model"])[["alerts", "mae_minutes"]].mean().groupby("model").mean()
    choices = []
    for name in [*RECIPES, BLEND]:
        gain = (coverage[name] - best_control) * 100
        clean_change = float(((clean[name] - clean["B0"]) * 100).min())
        choices.append({"model": name, "clean_floor_pass": clean_change >= -1.0,
                        "min_clean_change_vs_B0_pp": clean_change, "min_gain_vs_best_control_pp": gain.min(),
                        "mean_gain_vs_best_control_pp": gain.mean(),
                        "mean_alerts": means.at[name, "alerts"], "mean_mae": means.at[name, "mae_minutes"],
                        **{f"{period}_{scenario}_pp": value for (period, scenario), value in gain.items()}})
    table = pd.DataFrame(choices).sort_values(
        ["clean_floor_pass", "min_gain_vs_best_control_pp", "mean_gain_vs_best_control_pp", "mean_alerts", "mean_mae"],
        ascending=[False, False, False, True, True], kind="stable")
    if not table.iloc[0].clean_floor_pass:
        raise ValueError("No recipe met the project's clean coverage guardrail")
    return table, str(table.iloc[0].model)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("output", type=Path, help="New directory for the frozen validation-selected model")
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists():
        raise FileExistsError(f"Choose a new release directory: {output}")
    plan = json.loads((args.work / "experiment_plan.json").read_text(encoding="utf-8"))
    if plan != json.loads(json.dumps(PLAN)):
        raise ValueError("The recorded training plan differs from the evaluation code")
    training = json.loads((args.work / "training.json").read_text(encoding="utf-8"))
    expected = {"early_B0.txt", "early_B2.txt"}
    expected.update(f"{split}/{name}.txt" for split in ("early", "original") for name in RECIPES)
    if set(training["model_hashes"]) != expected or any(
        digest(args.work / filename) != checksum for filename, checksum in training["model_hashes"].items()
    ):
        raise ValueError("The validation inputs differ from the completed training run")
    rows = validation_run("early", args.work, plan)
    gc.collect()
    rows.extend(validation_run("original", args.work, plan))
    table, selected = select(rows)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent, prefix="top10_select_") as temporary:
        stage = Path(temporary) / "release"
        stage.mkdir()
        components = []
        for name in (BLEND_PARTS if selected == BLEND else (selected,)):
            dest = stage / (name + ".txt")
            shutil.copyfile(args.work / "original" / dest.name, dest)
            components.append({"recipe": name, "file": dest.name, "sha256": digest(dest)})
        categories = read_booster(dest).pandas_categorical[0]
        pd.DataFrame(rows).to_csv(stage / "validation_comparison.csv", index=False)
        table.to_csv(stage / "selection.csv", index=False)
        for f in ("experiment_plan.json", "training.json"):
            shutil.copyfile(args.work / f, stage / f)
        save_json(stage / "model_config.json", {"format": FORMAT, "selected": selected,
                  "region_categories": categories, "components": components, "training_cutoff": RELEASE,
                  "selection_cutoff": "2022-09-25", "score": "estimated_pickup_eta_minutes - remaining",
                  "eta_floor_minutes": 0, "plan_sha256": digest(stage / "experiment_plan.json"),
                  "selection_sha256": digest(stage / "selection.csv")})
        stage.rename(output)
    print(table.to_string(index=False), flush=True)
    print("Frozen candidate", selected, digest(output / "model_config.json"), flush=True)


if __name__ == "__main__":
    main()
