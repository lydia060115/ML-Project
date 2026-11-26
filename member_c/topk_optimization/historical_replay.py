"""Outcome-gated original A replay and locked Historical Test paired analysis."""

from datetime import datetime
import hashlib
import json
import logging
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pandas as pd

from audit_support import KEYS, ordered_key_hash, read_json, sha256, write_json
from case_optimization import order_status
from historical_freeze import COMPARE, EXPECTED_LATE, EXPECTED_ROWS, from_zip, read_seal, utc_now, validate_members
from optimization_support import checkpoint, code_hashes
from run_paired import paired_counts
from stress_support import csv_out, load_grader, valid_score, verified_checkpoint
from validate_optimization import replay


def audit_outcomes(archive, plan):
    config = plan["historical_test"]
    manifest = json.loads(archive.read("clean/test_manifest.json"))
    expected_period = {k: config[k][:10] for k in ("start_inclusive","end_exclusive")}
    if manifest["test_period"] != expected_period or manifest["protocol"] != plan["protocol"]:
        raise ValueError("Historical Test period or protocol differs from A release")
    known = manifest["test"]
    if known["candidate_rows"] != EXPECTED_ROWS or known["eligible_late_orders"] != EXPECTED_LATE:
        raise ValueError("A Historical Test metadata differs from published population")
    if manifest["training_period"]["end_exclusive"] != config["final_training_cutoff_exclusive"][:10]:
        raise ValueError("A reference cutoff differs from frozen cutoff")
    paths = [f"{scene}/test_outcomes.parquet" for scene in config["scenarios"]]
    digests = {name: hashlib.sha256(archive.read(name)).hexdigest() for name in paths}
    if len(set(digests.values())) != 1:
        raise ValueError("Historical Test outcome members differ across scenes")
    labels, digest = from_zip(archive, "clean/test_outcomes.parquet")
    late = int((labels.label_known & labels.late.fillna(False)).sum())
    unknown = int((~labels.label_known).sum())
    if (not labels.order_id.is_unique or labels.order_id.isna().any() or late != EXPECTED_LATE
            or len(labels) != known["eligible_orders"] or unknown != known["unknown_outcomes"]
            or not labels.late.notna().eq(labels.label_known).all()):
        raise ValueError("Historical Test outcome counts or labels differ from A")
    return labels, digest, {"outcome_members_sha256": digests, "outcomes_byte_identical": True,
                            "candidate_rows_per_scene": EXPECTED_ROWS, "eligible_orders": len(labels),
                            "known_late": late, "unknown_outcomes": unknown, "a_manifest": manifest}


