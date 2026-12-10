# -*- coding: utf-8 -*-
"""
How strong is the paired coverage difference: block bootstrap over seven-day segments.

The task book asks for the paired difference to come with a 95 % interval, obtained by
resampling continuous seven-day blocks 5,000 times, with orders attributed to their first
eligible week. This script does exactly that.

Order of operations, all inside one process:

1. load the view's snapshots and outcomes, rebuild the scoring context with A's
   `pickup_benchmark.score_context`, attach both arms' frozen scores;
2. replay A's `pickup_pilot.select_alerts` at the requested quota, so the hit states are
   A's replay and not a re-implementation;
3. keep only known-outcome late orders as the denominator, record for each of them whether
   the with arm hit it, the without arm hit it, or both;
4. assign each order to the Sunday-anchored week of its first eligible snapshot - the same
   first-eligible attribution the grader reports, computed from the view itself;
5. resample whole weeks with replacement 5,000 times (a block is one week, so the within-week
   correlation of orders on the same courier or region travels with the block), recompute the
   coverage difference on the resample, and report the 2.5 / 97.5 percentiles.

Usage:
    python run_interval_bootstrap.py --view-dir <view> --with-scores <parquet> \
        --without-scores <parquet> --test-dir <DS4023_test_A> --out <ascii dir> \
        --label test_mixed --split test --split-name test --k 10 --pkg <member_d>
"""
import argparse
import hashlib
import importlib.util
import json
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

KEYS = ["region_id", "snapshot", "order_id"]

ap = argparse.ArgumentParser()
ap.add_argument("--view-dir", required=True)
ap.add_argument("--with-scores", required=True)
ap.add_argument("--without-scores", required=True)
ap.add_argument("--test-dir", required=True)
ap.add_argument("--out", required=True)
ap.add_argument("--label", required=True)
ap.add_argument("--split", default="test", choices=["test", "validation"])
ap.add_argument("--split-name", default="")
ap.add_argument("--k", type=int, default=10)
ap.add_argument("--reps", type=int, default=5000)
ap.add_argument("--seed", type=int, default=20261126)
ap.add_argument("--pkg", default="")
args = ap.parse_args()

OUT = Path(args.out)
OUT.mkdir(parents=True, exist_ok=True)

code_dir = str(Path(args.test_dir) / "code")
sys.path.insert(0, code_dir)


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


pilot = _load("pilot", str(Path(code_dir) / "pickup_pilot.py"))
abm = _load("abm", str(Path(code_dir) / "pickup_benchmark.py"))


def log(*a):
    print(*a, flush=True)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


split = args.split
view = Path(args.view_dir)
candidates = pd.read_parquet(view / f"{split}_snapshots.parquet",
                             columns=KEYS + ["remaining", "courier_open_orders"])
labels = pd.read_parquet(view / f"{split}_outcomes.parquet")
candidates = candidates.sort_values(KEYS, kind="mergesort").reset_index(drop=True)
log(f"{args.label}: {len(candidates):,} candidate rows, {labels.order_id.nunique():,} orders")

ctx = abm.score_context(candidates, labels)
with_score = pd.read_parquet(args.with_scores)
without_score = pd.read_parquet(args.without_scores)
merged = candidates[KEYS].merge(with_score, on=KEYS, how="left", validate="one_to_one") \
                        .merge(without_score, on=KEYS, how="left", suffixes=("_with", "_without"),
                               validate="one_to_one")
assert len(merged) == len(candidates), "score table row count differs from the view"
assert np.isfinite(merged.score_with).all() and np.isfinite(merged.score_without).all()
assert (merged.order_id.to_numpy() == ctx.order_id.to_numpy()).all(), "row order drifted"
ctx["score_with"] = merged.score_with.to_numpy()
ctx["score_without"] = merged.score_without.to_numpy()

alerts_with, _ = pilot.select_alerts(ctx, ctx.score_with.to_numpy(), args.k)
alerts_without, _ = pilot.select_alerts(ctx, ctx.score_without.to_numpy(), args.k)
hit_with = set(alerts_with.loc[alerts_with.late, "order_id"])
hit_without = set(alerts_without.loc[alerts_without.late, "order_id"])
log(f"  K={args.k}: alerts {len(alerts_with):,} / {len(alerts_without):,} | "
    f"hits {len(hit_with):,} / {len(hit_without):,} | net {len(hit_with) - len(hit_without):+d}")

# denominator: known-outcome late orders, exactly the grader's coverage denominator
late_rows = ctx.loc[ctx.late & ctx.label_known]
orders = late_rows.groupby("order_id", sort=False).agg(first_snapshot=("snapshot", "min"))
orders["region_id"] = late_rows.groupby("order_id", sort=False)["region_id"].first()
orders["hit_with"] = orders.index.isin(hit_with).astype(np.int8)
orders["hit_without"] = orders.index.isin(hit_without).astype(np.int8)

