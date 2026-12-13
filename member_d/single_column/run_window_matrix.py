# -*- coding: utf-8 -*-
"""
Column-isolation matrix for one chronological window.

Four evaluation views are cut from one aligned clean/corrupted pair so that only
the two telemetry columns change:

    d_clean             waiting clean        courier_open_orders clean
    d_wait_corrupted    waiting corrupted    courier_open_orders clean
    d_orders_corrupted  waiting clean        courier_open_orders corrupted
    d_both_corrupted    waiting corrupted    courier_open_orders corrupted

Keys, `remaining`, clock, window, labels, row count and row order are taken from
the clean view in every case, so the views differ only in those two columns.

Four models are refitted on this window's own training data:
    Original  -> clean training snapshots
    Improved  -> corrupted training snapshots
each with and without `courier_open_orders`.  4 models x 4 views = 16 cells,
every cell graded by A's own `pickup_benchmark.score_submission`.

Usage:
    python run_window_matrix.py --clean-dir <clean bundle> --dirty-dir <corrupted bundle> \
        --test-dir <DS4023_test_A> --out <ascii dir> --label window_2022-07-16_2022-08-20
"""
import argparse
import importlib.util
import json
import os
import shutil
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

import joblib
import lightgbm as lgb

KEYS = ["region_id", "snapshot", "order_id"]
INPUTS = ["remaining", "waiting", "clock_sin", "clock_cos", "window_minutes", "courier_open_orders"]
FEATS_WITH = ["remaining", "waiting", "clock_sin", "clock_cos", "window_minutes", "region_id", "courier_open_orders"]
FEATS_WITHOUT = ["remaining", "waiting", "clock_sin", "clock_cos", "window_minutes", "region_id"]
PARAMS = dict(n_estimators=240, learning_rate=0.05, num_leaves=31,
              min_child_samples=20, n_jobs=4, random_state=42, verbosity=-1, force_col_wise=True)
VIEWS = {
    "d_clean": dict(waiting="clean", orders="clean"),
    "d_wait_corrupted": dict(waiting="corrupted", orders="clean"),
    "d_orders_corrupted": dict(waiting="clean", orders="corrupted"),
    "d_both_corrupted": dict(waiting="corrupted", orders="corrupted"),
}

ap = argparse.ArgumentParser()
ap.add_argument("--clean-dir", required=True)
ap.add_argument("--dirty-dir", required=True)
ap.add_argument("--test-dir", required=True)
ap.add_argument("--out", required=True)
ap.add_argument("--label", required=True, help="window label, e.g. window_2022-07-16_2022-08-20")
ap.add_argument("--pkg", default="", help="member_d folder; JSON results are written into single_column/")
args = ap.parse_args()

OUT = Path(args.out)
OUT.mkdir(parents=True, exist_ok=True)
SC = Path(args.pkg) / "single_column" if args.pkg else OUT
SC.mkdir(parents=True, exist_ok=True)
VIEW_DIR = OUT / "views"
VIEW_DIR.mkdir(exist_ok=True)
SCORES = OUT / "scores"
SCORES.mkdir(exist_ok=True)

code_dir = str(Path(args.test_dir) / "code")
sys.path.insert(0, code_dir)
_spec = importlib.util.spec_from_file_location("abm", str(Path(code_dir) / "pickup_benchmark.py"))
bm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bm)

# A's grader hard-codes the shipped split boundaries. This window is a different
# chronological split, so the same grader is pointed at that window's own dates;
# nothing else about scoring, replay or the weekly buckets changes.
_window = Path(args.clean_dir) / "window_manifest.json"
if _window.is_file():
    _manifest = json.loads(_window.read_text(encoding="utf-8"))
    bm.VALIDATION_START = pd.Timestamp(_manifest["validation_period"]["start_inclusive"])
    bm.VALIDATION_END = pd.Timestamp(_manifest["validation_period"]["end_inclusive"]
                                     if "end_inclusive" in _manifest["validation_period"]
                                     else _manifest["validation_period"]["end_exclusive"])


def log(*a):
    print(*a, flush=True)


log(f"grader split {bm.VALIDATION_START.date()} -> {bm.VALIDATION_END.date()} (end exclusive)")


def sha256(path):
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def changed(a, b):
    """Rows where two float columns differ, counting NaN as a value."""
    both_na = (a.isna() & b.isna()).to_numpy()
    eq = np.isclose(a.to_numpy(dtype=float), b.to_numpy(dtype=float), rtol=0, atol=0, equal_nan=False)
    eq = eq & a.notna().to_numpy() & b.notna().to_numpy()
    return int(len(a) - (both_na | eq).sum())


