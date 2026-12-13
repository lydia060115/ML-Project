# -*- coding: utf-8 -*-
"""
Score the earlier single-column window with the shipped order-weighted arms.

Inputs: a clean window bundle and its corrupted twin (both produced by
`single_column/build_window_bundle.py` and A's `make_corrupted_pickup_dataset.py`),
the two `order_weighted_*.txt` models, and A's `pickup_benchmark.py`.
Output: the four single-column views, eight score tables, A's grader output per cell,
and one JSON with the cells, the gaps and the invariance check.

Usage:
    python score_window1_single_column.py --clean <bundle> --dirty <corrupted> \
        --out <ascii dir> --models <dir with order_weighted_with/without.txt> \
        --test-dir <DS4023_test_A>
"""
import argparse
import importlib.util
import json
import shutil
import sys
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import lightgbm as lgb

p = argparse.ArgumentParser()
p.add_argument("--clean", required=True, help="clean bundle with validation_snapshots/outcomes")
p.add_argument("--dirty", required=True, help="corrupted twin of the same validation split")
p.add_argument("--models", default="<package>/latest_c", help="directory holding order_weighted_*.txt")
p.add_argument("--out", required=True, help="output directory")
p.add_argument("--test-dir", required=True, help="DS4023_test_A, for code/pickup_benchmark.py")
args = p.parse_args()

CLEAN, DIRTY = Path(args.clean), Path(args.dirty)
OUT = Path(args.out)
MODELS = Path(args.models)
GRADER = Path(args.test_dir) / "code" / "pickup_benchmark.py"
VIEWS_DIR, SUB, RES = OUT / "views", OUT / "subs", OUT / "res"
for d in (VIEWS_DIR, SUB, RES):
    d.mkdir(parents=True, exist_ok=True)

KEYS = ["region_id", "snapshot", "order_id"]
INPUTS = ["remaining", "waiting", "clock_sin", "clock_cos", "window_minutes", "courier_open_orders"]
con = duckdb.connect()


def read(path, cols):
    return con.execute(f"select {', '.join(cols)} from read_parquet('{Path(path).as_posix()}')").df()


clean = read(CLEAN / "validation_snapshots.parquet", KEYS + INPUTS)
dirty = read(DIRTY / "validation_snapshots.parquet", KEYS + INPUTS)
clean = clean.sort_values(KEYS, kind="stable").reset_index(drop=True)
dirty = dirty.sort_values(KEYS, kind="stable").reset_index(drop=True)
if len(clean) != len(dirty):
    raise SystemExit("the two bundles do not hold the same number of candidate rows")
for c in KEYS:
    if not (clean[c].to_numpy() == dirty[c].to_numpy()).all():
        raise SystemExit(f"the two bundles are not aligned on {c}")
print(f"aligned pair: {len(clean):,} rows", flush=True)

VIEWS = {"d_clean": ("clean", "clean"), "d_wait_corrupted": ("corrupted", "clean"),
         "d_orders_corrupted": ("clean", "corrupted"), "d_both_corrupted": ("corrupted", "corrupted")}
for name, (w, o) in VIEWS.items():
    frame = clean.copy()
    if w == "corrupted":
        frame["waiting"] = dirty["waiting"].to_numpy()
    if o == "corrupted":
        frame["courier_open_orders"] = dirty["courier_open_orders"].to_numpy()
    d = VIEWS_DIR / name
    d.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(d / "validation_snapshots.parquet", index=False)
    shutil.copyfile(CLEAN / "validation_outcomes.parquet", d / "validation_outcomes.parquet")
print("views written", flush=True)


