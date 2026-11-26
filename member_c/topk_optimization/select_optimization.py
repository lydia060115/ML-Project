"""Apply the frozen selection gate to complete paired validation cells."""

import csv
from fractions import Fraction
import logging
from statistics import mean

from audit_support import read_json, sha256, write_json
from optimization_support import METRICS, cases, checkpoint, code_hashes


NDCG = ["ndcg_at_10", "ndcg_at_10_mixed_groups"]
DISPLAY_NAMES = {"original": "Original C", "enhanced": "Enhanced C",
             "order_weighted": "Order-weighted C", "lambdarank": "LambdaRank C"}


def average(rows, key, denominator=None):
    if denominator:
        return mean(Fraction(row[key], row[denominator]) for row in rows)
    return mean(Fraction(row[key]) for row in rows)


def group_results(rows, plan):
    names = plan["selection"]["final_tie_order"]
    budgets = sorted([plan["replay"]["primary_budget"], *plan["replay"]["supplemental_budgets"]])
    splits = [w["id"] for w in plan["windows"]]
    keys = {(w, s, seed, m, k) for w in splits for s, seed in cases(plan, w) for m in names for k in budgets}
    lookup = {(r["window"], r["scenario"], r["seed"], r["model"], r["K"]): r for r in rows}
    if len(rows) != len(keys) or lookup.keys() != keys:
        raise ValueError("Evaluation grid incomplete, duplicated or contains nonplan cases")
    for w, s, seed, m, k in keys:
        cell = [lookup[w, s, seed, model, k] for model in names]
        for field in ("candidate_rows", "known_late", "ordered_key_sha256", "input_sha256"):
            if len({r[field] for r in cell}) != 1:
                raise ValueError(f"Unpaired {field} across models for {w} {s} {seed}")
    groups = {}
    for row in rows:
        key = (row["window"], row["scenario"], row["model"], row["K"])
        groups.setdefault(key, []).append(row)
    aggregates = []
    for (w, s, m, k), cell in groups.items():
        if len({r["known_late"] for r in cell}) != 1:
            raise ValueError("Coverage changed denominator across seed draws")
        aggregates.append({"window": w, "scenario": s, "model": m, "K": k,
                           "n_seeds": len(cell) if cell[0]["seed"] is not None else 0,
                           "known_late": cell[0]["known_late"],
                           **{metric: mean(r[metric] for r in cell) for metric in METRICS + NDCG}})
    return groups, aggregates


