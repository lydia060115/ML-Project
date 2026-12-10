"""Trace actual K=10 alert switches and compare descriptive order characteristics."""

import numpy as np
import pandas as pd

from audit_support import KEYS, read_json, write_json
from optimization_support import checkpoint, code_hashes
from stress_support import FIT, check_windows_audit, csv_out, rooted_view, scored_folder, valid_score, verified_checkpoint


CONTROLS = ("enhanced", "order_weighted")


def snapshots_for_orders(alerts, ids):
    return ids.map(alerts.set_index("order_id").snapshot)


def dynamic_ranks(ctx, score, alerts, k, round_codes):
    first = snapshots_for_orders(alerts, ctx.order_id)
    active = (first.isna() | first.ge(ctx.snapshot)).to_numpy()
    ranking = np.lexsort((ctx.order_id.to_numpy(), -score, ctx.region_id.to_numpy(), ctx.snapshot.to_numpy()))
    ordered = ranking[active[ranking]]
    codes = round_codes[ordered]
    starts = np.r_[0, np.flatnonzero(codes[1:] != codes[:-1]) + 1]
    sizes = np.diff(np.r_[starts, len(ordered)])
    ranks = np.zeros(len(ctx), dtype=np.int32)
    ranks[ordered] = np.arange(len(ordered)) - np.repeat(starts, sizes) + 1
    selected = np.flatnonzero((ranks > 0) & (ranks <= k))
    if not np.array_equal(selected, np.sort(alerts.index.to_numpy())):
        raise ValueError("Audit ranks disagree with official selected events")
    available = np.bincount(round_codes[active], minlength=int(round_codes.max())+1)
    return ranks, available, first


def local_time(value):
    return None if pd.isna(value) else str(pd.to_datetime(int(value), unit="s"))


def order_status(frame, selected):
    result = frame.copy()
    for name in CONTROLS:
        alerts = selected[name].set_index("order_id")
        result[f"{name}_first_alert"] = result.order_id.map(alerts.snapshot)
        result[f"{name}_lead"] = result.order_id.map(alerts.remaining)
        result[f"{name}_alerted"] = result[f"{name}_first_alert"].notna()
        result[f"{name}_hit"] = result.label_known & result.late.fillna(False) & result[f"{name}_alerted"]
    return result


def order_mechanism(stage, clean, label, selected, training_paths):
    first = clean.sort_values("snapshot", kind="stable").drop_duplicates("order_id")
    first_cols = ["order_id", "waiting", "remaining", "window_minutes", "courier_open_orders"]
    counts = clean.groupby("order_id", sort=False).size().rename("candidate_snapshots")
    late = label.loc[label.late.fillna(False)].copy()
    late = late.merge(first[first_cols], on="order_id", validate="one_to_one").merge(
        counts, on="order_id", validate="one_to_one")
    late = order_status(late, selected)
    e, w = (late[f"{name}_hit"] for name in CONTROLS)
    late["cohort"] = np.select([e & w, ~e & w, e & ~w], ["both_hit", "newly_hit", "lost_hit"], default="both_miss")
    late["first_eligible_hour_local"] = (late.first_snapshot % 86400) / 3600
    late["first_eligible_local"] = pd.to_datetime(late.first_snapshot, unit="s")
    csv_out(stage / "late_order_features.csv", late)
    cohort_summary = []
    for group, rows in late.groupby("cohort", sort=True):
        for field in ("candidate_snapshots", "waiting", "remaining", "window_minutes", "courier_open_orders",
                      "first_eligible_hour_local", "enhanced_lead", "order_weighted_lead"):
            values = rows[field].dropna()
            quantiles = values.quantile([.25, .5, .75]).tolist() if len(values) else [None]*3
            cohort_summary.append({"cohort": group, "orders": len(rows), "feature": field, "non_missing": len(values),
                                   "q25": quantiles[0], "median": quantiles[1], "q75": quantiles[2]})
    csv_out(stage / "mechanism_summary.csv", cohort_summary)
    regional = late.groupby(["region_id", "cohort"]).size().rename("orders").reset_index()
    csv_out(stage / "mechanism_by_region.csv", regional)
    exposure = []
    for w, filename in training_paths.items():
        ids = pd.read_parquet(filename, columns=["order_id"])
        n = ids.groupby("order_id", sort=False).size()
        bands = pd.cut(n, bins=[0, 1, 4, 14, 64, np.inf], labels=["1", "2–4", "5–14", "15–64", "65+"])
        uniform = len(ids)/len(n)
        for band, rows in n.groupby(bands, observed=True):
            exposure.append({"window": w, "snapshots_per_order": str(band), "orders": len(rows),
                             "enhanced_total_weight": int(rows.sum()), "order_weighted_total_weight": uniform*len(rows),
                             "enhanced_share": float(rows.sum()/len(ids)), "order_weighted_share": len(rows)/len(n),
                             "equal_weight_per_order": uniform})
    csv_out(stage / "training_exposure.csv", exposure)


