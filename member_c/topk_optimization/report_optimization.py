"""Publish aggregate, paired-difference, and failure tables for stages 6–9."""

import argparse
import logging
from pathlib import Path

import pandas as pd

from audit_support import HERE, read_json, write_json
from optimization_support import checkpoint, code_hashes
from stress_support import FIT, PHASE1, REPORT_METRICS, csv_out, sealed_experiment, verified_checkpoint


PAIR_METRICS = ["known_late_coverage", "early_coverage_60min", "known_alert_precision", "alerts",
                "median_lead_minutes", "identified_late", "early_hit_count", "outage_window_hits",
                "ndcg_at_10", "ndcg_at_10_mixed_groups"]
FRACTIONS = {"known_late_coverage", "early_coverage_60min", "known_alert_precision"}
MODELS = {"original": "Original C", "enhanced": "Enhanced C",
          "order_weighted": "Order-weighted C", "lambdarank": "LambdaRank C"}


def aggregate(data, group, metrics):
    agg = data.groupby(group, sort=False, dropna=False).agg(
        case_count=("view", "size"), **{f"{m}_{stat}": (m, stat)
                                      for m in metrics for stat in ("mean", "min", "max")})
    return agg.reset_index()


def differences(frame, baseline, candidate):
    names = ["view", "scenario", "severity", "seed", "K", "known_late"]
    left = frame.loc[frame.model.eq(candidate), names+PAIR_METRICS]
    right = frame.loc[frame.model.eq(baseline), names+PAIR_METRICS]
    joined = left.merge(right, on=names, validate="one_to_one", suffixes=("_candidate", "_control"))
    for metric in PAIR_METRICS:
        joined[f"delta_{metric}"] = (joined[f"{metric}_candidate"]-joined[f"{metric}_control"]) * (
            100 if metric in FRACTIONS else 1)
    return joined.assign(baseline=baseline, candidate=candidate)


def serialize_records(frame):
    # pandas NaN values in blank Clean seed and undefined empty ratios become JSON null.
    return frame.astype(object).where(pd.notna(frame), None).to_dict("records")