# ---------------------------------------------------------------- validation views
log("reading the aligned clean/corrupted validation pair")
clean = pd.read_parquet(Path(args.clean_dir) / "validation_snapshots.parquet", columns=KEYS + INPUTS)
dirty = pd.read_parquet(Path(args.dirty_dir) / "validation_snapshots.parquet", columns=KEYS + INPUTS)
for df in (clean, dirty):
    df.sort_values(KEYS, kind="mergesort", inplace=True)
    df.reset_index(drop=True, inplace=True)
assert len(clean) == len(dirty), (len(clean), len(dirty))
for c in KEYS:
    assert (clean[c].to_numpy() == dirty[c].to_numpy()).all(), c
assert (clean["remaining"].to_numpy() == dirty["remaining"].to_numpy()).all()
log(f"  {len(clean):,} candidates, keys and `remaining` identical in both views")

wait_changed = changed(clean["waiting"], dirty["waiting"])
orders_changed = changed(clean["courier_open_orders"], dirty["courier_open_orders"])
wait_missing = int(dirty["waiting"].isna().sum())
orders_missing = int(dirty["courier_open_orders"].isna().sum())
log(f"  waiting changed on {wait_changed:,} rows ({wait_changed - wait_missing:,} value-only + {wait_missing:,} blanked)")
log(f"  courier_open_orders changed on {orders_changed:,} rows ({orders_changed - orders_missing:,} value-only + {orders_missing:,} blanked)")

view_hashes = {}
for name, spec_ in VIEWS.items():
    frame = clean.copy()
    if spec_["waiting"] == "corrupted":
        frame["waiting"] = dirty["waiting"].to_numpy()
    if spec_["orders"] == "corrupted":
        frame["courier_open_orders"] = dirty["courier_open_orders"].to_numpy()
    d = VIEW_DIR / name
    d.mkdir(exist_ok=True)
    snap = d / "validation_snapshots.parquet"
    frame.to_parquet(snap, index=False)
    shutil.copyfile(Path(args.clean_dir) / "validation_outcomes.parquet", d / "validation_outcomes.parquet")
    view_hashes[name] = dict(waiting_source=spec_["waiting"], orders_source=spec_["orders"],
                             rows=int(len(frame)), sha256=sha256(snap),
                             waiting_missing_rows=int(frame["waiting"].isna().sum()),
                             orders_missing_rows=int(frame["courier_open_orders"].isna().sum()))

outcomes = pd.read_parquet(Path(args.clean_dir) / "validation_outcomes.parquet",
                           columns=["order_id", "region_id", "label_known", "late"])
orders_total = int(outcomes.order_id.nunique())
known_late = int((outcomes.label_known.fillna(False) & outcomes.late.fillna(False)).sum())
unknown_outcome = int((~outcomes.label_known.fillna(False)).sum())
log(f"  {orders_total:,} orders, {known_late:,} known late, {unknown_outcome:,} unknown outcome")

# ---------------------------------------------------------------- four models on this window
log("training the four models on this window's training snapshots")
clean_train = pd.read_parquet(Path(args.clean_dir) / "train_snapshots.parquet", columns=KEYS + INPUTS + ["late"])
dirty_train = pd.read_parquet(Path(args.dirty_dir) / "train_snapshots.parquet", columns=KEYS + INPUTS + ["late"])
assert len(clean_train) == len(dirty_train)
for c in KEYS + ["late"]:
    assert (clean_train[c].to_numpy() == dirty_train[c].to_numpy()).all(), c
assert not clean_train.late.isna().any() and not dirty_train.late.isna().any()
log(f"  train rows {len(clean_train):,} | late {int(clean_train.late.sum()):,}")

cat = pd.CategoricalDtype(categories=pd.Index(sorted(clean_train.region_id.unique())))
MODELS = {}
for training, source in (("Original", clean_train), ("Improved", dirty_train)):
    for feat, feats in (("with", FEATS_WITH), ("without", FEATS_WITHOUT)):
        x = source[feats].copy()
        x["region_id"] = source.region_id.astype(cat)
        assert not x.region_id.isna().any(), f"{training}_{feat}: unseen region"
        if training == "Original":
            assert not x.isna().any().any(), "the clean training view has no blanks"
        else:
            log(f"  [{training} / {feat}] blank training cells: "
                + ", ".join(f"{c} {int(x[c].isna().sum()):,}" for c in feats if x[c].isna().any()))
        m = lgb.LGBMClassifier(**PARAMS).fit(x, source.late)
        MODELS[(training, feat)] = dict(model=m, feats=feats, cat=cat)
        p = Path(OUT) / "models" / f"D_{args.label}_{training}_{feat}_model.joblib"
        p.parent.mkdir(exist_ok=True)
        joblib.dump(m, p)
        log(f"  [{training} / {feat}] trained on {'clean' if training == 'Original' else 'corrupted'} rows")
