# -*- coding: utf-8 -*-
"""
Thirty-six evaluation views: four corruption classes, three intensities, three seeds.

Design follows B's stress grid, applied to the same validation period
(2022-08-20 -> 2022-09-25) so the only thing that changes between cells is the
corruption pattern:

    noise_only     waiting and workload noise, `noise_rate` 10 / 20 / 40 %
    missing_only   per-input missing blocks, `missing_rate` 5 / 10 / 20 %
    outage_only    courier-day blackouts, 30 / 60 / 120 minutes, 10 % of courier-days
    mixed          all three at low / middle / high together

Three independent seeds per configuration, so a cell that moves is a cell that moved
under three draws, not under one favourable draw.

Both Improved models are scored on every view: with and without `courier_open_orders`.
No model is retrained here - the point is how the frozen deliverable behaves when the
feed degrades, not how well a model can be repaired.

Resumable: each configuration writes its own metric files, and the summary is rewritten
after every completed cell.

Usage:
    python run_stress_36.py --clean-dir <validation bundle> --raw <0000.parquet> \
        --test-dir <DS4023_test_A> --pkg <member_d> --out <ascii dir>
"""
import argparse
import importlib.util
import json
import os
import shutil
import subprocess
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

KEYS = ["region_id", "snapshot", "order_id"]
INPUTS = ["remaining", "waiting", "clock_sin", "clock_cos", "window_minutes", "courier_open_orders"]
FEATS_WITH = INPUTS + ["region_id"]
FEATS_WITHOUT = [c for c in INPUTS if c != "courier_open_orders"] + ["region_id"]

SEEDS = (20261124, 20261125, 20261126)
LEVELS = {
    "noise_only": [dict(noise_rate=0.10), dict(noise_rate=0.20), dict(noise_rate=0.40)],
    "missing_only": [dict(missing_rate=0.05), dict(missing_rate=0.10), dict(missing_rate=0.20)],
    "outage_only": [dict(outage_rate=0.10, outage_minutes=30), dict(outage_rate=0.10, outage_minutes=60),
                   dict(outage_rate=0.10, outage_minutes=120)],
    "mixed": [dict(noise_rate=0.10, missing_rate=0.05, outage_rate=0.10, outage_minutes=30),
              dict(noise_rate=0.20, missing_rate=0.10, outage_rate=0.10, outage_minutes=60),
              dict(noise_rate=0.40, missing_rate=0.20, outage_rate=0.10, outage_minutes=120)],
}
LEVEL_NAMES = ("low", "middle", "high")
DEFAULTS = dict(noise_rate=0.0, missing_rate=0.0, outage_rate=0.0, outage_minutes=60,
                waiting_noise_minutes=5.0, workload_noise_fraction=0.2)

ap = argparse.ArgumentParser()
ap.add_argument("--clean-dir", required=True)
ap.add_argument("--raw", required=True)
ap.add_argument("--test-dir", required=True)
ap.add_argument("--pkg", required=True)
ap.add_argument("--out", required=True)
ap.add_argument("--label", default="validation")
ap.add_argument("--only", default=None, help="run a single tag, for smoke testing")
args = ap.parse_args()

OUT = Path(args.out)
OUT.mkdir(parents=True, exist_ok=True)
PKG = Path(args.pkg)
STRESS = PKG / "stress"
STRESS.mkdir(parents=True, exist_ok=True)
SCORES = OUT / "scores"
SCORES.mkdir(exist_ok=True)

code_dir = str(Path(args.test_dir) / "code")
sys.path.insert(0, code_dir)
_spec = importlib.util.spec_from_file_location("abm", str(Path(code_dir) / "pickup_benchmark.py"))
bm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bm)

record_with = json.loads((PKG / "robustness/D_Improved_with_training_record.json").read_text(encoding="utf-8"))
record_without = json.loads((PKG / "robustness/D_Improved_without_training_record.json").read_text(encoding="utf-8"))
MODELS = {
    "with": dict(model=joblib.load(PKG / "robustness/D_Improved_with_model.joblib"),
                 feats=record_with["features"],
                 cat=pd.CategoricalDtype(categories=record_with["region_categories"])),
    "without": dict(model=joblib.load(PKG / "robustness/D_Improved_without_model.joblib"),
                    feats=record_without["features"],
                    cat=pd.CategoricalDtype(categories=record_without["region_categories"])),
}


