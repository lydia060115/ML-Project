# -*- coding: utf-8 -*-
"""
D's robustness package, mirroring member_c/robustness.

Cells:
  Original model (clean training)  x {clean eval, corrupted eval}
  Improved model (corrupted training) x {clean eval, corrupted eval}
  times two feature sets (with / without courier_open_orders)
  plus the two Improved models scored on A's five Test views.

Every number is produced by A's own grader:
  validation -> pickup_benchmark.score_submission(..., "score", "validation")
  test       -> pickup_benchmark.score_submission(..., "score", "test")
"""
import argparse, importlib.util, json, os, sys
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

import lightgbm as lgb
import joblib

KEYS = ["region_id", "snapshot", "order_id"]
INPUTS = ["remaining", "waiting", "clock_sin", "clock_cos", "window_minutes", "courier_open_orders"]
FEATS_WITH = ["remaining", "waiting", "clock_sin", "clock_cos", "window_minutes", "region_id", "courier_open_orders"]
FEATS_WITHOUT = ["remaining", "waiting", "clock_sin", "clock_cos", "window_minutes", "region_id"]
PARAMS = dict(n_estimators=240, learning_rate=0.05, num_leaves=31,
              min_child_samples=20, n_jobs=4, random_state=42, verbosity=-1, force_col_wise=True)
VIEWS = ("clean", "noise_only", "missing_only", "outage_only", "mixed")

ap = argparse.ArgumentParser()
ap.add_argument("--clean-dir", required=True)
ap.add_argument("--dirty-dir", required=True)
ap.add_argument("--test-dir", required=True)
ap.add_argument("--pkg", required=True, help="member_d folder")
ap.add_argument("--out", default=os.path.join(os.environ.get("TEMP", "."), "lade_rob_pkg"))
args = ap.parse_args()

OUT = Path(args.out)
OUT.mkdir(parents=True, exist_ok=True)
PKG = Path(args.pkg)
ROB = PKG / "robustness"
ROB.mkdir(parents=True, exist_ok=True)
SCORES = OUT / "scores"
SCORES.mkdir(exist_ok=True)

code_dir = str(Path(args.test_dir) / "code")
sys.path.insert(0, code_dir)
spec = importlib.util.spec_from_file_location("abm", str(Path(code_dir) / "pickup_benchmark.py"))
bm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bm)


def log(*a):
    print(*a, flush=True)


def read(path, cols):
    return pd.read_parquet(path, columns=cols)


# ---------------------------------------------------------------- inputs
log("reading validation views")
clean_val = read(Path(args.clean_dir) / "validation_snapshots.parquet", KEYS + INPUTS)
dirty_val = read(Path(args.dirty_dir) / "validation_snapshots.parquet", KEYS + INPUTS)
for df in (clean_val, dirty_val):
    df.sort_values(KEYS, kind="mergesort", inplace=True)
    df.reset_index(drop=True, inplace=True)
assert len(clean_val) == len(dirty_val), "candidate count differs between views"
for c in KEYS:
    assert (clean_val[c].to_numpy() == dirty_val[c].to_numpy()).all(), c
log(f"  validation candidates {len(clean_val):,} each view")

log("reading corrupted training view")
dirty_train = read(Path(args.dirty_dir) / "train_snapshots.parquet", KEYS + INPUTS + ["late"])
assert len(dirty_train) == 5453640, f"train rows {len(dirty_train):,}"
assert dirty_train.late.dtype == bool and not dirty_train.late.isna().any()
log(f"  train rows {len(dirty_train):,} | late {int(dirty_train.late.sum()):,}")

# ---------------------------------------------------------------- models
log("loading shipped (clean-trained) models")
rec_with = json.loads((PKG / "results/model_with_workload/D_training_record.json").read_text(encoding="utf-8"))
rec_without = json.loads((PKG / "results/model_without_workload/D_training_record.json").read_text(encoding="utf-8"))
cat_with = pd.CategoricalDtype(categories=rec_with["region_categories"])
cat_without = pd.CategoricalDtype(categories=rec_without["region_categories"])
assert rec_with["features"] == FEATS_WITH and rec_without["features"] == FEATS_WITHOUT

orig = {
    "with": dict(model=joblib.load(PKG / "results/model_with_workload/D_model.joblib"),
                 feats=FEATS_WITH, cat=cat_with),
    "without": dict(model=joblib.load(PKG / "results/model_without_workload/D_model.joblib"),
                    feats=FEATS_WITHOUT, cat=cat_without),
}