model_hashes = {f"{t}_{f}": sha256(Path(OUT) / "models" / f"D_{args.label}_{t}_{f}_model.joblib")
                for (t, f) in MODELS}


def score_frame(entry, frame):
    x = frame[entry["feats"]].copy()
    x["region_id"] = frame.region_id.astype(entry["cat"])
    p = np.asarray(entry["model"].predict_proba(x)[:, 1], dtype=np.float64)
    assert np.isfinite(p).all(), "non-finite score"
    return p


# ---------------------------------------------------------------- sixteen cells
log("scoring and grading sixteen cells")
cells = {}
score_store = {}
for view_name in VIEWS:
    frame = pd.read_parquet(VIEW_DIR / view_name / "validation_snapshots.parquet", columns=KEYS + INPUTS)
    for (training, feat), entry in MODELS.items():
        p = score_frame(entry, frame)
        tag = f"D_{args.label}_{training}_{feat}_{view_name}"
        sub_path = SCORES / f"{tag}_scores.parquet"
        pd.DataFrame({"region_id": frame.region_id.to_numpy(), "snapshot": frame.snapshot.to_numpy(),
                      "order_id": frame.order_id.to_numpy(), "score": p}).to_parquet(sub_path, index=False)
        score_store[(training, feat, view_name)] = p
        out_json = SCORES / f"{tag}_metrics.json"
        bm.score_submission(Path(VIEW_DIR / view_name), sub_path, out_json, "score", "validation")
        payload = json.loads(out_json.read_text(encoding="utf-8"))
        r10 = payload["results"]["10"]
        cells[f"{training}_{feat}_{view_name}"] = dict(
            training=training, model=feat, view=view_name,
            coverage_pct=round(r10["known_late_coverage"] * 100, 4),
            hits=int(r10["identified_late"]), alerts=int(r10["alerts"]),
            precision_pct=round(r10["known_alert_precision"] * 100, 4) if r10.get("known_alert_precision") is not None else None,
            median_lead_minutes=r10.get("median_lead_minutes"),
            k5_coverage_pct=round(payload["results"]["5"]["known_late_coverage"] * 100, 4),
            k20_coverage_pct=round(payload["results"]["20"]["known_late_coverage"] * 100, 4),
            metrics_file=f"{tag}_metrics.json",
            scores_sha256=sha256(sub_path),
        )
        log(f"  {training}_{feat}_{view_name:<19} K=10 {cells[f'{training}_{feat}_{view_name}']['coverage_pct']:6.2f}%  "
            f"hits {cells[f'{training}_{feat}_{view_name}']['hits']:>5}  "
            f"alerts {cells[f'{training}_{feat}_{view_name}']['alerts']:>7}")

# ---------------------------------------------------------------- invariance of the `without` models
log("checking row-for-row invariance of the two `without` models")
invariance = {}
for training in ("Original", "Improved"):
    for a, b in (("d_clean", "d_orders_corrupted"), ("d_wait_corrupted", "d_both_corrupted")):
        pa, pb = score_store[(training, "without", a)], score_store[(training, "without", b)]
        max_abs = float(np.max(np.abs(pa - pb)))
        equal_rows = int((pa == pb).sum())
        key = f"{training}_without {a} vs {b}"
        invariance[key] = dict(rows=int(len(pa)), identical_rows=equal_rows, max_abs_diff=max_abs,
                              holds=bool(max_abs == 0.0 and equal_rows == len(pa)))
        log(f"  {training} without: {a} vs {b}: max|diff| {max_abs}, identical {equal_rows:,}/{len(pa):,}")
        assert invariance[key]["holds"], "a model without the column must ignore it exactly"

# ---------------------------------------------------------------- gaps and attribution
log("building the with-minus-without gaps")
gaps = {}
for training in ("Original", "Improved"):
    for view_name in VIEWS:
        w = cells[f"{training}_with_{view_name}"]
        wo = cells[f"{training}_without_{view_name}"]
        gaps[f"{training}_{view_name}"] = dict(
            training=training, view=view_name,
            with_hits=w["hits"], without_hits=wo["hits"], net_hits=w["hits"] - wo["hits"],
            with_coverage_pct=w["coverage_pct"], without_coverage_pct=wo["coverage_pct"],
            coverage_gap_pp=round(w["coverage_pct"] - wo["coverage_pct"], 4),
            alerts_diff=w["alerts"] - wo["alerts"],
            precision_diff_pp=round((w["precision_pct"] or 0) - (wo["precision_pct"] or 0), 4),
        )
        log(f"  {training} {view_name:<19} net {gaps[f'{training}_{view_name}']['net_hits']:+5d} "
            f"gap {gaps[f'{training}_{view_name}']['coverage_gap_pp']:+6.2f} pp")

