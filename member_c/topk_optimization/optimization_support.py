"""Checkpoint and validation helpers for the two-window experiment."""

from pathlib import Path
import logging
from tempfile import TemporaryDirectory
from time import perf_counter

import numpy as np
import pandas as pd

from audit_support import HERE, KEYS, read_json, sha256, write_json


EXPECTED_PLAN_SHA256 = "29c0f3eb1490bd02cc636bf54095da2454bf24635e4dd0f9e57f70b3c720178b"
MUTABLE = ["waiting", "courier_open_orders"]
METRICS = ["alerts", "identified_late", "known_late_coverage", "known_alert_precision",
           "median_lead_minutes", "early_hit_count", "early_coverage_60min"]


def code_hashes(*names):
    return {name: sha256(HERE / name) for name in names}


def check_keys(frame):
    keys = frame[KEYS]
    if not all(dtype == np.dtype("int64") for dtype in keys.dtypes):
        raise ValueError("Expected Int64 candidate keys")
    if keys.isna().any().any() or keys.duplicated().any():
        raise ValueError("Invalid or duplicate candidate keys")
    if not keys.snapshot.mod(1800).eq(0).all():
        raise ValueError("Candidate key outside the half-hour grid")


def check_views(clean, mixed):
    if list(clean.columns) != list(mixed.columns) or len(clean) != len(mixed):
        raise ValueError("Clean and disturbed views do not share schema and row counts")
    protected = clean.columns.difference(MUTABLE)
    if not clean[protected].equals(mixed[protected]):
        raise ValueError("A protected field or row order changed during corruption")


def content(root):
    return {file.relative_to(root).as_posix(): sha256(file)
            for file in sorted(root.rglob("*"))
            if file.is_file() and file != root / "checkpoint.json"}


def checkpoint(root, signature, builder):
    """Return a verified checkpoint or build it in an adjacent temporary directory."""
    if root.exists():
        done = read_json(root / "checkpoint.json")
        if done["signature"] != signature or done["files"] != content(root):
            raise ValueError(f"Checkpoint inputs or outputs changed: {root}; use a fresh run directory")
        logging.info("Reused verified checkpoint %s", root)
        return done
    root.parent.mkdir(parents=True, exist_ok=True)
    start = perf_counter()
    with TemporaryDirectory(dir=root.parent, prefix=".building-") as temporary:
        stage = Path(temporary) / "output"
        stage.mkdir()
        builder(stage)
        done = {"signature": signature, "files": content(stage), "seconds": perf_counter() - start}
        write_json(stage / "checkpoint.json", done)
        stage.rename(root)
    logging.info("Completed %s in %.2fs", root, done["seconds"])
    return done


def cases(plan, window):
    yield "clean", None
    for scenario in plan["selection"]["scenarios"]:
        for seed in plan["selection"]["seeds"][window]:
            yield scenario, seed


def case_name(scenario, seed):
    return scenario if seed is None else f"{scenario}_{seed}"
