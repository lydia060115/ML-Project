# -*- coding: utf-8 -*-
"""Re-run D's single-column ablation on C's latest model recipe.

C's `topk_optimization` (branch `c`, commit 4e84430) replaced the baseline with an
order-weighted refit: 240 trees, lr 0.05, 31 leaves, min_child_samples 20, seed 42,
trained on the corrupted (mixed) training view with per-order equal total weight.
This script trains that recipe twice - once with every feature C uses, once with
`courier_open_orders` dropped - then replays both arms through member A's grader on
the five Test views and on the clean and mixed validation views.

With `--c-model member_c/topk_optimization/delivery/models/order_weighted.txt` the
with-arm predictions are compared against C's shipped model; the two are identical
on all 2,600,831 clean Test candidates when the recipe and the training view match.
"""
import argparse, importlib.util, json, os, subprocess, sys, time
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import lightgbm as lgb

ap = argparse.ArgumentParser(description=__doc__)
ap.add_argument("--corrupted-dir", required=True,
                help="folder with train_snapshots.parquet and validation_snapshots.parquet (mixed view)")
ap.add_argument("--test-dir", required=True,
                help="member A's DS4023_test_A folder (clean / noise_only / missing_only / outage_only / mixed)")
ap.add_argument("--validation-dir", required=True,
                help="clean validation bundle (validation_snapshots.parquet + validation_outcomes.parquet)")
ap.add_argument("--c-model", default=None,
                help="optional path to C's shipped order_weighted.txt, used for the replication check")
ap.add_argument("--with-from-c", action="store_true",
                help="take the with arm straight from --c-model instead of retraining it; the without arm "
                     "is still trained here, so a new C model needs one run and no retraining of the with arm")
ap.add_argument("--out", default=os.path.join(os.environ.get("TEMP", "."), "lade_order_weighted"),
                help="output folder for models, scores and D_order_weighted_sync.json")
ARGS = ap.parse_args()
COR, TEST, VAL = Path(ARGS.corrupted_dir), Path(ARGS.test_dir), Path(ARGS.validation_dir)
OUT = Path(ARGS.out)
OUT.mkdir(parents=True, exist_ok=True)
GRADER = TEST / "code" / "pickup_benchmark.py"

BASE = ["remaining", "waiting", "clock_sin", "clock_cos", "window_minutes", "region_id"]
WORKLOAD = "courier_open_orders"
KEYS = ["region_id", "snapshot", "order_id"]
PARAMS = dict(n_estimators=240, learning_rate=0.05, num_leaves=31, min_child_samples=20,
              n_jobs=4, random_state=42, verbosity=-1, objective="binary")

con = duckdb.connect()


def read(path, cols):
    return con.execute(f"select {', '.join(cols)} from read_parquet('{Path(path).as_posix()}')").df()


# ---------- 1. train both arms on the mixed training view ----------
train = read(COR / "train_snapshots.parquet", KEYS + BASE + [WORKLOAD, "late"])
train = train.sort_values(KEYS, kind="stable").reset_index(drop=True)
y = train["late"].to_numpy(dtype=np.int32)
codes, orders = pd.factorize(train["order_id"], sort=False)
counts = np.bincount(codes)
weight = (len(codes) / len(counts)) / counts[codes]          # C's order_weights()
assert np.isfinite(weight).all() and weight.min() > 0
cats = sorted(train["region_id"].unique().tolist())
print(f"train {len(train):,} rows / {len(counts):,} orders / weight mean {weight.mean():.6f}", flush=True)

arms = {}
for arm in ("with", "without"):
    if arm == "with" and ARGS.with_from_c:
        if not ARGS.c_model:
            raise SystemExit("--with-from-c needs --c-model")
        booster = lgb.Booster(model_file=ARGS.c_model)
        cols = list(booster.feature_name())
        arms[arm] = (booster, cols)
        print(f"with: taken from {ARGS.c_model}, {len(cols)} features", flush=True)
        continue
    cols = BASE + [WORKLOAD] if arm == "with" else BASE[:]
    x = train[cols].copy()
    x["region_id"] = x["region_id"].astype(pd.CategoricalDtype(categories=cats))
    t0 = time.perf_counter()
    model = lgb.LGBMClassifier(**PARAMS).fit(x, y, sample_weight=weight)
    model.booster_.save_model(OUT / f"order_weighted_{arm}.txt")
    arms[arm] = (model.booster_, cols)
    print(f"{arm}: {len(cols)} features, {time.perf_counter()-t0:.1f}s", flush=True)

