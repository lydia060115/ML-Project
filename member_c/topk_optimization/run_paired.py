"""Paired per-order analysis with B's circular moving-block bootstrap."""

import argparse
from concurrent.futures import ProcessPoolExecutor
import logging
from pathlib import Path

import numpy as np
import pandas as pd

from audit_support import HERE, KEYS, read_json, sha256, write_json
from case_optimization import CONTROLS, order_status
from optimization_support import checkpoint, code_hashes
from stress_support import FIT, PHASE1, check_windows_audit, csv_out, load_grader, sealed_experiment, valid_score, verified_checkpoint


STATE = {}


def init_worker(plan, h, paths, env, graders, models, run):
    w = plan["stress_test"]["window"]
    folder, audit, keys = check_windows_audit(w)
    labels = pd.read_parquet(folder / "validation_outcomes.parquet")
    clean = pd.read_parquet(folder / "validation_snapshots.parquet", columns=KEYS+["remaining"])
    a = load_grader(paths["a_grader"])
    ctx = a.score_context(clean, labels)
    if not ctx[KEYS].equals(keys):
        raise ValueError("Pairing candidate population changed")
    period = audit["period"]
    start = pd.Timestamp(period["validation_start_inclusive"])
    end = pd.Timestamp(period["validation_end_exclusive"])
    late = labels.loc[labels.label_known & labels.late.fillna(False)].copy()
    if len(late) != audit["known_late"] or not late.order_id.is_unique:
        raise ValueError("Paired cohort does not equal known-late denominator")
    offsets = ((late.first_snapshot.to_numpy() - start.value//10**9)//86400).astype(int)
    days = (end-start).days
    totals = np.bincount(offsets, minlength=days)
    spec = plan["paired_analysis"]
    rng = np.random.default_rng(spec["seed"])
    length = spec["days_per_block"]
    starts = rng.integers(days, size=(spec["replicates"], (days+length-1)//length))
    block = ((starts[:, :, None]+np.arange(length)) % days).reshape(len(starts), -1)[:, :days]
    den = totals[block].sum(axis=1)
    # B takes an unfiltered percentile. Require finite positive draws rather than
    # silently dropping a draw or changing that method.
    if (den <= 0).any():
        raise ValueError(f"{int((den<=0).sum())} zero-denominator draws; B quantiles require positive denominators")
    STATE.update(plan=plan, h=h, env=env, graders=graders, hashes=models[w], run=run, ctx=ctx, keys=keys,
                 late=late, total=totals, day=offsets, start=start, days=days, block=block, den=den,
                 a=a, audit=audit, labels_sha=sha256(folder / "validation_outcomes.parquet"),
                 code=code_hashes("run_paired.py", "stress_support.py", "case_optimization.py", "audit_support.py"))


def paired_counts(orders, a, b):
    old = orders[a].to_numpy(dtype=bool)
    new = orders[b].to_numpy(dtype=bool)
    paired = {"both_hit": int((old & new).sum()), "both_miss": int((~old & ~new).sum()),
              "newly_hit": int((~old & new).sum()), "lost_hit": int((old & ~new).sum()),
              "enhanced_hits": int(old.sum()), "order_weighted_hits": int(new.sum())}
    paired["net_hit_difference"] = paired["newly_hit"]-paired["lost_hit"]
    if (paired["net_hit_difference"] != paired["order_weighted_hits"]-paired["enhanced_hits"]
            or sum(paired[m] for m in ("both_hit","both_miss","newly_hit","lost_hit")) != len(orders)):
        raise ValueError("Paired hit identity failed")
    return paired


def evaluate_pair(out, view, formal, weekly):
    d = STATE
    p = d["plan"]["paired_analysis"]
    scope = d["plan"]["case_analysis"]
    k = scope["budget"]
    early_gate = d["plan"]["selection"]["constraints"]["early_lead_minutes_inclusive"]
    alerts = {}
    for m in CONTROLS:
        model = view["models"][m]
        path = Path(model["score_path"])
        if sha256(path) != model["score_sha256"] or model["model_sha256"] != d["hashes"][m]:
            raise ValueError("Score and model seal mismatch in paired replay")
        score = valid_score(path, d["keys"])
        alerts[m], full = d["a"].select_alerts(d["ctx"], score, k)
        result = formal[m]
        if (len(alerts[m]) != result["alerts"] or alerts[m].late.sum() != result["identified_late"]
                or result["known_late"] != len(d["late"]) or full != result["rounds_using_all_slots"]):
            raise ValueError("Paired replay disagrees with frozen overall results")
    orders = order_status(d["late"], alerts)
    for m in CONTROLS:
        orders[f"{m}_early_hit"] = orders[f"{m}_hit"] & orders[f"{m}_lead"].ge(early_gate)
        if int(orders[f"{m}_early_hit"].sum()) != formal[m]["early_hit_count"]:
            raise ValueError("Early hit mismatch between paired and official supplements")
    Hit = paired_counts(orders, "enhanced_hit", "order_weighted_hit")
    early = paired_counts(orders, "enhanced_early_hit", "order_weighted_early_hit")
    orders["first_eligible_date"] = pd.to_datetime(orders.first_snapshot, unit="s").dt.date
    orders.to_parquet(out / "orders.parquet", index=False)
    delta = orders.order_weighted_hit.to_numpy(dtype=np.int64)-orders.enhanced_hit.to_numpy(dtype=np.int64)
    early_delta = orders.order_weighted_early_hit.to_numpy(dtype=np.int64)-orders.enhanced_early_hit.to_numpy(dtype=np.int64)
    days = d["day"]
    daily = np.bincount(days, weights=delta, minlength=d["days"])
    daily_early = np.bincount(days, weights=early_delta, minlength=d["days"])
    if int(daily.sum()) != Hit["net_hit_difference"]:
        raise ValueError("Daily totals disagree with paired counts")
    draws = daily[d["block"]].sum(axis=1) * 100 / d["den"]
    lo, hi = np.quantile(draws, p["quantiles"])
    view_id = view["view"]
    base = {"view": view_id, "scenario": view["scenario"], "severity": view["severity"], "seed": view["seed"], "K": k}
    pd.DataFrame({"replicate": np.arange(len(draws))+1, "known_late": d["den"],
                  "coverage_delta_pp": draws}).to_parquet(out / "bootstrap_draws.parquet", index=False)
    weeks = []
    for i in range(0, d["days"], p["days_per_block"]):
        j = min(i+p["days_per_block"], d["days"])
        weekstart = str((d["start"] + pd.Timedelta(days=i)).date())
        week_end = str((d["start"] + pd.Timedelta(days=j)).date())
        mask = (days >= i) & (days < j)
        current = orders.loc[mask]
        row = {**base, "start_inclusive": weekstart, "end_exclusive": week_end,
               "days": j-i, "known_late": len(current), **paired_counts(current, "enhanced_hit", "order_weighted_hit")}
        if len(current) != int(d["total"][i:j].sum()):
            raise ValueError("Paired weekly cohort denominator mismatch")
        row["coverage_delta_pp"] = float(daily[i:j].sum()*100/len(current)) if len(current) else None
        row["early_delta_pp"] = float(daily_early[i:j].sum()*100/len(current)) if len(current) else None
        for m in CONTROLS:
            issued = weekly[m][weekstart]
            hits = int(current[f"{m}_hit"].sum())
            if (len(current) != issued["known_late_first_eligible_this_week"]
                    or hits != issued["identified_late_from_these_orders"]):
                raise ValueError("A's weekly cohort count differs from paired cohort")
            row[f"{m}_coverage"] = hits/len(current) if len(current) else None
            row[f"{m}_early_coverage"] = float(current[f"{m}_early_hit"].mean()) if len(current) else None
            for f in ("alerts","alerts_with_unknown_outcome","known_alert_precision","median_lead_minutes"):
                row[f"{m}_{f}_by_issue_week"] = issued[f]
            row[f"{m}_known_alerts_by_issue_week"] = issued["alerts"]-issued["alerts_with_unknown_outcome"]
        weeks.append(row)
    write_json(out / "paired.json", {
        **base, "known_late": len(orders), **Hit, "early": early,
        "coverage_delta_pp": Hit["net_hit_difference"]*100/len(orders), "ci_low_pp": float(lo),
        "ci_high_pp": float(hi), "includes_zero": bool(lo <= 0 <= hi), "paired_identity": True,
        "bootstrap": {"block_days": p["days_per_block"], "days_in_period": d["days"], "seed": p["seed"],
                      "replicates": len(draws), "valid_draws": len(draws), "zero_denominator_draws": 0,
                      "min_resampled_denominator": int(d["den"].min()), "max_resampled_denominator": int(d["den"].max()),
                      "tail": "Concatenate circular blocks and truncate to 36 days. Weekly report retains the final one-day cohort.",
                      "interval": "Pointwise percentile interval; no multiplicity adjustment."},
        "weeks": weeks,
    })


def pair(view, formal, weekly):
    d = STATE
    sig = {"plan": d["h"], "env": d["env"], "grader": d["graders"], "case": view["view"],
           "input": view["input_sha256"], "keys": view["candidate_sha256"], "labels": d["labels_sha"],
           "score": {m: view["models"][m]["score_sha256"] for m in CONTROLS},
           "models": {m: d["hashes"][m] for m in CONTROLS},
           "eval": {m: view["models"][m]["evaluation_sha256"] for m in CONTROLS}, "code": d["code"]}
    if view["candidate_sha256"] != d["audit"]["validation_key_sha256"] or view["outcomes_sha256"] != d["labels_sha"]:
        raise ValueError("Pairing changed candidate keys or outcome file")
    root = d["run"] / "pairs" / view["view"]
    checkpoint(root, sig, lambda out: evaluate_pair(out, view, formal, weekly))
    return read_json(root / "paired.json")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--workers", type=int, default=3)
    args = parser.parse_args()
    run = args.run.resolve()
    if run.parent != HERE / "runs" or run in (FIT, PHASE1):
        raise ValueError("Use the independent stress run directory")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.StreamHandler(), logging.FileHandler(run / "paired.log", encoding="utf-8")])
    try:
        plan, h, paths, env, _, graders, models, selection = sealed_experiment()
        verified_checkpoint(run / "stress")
        stress = read_json(run / "stress" / "stress.json")
        if stress["plan_sha256"] != h or stress["selection_sha256"] != selection:
            raise ValueError("Stress grid differs from frozen experiment")
        k = plan["case_analysis"]["budget"]
        formal = {(r["view"], r["model"]): r for r in stress["rows"] if r["K"] == k and r["model"] in CONTROLS}
        weekly = {}
        with (run / "stress" / "stress_weekly.csv").open(encoding="utf-8-sig", newline="") as stream:
            import csv
            for r in csv.DictReader(stream):
                if int(r["K"]) == k and r["model"] in CONTROLS:
                    fields = ("known_late_first_eligible_this_week","identified_late_from_these_orders","alerts",
                              "alerts_with_unknown_outcome","known_alert_precision","median_lead_minutes")
                    first = r.get("start_inclusive")
                    if first is None:
                        raise ValueError("A's weekly record is missing start_inclusive")
                    weekly.setdefault((r["view"], r["model"]), {})[first] = {
                        f: (float(r[f]) if r[f] != "" else None) for f in fields}
        with ProcessPoolExecutor(max_workers=args.workers, initializer=init_worker,
                                 initargs=(plan, h, paths, env, graders, models, run)) as pool:
            futures = [pool.submit(pair, view, {m: formal[view["view"], m] for m in CONTROLS},
                                   {m: weekly[view["view"], m] for m in CONTROLS}) for view in stress["views"]]
            results = []
            for future in futures:
                results.append(future.result())
                logging.info("Paired %s (%d/%d)", results[-1]["view"], len(results), len(futures))
        peak = plan["phase_1"]["reference_view"]
        primary = [r for r in results if (r["scenario"],r["severity"],r["seed"]) ==
                   (peak["scenario"],peak["severity"],peak["seed"])]
        if len(results) != 37 or len(primary) != 1:
            raise ValueError("Unfinished paired analysis grid")
        tables = [{k: v for k,v in r.items() if k not in ("weeks","early","bootstrap")} |
                  {f"early_{k}": v for k,v in r["early"].items()} for r in results]
        weeks = [row for r in results for row in r["weeks"]]
        worst = min((w for w in weeks if w["coverage_delta_pp"] is not None), key=lambda x:x["coverage_delta_pp"])
        sig = {"plan": h, "selection": selection, "environment": env, "code": code_hashes("run_paired.py"),
               "records": {r["view"]: sha256(run / "pairs" / r["view"] / "paired.json") for r in results}}
        def report(out):
            csv_out(out / "paired_by_view.csv", tables)
            csv_out(out / "paired_weeks.csv", weeks)
            write_json(out / "paired_summary.json", {"primary": primary[0], "worst_week_relative": worst,
                       "views": [{k:v for k,v in r.items() if k!="weeks"} for r in results],
                       "interval_scope": "Separate intervals for each view, with matching resampled days. "
                                         "Seeds share orders and are not pooled."})
        checkpoint(run / "paired_summary", sig, report)
        logging.info("Complete paired view statistics and 5,000-draw intervals.")
    except Exception:
        logging.exception("Paired run interrupted; valid checkpoints were preserved")
        raise


if __name__ == "__main__":
    main()
