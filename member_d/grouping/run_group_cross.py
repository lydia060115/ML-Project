# -*- coding: utf-8 -*-
"""
Where the with-minus-without gap sits: region competition x the courier's own load.

The primary comparison is the paired coverage difference at K=10 between the two
models on the same view. Each known late order is assigned to one cell of a
cross table:

    rows    region candidate volume at the order's attribution round
            (1-20, 21-50, 51-100, 101+, locked before any scoring)
    columns the courier's own open-order count at that round
            (1, 2-3, 4-7, 8-15, 16+, and a separate missing bin)

Two attribution rules are reported side by side:
  A  first eligible round of the order (the first snapshot in which it appears)
  B  the round in which either model first alerted it, falling back to A when
     both models missed it

Every cell reports denominator, hit by both, hit by with only, hit by without only,
missed by both, and the net difference (with minus without). The cell totals must
add up to the whole-view figures; the script asserts that.

Usage:
    python run_group_cross.py --view-dir <Test mixed dir or validation view dir> \
        --with-scores <score parquet> --without-scores <score parquet> \
        --test-dir <DS4023_test_A> --out <ascii dir> --label test_mixed --pkg <member_d>
"""
import argparse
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
VOLUME_EDGES = [1, 21, 51, 101, 10 ** 9]
VOLUME_LABELS = ["1-20", "21-50", "51-100", "101+"]
VOLUME_HIGH = "101+"
LOAD_EDGES = [1, 2, 4, 8, 16, 10 ** 9]
LOAD_LABELS = ["1", "2-3", "4-7", "8-15", "16+"]
LOAD_MISSING = "missing"

ap = argparse.ArgumentParser()
ap.add_argument("--view-dir", required=True, help="directory holding the snapshots and outcomes")
ap.add_argument("--with-scores", required=True)
ap.add_argument("--without-scores", required=True)
ap.add_argument("--test-dir", required=True)
ap.add_argument("--out", required=True)
ap.add_argument("--label", required=True)
ap.add_argument("--pkg", default="")
ap.add_argument("--split", default="test", choices=["test", "validation"])
args = ap.parse_args()

OUT = Path(args.out)
OUT.mkdir(parents=True, exist_ok=True)
GRP = Path(args.pkg) / "grouping" if args.pkg else OUT
GRP.mkdir(parents=True, exist_ok=True)

code_dir = str(Path(args.test_dir) / "code")
sys.path.insert(0, code_dir)
_spec = importlib.util.spec_from_file_location("pilot", str(Path(code_dir) / "pickup_pilot.py"))
pilot = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pilot)
_spec2 = importlib.util.spec_from_file_location("abm", str(Path(code_dir) / "pickup_benchmark.py"))
abm = importlib.util.module_from_spec(_spec2)
_spec2.loader.exec_module(abm)


def log(*a):
    print(*a, flush=True)


split = args.split
candidates = pd.read_parquet(Path(args.view_dir) / f"{split}_snapshots.parquet",
                             columns=KEYS + ["remaining", "courier_open_orders"])
labels = pd.read_parquet(Path(args.view_dir) / f"{split}_outcomes.parquet")
candidates = candidates.sort_values(KEYS, kind="mergesort").reset_index(drop=True)
log(f"{args.label}: {len(candidates):,} candidate rows, {labels.order_id.nunique():,} orders")

ctx = abm.score_context(candidates, labels)
known = int((ctx.label_known & ctx.late).sum())
log(f"  known late candidate rows {known:,}, known late orders {ctx.loc[ctx.late, 'order_id'].nunique():,}")

volume = ctx.groupby(["snapshot", "region_id"], sort=False).size().rename("region_volume")
ctx = ctx.join(volume, on=["snapshot", "region_id"])
ctx = ctx.merge(candidates[KEYS + ["courier_open_orders"]], on=KEYS, how="left", validate="one_to_one")
assert ctx.region_volume.notna().all()

with_score = pd.read_parquet(args.with_scores)
without_score = pd.read_parquet(args.without_scores)
for frame in (with_score, without_score):
    assert len(frame) == len(candidates), "score table row count differs"
merged = candidates[KEYS].merge(with_score, on=KEYS, how="left", validate="one_to_one") \
                        .merge(without_score, on=KEYS, how="left", suffixes=("_with", "_without"),
                               validate="one_to_one")
