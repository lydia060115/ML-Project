"""Execute the fixed 37-view stress grid with frozen Window 2 models."""

import argparse
from concurrent.futures import ProcessPoolExecutor
import logging
from pathlib import Path
import subprocess

import lightgbm as lgb
import numpy as np
import pandas as pd

from audit_support import HERE, KEYS, read_json, sha256, write_json
from fit_optimization import features
from optimization_support import check_views, checkpoint, code_hashes
from stress_support import (
    FIT, PHASE1, check_windows_audit, csv_out, grid, load_grader, reuse_from_fit,
    rooted_view, scored_folder, sealed_experiment, tag, valid_score, verified_checkpoint,
)
from validate_optimization import AuxiliaryRanking, evaluate_view


STATE = {}


def generator_command(python, script, *args):
    result = subprocess.run([str(python), "-X", "utf8", "-B", str(HERE / script), *map(str, args)],
                            capture_output=True, text=True, encoding="utf-8", check=False)
    if result.returncode:
        raise RuntimeError(f"Generator failed ({result.returncode}): {result.stdout}\n{result.stderr}")


def check_regression(run, plan_hash, python, expected, paths):
    result_dir = run / "regression"
    signature = {"plan": plan_hash, "environment": expected,
                 "inputs": {k: sha256(paths[k]) for k in ("raw_shanghai", "clean_validation", "mixed_validation",
                                                         "mixed_flags", "mixed_outage_windows", "corruption_generator")},
                 "code": code_hashes("verify_corruption.py", "audit_support.py")}
    checkpoint(result_dir, signature,
               lambda out: generator_command(python, "verify_corruption.py", out / "regenerated"))
    result = read_json(result_dir / "regenerated" / "regression.json")
    old = read_json(PHASE1 / "corruption" / "regression.json")
    if (not result["passed"] or result["outage_rows"]["regenerated"] != old["outage_rows"]["regenerated"]
            or result["ordered_key_sha256"] != old["ordered_key_sha256"] or result["environment"] != expected):
        raise ValueError("Moderate Mixed historical disturbance parity failed")


def init_worker(run, plan, plan_hash, paths, env, corruption_env, graders, models, python):
    w = plan["stress_test"]["window"]
    folder, audit, keys = check_windows_audit(w)
    clean_path = folder / "validation_snapshots.parquet"
    clean = pd.read_parquet(clean_path)
    labels_path = folder / "validation_outcomes.parquet"
    labels = pd.read_parquet(labels_path)
    a = load_grader(paths["a_grader"])
    ctx = a.score_context(clean, labels)
    if not ctx[KEYS].equals(keys):
        raise ValueError("Grader did not preserve validation candidate order")
    rank_k = next(r["eval_at"][0] for r in plan["training"]["models"] if r["id"] == "lambdarank")
    algorithm_hashes = code_hashes("run_stress.py", "stress_support.py", "fit_optimization.py",
                                   "optimization_support.py", "validate_optimization.py", "audit_support.py")
    ids = list(models[w])
    predictions = {}
    for name in ids:
        folder_old = FIT / w / "predictions" / "clean" / name
        old = verified_checkpoint(folder_old)
        if old["signature"]["model"] != models[w][name] or old["signature"]["view"] != sha256(clean_path):
            raise ValueError("Clean prediction reference does not match the frozen model or input")
        scores = valid_score(folder_old / "scores.parquet", keys)
        predictions[name] = (scores, old["files"]["scores.parquet"])
    STATE.update(run=run, w=w, plan=plan, h=plan_hash, paths=paths, env=env, corruption_env=corruption_env,
                 graders=graders, model_hashes=models[w], python=python, keys=keys, a=a, clean=clean,
                 clean_path=clean_path, clean_sha=sha256(clean_path), labels=labels,
                 labels_sha=sha256(labels_path), ctx=ctx, ranking=AuxiliaryRanking(ctx, rank_k),
                 start=pd.Timestamp(audit["period"]["validation_start_inclusive"]),
                 end=pd.Timestamp(audit["period"]["validation_end_exclusive"]),
                 audit=audit, ids=ids, code=algorithm_hashes, clean_predictions=predictions,
                 boosters={name: lgb.Booster(model_file=str(FIT / w / "models" / name / "model.txt")) for name in ids})


def new_view(case, path):
    d = STATE
    signature = {"plan": d["h"], "environment": d["corruption_env"], "case": list(case),
                 "keys": d["audit"]["validation_key_sha256"], "clean": d["clean_sha"],
                 "raw": sha256(d["paths"]["raw_shanghai"]), "generator": sha256(d["paths"]["corruption_generator"]),
                 "code": code_hashes("generate_stress_view.py", "audit_support.py", "run_stress.py")}
    def build(out):
        generator_command(d["python"], "generate_stress_view.py", d["clean_path"], out, *case)
    return checkpoint(path, signature, build)


