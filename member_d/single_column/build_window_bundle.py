# -*- coding: utf-8 -*-
"""
Build a clean replay bundle for any chronological window from the raw Shanghai file.

A's shipped bundle covers one split pair only:
    train 2022-05-03 -> 2022-08-20, validation 2022-08-20 -> 2022-09-25
The first of the two comparison windows needs the earlier pair:
    train 2022-05-03 -> 2022-07-16, validation 2022-07-16 -> 2022-08-20
This script rebuilds that pair with A's own construction functions
(pickup_pilot.prepare_period / snapshots / attach_workload,
 pickup_benchmark.build_candidates / observed_orders), so the second window
is produced by exactly the same rules as the first.

Usage:
    python build_window_bundle.py --raw <0000.parquet> --test-dir <DS4023_test_A> \
        --out <ascii dir> --train-end 2022-07-16 --val-end 2022-08-20
"""
import argparse
import importlib.util
import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

_orig_read_parquet = pd.read_parquet


def _read_parquet(path, columns=None, **kwargs):
    try:
        return _orig_read_parquet(path, columns=columns, **kwargs)
    except OSError:
        if kwargs.get("filters"):
            raise
        import duckdb
        frame = duckdb.sql("SELECT * FROM read_parquet(?)", params=[str(path)]).df()
        return frame.loc[:, columns] if columns else frame


pd.read_parquet = _read_parquet

TRAIN_START = pd.Timestamp("2022-05-03")
FEATURES = ["remaining", "waiting", "clock_sin", "clock_cos", "window_minutes", "courier_open_orders"]
SNAPSHOT_KEYS = ["region_id", "snapshot", "order_id"]

ap = argparse.ArgumentParser()
ap.add_argument("--raw", required=True, help="raw 0000.parquet with order_id / courier_id / times")
ap.add_argument("--test-dir", required=True, help="DS4023_test_A, for code/pickup_pilot.py")
ap.add_argument("--out", required=True, help="output bundle directory (must be empty or absent)")
ap.add_argument("--train-end", default="2022-07-16")
ap.add_argument("--val-end", default="2022-08-20")
ap.add_argument("--anchor-year", type=int, default=2022)
args = ap.parse_args()

code_dir = str(Path(args.test_dir) / "code")
sys.path.insert(0, code_dir)
_spec = importlib.util.spec_from_file_location("pilot", str(Path(code_dir) / "pickup_pilot.py"))
pilot = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pilot)
_spec2 = importlib.util.spec_from_file_location("abm", str(Path(code_dir) / "pickup_benchmark.py"))
abm = importlib.util.module_from_spec(_spec2)
_spec2.loader.exec_module(abm)

TRAIN_END = pd.Timestamp(args.train_end)
VAL_END = pd.Timestamp(args.val_end)
OUT = Path(args.out)
if OUT.exists() and any(OUT.iterdir()):
    raise SystemExit("output directory is not empty, choose a new one")
OUT.mkdir(parents=True, exist_ok=True)


def log(*a):
    print(*a, flush=True)


log(f"window under construction: train {TRAIN_START.date()} -> {TRAIN_END.date()}, "
    f"validation {TRAIN_END.date()} -> {VAL_END.date()}")
orders = pilot.load_orders(args.raw, anchor_year=args.anchor_year)
log(f"  raw rows {len(orders):,}")
# A's censoring rule: a completion at or after this window's cutoff is not observed yet.
orders = orders.loc[orders.accept_time.lt(VAL_END)].copy()
orders["pickup_time"] = orders.pickup_time.where(orders.pickup_time.lt(VAL_END))
log(f"  rows accepted before the cutoff {len(orders):,}")

train_orders, train_audit = pilot.prepare_period(orders, TRAIN_START, TRAIN_END)
train = pilot.snapshots(train_orders, (TRAIN_START, TRAIN_END))
pilot.attach_workload(train, orders, TRAIN_START, TRAIN_END)
log(f"  train: {len(train_orders):,} orders -> {len(train):,} snapshots, late rows {int(train.late.sum()):,}")

validation, labels, audit = abm.build_candidates(orders, TRAIN_END, VAL_END)
pilot.attach_workload(validation, orders, TRAIN_END, VAL_END)
log(f"  validation: {len(validation):,} candidates, {len(labels):,} orders, "
    f"{int(labels.late.sum()):,} known late, {int((~labels.label_known).sum()):,} unknown")

if train_orders.order_id.isin(labels.order_id).any():
    raise SystemExit("a training order is also an eligible validation order")

for frame in (train, validation):
    assert frame[SNAPSHOT_KEYS + FEATURES].notna().all().all(), "a candidate field is missing"
    assert frame.snapshot.mod(1800).eq(0).all(), "snapshots are not on the half-hour grid"
    assert not frame.duplicated(SNAPSHOT_KEYS).any(), "duplicate candidate keys"

train[SNAPSHOT_KEYS + FEATURES + ["late", "pickup_eta_target"]].to_parquet(OUT / "train_snapshots.parquet", index=False)
validation[SNAPSHOT_KEYS + FEATURES].to_parquet(OUT / "validation_snapshots.parquet", index=False)
labels.to_parquet(OUT / "validation_outcomes.parquet", index=False)

manifest = dict(
    protocol="lade-p-sh-pickup-alert-v1",
    built_by="member_d/single_column/build_window_bundle.py (rebuilds a window with A's construction)",
    training_period=dict(start_inclusive=str(TRAIN_START.date()), end_exclusive=str(TRAIN_END.date())),
    validation_period=dict(start_inclusive=str(TRAIN_END.date()), end_exclusive=str(VAL_END.date())),
    raw=dict(path=str(Path(args.raw)), rows=int(len(orders))),
    train=dict(orders=int(len(train_orders)), snapshot_rows=int(len(train)),
               late_rows=int(train.late.sum()), audit=train_audit),
    validation=dict(audit=audit, candidate_rows=int(len(validation)), orders=int(len(labels)),
                    known_late=int(labels.late.sum()), unknown_outcomes=int((~labels.label_known).sum())),
)
(OUT / "window_manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
log(f"  bundle written to {OUT}")
log("done")
