# -*- coding: utf-8 -*-
"""
The edges of the conclusion: weekly direction, outage rounds, boundary orders, two cases.

Four checks, all on the paired comparison (Improved with `courier_open_orders` minus
Improved without, K=10):

1. weekly gaps, per week, on every window and on Test, with the worst week named
2. orders whose first eligible row had the load column blanked (an outage at first look),
   against the rest
3. a full replay after removing, on both sides, the carry-in cohort and every order whose
   outcome is unknown at the cutoff
4. one order the workload column rescues, and one it crowds out, each traced to its
   deadline and its rank inside the quota

Usage:
    python run_boundary_checks.py --view-dir <validation view> --with-scores <parquet> \
        --without-scores <parquet> --test-dir <DS4023_test_A> --out <dir> --label <name> \
        --pkg <member_d> --weekly "<label>|<with metrics json>|<without metrics json>" ...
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

ap = argparse.ArgumentParser()
ap.add_argument("--view-dir", required=True)
ap.add_argument("--with-scores", required=True)
ap.add_argument("--without-scores", required=True)
ap.add_argument("--test-dir", required=True)
ap.add_argument("--out", required=True)
ap.add_argument("--label", required=True)
ap.add_argument("--pkg", default="")
ap.add_argument("--split", default="validation", choices=["validation", "test"])
ap.add_argument("--weekly", nargs="*", default=[], help="label|with_json|without_json")
args = ap.parse_args()

OUT = Path(args.out)
OUT.mkdir(parents=True, exist_ok=True)
BND = Path(args.pkg) / "boundaries" if args.pkg else OUT
BND.mkdir(parents=True, exist_ok=True)

code_dir = str(Path(args.test_dir) / "code")
sys.path.insert(0, code_dir)
_spec = importlib.util.spec_from_file_location("pilot", str(Path(code_dir) / "pickup_pilot.py"))
pilot = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pilot)
_spec2 = importlib.util.spec_from_file_location("abm", str(Path(code_dir) / "pickup_benchmark.py"))
abm = importlib.util.module_from_spec(_spec2)
_spec2.loader.exec_module(abm)

_window = Path(args.view_dir) / "window_manifest.json"
if _window.is_file() and args.split == "validation":
    _m = json.loads(_window.read_text(encoding="utf-8"))
    abm.VALIDATION_START = pd.Timestamp(_m["validation_period"]["start_inclusive"])
    abm.VALIDATION_END = pd.Timestamp(_m["validation_period"]["end_exclusive"])


def log(*a):
    print(*a, flush=True)


# ---------------------------------------------------------------- 1. weekly direction
weekly = {}
for spec in args.weekly:
    label, with_json, without_json = spec.split("|")
    w = json.loads(Path(with_json).read_text(encoding="utf-8"))["results"]["10"]
    o = json.loads(Path(without_json).read_text(encoding="utf-8"))["results"]["10"]
    rows = []
    for a, b in zip(w["weekly"], o["weekly"]):
        assert a["start_inclusive"] == b["start_inclusive"]
        denom = int(a["known_late_first_eligible_this_week"])
        assert denom == int(b["known_late_first_eligible_this_week"]), "denominators differ across models"
        hits_w = int(a["identified_late_from_these_orders"])
        hits_o = int(b["identified_late_from_these_orders"])
        rows.append(dict(
            week_start=a["start_inclusive"], week_end=a["end_exclusive"],
            denominator=denom, with_hits=hits_w, without_hits=hits_o, net=hits_w - hits_o,
            with_coverage_pct=round(a["known_late_coverage_by_first_eligible_week"] * 100, 4),
            without_coverage_pct=round(b["known_late_coverage_by_first_eligible_week"] * 100, 4),
            gap_pp=round((a["known_late_coverage_by_first_eligible_week"]
                          - b["known_late_coverage_by_first_eligible_week"]) * 100, 4),
        ))
    worst = min(rows, key=lambda r: r["gap_pp"])
    best = max(rows, key=lambda r: r["gap_pp"])
    weekly[label] = dict(weeks=rows, worst_week=worst, best_week=best,
                         positive_weeks=int(sum(r["gap_pp"] > 0 for r in rows)), total_weeks=len(rows),
                         note="weekly cells follow the first eligible day of the order, so they do not add up "
                              "to the whole-period count")
    log(f"[weekly] {label}: {sum(r['gap_pp'] > 0 for r in rows)}/{len(rows)} weeks positive, "
        f"worst {worst['week_start']} {worst['gap_pp']:+.2f} pp (net {worst['net']:+d}), "
        f"best {best['week_start']} {best['gap_pp']:+.2f} pp")

# ---------------------------------------------------------------- the paired view
candidates = pd.read_parquet(Path(args.view_dir) / f"{args.split}_snapshots.parquet",
                             columns=KEYS + ["remaining", "courier_open_orders"])
labels = pd.read_parquet(Path(args.view_dir) / f"{args.split}_outcomes.parquet")
candidates = candidates.sort_values(KEYS, kind="mergesort").reset_index(drop=True)
ctx = abm.score_context(candidates, labels)
ctx = ctx.merge(candidates[KEYS + ["courier_open_orders"]], on=KEYS, how="left", validate="one_to_one")

with_score = pd.read_parquet(args.with_scores)
without_score = pd.read_parquet(args.without_scores)
merged = candidates[KEYS].merge(with_score, on=KEYS, how="left", validate="one_to_one") \
                        .merge(without_score, on=KEYS, how="left", suffixes=("_with", "_without"),
                               validate="one_to_one")
assert np.isfinite(merged.score_with).all() and np.isfinite(merged.score_without).all()
assert (merged.order_id.to_numpy() == ctx.order_id.to_numpy()).all()
ctx["score_with"] = merged.score_with.to_numpy()
ctx["score_without"] = merged.score_without.to_numpy()

alerts_with, _ = pilot.select_alerts(ctx, ctx.score_with.to_numpy(), 10)
alerts_without, _ = pilot.select_alerts(ctx, ctx.score_without.to_numpy(), 10)
hits_w, hits_o = int(alerts_with.late.sum()), int(alerts_without.late.sum())
late_orders = ctx.loc[ctx.late].drop_duplicates("order_id").order_id
log(f"[paired] {args.label}: hits {hits_w:,} / {hits_o:,}, net {hits_w - hits_o:+d}, "
    f"denominator {len(late_orders):,}")

first_rows = ctx.groupby("order_id", sort=False).snapshot.idxmin()
first = ctx.loc[first_rows.to_numpy(), ["order_id", "snapshot", "region_id", "remaining",
                                        "courier_open_orders"]].copy()
first["blank_load"] = first.courier_open_orders.isna()
hit_with = set(alerts_with.loc[alerts_with.late, "order_id"])
hit_without = set(alerts_without.loc[alerts_without.late, "order_id"])
first["hit_with"] = first.order_id.isin(hit_with)
first["hit_without"] = first.order_id.isin(hit_without)

# ---------------------------------------------------------------- 2. outage at first look
late_first = first.loc[first.order_id.isin(set(late_orders))].copy()
assert len(late_first) == len(late_orders), "every known late order needs one first-eligible row"
outage = {}
for name, subset in (("first_look_blanked", late_first.loc[late_first.blank_load]),
                     ("rest", late_first.loc[~late_first.blank_load])):
    n = len(subset)
    w, o = int(subset.hit_with.sum()), int(subset.hit_without.sum())
    outage[name] = dict(denominator=n, with_hits=w, without_hits=o, net=w - o,
                        with_coverage_pct=round(w / n * 100, 4) if n else None,
                        without_coverage_pct=round(o / n * 100, 4) if n else None,
                        gap_pp=round((w - o) / n * 100, 4) if n else None)
    log(f"[outage] {name:<20} n {n:>6} with {w:>5} without {o:>5} net {w - o:>+5} "
        f"gap {outage[name]['gap_pp']:+.2f} pp")

# ---------------------------------------------------------------- 3. boundary orders removed
start_ts = int(first.snapshot.min())
carry_in = set(late_first.loc[late_first.snapshot.eq(start_ts), "order_id"])
unknown = set(labels.loc[~labels.label_known.fillna(False), "order_id"]) & set(ctx.order_id)
drop = carry_in | unknown
keep = ctx.loc[~ctx.order_id.isin(drop)].reset_index(drop=True)
keep = keep.sort_values(["snapshot", "region_id", "score_with", "order_id"],
                        ascending=[True, True, False, True]).reset_index(drop=True)
alerts_keep_w, _ = pilot.select_alerts(keep, keep.score_with.to_numpy(), 10)
alerts_keep_o, _ = pilot.select_alerts(keep, keep.score_without.to_numpy(), 10)
keep_late_orders = keep.loc[keep.late].drop_duplicates("order_id").order_id
kw, ko = int(alerts_keep_w.late.sum()), int(alerts_keep_o.late.sum())
boundary = dict(
    removed=dict(carry_in_orders=len(carry_in), unknown_outcome_orders=len(unknown),
                 overlap=len(carry_in & unknown), removed_total=len(drop)),
    original=dict(denominator=int(len(late_orders)), with_hits=hits_w, without_hits=hits_o,
                  net=hits_w - hits_o,
                  gap_pp=round((hits_w - hits_o) / len(late_orders) * 100, 4)),
    replay_after_removal=dict(denominator=int(len(keep_late_orders)), with_hits=kw, without_hits=ko,
                              net=kw - ko,
                              gap_pp=round((kw - ko) / len(keep_late_orders) * 100, 4),
                              alerts_with=int(len(alerts_keep_w)), alerts_without=int(len(alerts_keep_o)),
                              note="both sides replay from scratch on the reduced pool; the quota is not "
                                   "re-optimised, so a few rounds change hands"),
)
assert (len(keep_late_orders) > 0)
log(f"[boundary] removed {len(drop):,} orders ({len(carry_in):,} carry-in, {len(unknown):,} unknown), "
    f"replay: n {len(keep_late_orders):,}, hits {kw:,}/{ko:,}, net {kw - ko:+d}, "
    f"gap {boundary['replay_after_removal']['gap_pp']:+.2f} pp against {boundary['original']['gap_pp']:+.2f} pp")

# ---------------------------------------------------------------- 4. one rescue, one crowd-out
rescue_pool = sorted(hit_with - hit_without)
crowd_pool = sorted(hit_without - hit_with)


def rank_in_round(order_id, snapshot, region_id, score_col):
    grp = ctx.loc[(ctx.snapshot == snapshot) & (ctx.region_id == region_id), ["order_id", score_col]]
    grp = grp.sort_values([score_col, "order_id"], ascending=[False, True]).reset_index(drop=True)
    rank = grp.index[grp.order_id == order_id]
    return (int(rank[0]) + 1, int(len(grp))) if len(rank) else (None, int(len(grp)))


def trace(order_id):
    row = first.loc[first.order_id == order_id].iloc[0]
    aw = alerts_with.loc[alerts_with.order_id == order_id]
    ao = alerts_without.loc[alerts_without.order_id == order_id]
    rw, size = rank_in_round(order_id, row.snapshot, row.region_id, "score_with")
    ro, _ = rank_in_round(order_id, row.snapshot, row.region_id, "score_without")
    rw_alert, size_w = rank_in_round(order_id, int(aw.snapshot.iloc[0]), row.region_id, "score_with") if not aw.empty else (None, None)
    ro_alert, size_o = rank_in_round(order_id, int(ao.snapshot.iloc[0]), row.region_id, "score_without") if not ao.empty else (None, None)
    return dict(
        order_id=int(order_id), region_id=int(row.region_id),
        first_eligible_snapshot=pd.Timestamp(row.snapshot, unit="s").strftime("%Y-%m-%d %H:%M:%S"),
        deadline=pd.Timestamp(int(row.snapshot) + int(row.remaining * 60), unit="s").strftime("%Y-%m-%d %H:%M:%S"),
        minutes_to_deadline_at_first_look=round(float(row.remaining), 2),
        load_at_first_look=None if pd.isna(row.courier_open_orders) else int(row.courier_open_orders),
        candidates_in_round=size,
        rank_by_with_score=rw, rank_by_without_score=ro,
        rank_by_with_at_alert=rw_alert, candidates_in_with_alert_round=size_w,
        rank_by_without_at_alert=ro_alert, candidates_in_without_alert_round=size_o,
        with_alerted=not aw.empty, without_alerted=not ao.empty,
        with_alert_round=pd.Timestamp(int(aw.snapshot.iloc[0]), unit="s").strftime("%Y-%m-%d %H:%M:%S") if not aw.empty else None,
        without_alert_round=pd.Timestamp(int(ao.snapshot.iloc[0]), unit="s").strftime("%Y-%m-%d %H:%M:%S") if not ao.empty else None,
        with_lead_minutes=round(float(aw.remaining.iloc[0]), 2) if not aw.empty else None,
        without_lead_minutes=round(float(ao.remaining.iloc[0]), 2) if not ao.empty else None,
        late=bool(ctx.loc[ctx.order_id == order_id, "late"].iloc[0]),
    )


cases = {}
if rescue_pool:
    cases["rescued_by_the_column"] = trace(rescue_pool[0])
    log(f"[case] rescued {cases['rescued_by_the_column']}")
if crowd_pool:
    cases["crowded_out_by_the_column"] = trace(crowd_pool[0])
    log(f"[case] crowded out {cases['crowded_out_by_the_column']}")

payload = dict(
    label=args.label, split=args.split, protocol="lade-p-sh-pickup-alert-v1", budget=10,
    comparison="Improved with courier_open_orders minus Improved without, paired on the same view",
    alerts=dict(with_alerts=int(len(alerts_with)), without_alerts=int(len(alerts_without))),
    hits=dict(with_hits=hits_w, without_hits=hits_o, net=hits_w - hits_o,
              denominator=int(len(late_orders)),
              gap_pp=round((hits_w - hits_o) / len(late_orders) * 100, 4)),
    weekly=weekly, outage_at_first_look=outage, boundary_orders=boundary, cases=cases,
)
(BND / f"D_boundary_checks_{args.label}.json").write_text(
    json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
log(f"  written to {BND / f'D_boundary_checks_{args.label}.json'}")
log("done")