def build_cases(out, plan, a, clean, labels, score_paths, training_paths, refs, start, end):
    ctx = a.score_context(clean, labels)
    keys = clean[KEYS]
    if not ctx[KEYS].equals(keys):
        raise ValueError("A candidate context is not aligned")
    k = plan["case_analysis"]["budget"]
    codes = pd.factorize(pd.MultiIndex.from_frame(ctx[["snapshot", "region_id"]]), sort=False)[0]
    scores, selected, ranks, available, first = {}, {}, {}, {}, {}
    for name in CONTROLS:
        scores[name] = valid_score(score_paths[name], keys)
        alerts, full = a.select_alerts(ctx, scores[name], k)
        ref = refs[name]["budgets"][str(k)]
        if len(alerts) != ref["alerts"] or alerts.late.sum() != ref["identified_late"] or full != ref["rounds_using_all_slots"]:
            raise ValueError("Case replay disagrees with archived A totals")
        selected[name] = alerts
        ranks[name], available[name], first[name] = dynamic_ranks(ctx, scores[name], alerts, k, codes)
    left, right = (selected[name].index for name in CONTROLS)
    changed = np.sort(left.symmetric_difference(right).to_numpy())
    changes = ctx.loc[changed, KEYS+["remaining", "label_known", "late"]].copy()
    changes["snapshot_local"] = pd.to_datetime(changes.snapshot, unit="s")
    for name in CONTROLS:
        changes[f"{name}_score"] = scores[name][changed]
        changes[f"{name}_available"] = available[name][codes[changed]]
        changes[f"{name}_rank"] = pd.array(ranks[name][changed], dtype="Int32")
        changes[f"{name}_rank"] = changes[f"{name}_rank"].where(changes[f"{name}_rank"] > 0)
        changes[f"{name}_selected_this_round"] = changes.index.isin(selected[name].index)
        changes[f"{name}_already_alerted"] = first[name].loc[changed].lt(changes.snapshot)
        changes[f"{name}_alerted_later"] = first[name].loc[changed].gt(changes.snapshot)
    changes = order_status(changes, selected)
    for name in CONTROLS:
        changes[f"{name}_first_alert_local"] = pd.to_datetime(changes[f"{name}_first_alert"], unit="s")
    csv_out(out / "all_switched_alert_events.csv", changes)
    switched = changes.drop_duplicates("order_id").copy()
    outcome_cols = [f"{m}_{f}" for m in CONTROLS for f in ("hit", "alerted", "first_alert", "first_alert_local", "lead")]
    csv_out(out / "all_switched_orders.csv", switched[["order_id", "region_id", "label_known", "late", *outcome_cols]])
    summary = {
        "view": plan["case_analysis"]["primary_view"], "seed": plan["case_analysis"]["seed"], "K": k,
        "start_inclusive": str(start), "end_exclusive": str(end), "known_late": int(labels.late.sum()),
        "same_alert_events": len(left.intersection(right)),
        "enhanced_only_alert_events": len(left.difference(right)),
        "order_weighted_only_alert_events": len(right.difference(left)),
        "unique_switched_orders": len(switched),
        "switched_orders_late_unknown": int((~switched.label_known).sum()),
        "switched_orders_known_nonlate": int((switched.label_known & ~switched.late).sum()),
        "switched_orders_late_both_hit": int((switched.enhanced_hit & switched.order_weighted_hit).sum()),
        "switched_orders_late_newly_hit": int((~switched.enhanced_hit & switched.order_weighted_hit).sum()),
        "switched_orders_late_lost_hit": int((switched.enhanced_hit & ~switched.order_weighted_hit).sum()),
        "switched_orders_late_both_miss": int((switched.late & ~switched.enhanced_hit & ~switched.order_weighted_hit).sum()),
    }

    case_rows, near_rows = [], []
    for name, other, kind in (("order_weighted", "enhanced", "newly_hit"),
                              ("enhanced", "order_weighted", "lost_hit")):
        eligible = changes.loc[changes[f"{name}_hit"] & ~changes[f"{other}_hit"]].copy()
        if eligible.empty:
            continue
        # A deterministic audit choice at slot 10, then nearest slot and earliest round.
        eligible["distance_to_10"] = (eligible[f"{name}_rank"]-k).abs()
        chosen = eligible.sort_values(["distance_to_10", "snapshot", "region_id", "order_id"], kind="stable").iloc[0]
        i = chosen.name
        pool = np.flatnonzero(codes == codes[i])
        shared = pool[(ranks[CONTROLS[0]][pool] > 0) & (ranks[CONTROLS[1]][pool] > 0)]
        order_ids = ctx.order_id.to_numpy()
        common_rank = {}
        for model in CONTROLS:
            order = np.lexsort((order_ids[shared], -scores[model][shared]))
            common_rank[model] = {int(x): j for j, x in enumerate(shared[order], 1)}
        record = {"case": kind, "order_id": int(chosen.order_id), "region_id": int(chosen.region_id),
                  "snapshot": local_time(chosen.snapshot), "remaining_minutes": float(chosen.remaining),
                  "late": bool(chosen.late), "common_available": len(shared),
                  "full_round_candidates": len(pool),
                  "available_only_enhanced": int((ranks["enhanced"][pool] > 0).sum())-len(shared),
                  "available_only_order_weighted": int((ranks["order_weighted"][pool] > 0).sum())-len(shared)}
        relevant = {int(i)}
        for model in CONTROLS:
            record.update({
                f"{model}_available": int(chosen[f"{model}_available"]),
                f"{model}_score": float(chosen[f"{model}_score"]),
                f"{model}_dynamic_rank": int(ranks[model][i]) if ranks[model][i] else None,
                f"{model}_common_rank": common_rank[model].get(i),
                f"{model}_first_alert": local_time(chosen[f"{model}_first_alert"]),
                f"{model}_selected_this_round": bool(chosen[f"{model}_selected_this_round"]),
                f"{model}_alerted_later": bool(chosen[f"{model}_alerted_later"]),
                f"{model}_hit": bool(chosen[f"{model}_hit"]),
            })
            relevant.update(int(j) for j in pool if k-2 <= ranks[model][j] <= k+2)
        case_rows.append(record)
        for j in sorted(relevant, key=lambda x: int(order_ids[x])):
            row = ctx.iloc[j]
            near_rows.append({"case": kind, "order_id": int(row.order_id), "region_id": int(row.region_id),
                              "snapshot": local_time(row.snapshot), "remaining": float(row.remaining),
                              "known_late": bool(row.late) if row.label_known else None,
                              "focal_order": j == i, **{f"{m}_{key}": value for m in CONTROLS for key, value in (
                              ("score", float(scores[m][j])), ("dynamic_rank", int(ranks[m][j]) if ranks[m][j] else None),
                              ("common_pool_rank", common_rank[m].get(j)), ("selected_this_round", 0 < ranks[m][j] <= k))}})
    write_json(out / "cases.json", {"summary": summary, "cases": case_rows,
               "common_pool_note": "Intersection of per-policy active candidates. Auxiliary ranks isolate score order "
                                   "conditional on this shared pool; formal alerts come from each policy's actual pool."})
    csv_out(out / "slot_10_cases.csv", case_rows)
    csv_out(out / "slot_10_neighbors.csv", near_rows)
    order_mechanism(out, clean, labels, selected, training_paths)


