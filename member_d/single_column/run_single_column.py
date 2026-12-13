# -*- coding: utf-8 -*-
"""
D's single-column attribution experiment on the shared validation window.

Four scoring views are built from one aligned pair of snapshots (clean and
corrupted), by taking one telemetry column from each:

    d_clean            waiting = clean      courier_open_orders = clean
    d_wait_corrupted   waiting = corrupted  courier_open_orders = clean
    d_orders_corrupted waiting = clean      courier_open_orders = corrupted
    d_both_corrupted   waiting = corrupted  courier_open_orders = corrupted

Every other field, every row, every key and every outcome is identical across
the four views, so the only thing that moves is the column named in the view.

Each of the four frozen models - Original/Improved x with/without the column -
is scored on all four views: sixteen cells. A's own grader decides every number.

Invariance that must hold exactly (and is asserted):
    for the two `without` models, d_clean == d_orders_corrupted and
    d_wait_corrupted == d_both_corrupted, row for row.
"""
import argparse, hashlib, importlib.util, json, os, shutil, sys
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

KEYS = ["region_id", "snapshot", "order_id"]
INPUTS = ["remaining", "waiting", "clock_sin", "clock_cos", "window_minutes", "courier_open_orders"]
FEATS_WITH = ["remaining", "waiting", "clock_sin", "clock_cos", "window_minutes", "region_id", "courier_open_orders"]
FEATS_WITHOUT = ["remaining", "waiting", "clock_sin", "clock_cos", "window_minutes", "region_id"]

VIEWS = {
    "d_clean": dict(waiting="clean", orders="clean"),
    "d_wait_corrupted": dict(waiting="corrupted", orders="clean"),
    "d_orders_corrupted": dict(waiting="clean", orders="corrupted"),
    "d_both_corrupted": dict(waiting="corrupted", orders="corrupted"),
}

# expected K=10 coverage on d_clean, from the shipped result files
EXPECT_CLEAN = {("Original", "with"): 94.50, ("Original", "without"): 91.95,
                ("Improved", "with"): 94.75, ("Improved", "without"): 92.01}
# d_both_corrupted must reproduce the robustness four-cell grid
EXPECT_BOTH = {("Original", "with"): 93.61, ("Original", "without"): 91.83,
               ("Improved", "with"): 94.39, ("Improved", "without"): 91.59}

ap = argparse.ArgumentParser()
ap.add_argument("--clean-dir", required=True, help="A bundle: validation_snapshots + validation_outcomes")
ap.add_argument("--dirty-dir", required=True, help="pickup_corrupted_v1")
ap.add_argument("--test-dir", required=True, help="DS4023_test_A, for code/pickup_benchmark.py")
ap.add_argument("--pkg", required=True, help="member_d folder")
ap.add_argument("--out", default=os.path.join(os.environ.get("TEMP", "."), "lade_single_column"))
args = ap.parse_args()

OUT = Path(args.out); OUT.mkdir(parents=True, exist_ok=True)
PKG = Path(args.pkg)
SC = PKG / "single_column"; SC.mkdir(parents=True, exist_ok=True)
VIEW_DIR = OUT / "views"; VIEW_DIR.mkdir(exist_ok=True)
SCORES = OUT / "scores"; SCORES.mkdir(exist_ok=True)

code_dir = str(Path(args.test_dir) / "code")
sys.path.insert(0, code_dir)
spec = importlib.util.spec_from_file_location("abm", str(Path(code_dir) / "pickup_benchmark.py"))
bm = importlib.util.module_from_spec(spec); spec.loader.exec_module(bm)


def log(*a):
    print(*a, flush=True)


def sha256(path):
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


# ---------------------------------------------------------------- inputs
log("reading the aligned validation pair")
clean = pd.read_parquet(Path(args.clean_dir) / "validation_snapshots.parquet", columns=KEYS + INPUTS)
dirty = pd.read_parquet(Path(args.dirty_dir) / "validation_snapshots.parquet", columns=KEYS + INPUTS)
for df in (clean, dirty):
    df.sort_values(KEYS, kind="mergesort", inplace=True)
    df.reset_index(drop=True, inplace=True)
