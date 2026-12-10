"""Frozen Historical Test inputs, model freeze and outcome-free scoring."""

from datetime import datetime, timezone
from io import BytesIO
import hashlib
import logging
from pathlib import Path
import shutil
from zipfile import ZipFile

import lightgbm as lgb
import numpy as np
import pandas as pd

from audit_support import HERE, KEYS, ordered_key_hash, read_json, sha256, write_json
from fit_optimization import features
from optimization_support import checkpoint, check_keys, check_views, code_hashes
from stress_support import FIT, sealed_experiment, valid_score, verified_checkpoint


VALIDATED = HERE / "runs" / "stages_6_9"
EXPECTED_ROWS = 2_600_831
EXPECTED_LATE = 8_170
COMPARE = ("enhanced", "order_weighted")
MUTABLE = ["waiting", "courier_open_orders"]


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def from_zip(archive, name):
    data = archive.read(name)
    return pd.read_parquet(BytesIO(data)), hashlib.sha256(data).hexdigest()


def preflight():
    plan, h, paths, model_env, corruption_env, graders, models, selection = sealed_experiment()
    records = {}
    for path in sorted(VALIDATED.rglob("checkpoint.json")):
        checked = verified_checkpoint(path.parent)
        if checked["signature"]["plan"] != h:
            raise ValueError("Prior validation checkpoint differs from plan")
        records[path.relative_to(VALIDATED).as_posix()] = sha256(path)
    stages = read_json(VALIDATED / "reports" / "summary.json")
    stress = read_json(VALIDATED / "stress" / "stress.json")
    if (stages["plan_sha256"] != h or stages["selection_sha256"] != selection
            or stages["counts"]["budget_records"] != 444 or stages["pairs_total"] != 37
            or stress["model_environment"] != model_env or stress["corruption_environment"] != corruption_env
            or stress["window2_model_hashes"] != models["window_2"]):
        raise ValueError("Stages 6–9 evidence or environment differs from the frozen setup")
    for view in stress["views"]:
        files = {view["source_path"]: view["input_sha256"]}
        for item in view["models"].values():
            files.update({item["score_path"]: item["score_sha256"], item["evaluation_path"]: item["evaluation_sha256"]})
        if any(sha256(Path(path)) != digest for path, digest in files.items()):
            raise ValueError("Validated per-view input or score changed")
    return plan, h, paths, model_env, corruption_env, graders, models, selection, records