def load_grader():
    def read_parquet(path, columns=None, **kwargs):
        q = ", ".join(f'"{c}"' for c in columns) if columns else "*"
        return con.execute(f"select {q} from read_parquet('{Path(path).as_posix()}')").df()
    pd.read_parquet = read_parquet
    sys.path.insert(0, str(GRADER.parent))
    spec = importlib.util.spec_from_file_location("pickup_benchmark", GRADER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


grader = load_grader()
manifest = json.loads((CLEAN / "window_manifest.json").read_text(encoding="utf-8"))
grader.VALIDATION_START = pd.Timestamp(manifest["validation_period"]["start_inclusive"])
grader.VALIDATION_END = pd.Timestamp(manifest["validation_period"]["end_exclusive"])
print(f"grader split {grader.VALIDATION_START.date()} -> {grader.VALIDATION_END.date()}", flush=True)

ARMS = {}
for arm in ("with", "without"):
    booster = lgb.Booster(model_file=str(MODELS / f"order_weighted_{arm}.txt"))
    ARMS[arm] = (booster, booster.feature_name(), [int(c) for c in booster.pandas_categorical[0]])
print("models:", {a: len(v[1]) for a, v in ARMS.items()}, flush=True)

cells, scores, gaps = {}, {}, {}
for view in VIEWS:
    frame = pd.read_parquet(VIEWS_DIR / view / "validation_snapshots.parquet", columns=KEYS + INPUTS)
    for arm, (booster, feats, cats) in ARMS.items():
        x = frame[feats].copy()
        x["region_id"] = x["region_id"].astype(pd.CategoricalDtype(categories=cats))
        s = booster.predict(x).astype(np.float64)
        scores[(arm, view)] = s
        sub = pd.DataFrame({"region_id": frame.region_id.to_numpy(), "snapshot": frame.snapshot.to_numpy(),
                            "order_id": frame.order_id.to_numpy(), "score": s})
        sp = SUB / f"{arm}_{view}_scores.parquet"
        sub.to_parquet(sp, index=False)
        met = RES / f"{arm}_{view}_metrics.json"
        grader.score_submission(VIEWS_DIR / view, sp, met, "score", "validation")
        m = json.loads(met.read_text(encoding="utf-8"))["results"]
        cells[f"{arm}_{view}"] = {k: {"coverage_pct": round(m[k]["known_late_coverage"] * 100, 4),
                                     "hits": m[k]["identified_late"], "alerts": m[k]["alerts"],
                                     "median_lead_minutes": m[k]["median_lead_minutes"]} for k in ("5", "10", "20")}
        print(f"{arm:7s} {view:<19} K10 {cells[f'{arm}_{view}']['10']['coverage_pct']:7.4f}%  "
              f"hits {cells[f'{arm}_{view}']['10']['hits']:>5}", flush=True)
    w, wo = cells[f"with_{view}"], cells[f"without_{view}"]
    gaps[view] = {"with_coverage_pct": w["10"]["coverage_pct"], "without_coverage_pct": wo["10"]["coverage_pct"],
                  "coverage_gap_pp": round(w["10"]["coverage_pct"] - wo["10"]["coverage_pct"], 4),
                  "net_hits": w["10"]["hits"] - wo["10"]["hits"],
                  "k5_gap_pp": round(w["5"]["coverage_pct"] - wo["5"]["coverage_pct"], 4),
                  "k20_gap_pp": round(w["20"]["coverage_pct"] - wo["20"]["coverage_pct"], 4)}

invariance = {}
for a, b in (("d_clean", "d_orders_corrupted"), ("d_wait_corrupted", "d_both_corrupted")):
    pa, pb = scores[("without", a)], scores[("without", b)]
    d = float(np.abs(pa - pb).max())
    invariance[f"without {a} vs {b}"] = {"rows": int(len(pa)), "max_abs_diff": d, "holds": bool(d == 0.0)}
    print(f"without: {a} vs {b} max|diff| {d}", flush=True)
    if d != 0.0:
        raise SystemExit("the without arm moved when the workload column was corrupted")

doc = {
    "protocol": "D's single-column attribution, window 1, replayed on C's order-weighted recipe (c @ 4e84430)",
    "split": "validation", "window": manifest["validation_period"],
    "training_period": manifest["training_period"],
    "candidates": int(len(clean)), "orders": int(manifest["validation"]["orders"]),
    "known_late_orders": int(manifest["validation"]["known_late"]),
    "construction": "one telemetry column taken from the corrupted view, keys/remaining/clock/window/labels/row order from the clean view",
    "views": {k: {"waiting": v[0], "courier_open_orders": v[1]} for k, v in VIEWS.items()},
    "cells": cells, "gaps": gaps, "invariance": invariance,
    "bundle_audit": manifest["validation"]["audit"],
}
res_json = OUT / "D_order_weighted_single_column_window1.json"
res_json.write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")
print("gaps:", json.dumps({k: v["coverage_gap_pp"] for k, v in gaps.items()}), flush=True)
print("wrote", res_json, flush=True)