def publish(out, run, plan, stress):
    data = pd.DataFrame(stress["rows"])
    weekly = pd.read_csv(run / "stress" / "stress_weekly.csv")
    outage = pd.read_csv(run / "outage_summary" / "outage_cohorts.csv")
    non_outage = data.loc[data.outage_rows.eq(0), ["view","model","K","outage_window_hits"]].copy()
    non_outage["exposed_known_late_orders"] = 0
    non_outage["exposed_ever_hit_orders"] = 0
    non_outage["exposed_ever_hit_coverage"] = None
    exposure = pd.concat([outage, non_outage], ignore_index=True)
    data = data.merge(exposure, on=["view","model","K","outage_window_hits"], validate="one_to_one")
    if (len(data) != 444 or len(weekly) != 2664 or data.duplicated(["view","model","K"]).any()
            or weekly.duplicated(["view","model","K","start_inclusive"]).any()):
        raise ValueError("Final stress or weekly grid lost records")
    if not (data.known_alerts.eq(data.alerts-data.alerts_with_unknown_outcome)
            & data.known_late.eq(stress["rows"][0]["known_late"])).all():
        raise ValueError("Precision or Coverage denominators are inconsistent")
    csv_out(out / "complete_stress.csv", data)
    family = ["scenario", "severity", "model", "K", "known_late"]
    agg = aggregate(data, family, REPORT_METRICS+["exposed_known_late_orders", "exposed_ever_hit_orders",
                                                "exposed_ever_hit_coverage"])
    csv_out(out / "stress_mean_range.csv", agg)
    csv_out(out / "business_k10.csv", agg.loc[agg.K.eq(10)])
    csv_out(out / "business_k5_10_20.csv", agg)
    weighted = differences(data, "enhanced", "order_weighted")
    ranker = differences(data, "enhanced", "lambdarank")
    delta_names = [f"delta_{name}" for name in PAIR_METRICS]
    grouped = aggregate(weighted, ["scenario","severity","K","known_late"], delta_names)
    csv_out(out / "weighted_vs_enhanced_by_seed.csv", weighted)
    csv_out(out / "weighted_vs_enhanced_mean_range.csv", grouped)
    csv_out(out / "lambdarank_vs_enhanced_by_seed.csv", ranker)

    clean = data.loc[data.scenario.eq("clean"), ["model","K"]+PAIR_METRICS]
    stress_only = data.loc[~data.scenario.eq("clean")]
    relative = stress_only.merge(clean, on=["model","K"], suffixes=("", "_clean"), validate="many_to_one")
    for m in PAIR_METRICS:
        relative[f"clean_drop_{m}"] = (relative[f"{m}_clean"]-relative[m]) * (100 if m in FRACTIONS else 1)
    csv_out(out / "clean_drop_by_seed.csv", relative)
    csv_out(out / "clean_drop_mean_range.csv", aggregate(relative, family,
                                                        [f"clean_drop_{m}" for m in PAIR_METRICS]))
    csv_out(out / "worst_scenario_by_model.csv", stress_only.loc[
        stress_only.groupby(["model","K"], sort=False).known_late_coverage.idxmin()])
    seed_table = aggregate(weighted.loc[weighted.seed.notna()], ["seed","K","known_late"], delta_names)
    csv_out(out / "seed_overview.csv", seed_table)
    worst_week = weekly.loc[weekly.groupby(["model","K"], sort=False)[
        "known_late_coverage_by_first_eligible_week"].idxmin()]
    csv_out(out / "worst_week_by_model.csv", worst_week)
    excluded = weighted.loc[(weighted.delta_known_late_coverage < 0) |
                            (weighted.delta_early_coverage_60min < 0) |
                            (weighted.delta_median_lead_minutes < 0) |
                            (weighted.delta_known_alert_precision < 0) | (weighted.delta_alerts > 0)]
    csv_out(out / "tradeoff_views.csv", excluded)
    pairs = read_json(run / "paired_summary" / "paired_summary.json")
    cases = read_json(run / "cases" / "cases.json")
    boundary = read_json(run / "boundary_summary" / "boundary_summary.json")
    p = plan["case_analysis"]
    k = p["budget"]
    focus = weighted.loc[weighted.K.eq(k) & weighted.seed.notna()]
    best = focus.loc[focus.delta_known_late_coverage.idxmax()]
    worst = focus.loc[focus.delta_known_late_coverage.idxmin()]
    maxloss = relative.loc[relative.K.eq(k) & relative.model.eq("order_weighted")].sort_values(
        "clean_drop_known_late_coverage", ascending=False, kind="stable").iloc[[0]]
    overall = {str(kn): {"n": len(block), "mean": {m: float(block[m].mean()) for m in delta_names},
                        "coverage_negative": int((block.delta_known_late_coverage < 0).sum()),
                        "coverage_positive": int((block.delta_known_late_coverage > 0).sum()),
                        "early_negative": int((block.delta_early_coverage_60min < 0).sum()),
                        "precision_negative": int((block.delta_known_alert_precision < 0).sum()),
                        "more_alerts": int((block.delta_alerts > 0).sum()),
                        "lead_lower": int((block.delta_median_lead_minutes < 0).sum())}
              for kn, block in weighted.loc[weighted.seed.notna()].groupby("K")}
    conditions = grouped.loc[(grouped.K.eq(k)) & grouped.scenario.ne("clean")]
    summary = {
        "plan_sha256": stress["plan_sha256"], "selection_sha256": stress["selection_sha256"],
        "counts": {x: stress[x] for x in ("budget_records","weekly_records","completed_views","reused_stage_2_5_views","new_grid_views")},
        "paired_primary": pairs["primary"], "pairs_total": len(pairs["views"]),
        "pointwise_intervals_including_zero": sum(x["includes_zero"] for x in pairs["views"]),
        "worst_relative_week": pairs["worst_week_relative"],
        "cases": cases, "boundary": boundary["pools"], "overall_weighted_minus_enhanced": overall,
        "weighted_best_K10": serialize_records(best.to_frame().T)[0],
        "weighted_worst_K10": serialize_records(worst.to_frame().T)[0],
        "weighted_worst_vs_own_clean_K10": serialize_records(maxloss)[0],
        "absolute_worst_weeks_K10": serialize_records(worst_week.loc[worst_week.K.eq(k)]),
        "K10_condition_means": serialize_records(conditions),
        "units": "Changes to Coverage, Early Coverage and Precision are in percentage points. Remaining changes use quantity or minutes.",
    }
    write_json(out / "summary.json", summary)
    human(out / "results.md", summary, grouped)


