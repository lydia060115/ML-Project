# -*- coding: utf-8 -*-
"""Supplementary experiment: retrain B's ETA regressor once with
    courier_open_orders dropped. Data, parameters and replay rules are B's and
    the group's; the only difference is one fewer feature column.
    Output: three-quota metrics for both ETA runs, used to test whether this
    feature works on a second model family as well.
"""
import os, sys, json, argparse
sys.path.insert(0, os.environ.get("LADE_PYEXT", os.path.join(os.environ.get("TEMP", "."), "pyext")))
import duckdb, numpy as np, pandas as pd, lightgbm as lgb

# --- the only machine-specific part: pass the folders in on the command line ---
ap = argparse.ArgumentParser(
    description="Supplementary run: B's ETA regressor with and without courier_open_orders.")
ap.add_argument("--a-dir", required=True,
                help="Member A's bundle folder (train_snapshots / validation_snapshots / validation_outcomes)")
ap.add_argument("--b-dir", required=True,
                help="Member B's delivery folder (contains results/B_scores.parquet)")
ap.add_argument("--out", default=os.path.join(os.environ.get("TEMP", "."), "lade_eta_ablation"),
                help="output folder for eta_ablation_result.json")
ARGS = ap.parse_args()
A_DIR, B_DIR, OUT = ARGS.a_dir, ARGS.b_dir, ARGS.out
os.makedirs(OUT, exist_ok=True)

BASE_FEATURES = ["remaining", "waiting", "clock_sin", "clock_cos", "window_minutes", "region_id"]
WORKLOAD = "courier_open_orders"
TARGET = "pickup_eta_target"
PARAMS = dict(n_estimators=120, learning_rate=0.08, num_leaves=31,
              n_jobs=4, random_state=42, verbosity=-1)

# ---------- 1. load data ----------
cols = ["region_id", "snapshot", "order_id"] + BASE_FEATURES + [WORKLOAD, TARGET]
cols = [c for c in dict.fromkeys(cols)]
train = duckdb.sql(f"SELECT {', '.join(cols)} FROM read_parquet('{A_DIR}/train_snapshots.parquet')").df()
val = duckdb.sql(f"SELECT {', '.join(cols[:-1])} FROM read_parquet('{A_DIR}/validation_snapshots.parquet')").df()
print(f"train {len(train):,} rows / validation {len(val):,} rows", flush=True)

val = val.sort_values(["region_id", "snapshot", "order_id"], kind="mergesort").reset_index(drop=True)

# ---------- 2. replayer (same routine as D's main script) ----------
outcomes = duckdb.sql(
    f"SELECT order_id, late, label_known FROM read_parquet('{A_DIR}/validation_outcomes.parquet')").df()
late_b = outcomes.late.fillna(False).astype(bool).to_numpy()
known_b = outcomes.label_known.fillna(False).astype(bool).to_numpy()
n_late_known = int((late_b & known_b).sum())
max_oid = int(outcomes.order_id.max()) + 1
late_flag = np.zeros(max_oid, dtype=bool); late_flag[outcomes.order_id.to_numpy()] = late_b
known_flag = np.zeros(max_oid, dtype=bool); known_flag[outcomes.order_id.to_numpy()] = known_b

reg = val.region_id.to_numpy(); snap = val.snapshot.to_numpy()
oid = val.order_id.to_numpy(); rem = val.remaining.to_numpy()
change = np.flatnonzero((reg[1:] != reg[:-1]) | (snap[1:] != snap[:-1])) + 1
starts = np.insert(change, 0, 0); ends = np.append(change, len(val))


def replay(scores, k):
    seen = np.zeros(max_oid, dtype=bool)
    events = hits = 0
    leads = []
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
            if late_flag[oo] and known_flag[oo]:
                hits += 1
                leads.append(rem[s0:e0][idx])
            picked += 1
            if picked >= k:
                break
    return dict(alerts=int(events), identified_late=int(hits),
                known_late_coverage=round(hits / n_late_known, 4),
                known_alert_precision=round(hits / max(events, 1), 4),
                median_lead_minutes=float(np.median(leads)) if leads else None)


def train_eta(features, tag):
    regions = pd.CategoricalDtype(categories=train.region_id.unique())
    x_tr = train[features].assign(region_id=train.region_id.astype(regions))
    x_va = val[features].assign(region_id=val.region_id.astype(regions))
    print(f"[{tag}] {len(features)} features, training...", flush=True)
    m = lgb.LGBMRegressor(**PARAMS).fit(x_tr, train[TARGET])
    score = m.predict(x_va) - val.remaining.to_numpy()
    res = {str(k): replay(score, k) for k in (5, 10, 20)}
    print(f"[{tag}] k=10 -> coverage {res['10']['known_late_coverage']*100:.2f}%  "
          f"hits {res['10']['identified_late']} alerts {res['10']['alerts']} "
          f"lead {res['10']['median_lead_minutes']}", flush=True)
    return res


# ---------- 3. two runs: with / without the feature ----------
r_with_new = train_eta(BASE_FEATURES + [WORKLOAD], "ETA with workload (retrained here)")
r_without = train_eta(BASE_FEATURES, "ETA without workload")

# B's own submitted scores, replayed directly -> a second anchor for "with workload"
b_raw = duckdb.sql(f"SELECT region_id, snapshot, order_id, score FROM read_parquet('{B_DIR}/results/B_scores.parquet')").df()
b_aligned = val[["region_id", "snapshot", "order_id"]].merge(b_raw, on=["region_id", "snapshot", "order_id"], how="left")
if b_aligned.score.notna().all():
    r_b_official = {str(k): replay(b_aligned.score.to_numpy(), k) for k in (5, 10, 20)}
    print(f"[B submitted scores] k=10 -> coverage {r_b_official['10']['known_late_coverage']*100:.2f}%  "
          f"hits {r_b_official['10']['identified_late']} alerts {r_b_official['10']['alerts']}", flush=True)
else:
    r_b_official = None
    print("!! B's scores did not align", flush=True)

delta = {k: dict(coverage_pp=round((r_with_new[k]["known_late_coverage"]
                                    - r_without[k]["known_late_coverage"]) * 100, 2),
                 hits=r_with_new[k]["identified_late"] - r_without[k]["identified_late"],
                 alerts=r_with_new[k]["alerts"] - r_without[k]["alerts"])
         for k in ("5", "10", "20")}

payload = dict(
    meta=dict(protocol="lade-p-sh-pickup-alert-v1",
              purpose="Supplementary experiment: move the workload ablation onto B's ETA regressor "
                      "to test whether the feature's value is stable across model families",
              params=PARAMS, target=TARGET,
              train_rows=int(len(train)), validation_rows=int(len(val)),
              known_late_orders=n_late_known,
              environment="lightgbm 4.7.0"),
    eta_with_workload=r_with_new,
    eta_without_workload=r_without,
    b_official_replay=r_b_official,
    delta=delta,
)
path = os.path.join(OUT, "eta_ablation_result.json")
json.dump(payload, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
print("written:", path)