def paired_test(out, scenes, labels, start, end, config, ledge, chosen, results):
    cohort = labels.loc[labels.label_known & labels.late.fillna(False)].copy()
    days = (end-start).days
    day = ((cohort.first_snapshot.to_numpy() - start.value//10**9)//86400).astype(int)
    if ((day<0)|(day>=days)).any():
        raise ValueError("Test cohort outside release period")
    lengths = np.bincount(day, minlength=days)
    block_size = config["days_per_block"]
    rng = np.random.default_rng(config["seed"])
    offsets = rng.integers(days, size=(config["replicates"], (days+block_size-1)//block_size))
    sampled = ((offsets[:, :, None]+np.arange(block_size))%days).reshape(len(offsets), -1)[:, :days]
    denom = lengths[sampled].sum(axis=1)
    if (denom<=0).any():
        raise ValueError("B unfiltered percentile intervals require positive resampled denominators")
    rows, week_rows = [], []
    for budget, alerts in chosen["enhanced"].items():
        orders = order_status(cohort, {m: chosen[m][budget] for m in COMPARE})
        orders["first_eligible_date"] = pd.to_datetime(orders.first_snapshot, unit="s").dt.date
        for m in COMPARE:
            orders[f"{m}_early_hit"] = orders[f"{m}_hit"] & orders[f"{m}_lead"].ge(ledge)
            ref = results[m][budget]
            if int(orders[f"{m}_hit"].sum()) != ref["identified_late"] or (
                    int(orders[f"{m}_early_hit"].sum()) != ref["early_hit_count"]):
                raise ValueError("Paired order state differs from original A totals")
        paired = paired_counts(orders, "enhanced_hit", "order_weighted_hit")
        early = paired_counts(orders, "enhanced_early_hit", "order_weighted_early_hit")
        diff = (orders.order_weighted_hit.astype(int)-orders.enhanced_hit.astype(int)).to_numpy()
        daily = np.bincount(day, weights=diff, minlength=days)
        draws = daily[sampled].sum(axis=1)*100/denom
        qlo,qhi = np.quantile(draws, config["quantiles"])
        orders.to_parquet(out / f"orders_K{budget}.parquet", index=False)
        pd.DataFrame({"replicate": np.arange(len(draws))+1, "known_late": denom,
                      "coverage_delta_pp": draws}).to_parquet(out / f"draws_K{budget}.parquet", index=False)
        base = {"scenario": scenes, "K": int(budget)}
        rows.append({**base, "known_late": len(orders), **paired,
                     **{f"early_{k}": v for k,v in early.items()},
                     "coverage_delta_pp": paired["net_hit_difference"]*100/len(orders),
                     "early_delta_pp": early["net_hit_difference"]*100/len(orders),
                     "ci_low_pp": float(qlo), "ci_high_pp": float(qhi),
                     "includes_zero": bool(qlo<=0<=qhi), "valid_draws": len(draws), "zero_denominator_draws": 0,
                     "minimum_resampled_denominator": int(denom.min()), "maximum_resampled_denominator": int(denom.max()),
                     "identity_verified": True})
        for n, i in enumerate(range(0, days, block_size)):
            j = min(i+block_size, days)
            current = orders.loc[(day>=i)&(day<j)]
            status = paired_counts(current, "enhanced_hit", "order_weighted_hit")
            early_counts = paired_counts(current, "enhanced_early_hit", "order_weighted_early_hit")
            start_date = str((start+pd.Timedelta(days=i)).date())
            row = {**base, "start_inclusive": start_date,
                   "end_exclusive": str((start+pd.Timedelta(days=j)).date()), "days": j-i,
                   "known_late": len(current), **status,
                   "coverage_delta_pp": status["net_hit_difference"]*100/len(current) if len(current) else None,
                   "early_delta_pp": early_counts["net_hit_difference"]*100/len(current) if len(current) else None}
            for name in COMPARE:
                week = results[name][budget]["weekly"][n]
                if (week["start_inclusive"] != start_date or week["known_late_first_eligible_this_week"] != len(current)
                        or week["identified_late_from_these_orders"] != status[f"{name}_hits"]):
                    raise ValueError("First-eligibility cohorts differ from A weekly output")
                row.update({f"{name}_{m}_by_issue_week": week[m] for m in (
                    "alerts","known_alert_precision","median_lead_minutes")})
                row[f"{name}_coverage"] = status[f"{name}_hits"]/len(current) if len(current) else None
            week_rows.append(row)
    return rows,week_rows


def run_scene(out, run, plan, a, scene, anchor, labels, view, outage):
    spec = plan["historical_test"]
    start = pd.Timestamp(spec["start_inclusive"])
    end = pd.Timestamp(spec["end_exclusive"])
    early = plan["selection"]["constraints"]["early_lead_minutes_inclusive"]
    keys = anchor[KEYS]
    ctx = a.score_context(anchor, labels)
    if not ctx[KEYS].equals(keys):
        raise ValueError("A context changed Historical Test candidate order")
    exposed = pd.Index(ctx.loc[outage & ctx.late, "order_id"].unique())
    rows = []
    selected, reports = {}, {}
    for model, score in view["scores"].items():
        values = valid_score(run / score["file"], keys)
        budgets, alerts = replay(a, ctx, labels, values, start, end, early, outage)
        if set(map(int,budgets)) != set(spec["budgets"]):
            raise ValueError("A returned different budgets from frozen plan")
        for k, result in budgets.items():
            ever_hit = int(alerts[k].order_id.isin(exposed).sum())
            rows.append({"period":"Historical Test","scenario":scene,"model":model,"K":int(k),
                         "known_late":EXPECTED_LATE,"known_alerts":result["alerts"]-result["alerts_with_unknown_outcome"],
                         "candidate_rows":len(anchor),"candidate_orders":len(labels),"score_sha256":score["sha256"],
                         "outage_rows":int(outage.sum()),"exposed_known_late_orders":len(exposed),
                         "exposed_ever_hit_orders":ever_hit,
                         **{key:value for key,value in result.items() if key!="weekly"}})
        reports[model] = budgets
        if model in COMPARE:
            selected[model] = alerts
    pairs, weeks = paired_test(out,scene,labels,start,end,plan["paired_analysis"],early,selected,reports)
    write_json(out / "scene.json", {"scene":scene,"metrics":rows,"a_original_replay":reports,
                                   "pairs":pairs,"paired_weeks":weeks})


def run_replay(run, plan, h, paths, graders):
    freeze_dir = run / "frozen"
    verified_checkpoint(freeze_dir)
    frozen = read_json(freeze_dir / "freeze.json")
    archive_path = paths["a_historical_archive"]
    seal, seal_hash = read_seal(run,frozen,h,archive_path)
    a = load_grader(paths["a_grader"])
    code = code_hashes("historical_replay.py","historical_freeze.py","validate_optimization.py",
                       "case_optimization.py","run_paired.py","stress_support.py")
    rows, pairs, weeks, weekly_a = [],[],[],[]
    with ZipFile(archive_path) as archive:
        validate_members(archive,plan,graders)
        accessed = utc_now()
        if datetime.fromisoformat(accessed) < datetime.fromisoformat(seal["sealed_at_utc"]):
            raise ValueError("System timestamp predates score seal")
        logging.info("Outcome gate opened at %s after verifying 20 sealed scores (%s)", accessed, seal_hash)
        labels, outcome_hash, audit = audit_outcomes(archive,plan)
        clean, clean_hash = from_zip(archive, "clean/test_snapshots.parquet")
        if (clean_hash != seal["scenarios"]["clean"]["input_sha256"]
                or ordered_key_hash(clean) != seal["scenarios"]["clean"]["ordered_key_sha256"]):
            raise ValueError("Released Clean keys changed after sealing")
        keys = clean[KEYS]
        first = clean.groupby("order_id",sort=False).snapshot.min()
        ordered = labels.set_index("order_id")
        if (len(first)!=len(ordered) or not first.reindex(ordered.index).eq(ordered.first_snapshot).all()
                or not clean.region_id.eq(clean.order_id.map(ordered.region_id)).all()):
            raise ValueError("Outcome identities or eligibility time disagree with A candidate keys")
        sig = {"plan":h,"score_seal":seal_hash,"outcomes":outcome_hash,"grader":graders,
               "environment":frozen["environments"]["model"],"code":code}
        # Recorded timestamp is the first successful gate event for this run.
        gate = run / "outcome_gate"
        checkpoint(gate,sig,lambda stage:write_json(stage / "outcomes.json",{
            **audit,"outcomes_opened_at_utc":accessed,"score_sealed_at_utc":seal["sealed_at_utc"],
            "score_seal_sha256_verified":seal_hash,"all_score_files_verified_before_outcomes":20}))
        for scene in plan["historical_test"]["scenarios"]:
            view = seal["scenarios"][scene]
            if scene in ("outage_only","mixed"):
                flags, flags_hash = from_zip(archive, f"{scene}/test_corruption_flags.parquet")
                if not flags[KEYS].equals(keys):
                    raise ValueError("Historical Test outage flags misaligned")
                outage = flags.continuous_outage.to_numpy(dtype=bool)
            else:
                flags_hash = None
                outage = np.zeros(len(clean),dtype=bool)
            dest = run / "replay" / scene
            checkpoint(dest,{**sig,"scene":scene,"flags":flags_hash},lambda stage:
                       run_scene(stage,run,plan,a,scene,clean,labels,view,outage))
            frame = read_json(dest / "scene.json")
            rows.extend(frame["metrics"])
            pairs.extend(frame["pairs"])
            weeks.extend(frame["paired_weeks"])
            for name,budgets in frame["a_original_replay"].items():
                for k,result in budgets.items():
                    weekly_a.extend({"scenario":scene,"model":name,"K":int(k),**row}
                                    for row in result["weekly"])
    if (len(rows)!=60 or len(pairs)!=15 or len({(r["scenario"],r["model"],r["K"]) for r in rows})!=60):
        raise ValueError("Historical Test result grid is incomplete or duplicated")
    # Archived results are supplementary and retain their original model identities.
    archive = read_json(paths["c_historical_comparison"])
    if (archive["known_late_orders"]!=EXPECTED_LATE or archive["candidate_rows_per_scenario"]!=EXPECTED_ROWS
            or archive["original_model_sha256"]!=sha256(paths["original_model"])
            or archive["enhanced_model_sha256"]!=sha256(paths["enhanced_model"])):
        raise ValueError("Archived baseline metadata differs from matched historical release")
    same = {m: ("Archived Original C" if m=="Original C" else "Archived Enhanced C")
            for m in ("Original C","Enhanced C")}
    old = [{"scenario":r["scenario"],"K":r["K"],"model":same[m],"known_late":EXPECTED_LATE,**r[m]}
           for r in archive["rows"] for m in same]
    if len(old)!=30:
        raise ValueError("Archived published result table incomplete")
    def publish(out):
        csv_out(out / "historical_test_all.csv",rows)
        csv_out(out / "historical_test_K10.csv",[r for r in rows if r["K"]==10])
        csv_out(out / "historical_test_weekly.csv",weekly_a)
        csv_out(out / "historical_test_pairs.csv",pairs)
        csv_out(out / "historical_test_pair_weeks.csv",weeks)
        csv_out(out / "historical_test_archived_reference.csv",old)
        write_json(out / "historical_test.json",{
            "plan_sha256":h,"score_seal_sha256":seal_hash,"period":plan["historical_test"],
            "outcome_provenance":read_json(run / "outcome_gate" / "outcomes.json"),
            "budget_records":len(rows),"case_count":len(pairs),"rows":rows,"pairs":pairs,"paired_weeks":weeks,
            "statistical_method":plan["paired_analysis"],"interval_scope":"Pointwise intervals by scene and K; no multiplicity adjustments.",
            "archived_reference_sha256":sha256(paths["c_historical_comparison"]),
            "disclosure":"Retrospective reuse of a previously evaluated period; stages are sealed for this run.",
        })
    checkpoint(run / "test_summary",{**sig,"archived_reference":sha256(paths["c_historical_comparison"]),
               "scenes":{scene:sha256(run / "replay" / scene / "scene.json") for scene in plan["historical_test"]["scenarios"]}},publish)
    logging.info("Historical Test complete: 60 formal rows and 15 pairwise intervals")
