"""Evaluate four fixed ETA models under a common, repeated validation corruption grid."""

import argparse
from dataclasses import asdict, dataclass, fields
import hashlib
from importlib.metadata import version
import importlib.util
import json
from pathlib import Path
from time import perf_counter

import numpy as np
import pandas as pd


HERE = Path(__file__).resolve().parent
KEYS = ["region_id", "snapshot", "order_id"]
SEEDS = (20261124, 20261125, 20261126)
MODELS = ("B0", "B1", "B2", "B3")
SNAPSHOTS = "validation_snapshots.parquet"
FLAGS = "validation_corruption_flags.parquet"


@dataclass(frozen=True)
class Scenario:
    scenario: str
    severity: str
    noise_rate: float
    missing_rate: float
    outage_rate: float
    outage_minutes: int
    waiting_noise_minutes: float = 5.0
    workload_noise_fraction: float = 0.20


def scenario_grid():
    for severity, noise, missing, duration in (
        ("light", 0.10, 0.05, 30),
        ("moderate", 0.20, 0.10, 60),
        ("heavy", 0.40, 0.20, 120),
    ):
        yield Scenario("noise_only", severity, noise, 0.0, 0.0, 60)
        yield Scenario("random_missing_only", severity, 0.0, missing, 0.0, 60)
        yield Scenario("continuous_outage_only", severity, 0.0, 0.0, 0.10, duration)
        yield Scenario("mixed_corruption", severity, noise, missing, 0.10, duration)


