"""Extract the shared A Train/Validation and supplied corruption files for Member B."""

import argparse
import hashlib
import shutil
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZipFile


HERE = Path(__file__).resolve().parent
BENCHMARK = "outputs/pickup_benchmark"
CORRUPTION = "pickup_corrupted_v1"
CLEAN_MEMBERS = [
    f"{BENCHMARK}/A_metrics.json",
    f"{BENCHMARK}/train_snapshots.parquet",
    f"{BENCHMARK}/validation_snapshots.parquet",
    f"{BENCHMARK}/validation_outcomes.parquet",
    "work/pickup_benchmark.py",
    "work/pickup_pilot.py",
    "README.md",
]
CORRUPTED_NAMES = [
    "corruption_manifest.json", "make_corrupted_pickup_dataset.py",
    "validation_outcomes.parquet", "使用说明.txt",
] + [
    f"{split}_{suffix}" for split in ("train", "validation") for suffix in
    ("snapshots.parquet", "corruption_flags.parquet", "outage_windows.parquet", "examples.csv")
]
CORRUPTED_MEMBERS = [f"{CORRUPTION}/{name}" for name in CORRUPTED_NAMES]


def digest(handle):
    return hashlib.file_digest(handle, "sha256").hexdigest()


def copy_members(archive, target_dir, members):
    target_dir.mkdir(parents=True, exist_ok=True)
    with ZipFile(archive) as source:
        entries = [source.getinfo(member) for member in members]
        for entry in entries:
            target = target_dir / entry.filename.split("/")[-1]
            if target.is_file():
                with source.open(entry) as zipped, target.open("rb") as existing:
                    if digest(zipped) != digest(existing):
                        raise ValueError(f"Existing input differs from archive: {target}. Choose another output directory.")
                continue
            with NamedTemporaryFile(dir=target_dir, delete=False) as temporary:
                temporary_path = Path(temporary.name)
                try:
                    with source.open(entry) as zipped:
                        shutil.copyfileobj(zipped, temporary)
                except BaseException:
                    temporary.close()
                    temporary_path.unlink(missing_ok=True)
                    raise
            temporary_path.replace(target)
    print(f"Verified or extracted {len(members)} files into {target_dir}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--a-bundle", required=True, type=Path, help="DS4023_A_validation_bundle.zip")
    parser.add_argument("--corruption-bundle", required=True, type=Path, help="Supplied corruption ZIP")
    parser.add_argument("--out", default=HERE / "inputs", type=Path)
    args = parser.parse_args()
    copy_members(args.a_bundle, args.out / "clean", CLEAN_MEMBERS)
    copy_members(args.corruption_bundle, args.out / "corrupted", CORRUPTED_MEMBERS)


if __name__ == "__main__":
    main()
