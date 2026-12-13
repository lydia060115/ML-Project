"""Shared provenance and file checks for the stage 1 commands."""

import hashlib
from importlib.metadata import version
import json
from pathlib import Path
import platform
import sys


HERE = Path(__file__).resolve().parent
KEYS = ["region_id", "snapshot", "order_id"]


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path, data):
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def fingerprint(path):
    return {"path": str(path.resolve()), "bytes": path.stat().st_size, "sha256": sha256(path)}


def check_plan():
    path = HERE / "experiment_plan.json"
    expected, name = (HERE / "experiment_plan.sha256").read_text(encoding="utf-8").split()
    if name != path.name or sha256(path) != expected:
        raise ValueError("The experiment plan differs from its seal")
    return read_json(path), expected


def environment(plan, role):
    pin = plan["environments"][role]
    packages = {name: version(name) for name in pin["packages"]}
    if sys.version.split()[0] != pin["python"] or packages != pin["packages"]:
        raise ValueError(f"{role} environment differs from plan: {sys.version}, {packages}")
    return {
        "python_executable": sys.executable,
        "python_version": sys.version,
        "platform": platform.platform(),
        "packages": packages,
    }


def inventory(plan_hash, *names):
    path = HERE / "input_manifest.json"
    expected, name = (HERE / "input_manifest.sha256").read_text(encoding="utf-8").split()
    if name != path.name or sha256(path) != expected:
        raise ValueError("The input manifest differs from its seal")
    data = read_json(path)
    if data["experiment_plan_sha256"] != plan_hash:
        raise ValueError("Input manifest belongs to a different experiment plan")
    records = data["files"]
    paths = {name: Path(records[name]["path"]) for name in names}
    for name, path in paths.items():
        if fingerprint(path) != records[name]:
            raise ValueError(f"Frozen input changed: {name} at {path}")
    return paths


def ordered_key_hash(frame):
    import numpy as np

    digest = hashlib.sha256()
    for name in KEYS:
        values = frame[name].to_numpy(dtype="<i8")
        digest.update(np.ascontiguousarray(values).tobytes())
    return digest.hexdigest()