def freeze(run, plan, h, paths, env, corruption, graders, models, selection, prior):
    w = plan["stress_test"]["window"]
    window = next(item for item in plan["windows"] if item["id"] == w)
    cutoff = plan["historical_test"]["final_training_cutoff_exclusive"]
    if window["train_cutoff_exclusive"] != cutoff:
        raise ValueError("Final cutoff differs from Window 2")
    clean = FIT / w / "data" / "clean"
    verified_checkpoint(clean)
    audit = read_json(clean / "audit.json")
    if audit["period"] != window or pd.Timestamp(audit["train_last_pickup"]) >= pd.Timestamp(cutoff):
        raise ValueError("Window 2 labels or period differ from frozen cutoff")
    signature = {"plan": h, "selection": selection, "validation_checkpoints": prior,
                 "training_data": {"clean": sha256(clean / "train_snapshots.parquet"),
                                   "mixed": sha256(paths["mixed_train"])},
                 "clean_release_sha256": sha256(paths["clean_train"]), "model_hashes": models[w],
                 "test_archive_sha256": sha256(paths["a_historical_archive"]),
                 "model_environment": env, "corruption_environment": corruption,
                 "grader": graders, "training_audit_sha256": sha256(clean / "audit.json"),
                 "code": code_hashes("historical_freeze.py", "run_historical.py", "historical_replay.py",
                                     "historical_timing.py", "validate_optimization.py", "run_paired.py",
                                     "fit_optimization.py", "audit_support.py", "optimization_support.py")}
    def record(out):
        trained = {}
        recipes = plan["training"]["models"]
        for recipe in recipes:
            name = recipe["id"]
            reference = FIT / w / "models" / name
            check = verified_checkpoint(reference)
            source = check["signature"]
            train = read_json(reference / "training.json")
            parameters = {**plan["training"]["common_params"], "objective": recipe["objective"]}
            if name == "lambdarank":
                parameters.update({k: recipe[k] for k in ("metric","eval_at","label_gain","lambdarank_truncation_level")})
            if (source["training_input"] != signature["training_data"][recipe["view"]]
                    or source["code"] != code_hashes(*source["code"])
                    or source["window"] != w or source["plan"] != h
                    or train["configuration"] != parameters or train["trees"] != plan["training"]["common_params"]["n_estimators"]
                    or train["features"] != plan["layout"]["features"] or train["region_categories"] != audit["region_categories"]
                    or check["files"]["model.txt"] != models[w][name] or source["environment"] != env):
                raise ValueError(f"Model training provenance differs from frozen plan: {name}")
            model_path = Path("models") / f"{name}.txt"
            (out / model_path.parent).mkdir(exist_ok=True)
            shutil.copyfile(reference / "model.txt", out / model_path)
            if sha256(out / model_path) != models[w][name]:
                raise ValueError(f"Copied model differs from source: {name}")
            trained[name] = {**train, "recipe": recipe, "weight_rule": recipe["weight"],
                             "training_file_sha256": source["training_input"],
                             "file": model_path.as_posix(), "source_model_sha256": models[w][name]}
        shutil.copyfile(HERE / "experiment_plan.json", out / "experiment_plan.json")
        shutil.copyfile(FIT / "results" / "selection.json", out / "selection.json")
        if sha256(out / "selection.json") != selection or sha256(out / "experiment_plan.json") != h:
            raise ValueError("Copied selection or plan changed")
        write_json(out / "freeze.json", {
            "frozen_at_utc": utc_now(), "protocol": plan["protocol"], "plan_sha256": h, "selection_sha256": selection,
            "selected_model": "order_weighted", "source_window": w, "training_cutoff_exclusive": cutoff,
            "training_labels_last_known": audit["train_last_pickup"], "training_rows": audit["train_rows"],
            "training_audit": audit, "planned_models": list(trained), "models": trained,
            "environments": {"model": env, "corruption": corruption}, "input_archive_sha256": signature["test_archive_sha256"],
            "test_experiment": plan["historical_test"], "evaluation_rules": plan["replay"], "grader_sha256": graders,
            "code_sha256": signature["code"], "c_historical_source_revision": plan["sources"]["c_commit"],
            "selection_rule": plan["selection"], "core_comparison": list(COMPARE),
            "analysis_timing": "The current pipeline scores and seals all models and scenarios before opening the outcome members.",
        })
    return checkpoint(run / "frozen", signature, record)


def validate_members(archive, plan, graders):
    names = set(archive.namelist())
    scenes = plan["historical_test"]["scenarios"]
    allowed = {f"{scene}/test_snapshots.parquet" for scene in scenes}
    if not allowed.issubset(names):
        raise ValueError("Frozen A archive lacks exact released scenario members")
    for key, file in (("a_grader", "pickup_benchmark.py"), ("a_helper", "pickup_pilot.py")):
        if hashlib.sha256(archive.read("code/"+file)).hexdigest() != graders[key]:
            raise ValueError("Pinned A Grader differs from official Test archive")


