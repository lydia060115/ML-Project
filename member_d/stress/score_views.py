# -*- coding: utf-8 -*-
"""
Score and grade every stress view that already exists, then wait for the rest.

Run alongside `gen_views.py`: generation is disk-heavy, scoring is CPU-heavy, so the two
overlap without competing. Each cell writes its own metric files and the summary is
rewritten after every cell, so the script can be stopped and restarted at any point.

Usage:
    python score_views.py --test-dir <DS4023_test_A> --pkg <member_d> --out <ascii dir>
"""
import argparse
import importlib.util
import json
import sys
import time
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
SEEDS = (20261124, 20261125, 20261126)
CLASSES = ("noise_only", "missing_only", "outage_only", "mixed")
NAMES = ("low", "middle", "high")

ap = argparse.ArgumentParser()
ap.add_argument("--test-dir", required=True)
ap.add_argument("--pkg", required=True)
ap.add_argument("--out", required=True)
ap.add_argument("--label", default="validation")
ap.add_argument("--wait-minutes", type=float, default=45.0)
args = ap.parse_args()

OUT = Path(args.out)
PKG = Path(args.pkg)
SCORES = OUT / "scores"
SCORES.mkdir(parents=True, exist_ok=True)
code_dir = str(Path(args.test_dir) / "code")
sys.path.insert(0, code_dir)
_spec = importlib.util.spec_from_file_location("abm", str(Path(code_dir) / "pickup_benchmark.py"))
bm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bm)

MODELS = {}
for name in ("with", "without"):
    rec = json.loads((PKG / f"robustness/D_Improved_{name}_training_record.json").read_text(encoding="utf-8"))
    feats = rec["features"]
    MODELS[name] = dict(model=joblib.load(PKG / f"robustness/D_Improved_{name}_model.joblib"),
                        feats=feats, cat=pd.CategoricalDtype(categories=rec["region_categories"]))

summary_path = OUT / f"D_stress_36_{args.label}.json"
rows = json.loads(summary_path.read_text(encoding="utf-8"))["cells"] if summary_path.is_file() else []
done = {r["tag"] for r in rows}


LOGPATH = OUT / "score_views.log"


def log(*a):
    line = " ".join(str(x) for x in a)
    print(line, flush=True)
    with LOGPATH.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def tags():
    for cls in CLASSES:
        for level in NAMES:
            for seed in SEEDS:
                yield f"{cls}_{level}_s{seed}", cls, level, seed


def grade(view, tag):
    frame = pd.read_parquet(view / "validation_snapshots.parquet", columns=KEYS + INPUTS)
    frame = frame.loc[:, ~frame.columns.duplicated()]
    frame = frame.sort_values(KEYS, kind="mergesort").reset_index(drop=True)
    out = {}
    for name, entry in MODELS.items():
        x = frame[entry["feats"]].copy()
        x["region_id"] = frame.region_id.astype(entry["cat"])
        p = np.asarray(entry["model"].predict_proba(x)[:, 1], dtype=np.float64)
        assert np.isfinite(p).all()
        sub = SCORES / f"D_stress_{tag}_{name}_scores.parquet"
        pd.DataFrame({"region_id": frame.region_id.to_numpy(), "snapshot": frame.snapshot.to_numpy(),
                      "order_id": frame.order_id.to_numpy(), "score": p}).to_parquet(sub, index=False)
        metrics = SCORES / f"D_stress_{tag}_{name}_metrics.json"
        if not metrics.is_file():
            bm.score_submission(view, sub, metrics, "score", args.label)
        r = json.loads(metrics.read_text(encoding="utf-8"))["results"]["10"]
        out[name] = dict(coverage_pct=round(r["known_late_coverage"] * 100, 4), hits=int(r["identified_late"]),
                         alerts=int(r["alerts"]), precision_pct=round(r["known_alert_precision"] * 100, 4))
        sub.unlink()
    return out


deadline = time.time() + args.wait_minutes * 60
while time.time() < deadline:
    pending = 0
    for tag, cls, level, seed in tags():
        if tag in done:
            continue
        view = OUT / "views" / tag
        if not (view / "corruption_manifest.json").is_file():
            pending += 1
            continue
        manifest = json.loads((view / "corruption_manifest.json").read_text(encoding="utf-8"))
        cfg = manifest["config"]
        splits = manifest.get("splits", {}).get("validation", {})
        res = grade(view, tag)
        rows.append(dict(tag=tag, corruption_class=cls, level=level, seed=seed,
                         noise_rate=cfg["noise_rate"], missing_rate=cfg["missing_rate"],
                         outage_minutes=cfg["outage_minutes"], outage_rate=cfg["outage_rate"],
                         with_model=res["with"], without_model=res["without"],
                         net_hits=res["with"]["hits"] - res["without"]["hits"],
                         gap_pp=round(res["with"]["coverage_pct"] - res["without"]["coverage_pct"], 4),
                         rows_affected=splits.get("affected_rows"), rows_total=splits.get("rows"),
                         affected_fraction=splits.get("affected_fraction")))
        done.add(tag)
        summary_path.write_text(json.dumps(dict(label=args.label, cells=rows), indent=2), encoding="utf-8")
        log(f"[cell] {tag}: with {res['with']['coverage_pct']:.2f}% without {res['without']['coverage_pct']:.2f}% "
            f"net {rows[-1]['net_hits']:+d} gap {rows[-1]['gap_pp']:+.2f} pp")
        pending = sum(1 for t, _, _, _ in tags() if t not in done and
                      not (OUT / "views" / t / "corruption_manifest.json").is_file())
    if not pending:
        break
    log(f"waiting for {pending} views")
    time.sleep(20)

log(f"{len(rows)} cells in {summary_path}")
log("done")