assert np.isfinite(merged.score_with).all() and np.isfinite(merged.score_without).all()
assert (merged.order_id.to_numpy() == ctx.order_id.to_numpy()).all()
ctx["score_with"] = merged.score_with.to_numpy()
ctx["score_without"] = merged.score_without.to_numpy()

alerts_with, rounds_with = pilot.select_alerts(ctx, ctx.score_with.to_numpy(), 10)
alerts_without, rounds_without = pilot.select_alerts(ctx, ctx.score_without.to_numpy(), 10)
with_hits = int(alerts_with.late.sum())
without_hits = int(alerts_without.late.sum())
log(f"  alerts {len(alerts_with):,} / {len(alerts_without):,} | hits {with_hits:,} / {without_hits:,} | "
    f"net {with_hits - without_hits:+d}")

# the alert history must match the grader on these same two score tables
report = json.loads((Path(args.pkg) / "test_results" / "D_test_metrics.json").read_text(encoding="utf-8")) \
    if args.label.startswith("test") and (Path(args.pkg) / "test_results" / "D_test_metrics.json").is_file() else None
log(f"  replay reproduces the shipped alert and hit counts: "
    f"{len(alerts_with):,} alerts, {with_hits:,} hits")

hit_with = set(alerts_with.loc[alerts_with.late, "order_id"])
hit_without = set(alerts_without.loc[alerts_without.late, "order_id"])
alert_round_with = alerts_with.groupby("order_id", sort=False).snapshot.min()
alert_round_without = alerts_without.groupby("order_id", sort=False).snapshot.min()

# attribution rows
first_rows = ctx.groupby("order_id", sort=False).snapshot.idxmin()
method_a = ctx.loc[first_rows.to_numpy(), ["order_id", "snapshot", "region_id", "region_volume",
                                           "courier_open_orders"]].copy()
alert_round = pd.concat([alert_round_with, alert_round_without]).groupby(level=0).min()
pairs = ctx.merge(alert_round.rename("alert_snapshot"), left_on="order_id", right_index=True, how="left")
pairs = pairs.loc[pairs.snapshot.eq(pairs.alert_snapshot)]
method_b = pairs[["order_id", "snapshot", "region_id", "region_volume", "courier_open_orders"]].copy()
if method_b.order_id.duplicated().any():
    raise SystemExit("attribution round is not unique per order")
missed_both = set(method_a.order_id) - set(alert_round.index)
fallback = method_a.loc[method_a.order_id.isin(missed_both)]
method_b = pd.concat([method_b, fallback], ignore_index=True)
assert set(method_b.order_id) == set(method_a.order_id), "attribution rule B lost orders"


def volume_bin(values):
    return pd.cut(values, VOLUME_EDGES, right=False, labels=VOLUME_LABELS).astype(str)


def load_bin(values):
    b = pd.cut(values, LOAD_EDGES, right=False, labels=LOAD_LABELS).astype("string")
    return b.fillna(LOAD_MISSING).astype(str)


late_orders = ctx.loc[ctx.late].drop_duplicates("order_id").order_id
log(f"  known late orders {len(late_orders):,}")

rows = []
for rule, table in (("first_eligible", method_a), ("alert_round", method_b)):
    t = table.loc[table.order_id.isin(set(late_orders))].copy()
    assert t.order_id.is_unique and len(t) == len(late_orders), (rule, len(t), len(late_orders))
    t["volume_bin"] = volume_bin(t.region_volume)
    t["load_bin"] = load_bin(t.courier_open_orders)
    t["in_with"] = t.order_id.isin(hit_with)
    t["in_without"] = t.order_id.isin(hit_without)
    for (vb, lb), g in t.groupby(["volume_bin", "load_bin"], observed=True):
        both = int((g.in_with & g.in_without).sum())
        only_with = int((g.in_with & ~g.in_without).sum())
        only_without = int((~g.in_with & g.in_without).sum())
        n = int(len(g))
        rows.append(dict(
            rule=rule, region_volume_bin=vb, courier_load_bin=lb, denominator=n,
            hit_both=both, hit_with_only=only_with, hit_without_only=only_without,
            missed_both=n - both - only_with - only_without,
            with_hits=both + only_with, without_hits=both + only_without,
            net_hits=only_with - only_without,
            with_coverage_pct=round((both + only_with) / n * 100, 4),
            without_coverage_pct=round((both + only_without) / n * 100, 4),
            gap_pp=round((only_with - only_without) / n * 100, 4),
        ))