def log(*a):
    print(*a, flush=True)


def configs():
    for cls, levels in LEVELS.items():
        for level_name, override in zip(LEVEL_NAMES, levels):
            for seed in SEEDS:
                cfg = dict(DEFAULTS)
                cfg.update(override)
                yield cls, level_name, seed, cfg


def tag_of(cls, level, seed):
    return f"{cls}_{level}_s{seed}"


def score_view(view_dir, tag):
    frame = pd.read_parquet(view_dir / "validation_snapshots.parquet", columns=KEYS + INPUTS)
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
        bm.score_submission(view_dir, sub, metrics, "score", "validation")
        r = json.loads(metrics.read_text(encoding="utf-8"))["results"]["10"]
        out[name] = dict(coverage_pct=round(r["known_late_coverage"] * 100, 4),
                         hits=int(r["identified_late"]), alerts=int(r["alerts"]),
                         precision_pct=round(r["known_alert_precision"] * 100, 4))
        sub.unlink()
    return out


summary_path = OUT / f"D_stress_36_{args.label}.json"
rows = []
if summary_path.is_file():
    rows = json.loads(summary_path.read_text(encoding="utf-8")).get("cells", [])
done = {r["tag"] for r in rows}

for cls, level, seed, cfg in configs():
    tag = tag_of(cls, level, seed)
    if tag in done:
        continue
    if args.only and tag != args.only:
        continue
    view = OUT / "views" / tag
    if not (view / "validation_snapshots.parquet").is_file():
        cmd = [sys.executable, "-X", "utf8", str(Path(code_dir) / "make_corrupted_pickup_dataset.py"),
               "--bundle", args.clean_dir, "--raw", args.raw, "--out", str(view),
               "--splits", "validation", "--seed", str(seed),
               "--noise-rate", str(cfg["noise_rate"]), "--missing-rate", str(cfg["missing_rate"]),
               "--outage-rate", str(cfg["outage_rate"]), "--outage-minutes", str(cfg["outage_minutes"]),
               "--waiting-noise-minutes", str(cfg["waiting_noise_minutes"]),
               "--workload-noise-fraction", str(cfg["workload_noise_fraction"])]
        log(f"[gen] {tag}: noise {cfg['noise_rate']} missing {cfg['missing_rate']} "
            f"outage {cfg['outage_minutes']} min @ {cfg['outage_rate']}")
        run = subprocess.run(cmd, capture_output=True, text=True)
        if run.returncode != 0:
            log(run.stdout[-500:], run.stderr[-2000:])
            raise SystemExit(f"generator failed for {tag}")
    res = score_view(view, tag)
    manifest = json.loads((view / "corruption_manifest.json").read_text(encoding="utf-8"))
    splits = manifest.get("splits", {}).get("validation", {})
    rows.append(dict(tag=tag, corruption_class=cls, level=level, seed=seed,
                     noise_rate=cfg["noise_rate"], missing_rate=cfg["missing_rate"],
                     outage_minutes=cfg["outage_minutes"], outage_rate=cfg["outage_rate"],
                     with_model=res["with"], without_model=res["without"],
                     net_hits=res["with"]["hits"] - res["without"]["hits"],
                     gap_pp=round(res["with"]["coverage_pct"] - res["without"]["coverage_pct"], 4),
                     rows_affected=None if not isinstance(splits, dict) else splits.get("affected_rows"),
                     rows_total=None if not isinstance(splits, dict) else splits.get("rows")))
    log(f"[cell] {tag}: with {res['with']['coverage_pct']:.2f}% without {res['without']['coverage_pct']:.2f}% "
        f"net {rows[-1]['net_hits']:+d} gap {rows[-1]['gap_pp']:+.2f} pp")
    summary_path.write_text(json.dumps(dict(label=args.label, cells=rows), indent=2, ensure_ascii=False) + "\n",
                            encoding="utf-8")

log(f"{len(rows)} cells in {summary_path}")
log("done")
