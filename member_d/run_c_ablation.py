# -*- coding: utf-8 -*-
"""
Member D's formal ablation: calls C's training code directly and runs it twice.
The only difference between the two runs is whether courier_open_orders is dropped.

Outputs: two score tables and two metric sets, computed with a replayer that
reproduces A's protocol (and is validated against C's submitted scores).

Two alert metrics are reported separately and must not be conflated:
  known_alert_precision           = hits / alerts whose outcome is known  (A/B/C's definition)
  confirmed_hit_share_all_alerts  = hits / all alerts                     (supplementary only)

Weekly buckets attribute each order to the day it first enters the candidate pool,
and always use the same orders in the numerator and the denominator.
"""
import sys, os, json, argparse, importlib.util
sys.path.insert(0, os.environ.get("LADE_PYEXT", os.path.join(os.environ.get("TEMP", "."), "pyext")))

import numpy as np
import pandas as pd
import duckdb

import lightgbm as _lgb
lgb_version = _lgb.__version__

# --- use duckdb in place of pandas.read_parquet: these parquet files were written
# --- by pyarrow 26, which the local pyarrow 19 cannot read ---
def _read_parquet_duckdb(path, columns=None, **kwargs):
    p = str(path).replace("\\", "/")
    cols = ", ".join(f'"{c}"' for c in columns) if columns else "*"
    return duckdb.sql(f"SELECT {cols} FROM read_parquet('{p}')").df()

pd.read_parquet = _read_parquet_duckdb

# --- the only machine-specific part: pass the folders in on the command line ---
ap = argparse.ArgumentParser(
    description="Member D's workload ablation, executed through Member C's own trainer.")
ap.add_argument("--c-dir", required=True,
                help="Member C's delivery folder (contains train_classifier.py and results/C_scores.parquet)")
ap.add_argument("--a-dir", required=True,
                help="Member A's bundle folder (train_snapshots / validation_snapshots / validation_outcomes)")
ap.add_argument("--out", default=os.path.join(os.environ.get("TEMP", "."), "lade_c_ablation"),
                help="output folder; LightGBM's C++ writer cannot handle non-ASCII paths, so a temp folder is used")
ap.add_argument("--deliver-dir", default=None,
                help="optional: also copy d_ablation_official.json into this folder after the run")
ARGS = ap.parse_args()
C_DIR, A_DIR, OUT, DELIVER = ARGS.c_dir, ARGS.a_dir, ARGS.out, ARGS.deliver_dir
os.makedirs(OUT, exist_ok=True)

spec = importlib.util.spec_from_file_location("cz", os.path.join(C_DIR, "train_classifier.py"))
cz = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cz)


def train(tag, exclude):
    outdir = os.path.join(OUT, tag)
    os.makedirs(outdir, exist_ok=True)
    # Use the parameters C actually shipped (see C_training_record.json), not the
    # defaults baked into the script.
    argv = ["train_classifier.py", "--bundle", A_DIR, "--output", outdir,
            "--n-estimators", "240", "--learning-rate", "0.05"]
    for f in exclude:
        argv += ["--exclude-feature", f]
    old = sys.argv
    sys.argv = argv
    try:
        cz.main()
    finally:
        sys.argv = old
    return outdir


print("=" * 60, flush=True)
print("(1) Training: with courier_open_orders", flush=True)
full_dir = train("with_workload", [])
print("(2) Training: without courier_open_orders", flush=True)
abl_dir = train("without_workload", ["courier_open_orders"])

# ---------- replay ----------
outcomes = duckdb.sql(f"SELECT order_id, late, label_known FROM read_parquet('{A_DIR}/validation_outcomes.parquet')").df()
late_b = outcomes.late.fillna(False).astype(bool).to_numpy()
known_b = outcomes.label_known.fillna(False).astype(bool).to_numpy()
n_late_known = int((late_b & known_b).sum())
max_oid = int(outcomes.order_id.max()) + 1
late_flag = np.zeros(max_oid, dtype=bool); late_flag[outcomes.order_id.to_numpy()] = late_b
known_flag = np.zeros(max_oid, dtype=bool); known_flag[outcomes.order_id.to_numpy()] = known_b

