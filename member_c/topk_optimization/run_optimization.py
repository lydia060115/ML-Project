"""Orchestrate the sealed stage 2–5 experiment; no stress sweep or Test code runs."""

import argparse
import json
import logging
from pathlib import Path
import subprocess
import sys

from audit_support import HERE, check_plan, environment, fingerprint, inventory, read_json, sha256
from fit_optimization import train_window
from optimization_support import EXPECTED_PLAN_SHA256, checkpoint, code_hashes
from prepare_windows import prepare
from smoke_optimization import run_smoke


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("run", type=Path, help="Experiment directory below this project's runs folder")
    p.add_argument("--corruption-python", type=Path, required=True)
    p.add_argument("--through", choices=("smoke", "fit", "selection"), default="selection")
    args = p.parse_args()
    run = args.run.resolve()
    parent = (HERE / "runs").resolve()
    phase1 = parent / "phase1"
    if not run.is_relative_to(parent) or run == parent or run.is_relative_to(phase1):
        raise ValueError("Use a separate run directory under runs/")
    run.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.StreamHandler(), logging.FileHandler(run / "run.log", encoding="utf-8")])
    try:
        execute(args, run, phase1)
    except Exception:
        logging.exception("Stage 2–5 failed; completed checkpoints were preserved")
        raise


def execute(args, run, phase1):
    plan, plan_hash = check_plan()
    if plan_hash != EXPECTED_PLAN_SHA256:
        raise ValueError("The requested frozen plan changed")
    manifest = read_json(HERE / "input_manifest.json")
    paths = inventory(plan_hash, *manifest["files"])
    env = environment(plan, "model")
    result = subprocess.run([str(args.corruption_python), "-X", "utf8", "-B",
                             str(HERE / "generate_window_view.py"), "--environment"],
                            check=True, capture_output=True, text=True, encoding="utf-8")
    corruption_env = json.loads(result.stdout)
    for kind, role_env, file in (
        ("baselines", env, "reproduction.json"), ("corruption", corruption_env, "regression.json")):
        prior = read_json(phase1 / kind / file)
        if not prior["passed"] or prior["environment"] != role_env or prior["experiment_plan_sha256"] != plan_hash:
            raise ValueError(f"Frozen stage 1 reference mismatch: {kind}")
        artifacts = (list(prior["generated"].values()) if kind == "corruption" else
                     [m[k] for m in prior["models"].values() for k in ("regenerated_scores", "a_metrics_file")])
        for artifact in artifacts:
            if fingerprint(Path(artifact["path"])) != artifact:
                raise ValueError("Stage 1 archived output changed")

    sys.path.insert(0, str(paths["a_grader"].parent))
    import pickup_benchmark as a

    if Path(a.__file__).resolve() != paths["a_grader"].resolve():
        raise ValueError("Different A Grader from the frozen manifest")
    a_hashes = {k: sha256(paths[k]) for k in ("a_grader", "a_helper")}
    smoke_sig = {"plan": plan_hash, "grader": a_hashes, "environment": env,
                 "code": code_hashes("smoke_optimization.py", "optimization_support.py", "audit_support.py",
                                     "fit_optimization.py", "prepare_windows.py")}
    checkpoint(run / "smoke", smoke_sig, lambda out: run_smoke(out, plan, a))
    if args.through == "smoke":
        return
    prepare(run, plan, plan_hash, paths, a, env, args.corruption_python, corruption_env)
    for w in plan["windows"]:
        train_window(run, w, plan, plan_hash, paths, env)
    if args.through == "fit":
        return
    from validate_optimization import evaluate_windows
    from select_optimization import select_and_publish

    rows, historical = evaluate_windows(run, plan, plan_hash, paths, a, env)
    select_and_publish(run, plan, plan_hash, rows, historical)


if __name__ == "__main__":
    main()
