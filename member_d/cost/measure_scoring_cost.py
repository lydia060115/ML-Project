# -*- coding: utf-8 -*-
"""
Cost of the deliverable, measured on the machine that produced the numbers.

Three measurements, all single-process and LightGBM's own 4 threads:

1. scoring 100,000 candidate rows from the Test `mixed` view, two warm-up passes then
   five timed passes, median reported
2. scoring the whole Test `mixed` view once (2,600,831 rows)
3. grading that full submission with A's `score_submission` (replay over the whole period)

The subset is deterministic: rows are taken every 26th row of the key-sorted view, so the
same 100,000 rows are measured on every run.

Usage:
    python measure_scoring_cost.py --test-dir <DS4023_test_A> --model <joblib> \
        --record <training record json> --view <...>/mixed --out <dir>
"""
import argparse
import importlib.util
import json
import os
import platform
import statistics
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
import lightgbm

KEYS = ["region_id", "snapshot", "order_id"]
FEATS = ["remaining", "waiting", "clock_sin", "clock_cos", "window_minutes", "region_id", "courier_open_orders"]

ap = argparse.ArgumentParser()
ap.add_argument("--test-dir", required=True)
ap.add_argument("--model", required=True)
ap.add_argument("--record", required=True)
ap.add_argument("--view", required=True, help="a bundle view directory, e.g. test mixed")
ap.add_argument("--out", required=True)
ap.add_argument("--sample", type=int, default=100000)
ap.add_argument("--passes", type=int, default=5)
ap.add_argument("--split", default="test")
args = ap.parse_args()

OUT = Path(args.out)
OUT.mkdir(parents=True, exist_ok=True)
code_dir = str(Path(args.test_dir) / "code")
sys.path.insert(0, code_dir)
_spec = importlib.util.spec_from_file_location("abm", str(Path(code_dir) / "pickup_benchmark.py"))
bm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bm)
_spec2 = importlib.util.spec_from_file_location("pilot", str(Path(code_dir) / "pickup_pilot.py"))
pilot = importlib.util.module_from_spec(_spec2)
_spec2.loader.exec_module(pilot)


def log(*a):
    print(*a, flush=True)


record = json.loads(Path(args.record).read_text(encoding="utf-8"))
assert record["features"] == FEATS, "the model record does not match the expected feature list"
cat = pd.CategoricalDtype(categories=record["region_categories"])
model = joblib.load(args.model)

candidates = pd.read_parquet(Path(args.view) / f"{args.split}_snapshots.parquet", columns=KEYS + FEATS)
candidates = candidates.loc[:, ~candidates.columns.duplicated()]
candidates = candidates.sort_values(KEYS, kind="mergesort").reset_index(drop=True)
log(f"view rows {len(candidates):,}")


def prepare(frame):
    x = frame[FEATS].copy()
    x["region_id"] = frame.region_id.astype(cat)
    return x


step = max(1, len(candidates) // args.sample)
sample = candidates.iloc[::step].head(args.sample).copy()
log(f"measured subset {len(sample):,} rows, every {step}th row of the key-sorted view")
x_sample = prepare(sample)
p = np.asarray(model.predict_proba(x_sample)[:, 1])
assert np.isfinite(p).all()

for _ in range(2):
    model.predict_proba(x_sample)
timings = []
for _ in range(args.passes):
    t0 = time.perf_counter()
    model.predict_proba(x_sample)
    timings.append(time.perf_counter() - t0)
median_s = statistics.median(timings)
log(f"sample scoring: median {median_s * 1000:.1f} ms for {len(sample):,} rows "
    f"({len(sample) / median_s:,.0f} rows/s), min {min(timings) * 1000:.1f} ms, max {max(timings) * 1000:.1f} ms")

x_full = prepare(candidates)
t0 = time.perf_counter()
p_full = np.asarray(model.predict_proba(x_full)[:, 1])
full_s = time.perf_counter() - t0
assert np.isfinite(p_full).all()
log(f"full view scoring: {full_s:.1f} s for {len(candidates):,} rows ({len(candidates) / full_s:,.0f} rows/s)")

sub_path = OUT / "mixed_with_scores.parquet"
pd.DataFrame({"region_id": candidates.region_id.to_numpy(), "snapshot": candidates.snapshot.to_numpy(),
              "order_id": candidates.order_id.to_numpy(), "score": p_full}).to_parquet(sub_path, index=False)
t0 = time.perf_counter()
bm.score_submission(Path(args.view), sub_path, OUT / "mixed_with_metrics.json", "score", args.split)
grade_s = time.perf_counter() - t0
log(f"grading: {grade_s:.1f} s")

payload = dict(
    machine=dict(platform=platform.platform(), processor=platform.processor() or "unknown",
                 cpu_count=os.cpu_count(), python=platform.python_version(),
                 lightgbm=lightgbm.__version__, pandas=pd.__version__, numpy=np.__version__),
    threads=4,
    view_rows=int(len(candidates)),
    sample_rows=int(len(sample)), sample_stride=int(step),
    sample_scoring_ms_median=round(median_s * 1000, 2),
    sample_scoring_ms_min=round(min(timings) * 1000, 2),
    sample_scoring_ms_max=round(max(timings) * 1000, 2),
    sample_rows_per_second=round(len(sample) / median_s),
    full_scoring_seconds=round(full_s, 2),
    full_rows_per_second=round(len(candidates) / full_s),
    grading_seconds=round(grade_s, 2),
    end_to_end_seconds_for_the_whole_view=round(full_s + grade_s, 2),
    warmup_passes=2, timed_passes=args.passes,
    statistic="median of the timed passes",
    note="single process; LightGBM n_jobs=4 as shipped in the model record",
)
(OUT / "D_cost_measurement.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
log(json.dumps({k: v for k, v in payload.items() if k != "machine"}, indent=2))
log("done")