assert len(clean) == len(dirty) == 2568244, (len(clean), len(dirty))
for c in KEYS:
    assert (clean[c].to_numpy() == dirty[c].to_numpy()).all(), c
assert (clean["remaining"].to_numpy() == dirty["remaining"].to_numpy()).all()
log(f"  {len(clean):,} candidates, keys and `remaining` identical in both views")

wait_changed = changed(clean["waiting"], dirty["waiting"])
orders_changed = changed(clean["courier_open_orders"], dirty["courier_open_orders"])
wait_missing = int(dirty["waiting"].isna().sum())
orders_missing = int(dirty["courier_open_orders"].isna().sum())
log(f"  waiting changed on {wait_changed:,} rows ({wait_changed - wait_missing:,} value-only + {wait_missing:,} blanked)"
    f" | courier_open_orders on {orders_changed:,} ({orders_changed - orders_missing:,} value-only + {orders_missing:,} blanked)")

outcomes = pd.read_parquet(Path(args.clean_dir) / "validation_outcomes.parquet",
                           columns=["order_id", "region_id", "label_known", "late"])
orders_total = int(outcomes.order_id.nunique())
known_late = int(outcomes.loc[outcomes.label_known.fillna(False) & outcomes.late.fillna(False)].shape[0])
unknown_outcome = int(outcomes.loc[~outcomes.label_known.fillna(False)].shape[0])
log(f"  {orders_total:,} orders, {known_late:,} with a known late outcome, {unknown_outcome:,} unknown")

# ---------------------------------------------------------------- the four views
log("writing the four column-mixture views")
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
    view_hashes[name] = dict(
        waiting_source=spec_["waiting"], orders_source=spec_["orders"],
        rows=int(len(frame)), sha256=sha256(snap),
        waiting_missing_rows=int(frame["waiting"].isna().sum()),
        orders_missing_rows=int(frame["courier_open_orders"].isna().sum()),
    )
    log(f"  {name:<19} waiting={spec_['waiting']:<9} orders={spec_['orders']:<9} hash {view_hashes[name]['sha256'][:12]}")

# ---------------------------------------------------------------- models
log("loading the four frozen models")
rec_with = json.loads((PKG / "results/model_with_workload/D_training_record.json").read_text(encoding="utf-8"))
rec_without = json.loads((PKG / "results/model_without_workload/D_training_record.json").read_text(encoding="utf-8"))
assert rec_with["features"] == FEATS_WITH and rec_without["features"] == FEATS_WITHOUT
cat_with = pd.CategoricalDtype(categories=rec_with["region_categories"])
cat_without = pd.CategoricalDtype(categories=rec_without["region_categories"])

model_paths = {
    ("Original", "with"): PKG / "results/model_with_workload/D_model.joblib",
    ("Original", "without"): PKG / "results/model_without_workload/D_model.joblib",
    ("Improved", "with"): PKG / "robustness/D_Improved_with_model.joblib",
    ("Improved", "without"): PKG / "robustness/D_Improved_without_model.joblib",
}
MODELS = {}
for (training, feat), path in model_paths.items():
    feats, cat = (FEATS_WITH, cat_with) if feat == "with" else (FEATS_WITHOUT, cat_without)
    MODELS[(training, feat)] = dict(model=joblib.load(path), feats=feats, cat=cat)
model_hashes = {f"{t}_{f}": sha256(p) for (t, f), p in model_paths.items()}
log("  " + json.dumps(model_hashes, indent=2)[:400])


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
        tag = f"D_{training}_{feat}_{view_name}"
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
            metrics_file=f"{tag}_metrics.json", scores_file=f"{tag}_scores.parquet",
            scores_sha256=sha256(sub_path),
        )
        log(f"  {tag:<40} K=10 {cells[f'{training}_{feat}_{view_name}']['coverage_pct']:6.2f}%  "
            f"hits {cells[f'{training}_{feat}_{view_name}']['hits']:>5}  alerts {cells[f'{training}_{feat}_{view_name}']['alerts']:>7}")
        if view_name == "d_clean":
            got = cells[f"{training}_{feat}_{view_name}"]["coverage_pct"]
            assert round(got, 2) == EXPECT_CLEAN[(training, feat)], (training, feat, got)
        if view_name == "d_both_corrupted":
            got = cells[f"{training}_{feat}_{view_name}"]["coverage_pct"]
            assert round(got, 2) == EXPECT_BOTH[(training, feat)], (training, feat, got)

