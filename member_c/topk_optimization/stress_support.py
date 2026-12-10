"""Provenance, case routing, and shared metrics for stages 6–9."""

from pathlib import Path
import sys

import numpy as np
import pandas as pd

from audit_support import HERE, KEYS, check_plan, environment, fingerprint, inventory, ordered_key_hash, read_json, sha256
from optimization_support import EXPECTED_PLAN_SHA256, case_name, content


FIT = HERE / "runs" / "stages_2_5"
PHASE1 = HERE / "runs" / "phase1"
REPORT_METRICS = [
    "identified_late", "alerts", "known_late_coverage", "known_alert_precision", "median_lead_minutes",
    "early_hit_count", "early_coverage_60min", "outage_window_hits", "known_late", "known_alerts",
    "alerts_with_unknown_outcome", "ndcg_at_10", "ndcg_at_10_mixed_groups",
]


def verified_checkpoint(folder):
    ck = read_json(folder / "checkpoint.json")
    if ck["files"] != content(folder):
        raise ValueError(f"Checkpoint contents changed: {folder}")
    return ck


def sealed_experiment():
    plan, h = check_plan()
    if h != EXPECTED_PLAN_SHA256:
        raise ValueError("Frozen plan hash changed")
    specs = read_json(HERE / "input_manifest.json")["files"]
    paths = inventory(h, *specs)
    env = environment(plan, "model")
    prior = read_json(PHASE1 / "baselines" / "reproduction.json")
    if not prior["passed"] or prior["environment"] != env or prior["experiment_plan_sha256"] != h:
        raise ValueError("Stage 1 baseline or model environment changed")
    for model in prior["models"].values():
        for key in ("regenerated_scores", "a_metrics_file"):
            record = model[key]
            if not model["complete_grader_json_matches_archive"] or fingerprint(Path(record["path"])) != record:
                raise ValueError("Stage 1 baseline reference changed")
    reference = read_json(PHASE1 / "corruption" / "regression.json")
    if not reference["passed"] or reference["experiment_plan_sha256"] != h:
        raise ValueError("Stage 1 disturbance reference changed")
    for record in reference["generated"].values():
        if fingerprint(Path(record["path"])) != record:
            raise ValueError("Stage 1 disturbance reference file changed")
    selection_path = FIT / "results" / "selection.json"
    selection = read_json(selection_path)
    if (selection["winner"] != "order_weighted" or selection["decision"] != "new_candidate"
            or selection["experiment_plan_sha256"] != h
            or verified_checkpoint(selection_path.parent)["signature"]["plan"] != h):
        raise ValueError("Frozen validation selection changed")
    models = {}
    for win in plan["windows"]:
        w = win["id"]
        models[w] = {}
        for recipe in plan["training"]["models"]:
            name = recipe["id"]
            folder = FIT / w / "models" / name
            ck = verified_checkpoint(folder)
            model = read_json(folder / "training.json")
            if (model["trees"] != 240 or model["model_sha256"] != ck["files"]["model.txt"]
                    or ck["signature"]["recipe"] != recipe or ck["signature"]["environment"] != env):
                raise ValueError(f"Frozen model changed for {w} {name}")
            models[w][name] = model["model_sha256"]
    graders = {k: sha256(paths[k]) for k in ("a_grader", "a_helper")}
    return plan, h, paths, env, reference["environment"], graders, models, sha256(selection_path)


def load_grader(path):
    sys.path.insert(0, str(path.parent))
    import pickup_benchmark as a

    if Path(a.__file__).resolve() != path.resolve():
        raise ValueError("Loaded evaluator differs from frozen A")
    return a


def grid(plan):
    spec = plan["stress_test"]
    yield "clean", "clean", None
    for scenario in spec["scenarios"]:
        for severity in spec["severity"]:
            for seed in spec["seeds"]:
                yield scenario, severity, seed


def reuse_from_fit(case, plan):
    scenario, severity, seed = case
    return scenario == "clean" or (severity == plan["selection"]["severity"] and
                                   scenario in plan["selection"]["scenarios"])


def tag(case):
    scenario, severity, seed = case
    return "clean" if seed is None else f"{scenario}_{severity}_{seed}"


def rooted_view(run, w, case, plan):
    scenario, _, seed = case
    if scenario == "clean":
        return FIT / w / "data" / "clean"
    if w != plan["stress_test"]["window"] or reuse_from_fit(case, plan):
        return FIT / w / "views" / case_name(scenario, seed)
    return run / "views" / tag(case)


def scored_folder(run, w, case, model, plan, kind):
    scenario, _, seed = case
    if w != plan["stress_test"]["window"] or reuse_from_fit(case, plan):
        return FIT / w / kind / case_name(scenario, seed) / model
    return run / kind / tag(case) / model


def valid_score(path, keys):
    table = pd.read_parquet(path)
    if list(table) != KEYS + ["score"] or not table[KEYS].equals(keys):
        raise ValueError(f"Score keys or schema differ: {path}")
    scores = table.score.to_numpy(dtype=float)
    if not np.isfinite(scores).all():
        raise ValueError(f"Nonfinite score in {path}")
    return scores


def csv_out(path, rows):
    if isinstance(rows, pd.DataFrame):
        rows.to_csv(path, index=False, encoding="utf-8-sig")
    else:
        pd.DataFrame(rows).to_csv(path, index=False, encoding="utf-8-sig")


def check_windows_audit(w):
    path = FIT / w / "data" / "clean"
    verified_checkpoint(path)
    audit = read_json(path / "audit.json")
    keys = pd.read_parquet(path / "validation_snapshots.parquet", columns=KEYS)
    if (keys.duplicated().any() or keys.isna().any().any()
            or ordered_key_hash(keys) != audit["validation_key_sha256"]):
        raise ValueError("A candidate keys changed after window preparation")
    return path, audit, keys