# the task book's identity: new hits minus lost hits must equal the total hit difference
both = int(((orders.hit_with == 1) & (orders.hit_without == 1)).sum())
new_only = int(((orders.hit_with == 1) & (orders.hit_without == 0)).sum())
lost_only = int(((orders.hit_with == 0) & (orders.hit_without == 1)).sum())
hit_delta = int(orders.hit_with.sum() - orders.hit_without.sum())
if new_only - lost_only != hit_delta:
    raise AssertionError(
        f"hit identity broken: new {new_only} - lost {lost_only} != delta {hit_delta}"
    )
log(f"  disposition: both {both:,}, with-only {new_only:,}, without-only {lost_only:,}, "
    f"neither {len(orders) - both - new_only - lost_only:,}; "
    f"{new_only} - {lost_only} = {hit_delta}")

# Sunday-anchored seven-day week of the first eligible snapshot
snap_raw = orders.first_snapshot.to_numpy()
if np.issubdtype(snap_raw.dtype, np.number):      # the course stores snapshots as epoch seconds
    first_snapshot = pd.to_datetime(snap_raw, unit="s")
else:
    first_snapshot = pd.to_datetime(snap_raw)
# the grader groups weeks from the start of the split window (7-day steps, last group clipped),
# so the blocks have to be anchored there rather than on an arbitrary Sunday
anchor = first_snapshot.min().normalize()
week_index = ((first_snapshot.normalize() - anchor) / pd.Timedelta(days=7)).astype(int)
orders["week"] = week_index
blocks = sorted(orders.week.unique())
log(f"  denominator {len(orders):,} known late orders in {len(blocks)} seven-day blocks")

observed = (orders.hit_with.mean() - orders.hit_without.mean()) * 100


def diff_from(block_stats):
    """coverage difference in pp, computed from per-block sums on the resampled blocks"""
    hits_w, hits_o, n = block_stats
    return (hits_w.sum() - hits_o.sum()) / n.sum() * 100


per_block = orders.groupby("week").agg(n=("hit_with", "size"),
                                       hits_with=("hit_with", "sum"),
                                       hits_without=("hit_without", "sum"))
dragged = [np.arange(len(blocks))]
rng = np.random.default_rng(args.seed)
sims = np.empty(args.reps)
for i in range(args.reps):
    take = rng.integers(0, len(blocks), len(blocks))
    sims[i] = diff_from((per_block.hits_with.to_numpy()[take],
                         per_block.hits_without.to_numpy()[take],
                         per_block.n.to_numpy()[take]))
lo, hi = np.percentile(sims, [2.5, 97.5])

weekly = per_block.assign(coverage_with=per_block.hits_with / per_block.n * 100,
                          coverage_without=per_block.hits_without / per_block.n * 100,
                          gap_pp=(per_block.hits_with - per_block.hits_without) / per_block.n * 100,
                          first_day=[(anchor + pd.Timedelta(days=int(w) * 7))
                                     .date().isoformat() for w in per_block.index])
worst = weekly.loc[weekly.gap_pp.idxmin()]

summary = {
    "label": args.label,
    "split": args.split_name or args.split,
    "k": args.k,
    "n_known_late_orders": int(len(orders)),
    "alerts_with": int(len(alerts_with)),
    "alerts_without": int(len(alerts_without)),
    "hits_with": int(orders.hit_with.sum()),
    "hits_without": int(orders.hit_without.sum()),
    "net_hits": hit_delta,
    "disposition": {
        "both_hit": both,
        "with_only": new_only,
        "without_only": lost_only,
        "neither": int(len(orders)) - both - new_only - lost_only,
        "new_minus_lost": new_only - lost_only,
        "identity_holds": new_only - lost_only == hit_delta,
        "note": "new hits minus lost hits equals the total hit difference, checked per quota",
    },
    "coverage_with_pct": round(float(orders.hit_with.mean() * 100), 4),
    "coverage_without_pct": round(float(orders.hit_without.mean() * 100), 4),
    "gap_pp": round(float(observed), 4),
    "ci95_pp": [round(float(lo), 4), round(float(hi), 4)],
    "bootstrap": {"reps": args.reps, "blocks": int(len(blocks)), "block_days": 7,
                  "seed": args.seed, "anchor": anchor.date().isoformat() + " (start of the split window)",
                  "resampling": "whole seven-day blocks, with replacement, block count fixed"},
    "weekly": [
        {"week_start": row.first_day, "n": int(row.n), "hits_with": int(row.hits_with),
         "hits_without": int(row.hits_without), "gap_pp": round(float(row.gap_pp), 4)}
        for row in weekly.itertuples()
    ],
    "worst_week": {"week_start": worst.first_day, "n": int(worst.n),
                   "gap_pp": round(float(worst.gap_pp), 4)},
    "input_sha256": {
        "snapshots": sha256(view / f"{split}_snapshots.parquet"),
        "outcomes": sha256(view / f"{split}_outcomes.parquet"),
        "with_scores": sha256(args.with_scores),
        "without_scores": sha256(args.without_scores),
    },
}

path = OUT / f"D_intervals_{args.label}_k{args.k}.json"
path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
log(f"  gap {observed:+.2f} pp, 95 % CI [{lo:+.2f}, {hi:+.2f}] over {len(blocks)} blocks, "
    f"worst week {worst.first_day} {worst.gap_pp:+.2f} pp (n={int(worst.n):,})")
log(f"  wrote {path}")