log("retraining on the corrupted training view")
improved = {}
for name, feats, cat in (("with", FEATS_WITH, cat_with), ("without", FEATS_WITHOUT, cat_without)):
    x = dirty_train[feats].copy()
    x["region_id"] = dirty_train.region_id.astype(cat)
    assert not x.region_id.isna().any(), "unseen region in corrupted training"
    m = lgb.LGBMClassifier(**PARAMS).fit(x, dirty_train.late)
    improved[name] = dict(model=m, feats=feats, cat=cat)
    tag = "D_Improved_" + name
    mdl_dir = OUT / "models"
    mdl_dir.mkdir(exist_ok=True)
    m.booster_.save_model(str(mdl_dir / f"{tag}_model.txt"))
    joblib.dump(m, mdl_dir / f"{tag}_model.joblib")
    import shutil
    for suffix in ("_model.txt", "_model.joblib"):
        shutil.copyfile(str(mdl_dir / f"{tag}{suffix}"), str(ROB / f"{tag}{suffix}"))
    record = dict(
        model=f"{tag}_model",
        train_view="corrupted (pickup_corrupted_v1)",
        train_rows=int(len(dirty_train)),
        late_rows=int(dirty_train.late.sum()),
        features=feats,
        params={k: v for k, v in PARAMS.items() if k != "force_col_wise"},
        region_categories=rec_with["region_categories"],
        note="trained on the corrupted training snapshots only; no clean rows mixed in",
    )
    (ROB / f"{tag}_training_record.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    log(f"  [{name}] trained")

# ---------------------------------------------------------------- scoring helpers
def score_frame(model_entry, view):
    feats = model_entry["feats"]
    x = view[feats].copy()
    x["region_id"] = view.region_id.astype(model_entry["cat"])
    p = np.asarray(model_entry["model"].predict_proba(x)[:, 1], dtype=np.float64)
    assert np.isfinite(p).all(), "non-finite score"
    return p


def grade(view_dir, tag, split, expect=None):
    sub_path = SCORES / f"{tag}_scores.parquet"
    out_json = SCORES / f"{tag}_metrics.json"
    bm.score_submission(Path(view_dir), sub_path, out_json, "score", split)
    payload = json.loads(Path(out_json).read_text(encoding="utf-8"))
    r10 = payload["results"]["10"]
    log(f"  {tag:<34} k=10 {r10['known_late_coverage']*100:6.2f}%  hits {r10['identified_late']:>5}  "
        f"alerts {r10['alerts']:>7}")
    if expect:
        got = round(r10["known_late_coverage"] * 100, 2)
        assert got == expect, f"{tag}: expected {expect}, got {got}"
    return payload


# ---------------------------------------------------------------- eight validation cells
log("scoring validation cells")
val_cells = [
    ("Original", "with", "clean", clean_val, args.clean_dir, 94.50),
    ("Original", "with", "corrupted", dirty_val, args.dirty_dir, None),
    ("Original", "without", "clean", clean_val, args.clean_dir, 91.95),
    ("Original", "without", "corrupted", dirty_val, args.dirty_dir, None),
    ("Improved", "with", "clean", clean_val, args.clean_dir, None),
    ("Improved", "with", "corrupted", dirty_val, args.dirty_dir, None),
    ("Improved", "without", "clean", clean_val, args.clean_dir, None),
    ("Improved", "without", "corrupted", dirty_val, args.dirty_dir, None),
]
summary = {"validation": {}, "test": {}}
for origin, feat, view_kind, view, view_dir, expect in val_cells:
    entry = (orig if origin == "Original" else improved)[feat]
    p = score_frame(entry, view)
    sub = view[KEYS].assign(score=p)
    tag = f"D_{origin}_{feat}_{view_kind}"
    sub.to_parquet(SCORES / f"{tag}_scores.parquet", index=False)
    payload = grade(view_dir, tag, "validation", expect)
    summary["validation"][f"{origin}_{feat}_{view_kind}"] = payload["results"]

# ---------------------------------------------------------------- ten Test cells (improved models)
log("scoring Test views with the improved models")
for view in VIEWS:
    cand = read(Path(args.test_dir) / view / "test_snapshots.parquet", KEYS + INPUTS)
    for feat in ("with", "without"):
        p = score_frame(improved[feat], cand)
        tag = f"D_Improved_{feat}_test_{view}"
        sub = cand[KEYS].assign(score=p)
        sub.to_parquet(SCORES / f"{tag}_scores.parquet", index=False)
        payload = grade(Path(args.test_dir) / view, tag, "test")
        summary["test"][f"Improved_{feat}_{view}"] = payload["results"]

# ---------------------------------------------------------------- move files into the package
log("copying metrics and score tables into member_d/robustness")
moved = 0
for f in sorted(SCORES.iterdir()):
    if f.suffix in (".json", ".parquet"):
        dst = ROB / f.name
        if dst.exists():
            dst.unlink()
        os.replace(f, dst)
        moved += 1
log(f"  {moved} files moved")

(ROB / "D_robustness_summary.json").write_text(
    json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
log("done")