def rank_models(groups, plan):
    rule = plan["selection"]
    models = rule["final_tie_order"]
    windows = [w["id"] for w in plan["windows"]]
    k = rule["budget"]
    cells = [(w, s) for w in windows for s in rule["scenarios"]]
    base = {
        (w, s): max(average(groups[w, s, m, k], "identified_late", "known_late") for m in models[:2])
        for w, s in cells
    }
    limits = rule["constraints"]
    gate = rule["new_candidate_gate"]
    rankings = []
    for i, m in enumerate(models):
        margins = {(w, s): 100 * (average(groups[w, s, m, k], "identified_late", "known_late") - base[w, s])
                   for w, s in cells}
        clean = {
            w: 100 * (average(groups[w, "clean", m, k], "identified_late", "known_late")
                      - average(groups[w, "clean", "original", k], "identified_late", "known_late"))
            for w in windows
        }
        early = {
            w: 100 * (average(groups[w, "mixed_corruption", m, k], "early_hit_count", "known_late")
                      - average(groups[w, "mixed_corruption", "enhanced", k], "early_hit_count", "known_late"))
            for w in windows
        }
        checks = {f"{w}_clean": clean[w] >= limits["clean_coverage_min_delta_vs_original_pp"] for w in windows}
        checks.update({f"{w}_mixed_early": early[w] >= limits["mixed_early_coverage_min_delta_vs_enhanced_pp"]
                       for w in windows})
        minimum, avg = min(margins.values()), mean(margins.values())
        minimum_ok = minimum >= gate["minimum_delta_pp_gte"]
        mean_ok = avg > gate["mean_delta_pp_gt"]
        eligible = all(checks.values())
        alerts = mean(average(groups[w, s, m, k], "alerts") for w, s in cells)
        record = {
            "model": m, "all_guardrails_pass": eligible, "guardrails": checks,
            "clean_delta_vs_original_pp": {w: float(v) for w, v in clean.items()},
            "mixed_early_delta_vs_enhanced_pp": {w: float(v) for w, v in early.items()},
            "coverage_vs_best_control_pp": {f"{w}_{s}": float(v) for (w, s), v in margins.items()},
            "exact_coverage_vs_best_control_pp": {f"{w}_{s}": str(v) for (w, s), v in margins.items()},
            "min_delta_pp": float(minimum), "mean_delta_pp": float(avg), "mean_alerts": float(alerts),
            "exact_min_delta_pp": str(minimum), "exact_mean_delta_pp": str(avg),
            "minimum_gate_pass": minimum_ok if i >= 2 else None,
            "mean_gate_pass": mean_ok if i >= 2 else None,
            "new_candidate_eligible": i >= 2 and eligible and minimum_ok and mean_ok,
        }
        rankings.append(((not eligible, -minimum, -avg, alerts, i), record))

    ordered = [r for _, r in sorted(rankings, key=lambda item: item[0])]
    viable_new = next((r for r in ordered if r["new_candidate_eligible"]), None)
    viable_base = next((r for r in ordered if r["model"] in models[:2] and r["all_guardrails_pass"]), None)
    winner = (viable_new or viable_base or {"model": "original"})["model"]
    method = ("new_candidate" if viable_new else "feasible_baseline_fallback"
              if viable_base else "original_fallback_no_feasible_baseline")
    for rank, r in enumerate(ordered, 1):
        excluded = [f"guardrail_failed:{key}" for key, passed in r["guardrails"].items() if not passed]
        if r["minimum_gate_pass"] is False:
            excluded.append("negative_minimum_delta")
        if r["mean_gate_pass"] is False:
            excluded.append("nonpositive_mean_delta")
        if r["model"] != winner and not excluded:
            excluded.append("lower_preference_under_frozen_selection")
        r.update(rank=rank, selected=r["model"] == winner, reasons=excluded)
    return {"winner": winner, "decision": method, "ranking": ordered,
            "stronger_baseline_coverage": {f"{w}_{s}": float(v) for (w, s), v in base.items()},
            "arithmetic": "Coverage, deltas, gate and comparisons use exact fractions of integer counts."}


def comparison_rows(aggregate):
    keyed = {(r["window"], r["scenario"], r["K"], r["model"]): r for r in aggregate}
    pairs = [("original", "enhanced"), ("enhanced", "order_weighted"), ("enhanced", "lambdarank")]
    rows = []
    for (w, s, k, m), item in keyed.items():
        for baseline, candidate in pairs:
            if m != candidate:
                continue
            ref = keyed[w, s, k, baseline]
            changes = {metric: item[metric] - ref[metric] for metric in METRICS + NDCG}
            rows.append({"window": w, "scenario": s, "K": k, "baseline": baseline,
                         "candidate": candidate, "known_late": item["known_late"], **changes})
    return rows


def write_csv(path, records):
    if not records:
        raise ValueError("Cannot publish an empty result table")
    with path.open("x", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(records[0]))
        writer.writeheader()
        writer.writerows(records)