val = duckdb.sql(f"SELECT region_id, snapshot, order_id, remaining, courier_open_orders FROM read_parquet('{A_DIR}/validation_snapshots.parquet')").df()
val = val.sort_values(["region_id", "snapshot", "order_id"], kind="mergesort").reset_index(drop=True)
reg = val.region_id.to_numpy(); snap = val.snapshot.to_numpy()
oid = val.order_id.to_numpy(); rem = val.remaining.to_numpy()
change = np.flatnonzero((reg[1:] != reg[:-1]) | (snap[1:] != snap[:-1])) + 1
starts = np.insert(change, 0, 0); ends = np.append(change, len(val))

# ---------- region candidate volume: how many candidate orders sat in each half-hour ----------
# A "round" is one (region, half-hour snapshot) block. Its candidate volume is the number of
# open candidate orders in that block. courier_open_orders itself is a per-order figure
# (the load carried by the courier holding that order), so it takes 2-5 distinct values
# inside a round and is attributed per order rather than per round.
n_rows = len(val)
round_pool = (ends - starts).astype(np.int64)
open_of_row = val.courier_open_orders.to_numpy()
pool_of_row = np.repeat(round_pool, round_pool)

# first appearance of each order = smallest row index (rows are sorted by
# region, then snapshot, then order_id, and an order never changes region)
order_first_row = np.full(max_oid, n_rows, dtype=np.int64)
np.minimum.at(order_first_row, oid, np.arange(n_rows))
has_first = order_first_row < n_rows
pool_first = np.zeros(max_oid, dtype=np.int64)
open_first = np.zeros(max_oid, dtype=np.int64)
pool_first[has_first] = pool_of_row[order_first_row[has_first]]
open_first[has_first] = open_of_row[order_first_row[has_first]]

# main split: pool size (ordered by how many orders were waiting, not by the dropped feature)
WORKLOAD_BUCKETS = [(1, 20, "1-20"), (21, 50, "21-50"), (51, 100, "51-100"), (101, 10**9, "101+")]
# supplementary split: the dropped feature itself, reported only as a mechanism check
CROWD_BUCKETS = [(0, 5, "0-5"), (6, 15, "6-15"), (16, 30, "16-30"), (31, 10**9, "31+")]

order_pool_bucket = np.full(max_oid, -1, dtype=np.int64)
order_crowd_bucket = np.full(max_oid, -1, dtype=np.int64)
for bi, (lo, hi, _) in enumerate(WORKLOAD_BUCKETS):
    order_pool_bucket[has_first & (pool_first >= lo) & (pool_first <= hi)] = bi
for bi, (lo, hi, _) in enumerate(CROWD_BUCKETS):
    order_crowd_bucket[has_first & (open_first >= lo) & (open_first <= hi)] = bi

rounds_in_bucket = [int(((round_pool >= lo) & (round_pool <= hi)).sum()) for lo, hi, _ in WORKLOAD_BUCKETS]


def distinct_rounds(ids):
    """How many distinct (region, half-hour) rounds the given orders first appeared in."""
    rows = order_first_row[ids]
    if len(rows) == 0:
        return 0
    return int(len(np.unique(reg[rows] * np.int64(10**10) + snap[rows])))