def check_reused(model, case, pred_path, eval_path, view_hash, flags_hash):
    d = STATE
    pred = verified_checkpoint(pred_path)
    replay_ck = verified_checkpoint(eval_path)
    expected = {"plan": d["h"], "env": d["env"], "grader": d["graders"], "view": view_hash,
                "ordered_keys": d["audit"]["validation_key_sha256"], "model": d["model_hashes"][model],
                "code": code_hashes("validate_optimization.py", "fit_optimization.py", "audit_support.py",
                                    "optimization_support.py", "reproduce_baselines.py")}
    if pred["signature"] != expected:
        raise ValueError(f"Prior prediction is incompatible: {case} {model}")
    full = {**expected, "score_sha256": pred["files"]["scores.parquet"],
            "outcomes": d["labels_sha"], "outage_flags": flags_hash}
    if replay_ck["signature"] != full:
        raise ValueError(f"Prior evaluation is incompatible: {case} {model}")
    valid_score(pred_path / "scores.parquet", d["keys"])
    return pred["files"]["scores.parquet"]


def stress_case(case):
    d = STATE
    scenario, severity, seed = case
    run, w, plan = d["run"], d["w"], d["plan"]
    old = reuse_from_fit(case, plan)
    folder = rooted_view(run, w, case, plan)
    if old:
        view_checkpoint = verified_checkpoint(folder)
        if view_checkpoint["signature"]["plan"] != d["h"]:
            raise ValueError("Prior view belongs to a different plan")
    else:
        new_view(case, folder)
    source = folder / "validation_snapshots.parquet"
    view = d["clean"] if seed is None else pd.read_parquet(source)
    view_hash = sha256(source)
    check_views(d["clean"], view)
    flags_hash, corrupted = None, None
    outage = np.zeros(len(view), dtype=bool)
    changed = np.zeros(len(view), dtype=bool)
    if seed is not None:
        flag_path = folder / "validation_corruption_flags.parquet"
        flags_hash = sha256(flag_path)
        flags = pd.read_parquet(flag_path, columns=KEYS + ["continuous_outage"])
        if not flags[KEYS].equals(d["keys"]):
            raise ValueError("Outage flags are misaligned")
        outage = flags.continuous_outage.to_numpy()
        del flags
        mutated = ["waiting", "courier_open_orders"]
        changed = (view[mutated].ne(d["clean"][mutated])).any(axis=1).to_numpy()
        corrupted = read_json(folder / "corruption.json")
        if (int(changed.sum()) != corrupted["statistics"]["affected_rows"]
                or int(outage.sum()) != corrupted["statistics"]["outage_rows"]
                or corrupted["environment"] != d["corruption_env"]):
            raise ValueError("Stored corruption statistics or environment do not match")
    view_meta = {"scenario": scenario, "severity": severity, "seed": seed, "view": tag(case),
                 "rows": len(view), "candidate_sha256": d["audit"]["validation_key_sha256"],
                 "input_sha256": view_hash, "outcomes_sha256": d["labels_sha"], "flags_sha256": flags_hash,
                 "source_path": str(source), "reused_stage_2_5": old, "affected_rows": int(changed.sum()),
                 "waiting_missing": int(view.waiting.isna().sum()),
                 "workload_missing": int(view.courier_open_orders.isna().sum()),
                 "outage_rows": int(outage.sum()), "corruption": corrupted, "models": {}}
    if not old:
        x = features(view.loc[changed], plan["layout"]["features"], d["audit"]["region_categories"])
    rows, weeks = [], []
    threads = plan["training"]["common_params"]["n_jobs"]
    early = plan["selection"]["constraints"]["early_lead_minutes_inclusive"]
    for name in d["ids"]:
        pred_path = scored_folder(run, w, case, name, plan, "predictions")
        eval_path = scored_folder(run, w, case, name, plan, "evaluations")
        model_hash = d["model_hashes"][name]
        if old:
            score_hash = check_reused(name, case, pred_path, eval_path, view_hash, flags_hash)
        else:
            clean_score, clean_score_hash = d["clean_predictions"][name]
            signature = {"plan": d["h"], "environment": d["env"], "code": d["code"], "view": view_hash,
                         "candidate_keys": view_meta["candidate_sha256"], "model": model_hash,
                         "unchanged_row_source": clean_score_hash}
            def predict(out):
                values = clean_score.copy()
                if len(x):
                    values[changed] = d["boosters"][name].predict(x, num_threads=threads, validate_features=True)
                if not np.isfinite(values).all():
                    raise ValueError("Nonfinite prediction")
                d["keys"].assign(score=values).to_parquet(out / "scores.parquet", index=False)
            pred = checkpoint(pred_path, signature, predict)
            values = valid_score(pred_path / "scores.parquet", d["keys"])
            score_hash = pred["files"]["scores.parquet"]
            eval_sig = {**signature, "score": score_hash, "grader": d["graders"],
                        "labels": d["labels_sha"], "flags": flags_hash}
            common = {"window": w, "scenario": scenario, "severity": severity, "seed": seed, "model": name,
                      "input_sha256": view_hash, "score_sha256": score_hash, "candidate_rows": len(view),
                      "known_late": d["audit"]["known_late"]}
            checkpoint(eval_path, eval_sig, lambda out: evaluate_view(
                out, d["a"], d["ctx"], d["labels"], values, d["start"], d["end"], early,
                outage, d["ranking"], common))
        metric_file = eval_path / "evaluation.json"
        result = read_json(metric_file)
        view_meta["models"][name] = {"model_sha256": model_hash, "score_sha256": score_hash,
                                    "score_path": str(pred_path / "scores.parquet"),
                                    "evaluation_sha256": sha256(metric_file), "evaluation_path": str(metric_file)}
        for k, metrics in result["budgets"].items():
            row = {"window": w, "view": tag(case), "scenario": scenario, "severity": severity, "seed": seed,
                   "model": name, "K": int(k), "known_late": d["audit"]["known_late"],
                   "candidate_rows": len(view), "candidate_orders": d["audit"]["candidate_orders"],
                   "known_alerts": metrics["alerts"] - metrics["alerts_with_unknown_outcome"],
                   "input_sha256": view_hash, "candidate_sha256": view_meta["candidate_sha256"],
                   "score_sha256": score_hash, "affected_rows": view_meta["affected_rows"],
                   "waiting_missing": view_meta["waiting_missing"], "workload_missing": view_meta["workload_missing"],
                   "outage_rows": view_meta["outage_rows"], "reused_stage_2_5": old,
                   **result["auxiliary_ranking"], **{m: v for m, v in metrics.items() if m != "weekly"}}
            rows.append(row)
            for item in metrics["weekly"]:
                weeks.append({"view": tag(case), "scenario": scenario, "severity": severity, "seed": seed,
                              "model": name, "K": int(k), **item,
                              "known_alerts": item["alerts"]-item["alerts_with_unknown_outcome"]})
    return view_meta, rows, weeks


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("run", type=Path)
    p.add_argument("--corruption-python", required=True, type=Path)
    p.add_argument("--workers", type=int, default=3)
    args = p.parse_args()
    run = args.run.resolve()
    parent = (HERE / "runs").resolve()
    if run.parent != parent or run in (FIT, PHASE1) or args.workers < 1:
        raise ValueError("Use a separate direct child of runs and a positive worker count")
    run.mkdir(exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.StreamHandler(), logging.FileHandler(run / "stress.log", encoding="utf-8")])
    try:
        execute(run, args)
    except Exception:
        logging.exception("Stress interrupted; valid checkpoints were preserved")
        raise