def case_analysis(run, plan, h, paths, env, graders, a, models):
    p = plan["case_analysis"]
    w = p["primary_window"]
    reference = plan["phase_1"]["reference_view"]
    case = (reference["scenario"], reference["severity"], p["seed"])
    clean_path, audit, keys = check_windows_audit(w)
    view = rooted_view(run, w, case, plan)
    view_ck = verified_checkpoint(view)
    if not pd.read_parquet(view / "validation_snapshots.parquet", columns=KEYS).equals(keys):
        raise ValueError("Focal view changed candidate keys")
    prediction = {m: scored_folder(run, w, case, m, plan, "predictions") for m in CONTROLS}
    evaluation = {m: scored_folder(run, w, case, m, plan, "evaluations") for m in CONTROLS}
    score_hashes = {m: verified_checkpoint(folder)["files"]["scores.parquet"] for m, folder in prediction.items()}
    eval_hashes = {m: verified_checkpoint(folder)["files"]["evaluation.json"] for m, folder in evaluation.items()}
    training = {win["id"]: FIT / win["id"] / "data" / "clean" / "train_snapshots.parquet" for win in plan["windows"]}
    training_hashes = {key: verified_checkpoint(f.parent)["files"][f.name] for key, f in training.items()}
    sig = {"plan": h, "env": env, "grader": graders, "models": models[w], "scores": score_hashes,
           "evaluation": eval_hashes, "training": training_hashes,
           "view": view_ck["files"]["validation_snapshots.parquet"],
           "outcomes": verified_checkpoint(clean_path)["files"]["validation_outcomes.parquet"],
           "code": code_hashes("case_optimization.py", "stress_support.py", "audit_support.py")}
    start = pd.Timestamp(audit["period"]["validation_start_inclusive"])
    end = pd.Timestamp(audit["period"]["validation_end_exclusive"])
    refs = {m: read_json(folder / "evaluation.json") for m, folder in evaluation.items()}
    checkpoint(run / "cases", sig, lambda stage: build_cases(
        stage, plan, a, pd.read_parquet(clean_path / "validation_snapshots.parquet"),
        pd.read_parquet(clean_path / "validation_outcomes.parquet"),
        {m: f / "scores.parquet" for m, f in prediction.items()}, training, refs, start, end))