def sha256(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def load_generator(path):
    spec = importlib.util.spec_from_file_location("supplied_corruption_generator", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ValidationCorruptor:
    """Apply the supplied corruption logic in memory with reusable validation group codes."""

    def __init__(self, clean, audit_keys, generator):
        if not clean[KEYS].equals(audit_keys[KEYS]):
            raise ValueError("Courier lookup is not aligned with the exact validation candidate keys")
        if clean[KEYS].duplicated().any() or not clean.snapshot.mod(generator.STEP).eq(0).all():
            raise ValueError("Expected unique candidates on the supplied half-hour grid")
        if audit_keys.courier_id.isna().any():
            raise ValueError("Validation courier lookup has missing IDs")
        if audit_keys.groupby("order_id", sort=False).courier_id.nunique().gt(1).any():
            raise ValueError("Validation courier lookup is not stable within orders")
        self.generator = generator
        self.clean = clean
        self.waiting = clean.waiting.to_numpy(dtype=float)
        self.workload = clean.courier_open_orders.to_numpy(dtype=float)
        if not (np.isfinite(self.waiting).all() and np.isfinite(self.workload).all()):
            raise ValueError("The scenario source must have complete clean waiting and workload")
        context = pd.MultiIndex.from_frame(audit_keys[["courier_id", "snapshot"]])
        self.slot_codes, unique_slots = pd.factorize(context, sort=True)
        self.slots = unique_slots.to_frame(index=False)
        self.slots.columns = ["courier_id", "snapshot"]
        self.order_codes, orders = pd.factorize(clean.order_id, sort=True)
        self.order_count = len(orders)
        representatives = np.full(len(self.slots), -1, dtype=np.int64)
        representatives[self.slot_codes] = np.arange(len(clean))
        self.slot_workload = self.workload[representatives]
        if not np.array_equal(self.workload, self.slot_workload[self.slot_codes]):
            raise ValueError("Clean workload disagrees within a courier/round")

    def generate(self, scenario, seed):
        # This is the validation stream used by the supplied corrupt_split function.
        # Preserve its draw order: outage, per-order waiting noise and row missingness,
        # then courier/round workload noise and missingness.
        rng = np.random.default_rng(np.random.SeedSequence([seed, 1]))
        blocks, slot_outage, eligible_days = self.generator.make_outages(
            self.slots, rng, scenario.outage_rate, scenario.outage_minutes,
        )
        outage = slot_outage[self.slot_codes]
        waiting_chosen = rng.random(self.order_count) < scenario.noise_rate
        offsets = np.where(
            waiting_chosen, rng.normal(0, scenario.waiting_noise_minutes, self.order_count), 0,
        )
        waiting = np.maximum(0, self.waiting + offsets[self.order_codes])
        waiting_missing = rng.random(len(self.clean)) < scenario.missing_rate
        workload_chosen = rng.random(len(self.slots)) < scenario.noise_rate
        delta = np.rint(rng.normal(0, np.maximum(1.0, scenario.workload_noise_fraction * self.slot_workload)))
        workload = np.where(workload_chosen, np.maximum(1, self.slot_workload + delta), self.slot_workload)
        workload = workload[self.slot_codes]
        workload_missing = (rng.random(len(self.slots)) < scenario.missing_rate)[self.slot_codes]

        waiting[waiting_missing | outage] = np.nan
        workload[workload_missing | outage] = np.nan
        counts = {
            "candidate_rows": len(self.clean),
            "eligible_courier_days": eligible_days,
            "outage_windows": len(blocks),
            "outage_rows": int(outage.sum()),
        }
        changed = np.zeros(len(self.clean), dtype=bool)
        for feature, original, corrupted, missing in (
            ("waiting", self.waiting, waiting, waiting_missing),
            ("workload", self.workload, workload, workload_missing),
        ):
            final_missing = np.isnan(corrupted)
            different = corrupted != original
            changed |= different
            counts[f"{feature}_visible_noisy_rows"] = int((different & ~final_missing).sum())
            counts[f"{feature}_random_missing_rows"] = int(missing.sum())
            counts[f"{feature}_final_missing_rows"] = int(final_missing.sum())
        counts["affected_rows"] = int(changed.sum())
        frame = self.clean.assign(waiting=waiting, courier_open_orders=workload)
        return frame, changed, outage, counts


def prepare_inputs(clean_dir, corrupted_dir):
    manifest = json.loads((corrupted_dir / "corruption_manifest.json").read_text(encoding="utf-8"))
    clean_path = clean_dir / SNAPSHOTS
    outcomes_path = clean_dir / "validation_outcomes.parquet"
    if sha256(clean_path) != manifest["splits"]["validation"]["source_sha256"]:
        raise ValueError("Sensitivity requires the original clean validation candidate data")
    if sha256(outcomes_path) != manifest["validation_outcomes_sha256"]:
        raise ValueError("Sensitivity requires the unchanged validation outcome file")
    clean = pd.read_parquet(clean_path)
    validation_period = manifest["periods"]["validation_period"]
    start, end = [pd.Timestamp(validation_period[key]).value // 10**9 for key in ("start_inclusive", "end_exclusive")]
    if len(clean) != manifest["splits"]["validation"]["rows"] or not clean.snapshot.between(start, end, inclusive="left").all():
        raise ValueError("Sensitivity inputs must be the complete fixed validation period")
    courier = pd.read_parquet(corrupted_dir / FLAGS, columns=KEYS + ["courier_id"])
    generator = load_generator(corrupted_dir / "make_corrupted_pickup_dataset.py")
    return ValidationCorruptor(clean, courier, generator), manifest


def verify_reference(corruptor, manifest, corrupted_dir):
    """Check the in-memory simulator against all supplied validation rows and outage flags."""
    config = manifest["config"]
    parameters = {field.name: config[field.name] for field in fields(Scenario) if field.name in config}
    case = Scenario("mixed_corruption", "moderate", **parameters)
    frame, _, outage, counts = corruptor.generate(case, config["seed"])
    expected = pd.read_parquet(corrupted_dir / SNAPSHOTS)
    pd.testing.assert_frame_equal(frame, expected, check_exact=True)
    flags = pd.read_parquet(corrupted_dir / FLAGS, columns=["continuous_outage"])
    np.testing.assert_array_equal(outage, flags.continuous_outage.to_numpy())
    print(
        f"Generator parity verified across {len(frame):,} rows: "
        f"{counts['affected_rows']:,} affected and {counts['outage_rows']:,} in outage.", flush=True,
    )


def model_paths(model_dir, original_model):
    return {"B0": original_model, **{name: model_dir / f"{name}.txt" for name in MODELS[1:]}}


def equivalent_missing_aware_model(base, enhanced):
    """An expanded feature list is equivalent when every decision tree is unchanged."""
    names = base.feature_name()
    if enhanced.feature_name()[:len(names)] != names or base.pandas_categorical != enhanced.pandas_categorical:
        return False
    base_trees, enhanced_trees = base.dump_model(), enhanced.dump_model()
    prediction_fields = ("objective", "average_output", "num_tree_per_iteration", "num_class", "tree_info")
    return all(base_trees[field] == enhanced_trees[field] for field in prediction_fields)


def write_csv(path, records):
    temp = path.with_suffix(".csv.tmp")
    pd.DataFrame.from_records(records).to_csv(temp, index=False)
    temp.replace(path)


def restore_results(path, weekly_path, config, cases, metadata_path):
    metadata_path.parent.mkdir(parents=True, exist_ok=True)
    if not metadata_path.exists():
        if path.exists() or weekly_path.exists():
            raise ValueError("Sensitivity outputs exist without an input/configuration record")
        metadata_path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    elif json.loads(metadata_path.read_text(encoding="utf-8")) != config:
        raise ValueError("Sensitivity configurations differ from the previous run; use a fresh output folder")
    if not path.exists():
        return [], [], set()
    overall = pd.read_csv(path, float_precision="round_trip")
    weekly = pd.read_csv(weekly_path, float_precision="round_trip")
    expected = {(case.scenario, case.severity, seed) for case in cases for seed in SEEDS}
    finished = set()
    complete_combinations = {(model, budget) for model in MODELS for budget in (5, 10, 20)}
    for ident, rows in overall.groupby(["scenario", "severity", "seed"], sort=False):
        combinations = set(zip(rows.model, rows.budget))
        week_rows = weekly.loc[
            weekly.scenario.eq(ident[0]) & weekly.severity.eq(ident[1]) & weekly.seed.eq(ident[2])
        ]
        week_counts = week_rows.groupby(["model", "budget"]).size()
        if (
            ident not in expected or len(rows) != len(complete_combinations)
            or combinations != complete_combinations or set(week_counts.index) != complete_combinations
            or not week_counts.eq(config["weeks_per_model_budget"]).all()
            or week_rows.duplicated(["model", "budget", "start_inclusive"]).any()
        ):
            raise ValueError(f"Invalid sensitivity checkpoint for {ident}")
        finished.add(ident)
    # A stop between file replacements can leave weekly data one scenario ahead.
    week_keys = pd.MultiIndex.from_frame(weekly[["scenario", "severity", "seed"]])
    weekly = weekly.loc[week_keys.isin(finished)]
    return overall.to_dict("records"), weekly.to_dict("records"), finished


def run(args, corruptor):
    from evaluation import ValidationEvaluator
    from models import load_model, predict_eta

    start = perf_counter()
    clean = corruptor.clean
    paths = model_paths(args.model_dir, args.original_model)
    models = {name: load_model(path) for name, path in paths.items()}
    reuse_b2 = equivalent_missing_aware_model(models["B2"], models["B3"])
    clean_outcomes = args.clean_dir / "validation_outcomes.parquet"
    replay = args.clean_dir / "pickup_benchmark.py"
    outcome_frame = pd.read_parquet(clean_outcomes)
    evaluator = ValidationEvaluator(replay, clean, outcome_frame, args.raw_data)
    cases = list(scenario_grid())
    validation = json.loads((args.clean_dir / "A_metrics.json").read_text(encoding="utf-8"))["validation_period"]
    weeks = len(pd.date_range(validation["start_inclusive"], validation["end_exclusive"], freq="7D", inclusive="left"))
    config = {
        "protocol": "lade-p-sh-pickup-alert-v1",
        "formal_test_scored": False,
        "validation_period": validation,
        "software_versions": {name: version(name) for name in ("numpy", "pandas", "pyarrow", "lightgbm")},
        "weeks_per_model_budget": weeks,
        "verified_prediction_reuse": {"B3": "B2"} if reuse_b2 else {},
        "prediction_reuse_check": "Exact decision tree and objective equality, identical original features and categories, and bit-for-bit checks on both full original validation inputs",
        "planned_scenarios": [asdict(case) for case in cases],
        "seeds": list(SEEDS),
        "seed_derivation": "NumPy SeedSequence([seed, 1]), matching supplied validation stream",
        "selection_role": "post-selection validation stress test",
        "no_outage_duration_note": "The unused outage duration is held at 60 minutes when outage rate is zero.",
        "realized_rates_note": "Target incidence is sampled at the generator's original unit. Realized counts use candidate rows.",
        "courier_lookup": "Key-verified courier_id from validation_corruption_flags.parquet, used only for simulation",
        "waiting_noise": "Fixed per-order Gaussian offset with standard deviation 5 minutes",
        "workload_noise": "Per courier-round rounded Gaussian offset, standard deviation max(1, 20% of count)",
        "noise_width_note": "The grid varies noise incidence and holds error widths fixed.",
        "outage_note": "10% of eligible courier-days, one contiguous block; eligibility depends on requested duration.",
        "pairing_note": "All models share each generated validation frame. Mixed severities do not guarantee nested masks because outage sampling consumes the shared random stream first.",
        "input_sha256": {
            "clean_snapshots": sha256(args.clean_dir / SNAPSHOTS),
            "clean_outcomes": sha256(clean_outcomes),
            "eligible_exact_eta_in_candidate_order": hashlib.sha256(
                np.ascontiguousarray(evaluator.exact_eta).view(np.uint8)
            ).hexdigest(),
            "courier_lookup": sha256(args.corrupted_dir / FLAGS),
            "supplied_generator": sha256(args.corrupted_dir / "make_corrupted_pickup_dataset.py"),
            "supplied_replay": sha256(replay),
            "supplied_replay_helper": sha256(args.clean_dir / "pickup_pilot.py"),
            "sensitivity_runner": sha256(Path(__file__)),
            "model_prediction_helper": sha256(HERE / "models.py"),
            "evaluator": sha256(HERE / "evaluation.py"),
        },
        "model_sha256": {name: sha256(path) for name, path in paths.items()},
    }
    output = args.output / "B_corruption_sensitivity.csv"
    weekly_output = args.output / "B_corruption_sensitivity_weekly.csv"
    rows, weekly_rows, finished = restore_results(
        output, weekly_output, config, cases, args.output / "corruption_sensitivity_config.json",
    )
    if len(finished) == len(cases) * len(SEEDS):
        print(f"All {len(finished)} sensitivity cases are already complete.", flush=True)
        return

    clean_eta = {name: predict_eta(model, clean) for name, model in models.items()}
    if reuse_b2:
        np.testing.assert_array_equal(clean_eta["B2"], clean_eta["B3"])
        supplied_mixed = pd.read_parquet(args.corrupted_dir / SNAPSHOTS)
        np.testing.assert_array_equal(
            predict_eta(models["B2"], supplied_mixed), predict_eta(models["B3"], supplied_mixed)
        )
        del supplied_mixed
        print("B2 and B3 have identical decision trees, scoring metadata, and clean and mixed ETAs. Reusing B2 sensitivity replay for B3.", flush=True)
    active = {name: model for name, model in models.items() if not (name == "B3" and reuse_b2)}
    clean_metrics = {name: evaluator.evaluate(clean_eta[name], fast=True)["ranking"] for name in active}
    if reuse_b2:
        clean_metrics["B3"] = clean_metrics["B2"]
        del clean_eta["B3"]
    print(f"Cached clean scores and replay references for {len(models)} models.", flush=True)
    for case in cases:
        for seed in SEEDS:
            ident = case.scenario, case.severity, seed
            if ident in finished:
                continue
            tick = perf_counter()
            frame, changed, outage, counts = corruptor.generate(case, seed)
            updates = frame.loc[changed]
            outage_mask = outage if counts["outage_rows"] else None
            results = {}
            for name, model in active.items():
                eta = clean_eta[name].copy()
                # Every untouched row has the same feature vector as in the clean run.
                if len(updates):
                    eta[changed] = predict_eta(model, updates, validate=False)
                results[name] = evaluator.evaluate(eta, fast=True, outage_mask=outage_mask)
            if reuse_b2:
                results["B3"] = results["B2"]
            for name, result in results.items():
                base = {"model": name, **asdict(case), "seed": seed}
                for budget, ranking in result["ranking"].items():
                    common = {**base, "budget": int(budget)}
                    coverage = ranking["known_late_coverage"]
                    clean_coverage = clean_metrics[name][budget]["known_late_coverage"]
                    b0_coverage = results["B0"]["ranking"][budget]["known_late_coverage"]
                    rows.append({
                        **common,
                        **counts,
                        **{key: value for key, value in ranking.items() if key != "weekly"},
                        **result["eta"],
                        **result.get("outage", {}).get(budget, {}),
                        "coverage_drop_vs_clean_pp": 100 * (clean_coverage - coverage),
                        "coverage_gain_vs_B0_corrupted_pp": 100 * (coverage - b0_coverage),
                    })
                    weekly_rows.extend({**common, **week} for week in ranking["weekly"])
            write_csv(weekly_output, weekly_rows)
            write_csv(output, rows)
            finished.add(ident)
            b0 = results["B0"]["ranking"]["5"]["known_late_coverage"]
            b3 = results["B3"]["ranking"]["5"]["known_late_coverage"]
            print(
                f"{len(finished):2d}/{len(cases) * len(SEEDS)} {case.scenario} {case.severity} seed={seed}: "
                f"{len(updates):,} affected, K=5 B0={b0:.2%} B3={b3:.2%}, {perf_counter() - tick:.1f}s",
                flush=True,
            )
            del frame, changed, outage, updates, outage_mask, eta
    print(f"Sensitivity collected {len(rows):,} scenario/model/budget records in {perf_counter() - start:.1f}s.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clean-dir", type=Path, default=HERE / "inputs" / "clean")
    parser.add_argument("--corrupted-dir", type=Path, default=HERE / "inputs" / "corrupted")
    parser.add_argument("--model-dir", type=Path, default=HERE / "models")
    original = HERE.parent / "final project" / "part_b" / "group_validation" / "results" / "B_model.txt"
    parser.add_argument("--original-model", type=Path, default=original)
    parser.add_argument("--raw-data", type=Path, default=HERE.parent / "final project" / "0000 (1).parquet")
    parser.add_argument("--output", type=Path, default=HERE)
    parser.add_argument("--check-generator", action="store_true", help="Verify the supplied scenario without loading any model")
    args = parser.parse_args()
    corruptor, manifest = prepare_inputs(args.clean_dir, args.corrupted_dir)
    verify_reference(corruptor, manifest, args.corrupted_dir)
    if not args.check_generator:
        run(args, corruptor)


if __name__ == "__main__":
    main()
