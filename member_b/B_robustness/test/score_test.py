"""Generate and freeze Member B's original and robustness Test submissions without outcomes."""

import argparse
import hashlib
import json
from pathlib import Path
import platform
import shutil
import sys
import tempfile
import time
from zipfile import ZipFile

import lightgbm as lgb
import numpy as np
import pandas as pd
import pyarrow
import pyarrow.parquet as pq


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from models import (FEATURES, INPUT_COLUMNS, KEYS, MUTABLE_FEATURES, ORIGINAL_MODEL,
                    check_snapshots, load_model, predict_eta, write_scores)


SCENARIOS = ("clean", "noise_only", "missing_only", "outage_only", "mixed")
PROTOCOL = "lade-p-sh-pickup-alert-v1"
TEST_PERIOD = {"start_inclusive": "2022-09-25", "end_exclusive": "2022-11-01"}


def sha256(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def archive_json(archive, member):
    return json.loads(archive.read(member))


def read_models():
    frozen = json.loads((HERE.parent / "model_config.json").read_text(encoding="utf-8"))
    selected = json.loads((HERE.parent / "training_record.json").read_text(encoding="utf-8"))
    if (frozen["selected_variant"] != "B2_c75" or selected["selected_variant"] != "B2_c75" or
            frozen["formal_test_scored"] is not False or selected["formal_test_scored"] is not False):
        raise ValueError("Expected the pre-Test B2_c75 configuration and training record")
    release = json.loads((HERE.parent / "B0_verification.json").read_text(encoding="utf-8"))
    model_files = {"B0": ORIGINAL_MODEL, "B2": HERE.parent / frozen["model_file"]}
    expected = {"B0": release["original_model_sha256"], "B2": frozen["model_sha256"]}
    models, records = {}, {}
    for name, model_file in model_files.items():
        if sha256(model_file) != expected[name]:
            raise ValueError(f"{name} hash differs from the pre-Test frozen hash")
        booster = load_model(model_file)
        if (booster.feature_name() != FEATURES or booster.feature_name() != frozen["feature_order"] or
                booster.pandas_categorical[0] != frozen["region_categories"] or booster.current_iteration() != 120):
            raise ValueError(f"{name} feature names, region categories or tree count differ")
        models[name] = booster
        records[name] = {"variant": "B2_c75" if name == "B2" else "B0_original", "sha256": expected[name],
                         "feature_order": booster.feature_name(), "region_categories": booster.pandas_categorical[0],
                         "trees": booster.current_iteration()}
    return models, records


def score_name(model, scenario):
    if model == "B0" and scenario == "clean":
        return "B_test_scores.parquet"
    return f"{model}_test_{scenario}_scores.parquet"


def score_stage(archive_path, output):
    output = output.resolve()
    audit_file = output / "B_score_audit.json"
    if audit_file.exists():
        raise FileExistsError(f"These submissions are already frozen. Choose a new --output: {output}")
    submissions = output / "submissions"
    submissions.mkdir(parents=True, exist_ok=True)
    models, model_records = read_models()
    protected = [field for field in INPUT_COLUMNS if field not in MUTABLE_FEATURES]
    audit = {"protocol": PROTOCOL, "evaluation_split": "test", "test_period": TEST_PERIOD,
             "status": "scores_frozen", "model_fit_performed": False, "test_outcomes_read_during_scoring": False,
             "score_columns": KEYS + ["score"], "score_formula": "predicted_pickup_eta_minutes - remaining",
             "model_records": model_records, "selected_validation_variant": "B2_c75",
             "runtime": {"python": platform.python_version(), "lightgbm": lgb.__version__, "pandas": pd.__version__,
                         "numpy": np.__version__, "pyarrow": pyarrow.__version__}, "runs": []}
    started = time.perf_counter()
    earlier = pd.Timestamp(TEST_PERIOD["start_inclusive"]).value // 10**9
    later = pd.Timestamp(TEST_PERIOD["end_exclusive"]).value // 10**9
    with ZipFile(archive_path) as source, tempfile.TemporaryDirectory(prefix="ds4023_b_features_") as temp:
        manifest = archive_json(source, "clean/test_manifest.json")
        checks = archive_json(source, "dataset_checks.json")
        if manifest["protocol"] != PROTOCOL or manifest["test_period"] != TEST_PERIOD:
            raise ValueError("Unexpected Member A Test protocol or dates")
        parameters = {name: archive_json(source, f"{name}/corruption_manifest.json") for name in SCENARIOS[1:]}
        upstream_clean_hashes = {value["splits"]["test"]["source_sha256"] for value in parameters.values()}
        if len(upstream_clean_hashes) != 1:
            raise ValueError("A's corruption manifests disagree on the clean source hash")
        expected_rows = manifest["test"]["candidate_rows"]
        if checks["candidate_rows"] != expected_rows:
            raise ValueError("A's candidate manifests disagree")
        audit["candidate_manifest_counts"] = {key: manifest["test"][key] for key in (
            "candidate_rows", "eligible_orders", "eligible_orders_accepted_before_start", "region_rounds_with_candidates")}
        audit["input_manifest_sha256"] = hashlib.sha256(source.read("clean/test_manifest.json")).hexdigest()
        clean_frame = None
        for scenario in SCENARIOS:
            scenario_started = time.perf_counter()
            member = f"{scenario}/test_snapshots.parquet"
            path = Path(temp) / "test_snapshots.parquet"
            with source.open(member) as compressed, path.open("wb") as extracted:
                shutil.copyfileobj(compressed, extracted, length=4 * 1024 * 1024)
            snapshot_sha = sha256(path)
            expected_sha = (next(iter(upstream_clean_hashes)) if scenario == "clean" else
                            parameters[scenario]["splits"]["test"]["output_sha256"])
            if snapshot_sha != expected_sha:
                raise ValueError(f"Snapshot hash differs from A's manifest for {scenario}")
            if set(pq.ParquetFile(path).schema_arrow.names) != set(INPUT_COLUMNS):
                raise ValueError(f"Unexpected candidate schema for {scenario}")
            frame = pd.read_parquet(path, columns=INPUT_COLUMNS)
            check_snapshots(frame, allow_missing=scenario != "clean")
            if len(frame) != expected_rows or not frame.snapshot.between(earlier, later - 1).all():
                raise ValueError(f"Unexpected candidate count or date for {scenario}")
            missing = {field: int(frame[field].isna().sum()) for field in MUTABLE_FEATURES}
            if scenario == "clean":
                clean_frame = frame
                unique_orders = frame.order_id.nunique()
                if unique_orders != manifest["test"]["eligible_orders"]:
                    raise ValueError("A's order count differs from the candidate file")
                changed = 0
            else:
                if not all(frame[field].equals(clean_frame[field]) for field in protected):
                    raise ValueError(f"Protected fields or ordered keys differ for {scenario}")
                check = checks["checks"][scenario]
                if (missing["waiting"] != check["missing_waiting_rows"] or
                        missing["courier_open_orders"] != check["missing_workload_rows"]):
                    raise ValueError(f"Missing counts differ from A's audit for {scenario}")
                changed_rows = np.zeros(len(frame), dtype=bool)
                for field in MUTABLE_FEATURES:
                    changed_rows |= frame[field].to_numpy() != clean_frame[field].to_numpy()
                changed = int(changed_rows.sum())
                if changed != parameters[scenario]["splits"]["test"]["affected_rows"]:
                    raise ValueError(f"Affected count differs from A's manifest for {scenario}")
            for model, booster in models.items():
                eta = predict_eta(booster, frame, validate=False)
                score = eta - frame.remaining.to_numpy()
                dest = submissions / score_name(model, scenario)
                temporary = dest.with_suffix(".parquet.tmp")
                write_scores(frame, eta, temporary)
                temporary.replace(dest)
                quantiles = [0, .01, .05, .25, .50, .75, .95, .99, 1]
                audit["runs"].append({"model": model, "scenario": scenario,
                                      "score_file": dest.relative_to(output).as_posix(), "score_sha256": sha256(dest),
                                      "snapshot_sha256": snapshot_sha, "rows": len(frame), "unique_orders": unique_orders,
                                      "duplicate_candidate_keys": 0, "missing_scores": 0, "non_finite_scores": 0,
                                      "score_quantiles_minutes": dict(zip(map(str, quantiles), np.quantile(score, quantiles).tolist())),
                                      "negative_eta_predictions": int((eta < 0).sum()), "missing_feature_rows": missing,
                                      "corrupted_candidate_rows": changed})
                del eta, score
                print(f"{model} {scenario}: {len(frame):,} finite scores -> {dest.name}", flush=True)
            print(f"{scenario}: checked keys, hashes and predictions in {time.perf_counter() - scenario_started:.1f}s", flush=True)
            del frame
    audit["scoring_seconds"] = time.perf_counter() - started
    temp_audit = audit_file.with_suffix(".json.tmp")
    temp_audit.write_text(json.dumps(audit, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    temp_audit.replace(audit_file)
    print(f"Frozen {len(audit['runs'])} submissions before opening outcomes: {audit_file}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="Original DS4023_test_A.zip")
    parser.add_argument("--output", type=Path, default=HERE)
    args = parser.parse_args()
    score_stage(args.archive, args.output)


if __name__ == "__main__":
    main()