attribution = {}
for training in ("Original", "Improved"):
    for feat in ("with", "without"):
        base = cells[f"{training}_{feat}_d_clean"]
        entry = {}
        for view_name in VIEWS:
            c = cells[f"{training}_{feat}_{view_name}"]
            entry[view_name] = dict(
                hits_delta=c["hits"] - base["hits"],
                coverage_delta_pp=round(c["coverage_pct"] - base["coverage_pct"], 4),
                alerts_delta=c["alerts"] - base["alerts"],
            )
        attribution[f"{training}_{feat}"] = entry
        w, o, both = (entry["d_wait_corrupted"], entry["d_orders_corrupted"], entry["d_both_corrupted"])
        log(f"  {training} {feat:<8} single-column damage: waiting {w['hits_delta']:+4d} hits "
            f"({w['coverage_delta_pp']:+.2f} pp), courier_open_orders {o['hits_delta']:+4d} hits "
            f"({o['coverage_delta_pp']:+.2f} pp), both {both['hits_delta']:+4d} hits ({both['coverage_delta_pp']:+.2f} pp)")

gap_shift = {}
for view_name in VIEWS:
    orr, imp = gaps[f"Original_{view_name}"], gaps[f"Improved_{view_name}"]
    gap_shift[view_name] = dict(view=view_name,
                                original_gap_pp=orr["coverage_gap_pp"], improved_gap_pp=imp["coverage_gap_pp"],
                                change_pp=round(imp["coverage_gap_pp"] - orr["coverage_gap_pp"], 4),
                                original_net_hits=orr["net_hits"], improved_net_hits=imp["net_hits"],
                                change_hits=imp["net_hits"] - orr["net_hits"])

record = dict(
    protocol="lade-p-sh-pickup-alert-v1", window=args.label, split="validation",
    candidates=int(len(clean)),
    orders=orders_total, known_late_orders=known_late, unknown_outcome_orders=unknown_outcome,
    train_rows=int(len(clean_train)), train_late_rows=int(clean_train.late.sum()),
    train_rows_corrupted=int(len(dirty_train)),
    model_params={k: v for k, v in PARAMS.items() if k != "force_col_wise"},
    region_categories=int(len(cat.categories)),
    construction="one telemetry column taken from the corrupted view, everything else - keys, remaining, clock, window, labels, row order, row count - from the clean view",
    views=view_hashes,
    rows_changed=dict(waiting_total=wait_changed, waiting_value_only=wait_changed - wait_missing,
                      waiting_blanked=wait_missing,
                      courier_open_orders_total=orders_changed,
                      courier_open_orders_value_only=orders_changed - orders_missing,
                      courier_open_orders_blanked=orders_missing,
                      note="rows whose value (including NaN) differs between the clean and corrupted views"),
    models=model_hashes,
    clean_bundle=dict(validation_snapshots_sha256=sha256(Path(args.clean_dir) / "validation_snapshots.parquet"),
                      validation_outcomes_sha256=sha256(Path(args.clean_dir) / "validation_outcomes.parquet"),
                      train_snapshots_sha256=sha256(Path(args.clean_dir) / "train_snapshots.parquet")),
    corrupted_bundle=dict(validation_snapshots_sha256=sha256(Path(args.dirty_dir) / "validation_snapshots.parquet"),
                          train_snapshots_sha256=sha256(Path(args.dirty_dir) / "train_snapshots.parquet")),
    grader="A's pickup_benchmark.score_submission(..., 'score', 'validation')",
)

prefix = f"D_{args.label}"
(SC / f"{prefix}_record.json").write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
(SC / f"{prefix}_cells.json").write_text(json.dumps(cells, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
(SC / f"{prefix}_gaps.json").write_text(json.dumps(dict(gaps=gaps, attribution=attribution,
                                                        change_from_original_to_improved=gap_shift),
                                                   indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
(SC / f"{prefix}_invariance.json").write_text(json.dumps(invariance, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
for f in sorted(SCORES.glob("*_metrics.json")):
    shutil.copyfile(f, SC / f.name)
log(f"  results in {SC}")
log("done")
