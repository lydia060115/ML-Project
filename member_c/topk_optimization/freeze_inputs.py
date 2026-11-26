"""Record the local inputs for the frozen protocol without running a model."""

import argparse
from pathlib import Path

from audit_support import HERE, check_plan, fingerprint, read_json, sha256, write_json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path, help="Directory containing the A data bundles")
    parser.add_argument("--output", type=Path, default=HERE / "input_manifest.json")
    args = parser.parse_args()
    plan, plan_hash = check_plan()
    root = args.workspace.resolve()
    c = HERE.parent
    clean = root / "DS4023_A_validation_bundle" / "outputs" / "pickup_benchmark"
    mixed = root / "含噪音中断数据" / "pickup_corrupted_v1"
    a = root / "DS4023_test_A" / "code"
    files = {
        "raw_shanghai": root / "final project" / "final project" / "0000 (1).parquet",
        "clean_train": clean / "train_snapshots.parquet",
        "clean_validation": clean / "validation_snapshots.parquet",
        "clean_outcomes": clean / "validation_outcomes.parquet",
        "clean_metadata": clean / "A_metrics.json",
        "mixed_train": mixed / "train_snapshots.parquet",
        "mixed_validation": mixed / "validation_snapshots.parquet",
        "mixed_outcomes": mixed / "validation_outcomes.parquet",
        "mixed_flags": mixed / "validation_corruption_flags.parquet",
        "mixed_train_flags": mixed / "train_corruption_flags.parquet",
        "mixed_outage_windows": mixed / "validation_outage_windows.parquet",
        "corruption_manifest": mixed / "corruption_manifest.json",
        "corruption_generator": mixed / "make_corrupted_pickup_dataset.py",
        "a_grader": a / "pickup_benchmark.py",
        "a_helper": a / "pickup_pilot.py",
        "a_validation_reference_grader": clean.parents[1] / "work" / "pickup_benchmark.py",
        "a_validation_reference_helper": clean.parents[1] / "work" / "pickup_pilot.py",
        "a_historical_archive": root / "DS4023_test_A.zip",
        "original_model": c / "results" / "C_model.txt",
        "original_record": c / "results" / "C_training_record.json",
        "enhanced_model": c / "robustness" / "Improved_C_model.txt",
        "enhanced_record": c / "robustness" / "Improved_C_training_record.json",
        "c_historical_comparison": c / "robustness" / "enhanced_test_results" / "Enhanced_C_test_comparison.json",
    }
    for name, stem in (("original", "Original_C"), ("enhanced", "Improved_C")):
        files[f"{name}_scores"] = c / "robustness" / f"{stem}_corrupted_scores.parquet"
        files[f"{name}_metrics"] = c / "robustness" / f"{stem}_corrupted_metrics.json"

    records = {name: fingerprint(path) for name, path in files.items()}
    comparison = read_json(files["c_historical_comparison"])
    for name in ("original_model", "enhanced_model", "a_grader"):
        reference_key = "a_scorer_sha256" if name == "a_grader" else f"{name}_sha256"
        if records[name]["sha256"] != comparison[reference_key]:
            raise ValueError(f"{name} does not match the archived C provenance")
    corruption = read_json(files["corruption_manifest"])
    for split in ("train", "validation"):
        expected = corruption["splits"][split]
        if (records[f"clean_{split}"]["sha256"] != expected["source_sha256"]
                or records[f"mixed_{split}"]["sha256"] != expected["output_sha256"]):
            raise ValueError(f"{split} inputs differ from the released corruption manifest")
    if not records["clean_outcomes"]["sha256"] == records["mixed_outcomes"]["sha256"] == corruption["validation_outcomes_sha256"]:
        raise ValueError("Clean and Mixed do not share the released validation outcomes")
    if records["a_helper"]["sha256"] != records["a_validation_reference_helper"]["sha256"]:
        raise ValueError("A Grader packages use different alert selection helpers")
    write_json(args.output, {
        "experiment_plan_sha256": plan_hash,
        "protocol": plan["protocol"],
        "c_reference_commit": plan["sources"]["c_commit"],
        "clean_and_mixed_outcomes_identical": True,
        "historical_archive_access": "File fingerprint only; no archive members opened.",
        "files": records,
    })
    with args.output.with_suffix(".sha256").open("x", encoding="utf-8", newline="\n") as seal:
        seal.write(f"{sha256(args.output)}  {args.output.name}\n")
    print(f"Recorded and verified {len(records)} input files in {args.output}", flush=True)


if __name__ == "__main__":
    main()