def execute(run, args):
    plan, h, paths, env, corruption, graders, models, selection = sealed_experiment()
    logging.info("Frozen plan, 27 inputs, both baseline results, eight models and selection verified")
    check_regression(run, h, args.corruption_python, corruption, paths)
    logging.info("Regenerated historical moderate Mixed, 13,552 outage rows and exact agreement")
    cases = list(grid(plan))
    if len(cases) != plan["stress_test"]["views"] + 1 or len(set(cases)) != len(cases):
        raise ValueError("Unexpected frozen case grid")
    with ProcessPoolExecutor(max_workers=args.workers, initializer=init_worker,
                             initargs=(run, plan, h, paths, env, corruption, graders, models,
                                       args.corruption_python)) as pool:
        results = []
        for i, result in enumerate(pool.map(stress_case, cases, chunksize=1), 1):
            results.append(result)
            logging.info("%s/%s validated %s (%s)", i, len(cases), result[0]["view"],
                         "reused stages 2–5" if result[0]["reused_stage_2_5"] else "stress checkpoint")
    views = [item[0] for item in results]
    rows = [row for item in results for row in item[1]]
    weekly = [row for item in results for row in item[2]]
    expected_models = set(models[plan["stress_test"]["window"]])
    expected_budgets = {plan["replay"]["primary_budget"], *plan["replay"]["supplemental_budgets"]}
    keys = {(tag(case), m, k) for case in cases for m in expected_models for k in expected_budgets}
    if len(rows) != len(keys) or keys != {(r["view"], r["model"], r["K"]) for r in rows}:
        raise ValueError("Stress output duplicate or missing budget record")
    reused = sum(v["reused_stage_2_5"] for v in views)
    hashes = {v["view"]: [v["input_sha256"], *[m["evaluation_sha256"] for m in v["models"].values()]] for v in views}
    signature = {"plan": h, "selection": selection, "environment": env, "corruption_environment": corruption,
                 "evaluations": hashes, "code": code_hashes("run_stress.py", "stress_support.py")}
    def write_stress(out):
        write_json(out / "stress.json", {"plan_sha256": h, "selection_sha256": selection,
                   "selected_model": "order_weighted", "model_environment": env, "corruption_environment": corruption,
                   "completed_views": len(views), "reused_stage_2_5_views": reused,
                   "new_grid_views": len(views)-reused, "budget_records": len(rows), "weekly_records": len(weekly),
                   "window2_model_hashes": models[plan["stress_test"]["window"]], "views": views, "rows": rows})
        csv_out(out / "stress_by_seed.csv", rows)
        csv_out(out / "stress_weekly.csv", weekly)
    checkpoint(run / "stress", signature, write_stress)
    logging.info("Stress complete. %d unique records across %d views", len(rows), len(views))


if __name__ == "__main__":
    main()