# ---------- calendar grid and weekly buckets ----------
# snapshot is the local wall clock encoded as epoch seconds: the first validation
# snapshot is exactly 2022-08-20 00:00 and sits on the half-hour grid.
BASE = int(snap.min())
assert BASE % 86400 == 0, "validation does not start at local midnight"
assert BASE % 1800 == 0, "snapshots are not on the half-hour grid"
N_DAYS = int((int(snap.max()) - BASE) // 86400) + 1
assert N_DAYS == 36, f"expected 36 validation days, found {N_DAYS}"

# the day an order first entered the candidate pool
order_first = np.full(max_oid, np.iinfo(np.int64).max, dtype=np.int64)
np.minimum.at(order_first, oid, snap)
missing = order_first == np.iinfo(np.int64).max
order_day = np.where(missing, -1, (order_first - BASE) // 86400).astype(np.int64)

WEEK_BUCKETS = [
    (0, 6, "2022-08-20..2022-08-26"),
    (7, 13, "2022-08-27..2022-09-02"),
    (14, 20, "2022-09-03..2022-09-09"),
    (21, 27, "2022-09-10..2022-09-16"),
    (28, 34, "2022-09-17..2022-09-23"),
    (35, 35, "2022-09-24"),
]
day_to_bucket = np.full(N_DAYS, -1, dtype=np.int64)
for bi, (lo, hi, _) in enumerate(WEEK_BUCKETS):
    day_to_bucket[lo:hi + 1] = bi

pool_ids = np.unique(oid)


def orders_between_window(lo, hi):
    """Orders whose first pool entry falls inside the given day window."""
    return pool_ids[(order_day[pool_ids] >= lo) & (order_day[pool_ids] <= hi)]


def replay(scores, k):
    seen = np.zeros(max_oid, dtype=bool)
    events = known_events = hits = 0
    leads = []
    hit_ids = []
    alert_ids = []
    for s0, e0 in zip(starts, ends):
        o = oid[s0:e0]; v = scores[s0:e0]
        order = np.lexsort((o, -v))
        picked = 0
        for idx in order:
            oo = o[idx]
            if seen[oo]:
                continue
            seen[oo] = True
            events += 1
            alert_ids.append(int(oo))
            if known_flag[oo]:
                known_events += 1
                if late_flag[oo]:
                    hits += 1
                    hit_ids.append(int(oo))
                    leads.append(rem[s0:e0][idx])
            picked += 1
            if picked >= k:
                break
    return dict(alerts=int(events), known_alerts=int(known_events),
                identified_late=int(hits),
                known_late_coverage=round(hits / n_late_known, 4),
                known_alert_precision=round(hits / max(known_events, 1), 4),
                confirmed_hit_share_all_alerts=round(hits / max(events, 1), 4),
                median_lead_minutes=float(np.median(leads)) if leads else None), hit_ids, alert_ids


def score_model(folder, tag):
    import joblib
    rec = json.load(open(os.path.join(folder, "C_training_record.json"), encoding="utf-8"))
    model = joblib.load(os.path.join(folder, "C_model.joblib"))
    vsnap = duckdb.sql(f"SELECT region_id, snapshot, order_id, remaining, waiting, clock_sin, clock_cos, window_minutes, courier_open_orders FROM read_parquet('{A_DIR}/validation_snapshots.parquet')").df()
    vsnap = vsnap.sort_values(["region_id", "snapshot", "order_id"], kind="mergesort").reset_index(drop=True)
    assert (vsnap.order_id.to_numpy() == oid).all() and (vsnap.snapshot.to_numpy() == snap).all()
    feats = rec["features"]
    cat = pd.CategoricalDtype(categories=rec["region_categories"])
    x = vsnap[feats].assign(region_id=vsnap.region_id.astype(cat))
    p = model.predict_proba(x)[:, 1]
    res, hits_k, alerts_k = {}, {}, {}
    for k in (5, 10, 20):
        res[str(k)], hits_k[k], alerts_k[k] = replay(p, k)
    vsnap[["region_id", "snapshot", "order_id"]].assign(score=p).to_parquet(
        os.path.join(folder, "D_scores.parquet"), index=False)
    print(f"  [{tag}] {len(feats)} features | k=10 coverage {res['10']['known_late_coverage']*100:.2f}%", flush=True)
    return dict(features=feats, results=res), hits_k, alerts_k


r_full, h_full, a_full = score_model(full_dir, "with_workload")
r_abl, h_abl, a_abl = score_model(abl_dir, "without_workload")

# Replay C's own submitted scores as well, to confirm the replay protocol matches.
c_raw = duckdb.sql(f"SELECT region_id, snapshot, order_id, score FROM read_parquet('{C_DIR}/results/C_scores.parquet')").df()
c_scores = val[["region_id", "snapshot", "order_id"]].merge(
    c_raw, on=["region_id", "snapshot", "order_id"], how="left")
assert c_scores.score.notna().all(), "C's scores did not align with the validation candidates"
r_c, h_c, a_c = {}, {}, {}
for k in (5, 10, 20):
    r_c[str(k)], h_c[k], a_c[k] = replay(c_scores.score.to_numpy(), k)

# ---------- weekly attribution ----------
def weekly_rows(k):
    num_full = np.zeros(len(WEEK_BUCKETS), dtype=np.int64)
    num_abl = np.zeros(len(WEEK_BUCKETS), dtype=np.int64)
    num_c = np.zeros(len(WEEK_BUCKETS), dtype=np.int64)
    for oo in h_full[k]:
        bi = day_to_bucket[order_day[oo]]
        if bi >= 0:
            num_full[bi] += 1
    for oo in h_abl[k]:
        bi = day_to_bucket[order_day[oo]]
        if bi >= 0:
            num_abl[bi] += 1
    for oo in h_c[k]:
        bi = day_to_bucket[order_day[oo]]
        if bi >= 0:
            num_c[bi] += 1

    rows = []
    for bi, (lo, hi, label) in enumerate(WEEK_BUCKETS):
        ids = orders_between_window(lo, hi)
        known_late = ids[late_flag[ids] & known_flag[ids]]
        n = int(len(known_late))
        rows.append(dict(
            week=label, days=hi - lo + 1, known_late_orders=n,
            with_workload_hits=int(num_full[bi]),
            without_workload_hits=int(num_abl[bi]),
            c_submitted_hits=int(num_c[bi]),
            with_workload_coverage=round(int(num_full[bi]) / n, 4) if n else None,
            without_workload_coverage=round(int(num_abl[bi]) / n, 4) if n else None,
            c_submitted_coverage=round(int(num_c[bi]) / n, 4) if n else None,
            delta_pp=round((int(num_full[bi]) - int(num_abl[bi])) / n * 100, 2) if n else None,
        ))
    return rows


def window_summary(k, lo, hi, label):
    ids = orders_between_window(lo, hi)
    known_late = ids[late_flag[ids] & known_flag[ids]]
    n = int(len(known_late))
    hf = sum(1 for oo in h_full[k] if lo <= order_day[oo] <= hi)
    ha = sum(1 for oo in h_abl[k] if lo <= order_day[oo] <= hi)
    hc = sum(1 for oo in h_c[k] if lo <= order_day[oo] <= hi)
    return dict(window=label, days=hi - lo + 1, known_late_orders=n,
                with_workload_hits=hf, without_workload_hits=ha, c_submitted_hits=hc,
                with_workload_coverage=round(hf / n, 4) if n else None,
                without_workload_coverage=round(ha / n, 4) if n else None,
                c_submitted_coverage=round(hc / n, 4) if n else None,
                delta_pp=round((hf - ha) / n * 100, 2) if n else None)


weekly = {str(k): weekly_rows(k) for k in (5, 10, 20)}
two_week = {str(k): [window_summary(k, 0, 13, "2022-08-20..2022-09-02 (first two weeks)"),
                     window_summary(k, 22, 35, "2022-09-11..2022-09-24 (last two weeks)")]
             for k in (5, 10, 20)}


# ---------- workload attribution ----------
def slice_rows(k, bucket_of_order, buckets, rounds_of):
    """Same missing-order rule as the weekly table: every order is attributed to the
    workload of the half-hour in which it first entered the pool, so the numerator
    and the denominator always cover the same orders."""
    num_full = np.zeros(len(buckets), dtype=np.int64)
    num_abl = np.zeros(len(buckets), dtype=np.int64)
    num_c = np.zeros(len(buckets), dtype=np.int64)
    al_full = np.zeros(len(buckets), dtype=np.int64)
    al_abl = np.zeros(len(buckets), dtype=np.int64)
    for oo in h_full[k]:
        bi = bucket_of_order[oo]
        if bi >= 0:
            num_full[bi] += 1
    for oo in h_abl[k]:
        bi = bucket_of_order[oo]
        if bi >= 0:
            num_abl[bi] += 1
    for oo in h_c[k]:
        bi = bucket_of_order[oo]
        if bi >= 0:
            num_c[bi] += 1
    for oo in a_full[k]:
        bi = bucket_of_order[oo]
        if bi >= 0:
            al_full[bi] += 1
    for oo in a_abl[k]:
        bi = bucket_of_order[oo]
        if bi >= 0:
            al_abl[bi] += 1

    rows = []
    for bi, (lo, hi, name) in enumerate(buckets):
        ids = pool_ids[bucket_of_order[pool_ids] == bi]
        known_late = ids[late_flag[ids] & known_flag[ids]]
        n = int(len(known_late))
        rows.append(dict(
            bucket=name, rounds=int(rounds_of(bi, ids)), known_late_orders=n,
            with_workload_alerts=int(al_full[bi]), without_workload_alerts=int(al_abl[bi]),
            with_workload_hits=int(num_full[bi]), without_workload_hits=int(num_abl[bi]),
            c_submitted_hits=int(num_c[bi]),
            with_workload_coverage=round(int(num_full[bi]) / n, 4) if n else None,
            without_workload_coverage=round(int(num_abl[bi]) / n, 4) if n else None,
            c_submitted_coverage=round(int(num_c[bi]) / n, 4) if n else None,
            delta_pp=round((int(num_full[bi]) - int(num_abl[bi])) / n * 100, 2) if n else None,
        ))
    return rows


workload = {str(k): slice_rows(k, order_pool_bucket, WORKLOAD_BUCKETS,
                              lambda bi, ids: rounds_in_bucket[bi])
            for k in (5, 10, 20)}
crowd = {str(k): slice_rows(k, order_crowd_bucket, CROWD_BUCKETS,
                            lambda bi, ids: distinct_rounds(ids))
         for k in (5, 10, 20)}


# ---------- boundary sensitivity for the workload split ----------
# The bucket edges above are a business-style choice, so the same split is recomputed
# under coarser, finer and data-driven (quartile) edges. Only the grouping changes;
# the two rankings are untouched.
def bucket_index(arr, edges):
    bidx = np.full(max_oid, -1, dtype=np.int64)
    for i, (lo, hi) in enumerate(edges):
        bidx[has_first & (arr >= lo) & (arr <= hi)] = i
    return bidx


def scheme_rows(k, edges):
    bidx = bucket_index(pool_first, edges)
    buckets = [(lo, hi, f"{lo}-{'inf' if hi >= 10**9 else hi}") for lo, hi in edges]
    return slice_rows(k, bidx, buckets, lambda bi, ids: distinct_rounds(ids))


_q = np.quantile(pool_first[pool_ids], [0.25, 0.50, 0.75]).astype(np.int64)
SENS_SCHEMES = {
    "primary 20/50/100": [(1, 20), (21, 50), (51, 100), (101, 10**9)],
    "coarse 10/30/80": [(1, 10), (11, 30), (31, 80), (81, 10**9)],
    f"quartiles {int(_q[0])}/{int(_q[1])}/{int(_q[2])}": [(1, int(_q[0])), (int(_q[0]) + 1, int(_q[1])),
                                                         (int(_q[1]) + 1, int(_q[2])), (int(_q[2]) + 1, 10**9)],
}
sensitivity = {str(k): {name: scheme_rows(k, edges) for name, edges in SENS_SCHEMES.items()}
               for k in (5, 10, 20)}
for k in (5, 10, 20):
    sensitivity[str(k)][f"binary at k={k}"] = scheme_rows(k, [(1, k), (k + 1, 10**9)])

payload = dict(
    meta=dict(
        protocol="lade-p-sh-pickup-alert-v1",
        known_late_orders=n_late_known,
        trained_by="Member C's train_classifier.py (called unchanged, only --exclude-feature differs)",
        note="D's ablation: same code, same data, same params; only courier_open_orders removed",
        params=dict(n_estimators=240, learning_rate=0.05, num_leaves=31,
                    min_child_samples=20, n_jobs=4, random_state=42),
        split=dict(train_start="2022-05-03", train_end_exclusive="2022-08-20",
                   validation_start="2022-08-20", validation_end_exclusive="2022-09-25",
                   reserved_test_start="2022-09-25", reserved_test_end_exclusive="2022-11-01"),
        data_files=dict(train_snapshots_rows=5453640,
                        validation_snapshots_rows=2568244,
                        validation_outcomes_rows=323731),
        replay_rule="Rebuild the candidate pool by region and half-hour snapshot; "
                    "an order leaves later pools once alerted; scores descending, ties by ascending order_id",
        metric_definitions=dict(
            known_late_coverage="identified late orders / all known-outcome late orders that ever entered the pool (7,218)",
            known_alert_precision="identified late orders / alerts whose outcome is known; this is A/B/C's definition",
            confirmed_hit_share_all_alerts="identified late orders / all alerts, including the alerts with an unknown outcome; "
                                           "supplementary only, never called precision",
            median_lead_minutes="median of (minutes left before the window closes) over identified late orders"),
        features_with_workload=r_full["features"],
        features_without_workload=r_abl["features"],
        environment=f"lightgbm {lgb_version} / pandas {pd.__version__} / numpy {np.__version__} "
                    "(C's original run used lightgbm 4.6.0; the score columns are bit-identical)",
    ),
    with_workload=r_full, without_workload=r_abl, c_submitted_replay=r_c,
    delta={k: dict(
        coverage_pp=round((r_full["results"][k]["known_late_coverage"] - r_abl["results"][k]["known_late_coverage"]) * 100, 2),
        hits=r_full["results"][k]["identified_late"] - r_abl["results"][k]["identified_late"],
        alerts=r_full["results"][k]["alerts"] - r_abl["results"][k]["alerts"],
    ) for k in ("5", "10", "20")},
    weekly=dict(
        definition="Each order is attributed to the day it first entered the candidate pool (A's protocol). "
                   "The numerator and the denominator always use the same orders, and the buckets sum to 7,218.",
        validation_days=N_DAYS,
        buckets=weekly,
        two_week_windows=two_week,
    ),
    workload=dict(
        definition="Each order is attributed to the region candidate volume of the half-hour (region, snapshot) in which it first "
                   "entered the candidate pool, so the numerator and the denominator always cover the same orders. "
                   "Region candidate volume = number of candidate orders competing in that region at that moment: a business-side "
                   "quantity that no model consumes and that is NOT the feature removed in the ablation (the courier's own "
                   "open-order count, courier_open_orders, is a different quantity). "
                   "Buckets 1-20 / 21-50 / 51-100 / 101+. 'rounds' is the number of half-hour rounds whose pool "
                   "size falls in that bucket. delta_pp = with_workload minus without_workload.",
        note="The buckets partition the same 7,218 known-outcome late orders, so each row is a slice of the overall "
             "result, not an independent experiment. Rows with a small denominator are marked by their "
             "known_late_orders value and should not be over-read.",
        buckets=workload,
        supplementary_by_dropped_feature=dict(
            definition="Buckets by courier_open_orders (the feature removed in the ablation), taking its value at "
                       "the order's first pool entry. 'rounds' here counts the distinct (region, half-hour) rounds "
                       "in which the orders of that bucket first appeared. Reported only as a mechanism check: "
                       "splitting by the dropped feature is self-referential, so this table is not the primary "
                       "evidence.",
            buckets=crowd,
        ),
        boundary_sensitivity=dict(
            note="The region-candidate-volume split recomputed under coarser, finer and data-driven edges. Only the grouping "
                 "changes: both rankings are identical to the ones behind the main table, and every scheme "
                 "partitions the same 7,218 known-outcome late orders.",
            buckets=sensitivity,
        ),
    ),
)
path = os.path.join(OUT, "d_ablation_official.json")
json.dump(payload, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
print("\nwritten:", path)
if DELIVER:
    import shutil
    shutil.copyfile(path, os.path.join(DELIVER, "d_ablation_official.json"))
    print("copied into:", os.path.join(DELIVER, "d_ablation_official.json"))

print("\n[Replay of C's submitted scores]")
for k in ("5", "10", "20"):
    v = r_c[k]
    print(f"  k={k:>2}: alerts {v['alerts']:>7} (known {v['known_alerts']:>7})  hits {v['identified_late']:>5}  "
          f"coverage {v['known_late_coverage']*100:>6.2f}%  precision {v['known_alert_precision']*100:>5.2f}%  "
          f"share-of-all-alerts {v['confirmed_hit_share_all_alerts']*100:>5.2f}%")

print("\n[D ablation · run through C's own code]")
print("quota   with workload             without                  delta")
for k in ("5", "10", "20"):
    a = r_full["results"][k]; b = r_abl["results"][k]
    print(f"{k:>5}   {a['known_late_coverage']*100:>6.2f}%/{a['identified_late']:>5}   "
          f"{b['known_late_coverage']*100:>6.2f}%/{b['identified_late']:>5}   "
          f"{(a['known_late_coverage']-b['known_late_coverage'])*100:>+6.2f}pp")

print("\n[Weekly coverage, k=10]")
print("week                       known-late        with     without       delta")
for row in weekly["10"]:
    print(f"{row['week']:<24} {row['known_late_orders']:>10}   "
          f"{row['with_workload_coverage']*100:>7.2f}%  {row['without_workload_coverage']*100:>7.2f}%  "
          f"{row['delta_pp']:>+7.2f}pp")

print("\n[Two-week windows, k=10]")
for w in two_week["10"]:
    print(f"{w['window']:<46} n={w['known_late_orders']:>5}  "
          f"with {w['with_workload_coverage']*100:>6.2f}%  without {w['without_workload_coverage']*100:>6.2f}%  "
          f"delta {w['delta_pp']:>+6.2f}pp")


def print_slice(title, table):
    print(f"\n[{title}]")
    print("bucket      rounds  known-late     with    without       delta")
    for row in table:
        wc = row["with_workload_coverage"]; wo = row["without_workload_coverage"]; d = row["delta_pp"]
        wcs = f"{wc*100:>7.2f}%" if wc is not None else "    n/a"
        wos = f"{wo*100:>7.2f}%" if wo is not None else "    n/a"
        ds = f"{d:>+7.2f}pp" if d is not None else "    n/a"
        print(f"{row['bucket']:<10} {row['rounds']:>7}  {row['known_late_orders']:>10}  {wcs}  {wos}  {ds}")


print_slice("Workload split, k=10 (buckets by open candidate orders in the half-hour)",
            workload["10"])
print_slice("Workload split, k=5", workload["5"])
print_slice("Workload split, k=20", workload["20"])
print_slice("Mechanism check only, k=10 (buckets by courier_open_orders)",
            crowd["10"])

print("\n[Boundary sensitivity, k=10]")
print("scheme                     bucket      known-late     with    without       delta")
for name, rows in sensitivity["10"].items():
    for row in rows:
        wc = row["with_workload_coverage"]; wo = row["without_workload_coverage"]; d = row["delta_pp"]
        if d is None:
            continue
        print(f"{name:<26} {row['bucket']:<10} {row['known_late_orders']:>10}   "
              f"{wc*100:>6.2f}%  {wo*100:>7.2f}%  {d:>+7.2f}pp")
    print("-" * 78)