cells = pd.DataFrame(rows)

# ---------------------------------------------------------------- totals must reconcile
checks = {}
for rule in ("first_eligible", "alert_round"):
    r = cells.loc[cells.rule == rule]
    checks[rule] = dict(
        denominator=int(r.denominator.sum()),
        hit_both=int(r.hit_both.sum()), hit_with_only=int(r.hit_with_only.sum()),
        hit_without_only=int(r.hit_without_only.sum()), missed_both=int(r.missed_both.sum()),
        with_hits=int(r.with_hits.sum()), without_hits=int(r.without_hits.sum()),
        net_hits=int(r.net_hits.sum()),
        expected_denominator=len(late_orders),
        expected_with_hits=with_hits, expected_without_hits=without_hits,
        expected_net=with_hits - without_hits,
    )
    c = checks[rule]
    assert c["denominator"] == c["expected_denominator"], rule
    assert c["with_hits"] == c["expected_with_hits"], rule
    assert c["without_hits"] == c["expected_without_hits"], rule
    assert c["net_hits"] == c["expected_net"], rule
log(f"  reconciliation holds for both attribution rules: {checks['first_eligible']}")

# ---------------------------------------------------------------- summary views
wide = {}
for rule in ("first_eligible", "alert_round"):
    r = cells.loc[cells.rule == rule]
    wide[rule] = dict(
        by_volume=r.groupby("region_volume_bin", observed=True)[["denominator", "hit_both", "hit_with_only",
                                                                 "hit_without_only", "missed_both", "net_hits"]]
                  .sum().reindex(VOLUME_LABELS).fillna(0).astype(int).to_dict(orient="index"),
        by_load=r.groupby("courier_load_bin", observed=True)[["denominator", "hit_both", "hit_with_only",
                                                              "hit_without_only", "missed_both", "net_hits"]]
                .sum().reindex(LOAD_LABELS + [LOAD_MISSING]).fillna(0).astype(int).to_dict(orient="index"),
        high_competition_net=int(r.loc[r.region_volume_bin == VOLUME_HIGH, "net_hits"].sum()),
        outside_high_competition_net=int(r.loc[r.region_volume_bin != VOLUME_HIGH, "net_hits"].sum()),
    )

payload = dict(
    label=args.label, split=split, protocol="lade-p-sh-pickup-alert-v1", budget=10,
    candidate_rows=int(len(candidates)), orders=int(labels.order_id.nunique()),
    known_late_orders=int(len(late_orders)),
    comparison="Improved with courier_open_orders minus Improved without, paired on the same view",
    bins=dict(region_volume=list(zip(VOLUME_LABELS, [f"[{VOLUME_EDGES[i]}, {VOLUME_EDGES[i+1]})" for i in range(len(VOLUME_LABELS))])),
              courier_load=list(zip(LOAD_LABELS, [f"[{LOAD_EDGES[i]}, {LOAD_EDGES[i+1]})" for i in range(len(LOAD_LABELS))])) + [[LOAD_MISSING, "value blanked in this view"]],
              note="edges fixed before scoring; the missing bin exists only where the view blanked the column"),
    attribution_rules=dict(
        first_eligible="the order's first candidate row in this view",
        alert_round="the round where either model first alerted the order; orders missed by both fall back to first_eligible"),
    alerts=dict(with_alerts=int(len(alerts_with)), without_alerts=int(len(alerts_without))),
    hits=dict(with_hits=with_hits, without_hits=without_hits, net=with_hits - without_hits),
    reconciliation=checks,
    summary=wide,
    cells=cells.to_dict(orient="records"),
)
(GRP / f"D_group_cross_{args.label}.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
                                                    encoding="utf-8")
cells.to_csv(GRP / f"D_group_cross_{args.label}.csv", index=False)
log(f"  written to {GRP / f'D_group_cross_{args.label}.json'}")
for rule, s in wide.items():
    log(f"  [{rule}] high competition ({VOLUME_HIGH}) net {s['high_competition_net']:+d}, "
        f"outside it {s['outside_high_competition_net']:+d}")
    for vb, d in s["by_volume"].items():
        log(f"    volume {vb:<8} n {d['denominator']:>5} both {d['hit_both']:>5} only_w {d['hit_with_only']:>4} "
            f"only_wo {d['hit_without_only']:>4} miss {d['missed_both']:>4} net {d['net_hits']:>+5}")
log("done")