# ---------- 2. optional replication check against C's shipped model ----------
replication = None
if ARGS.c_model:
    cand = read(TEST / "clean" / "test_snapshots.parquet", BASE + [WORKLOAD])
    x = cand[arms["with"][1]].copy()
    x["region_id"] = x["region_id"].astype(pd.CategoricalDtype(categories=cats))
    diff = np.abs(lgb.Booster(model_file=ARGS.c_model).predict(x) - arms["with"][0].predict(x))
    replication = {"reference": str(ARGS.c_model), "rows": int(len(cand)),
                   "max_abs_diff": float(diff.max()), "mean_abs_diff": float(diff.mean()),
                   "identical": bool(diff.max() == 0.0),
                   "mode": "taken from C" if ARGS.with_from_c else "retrained here"}
    print(f"replication: max |diff| {diff.max():.3e} on {len(cand):,} rows", flush=True)


# ---------- 3. member A's grader, with a duckdb parquet reader ----------
def load_grader():
    # the grader keeps calling pd.read_parquet at scoring time, so the duckdb reader stays installed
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
VIEWS = [("test", v, TEST / v) for v in ("clean", "noise_only", "missing_only", "outage_only", "mixed")]
VIEWS += [("validation", "clean", VAL), ("validation", "mixed", COR)]

views, scored = {}, {}
for split, view, snapdir in VIEWS:
    cand = read(snapdir / f"{split}_snapshots.parquet", KEYS + BASE + [WORKLOAD])
    rec, scores = {"rows": int(len(cand)), "arms": {}, "gap_pp": {}, "delta": {}}, {}
    for arm, (booster, cols) in arms.items():
        x = cand[cols].copy()
        x["region_id"] = x["region_id"].astype(pd.CategoricalDtype(categories=cats))
        sub = pd.DataFrame({"region_id": cand.region_id.astype(np.int64),
                            "snapshot": cand.snapshot.astype(np.int64),
                            "order_id": cand.order_id.astype(np.int64),
                            "score": booster.predict(x).astype(np.float64)})
        path = OUT / f"{arm}_{split}_{view}_scores.parquet"
        sub.to_parquet(path, index=False)
        met = OUT / f"{arm}_{split}_{view}_metrics.json"
        grader.score_submission(snapdir, path, met, "score", split)
        m = json.loads(met.read_text(encoding="utf-8"))["results"]
        scores[arm] = m
        rec["arms"][arm] = {k: {"coverage_pct": round(m[k]["known_late_coverage"] * 100, 4),
                                "identified_late": m[k]["identified_late"],
                                "alerts": m[k]["alerts"],
                                "median_lead_minutes": m[k]["median_lead_minutes"]}
                            for k in ("5", "10", "20")}
    for k in ("5", "10", "20"):
        rec["gap_pp"][k] = round(rec["arms"]["with"][k]["coverage_pct"] - rec["arms"]["without"][k]["coverage_pct"], 4)
        rec["delta"][k] = {"identified_late_with": rec["arms"]["with"][k]["identified_late"],
                           "identified_late_without": rec["arms"]["without"][k]["identified_late"],
                           "alerts_with": rec["arms"]["with"][k]["alerts"],
                           "alerts_without": rec["arms"]["without"][k]["alerts"]}
    views[f"{split}/{view}"] = rec
    scored[f"{split}/{view}"] = {arm: {k: m[k]["known_late_coverage"] for k in ("5", "10", "20")} for arm, m in scores.items()}
    print(f"{split}/{view}: gap at K=10 {rec['gap_pp']['10']:+.4f} pp", flush=True)

json.dump({
    "protocol": "C's order-weighted recipe retrained on the mixed training view; the without arm drops courier_open_orders",
    "recipe_source": "member_c/topk_optimization/{fit_optimization.py,experiment_plan.json} @ c (4e84430)",
    "params": PARAMS, "features": {arm: cols for arm, (_, cols) in arms.items()},
    "replication": replication, "views": views,
}, open(OUT / "D_order_weighted_sync.json", "w", encoding="utf-8"), indent=2)
print(f"wrote {OUT / 'D_order_weighted_sync.json'}", flush=True)