def score(run, plan, h, paths, graders):
    freeze_ck = verified_checkpoint(run / "frozen")
    frozen = read_json(run / "frozen" / "freeze.json")
    config = plan["historical_test"]
    archive_path = paths["a_historical_archive"]
    signature = {"plan": h, "freeze": freeze_ck["files"]["freeze.json"],
                 "archive": frozen["input_archive_sha256"], "environment": frozen["environments"]["model"],
                 "code": code_hashes("historical_freeze.py", "fit_optimization.py", "stress_support.py")}
    models = frozen["models"]
    names = plan["layout"]["features"]
    threads = plan["training"]["common_params"]["n_jobs"]
    boosters = {name: lgb.Booster(model_file=str(run / "frozen" / r["file"])) for name,r in models.items()}
    metadata = {}
    begin = pd.Timestamp(config["start_inclusive"]).value//10**9
    end = pd.Timestamp(config["end_exclusive"]).value//10**9
    clean = None
    with ZipFile(archive_path) as release:
        validate_members(release, plan, graders)
        for scene in config["scenarios"]:
            member = f"{scene}/test_snapshots.parquet"
            frame, sha = from_zip(release, member)
            if list(frame.columns) != list(dict.fromkeys(KEYS + names)):
                raise ValueError(f"Unapproved Historical Test feature columns: {scene}")
            keys = frame[KEYS]
            check_keys(frame)
            if len(frame) != EXPECTED_ROWS or not (frame.snapshot.ge(begin) & frame.snapshot.lt(end)).all():
                raise ValueError("Historical Test rows or dates differ from released scope")
            if clean is None:
                if scene != "clean":
                    raise ValueError("Expected Clean anchor first")
                clean = frame
            else:
                check_views(clean, frame)
            ordered = ordered_key_hash(frame)
            scene_info = {"snapshot_member": member, "input_sha256": sha, "ordered_key_sha256": ordered,
                          "rows": len(frame), "missing_waiting": int(frame.waiting.isna().sum()),
                          "missing_workload": int(frame.courier_open_orders.isna().sum()), "scores": {}}
            for name, spec in models.items():
                path = run / "predictions" / scene / name
                if spec["features"] != names:
                    raise ValueError("Frozen score feature order changed")
                if (boosters[name].feature_name() != names
                        or boosters[name].pandas_categorical != [spec["region_categories"]]):
                    raise ValueError("Model feature order or category mapping differs from freeze")
                sig = {**signature, "scene": scene, "input_sha256": sha, "ordered_key_sha256": ordered,
                       "model_sha256": spec["model_sha256"]}
                def predict(out):
                    x = features(frame, names, spec["region_categories"])
                    values = boosters[name].predict(x, num_threads=threads, validate_features=True)
                    if values.shape != (len(frame),) or not np.isfinite(values).all():
                        raise ValueError("Historical Test produced nonfinite or misaligned scores")
                    keys.assign(score=values).to_parquet(out / "scores.parquet", index=False)

                ck = checkpoint(path, sig, predict)
                values = valid_score(path / "scores.parquet", keys)
                scene_info["scores"][name] = {
                    "file": (path / "scores.parquet").relative_to(run).as_posix(),
                    "sha256": ck["files"]["scores.parquet"], "model_sha256": spec["model_sha256"],
                    "rows": len(values), "unique_complete_finite_keys": True, "min_score": float(values.min()),
                    "max_score": float(values.max()), "negative_scores": int((values<0).sum()),
                }
            metadata[scene] = scene_info
            logging.info("Historical Test snapshot-only prediction verified for %s", scene)
    files = [entry for v in metadata.values() for entry in v["scores"].values()]
    if len(files) != 20 or len({m["ordered_key_sha256"] for m in metadata.values()}) != 1:
        raise ValueError("Historical Test scoring grid or candidate keys inconsistent")
    def seal(out):
        write_json(out / "score_seal.json", {
            "sealed_at_utc": utc_now(), "freeze_sha256": signature["freeze"], "plan_sha256": h,
            "archive_sha256": signature["archive"], "files": len(files), "outcome_members_opened": False,
            "ordered_candidate_keys_equal": True, "historical_period": config,
            "feature_order": names, "scenarios": metadata,
        })
    checkpoint(run / "score_seal", {**signature, "inputs": metadata}, seal)
    logging.info("All 20 scores sealed. Stage 10 may now open the outcome members.")


def read_seal(run, frozen, h, archive):
    folder = run / "score_seal"
    verified_checkpoint(folder)
    path = folder / "score_seal.json"
    seal = read_json(path)
    if (seal["plan_sha256"] != h or seal["archive_sha256"] != sha256(archive)
            or seal["freeze_sha256"] != sha256(run / "frozen" / "freeze.json") or seal["files"] != 20
            or seal["outcome_members_opened"] or not seal["ordered_candidate_keys_equal"]
            or set(seal["scenarios"]) != set(frozen["test_experiment"]["scenarios"])):
        raise ValueError("Historical Test outcome gate rejected score seal")
    for scenario, view in seal["scenarios"].items():
        if set(view["scores"]) != set(frozen["models"]) or view["rows"] != EXPECTED_ROWS:
            raise ValueError("Score seal missing a frozen scenario/model")
        for name, score in view["scores"].items():
            path_score = run / score["file"]
            if (not path_score.resolve().is_relative_to(run.resolve())
                    or score["model_sha256"] != frozen["models"][name]["model_sha256"]
                    or score["rows"] != EXPECTED_ROWS or not score["unique_complete_finite_keys"]
                    or sha256(path_score) != score["sha256"]):
                raise ValueError(f"Sealed score changed: {scenario}/{name}")
    return seal, sha256(path)