# ---------------------------------------------------------------- invariance
log("checking row-for-row invariance of the two `without` models")
invariance = {}
for training in ("Original", "Improved"):
    pairs = [("d_clean", "d_orders_corrupted"), ("d_wait_corrupted", "d_both_corrupted")]
    for a, b in pairs:
        pa, pb = score_store[(training, "without", a)], score_store[(training, "without", b)]
        max_abs = float(np.max(np.abs(pa - pb)))
        equal_rows = int((pa == pb).sum())
        invariance[f"{training}_without {a} vs {b}"] = dict(
            rows=int(len(pa)), identical_rows=equal_rows, max_abs_diff=max_abs,
            holds=bool(max_abs == 0.0 and equal_rows == len(pa)))
        log(f"  {training} without: {a} vs {b}: max|diff| {max_abs}, identical {equal_rows:,}/{len(pa):,}")
        assert invariance[f"{training}_without {a} vs {b}"]["holds"], "invariance violated"

# ---------------------------------------------------------------- gaps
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

gap_shift = {}
for view_name in VIEWS:
    o, i = gaps[f"Original_{view_name}"], gaps[f"Improved_{view_name}"]
    gap_shift[view_name] = dict(view=view_name,
                                original_gap_pp=o["coverage_gap_pp"], improved_gap_pp=i["coverage_gap_pp"],
                                change_pp=round(i["coverage_gap_pp"] - o["coverage_gap_pp"], 4),
                                original_net_hits=o["net_hits"], improved_net_hits=i["net_hits"],
                                change_hits=i["net_hits"] - o["net_hits"])

# ---------------------------------------------------------------- write results
record = dict(
    protocol="lade-p-sh-pickup-alert-v1",
    split="validation", period="2022-08-20 -> 2022-09-25 (end exclusive)",
    candidates=int(len(clean)),
    orders=orders_total, known_late_orders=known_late, unknown_outcome_orders=unknown_outcome,
    construction="one telemetry column taken from the corrupted view, everything else - keys, remaining, clock, window, labels, row order, row count - from the clean view",
    views=view_hashes,
    rows_changed=dict(waiting_total=wait_changed, waiting_value_only=wait_changed - wait_missing,
                      waiting_blanked=wait_missing,
                      courier_open_orders_total=orders_changed,
                      courier_open_orders_value_only=orders_changed - orders_missing,
                      courier_open_orders_blanked=orders_missing,
                      note="counted as rows whose value (including NaN) differs between the clean and corrupted views"),
    models=model_hashes,
    clean_bundle=dict(validation_snapshots_sha256=sha256(Path(args.clean_dir) / "validation_snapshots.parquet"),
                      validation_outcomes_sha256=sha256(Path(args.clean_dir) / "validation_outcomes.parquet")),
    corrupted_bundle=dict(validation_snapshots_sha256=sha256(Path(args.dirty_dir) / "validation_snapshots.parquet"),
                          corruption_manifest_sha256=sha256(Path(args.dirty_dir) / "corruption_manifest.json")),
    grader="A's pickup_benchmark.score_submission(..., 'score', 'validation')",
)
(SC / "D_column_record.json").write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
(SC / "D_column_cells.json").write_text(json.dumps(cells, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
(SC / "D_column_gaps.json").write_text(json.dumps(dict(gaps=gaps, change_from_original_to_improved=gap_shift),
                                                indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
(SC / "D_column_invariance.json").write_text(json.dumps(invariance, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

# keep the sixteen metric files next to the json
for f in sorted(SCORES.glob("*_metrics.json")):
    shutil.copyfile(f, SC / f.name)

# the eight new score tables only: the clean / both cells already ship in the robustness release
NEW_VIEWS = ("d_wait_corrupted", "d_orders_corrupted")
new_tables = [f for f in sorted(SCORES.glob("*_scores.parquet")) if any(v in f.name for v in NEW_VIEWS)]
log(f"  {len(new_tables)} new score tables in {SCORES}")
for f in new_tables:
    shutil.copyfile(f, OUT / f.name)
log("done")
