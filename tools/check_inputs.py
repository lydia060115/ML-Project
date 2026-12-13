"""Check the exact input artifacts without exposing record-level data."""
import argparse
import hashlib
import json
from pathlib import Path
import zipfile

EXPECTED = {
    "raw": "b2e52986c9e3f9c9b62bf966cfa54db2034337922a9b6baa2aede12a663179a2",
    "validation_zip": "e106b3961d28e12360ed3550e28b50b2ffa1bdb0bcd3ea54a9bdbdf2f94e534b",
    "test_zip": "c359f3dbfbce090bab431c05a0ff54f907bc2651d776e9ffcbbb87db0f1b3cbc",
    "noise_zip": "5318ae6482ec044ca43a5403e21c1bfb89ce781c836814b7b5fbbb632087b715",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in EXPECTED:
        parser.add_argument("--"+name.replace("_", "-"), type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists():
        raise FileExistsError("Choose a new receipt path")
    checked = {}
    for name, expected in EXPECTED.items():
        path = getattr(args, name)
        if path is None:
            continue
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if digest != expected:
            raise ValueError("SHA-256 mismatch: " + name)
        record = {"bytes": path.stat().st_size, "sha256": digest}
        if name.endswith("_zip"):
            with zipfile.ZipFile(path) as archive:
                if archive.testzip() is not None:
                    raise ValueError("ZIP CRC failed: " + name)
                record["archive_entries"] = len(archive.infolist())
        checked[name] = record
    if not checked:
        parser.error("Provide at least one input")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"status": "PASS", "inputs": checked}, indent=2)+"\n", encoding="utf-8")
    print("PASS:", ", ".join(checked))


if __name__ == "__main__":
    main()