def human(path, s, grouped):
    p = s["paired_primary"]
    lines = ["# Member C 阶段 6–9｜共享验证期", "",
             "2022-08-20 至 2022-09-24，主预算 K=10。共享候选池有 7,218 个已知超时订单。"
             "相同输入视图下比较本轮重拟合的模型。每档的三个种子使用同一批订单。",
             "", "## Order-weighted C 相对 Enhanced C", "",
             "| 扰动 | 强度 | Δ Coverage（百分点） | Δ Early Coverage（百分点） | Δ 提醒 | Δ Precision（百分点） | Δ 中位提前量（分钟） |",
             "|---|---|---:|---:|---:|---:|---:|"]
    for r in grouped.loc[grouped.K.eq(10)].to_dict("records"):
        lines.append(f"| {r['scenario']} | {r['severity']} | {r['delta_known_late_coverage_mean']:+.4f} | "
                     f"{r['delta_early_coverage_60min_mean']:+.4f} | {r['delta_alerts_mean']:+.1f} | "
                     f"{r['delta_known_alert_precision_mean']:+.4f} | {r['delta_median_lead_minutes_mean']:+.1f} |")
    lines.extend(["", "## 主案例配对", "",
                  f"moderate Mixed、种子 20261124 新增 {p['newly_hit']} 单，丢失 {p['lost_hit']} 单，"
                  f"净增 {p['net_hit_difference']} 单。Coverage 差值 {p['coverage_delta_pp']:+.4f} 个百分点，"
                  f"95% 区间 [{p['ci_low_pp']:+.4f}, {p['ci_high_pp']:+.4f}]。", "",
                  f"其余视图的区间以逐视图方式计算。37 个区间中有 {s['pointwise_intervals_including_zero']} 个包含 0。"
                  "配对抽样按订单首次符合资格日进行，6 周含最后一个仅 1 天的队列。", "",
                  "两个真实名额案例同时列出各策略实际未提醒池的名次，以及双方共同未提醒池的辅助名次。",
                  "最差视图、最差周、压力范围和所有退化结果见本目录 CSV。", ""])
    path.write_text("\n".join(lines), encoding="utf-8")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("run", type=Path)
    args = p.parse_args()
    run = args.run.resolve()
    if run.parent != HERE / "runs" or run in (FIT, PHASE1):
        raise ValueError("Use the independent stages 6–9 run directory")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.StreamHandler(), logging.FileHandler(run / "report.log", encoding="utf-8")])
    plan, h, _, env, _, _, _, selected = sealed_experiment()
    stress = read_json(run / "stress" / "stress.json")
    if stress["plan_sha256"] != h or stress["selection_sha256"] != selected:
        raise ValueError("Stress manifest out of scope")
    components = {item: verified_checkpoint(run / item)["files"] for item in (
        "stress", "paired_summary", "cases", "boundary_summary", "outage_summary")}
    sig = {"plan": h, "selected": selected, "environment": env, "inputs": components,
           "code": code_hashes("report_optimization.py", "stress_support.py")}
    checkpoint(run / "reports", sig, lambda out: publish(out, run, plan, stress))
    logging.info("Stages 6–9 reports sealed.")


if __name__ == "__main__":
    main()