def human_summary(path, selection, aggregate, comparisons):
    header = """# 阶段 2–5 结果

逐种子、三档预算和完整指标见 `validation_by_seed.csv` 和 `validation_aggregate.csv`。
跨种子表对同一批订单的各次扰动等权平均，提前量列为各视图中位数的平均。
Coverage 和 Early Coverage 的分母为窗口 1 的 4,006 单、窗口 2 的 7,218 单。

"""
    lines = [header, f"入选 **{DISPLAY_NAMES[selection['winner']]}**。规则结果 `{selection['decision']}`。\n",
             "## K=10 汇总\n",
             "| 窗口 | 视图 | 模型 | 命中 | 提醒 | Coverage | Precision | 中位提前量（分钟） | Early Coverage | NDCG@10 |",
             "|---|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    for r in aggregate:
        if r["K"] != 10:
            continue
        lines.append(f"| {r['window']} | {r['scenario']} | {DISPLAY_NAMES[r['model']]} | {r['identified_late']:,.1f} | "
                     f"{r['alerts']:,.1f} | {r['known_late_coverage']:.5%} | {r['known_alert_precision']:.5%} | "
                     f"{r['median_lead_minutes']:.1f} | {r['early_coverage_60min']:.5%} | {r['ndcg_at_10']:.6f} |")
    lines.extend(["", "## 选模排名\n",
                  "| 排名 | 模型 | 最小增量（百分点） | 平均增量（百分点） | 全部约束通过 | 原因 |",
                  "|---:|---|---:|---:|---|---|"])
    for r in selection["ranking"]:
        reasons = " / ".join(r["reasons"]) if r["reasons"] else "选中"
        lines.append(f"| {r['rank']} | {DISPLAY_NAMES[r['model']]} | {r['min_delta_pp']:+.6f} | "
                     f"{r['mean_delta_pp']:+.6f} | {r['all_guardrails_pass']} | {reasons} |")
    lines.extend(["", "## 两窗对照与 K=5 提前量\n",
                  "| 窗口 | 视图 | 对照 → 候选 | ΔK10 Coverage（百分点） | ΔK10 Early（百分点） | ΔK10 提醒 | ΔK10 Precision（百分点） | ΔK10 NDCG | ΔK5 中位提前量（分钟） | ΔK5 Early（百分点） |",
                  "|---|---|---|---:|---:|---:|---:|---:|---:|---:|"])
    lookup = {(r["window"], r["scenario"], r["baseline"], r["candidate"], r["K"]): r for r in comparisons}
    for r in comparisons:
        if r["K"] != 10:
            continue
        short = lookup[r["window"], r["scenario"], r["baseline"], r["candidate"], 5]
        lines.append(f"| {r['window']} | {r['scenario']} | {DISPLAY_NAMES[r['baseline']]} → {DISPLAY_NAMES[r['candidate']]} | "
                     f"{r['known_late_coverage']*100:+.5f} | {r['early_coverage_60min']*100:+.5f} | "
                     f"{r['alerts']:+.1f} | {r['known_alert_precision']*100:+.5f} | {r['ndcg_at_10']:+.6f} | "
                     f"{short['median_lead_minutes']:+.1f} | {short['early_coverage_60min']*100:+.5f} |")
    lines.extend(["", "NDCG@10 衡量已知结局快照在单轮内的相对次序，Coverage 衡量跨轮去重后的唯一超时订单。",
                  "本轮两个验证窗及其扰动种子提供描述性证据，完整压力测试和配对统计留待后续阶段。", ""])
    path.write_text("\n".join(lines), encoding="utf-8")


def select_and_publish(run, plan, plan_hash, rows, historical):
    groups, aggregate = group_results(rows, plan)
    selection = rank_models(groups, plan)
    comparisons = comparison_rows(aggregate)
    assessments = sorted(run.glob("window_*/evaluations/*/*/evaluation.json"))
    audits = sorted(run.glob("window_*/data/clean/audit.json"))
    models = sorted(run.glob("window_*/models/*/training.json"))
    training = [{"window": x.parents[2].name, **read_json(x)} for x in models]
    if set(historical) != {"original", "enhanced"} or len(models) != 8 or len(assessments) != 48 or len(audits) != 2:
        raise ValueError("Missing model, validation checkpoint, or archive comparison")
    signature = {"plan": plan_hash, "code": code_hashes("select_optimization.py", "optimization_support.py"),
                 "inputs": {p.relative_to(run).as_posix(): sha256(p) for p in assessments + audits + models +
                            sorted(run.glob("window_*/historical_baseline_comparison/*/comparison.json"))}}

    def publish(out):
        write_json(out / "selection.json", {"experiment_plan_sha256": plan_hash, **selection})
        write_json(out / "validation_by_seed.json", rows)
        write_csv(out / "validation_by_seed.csv", rows)
        write_csv(out / "validation_aggregate.csv", aggregate)
        write_csv(out / "model_comparisons.csv", comparisons)
        write_json(out / "historical_refits.json", historical)
        write_json(out / "training_summary.json", training)
        write_json(out / "window_audits.json", [read_json(x) for x in audits])
        human_summary(out / "results.md", selection, aggregate, comparisons)

    checkpoint(run / "results", signature, publish)
    logging.info("Frozen selection %s, selected %s. Stage 5 is complete.", selection["decision"], selection["winner"])
