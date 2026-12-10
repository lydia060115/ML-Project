"""Render the final scientific report, group brief and README from measured data."""

from statistics import mean


MODELS={
    "original":"Refitted Original C","enhanced":"Refitted Enhanced C",
    "order_weighted":"Order-weighted C","lambdarank":"LambdaRank C",
}
SCENARIOS={"clean":"Clean","noise_only":"Noise Only","missing_only":"Missing Only",
           "outage_only":"Outage Only","mixed":"Mixed"}


def data_tables(historical,stress,selection,timing):
    h=historical["rows"]
    mapping={(r["scenario"],r["K"],r["model"]):r for r in h}
    lookup=lambda scene,k,model:mapping[(scene,k,model)]
    pair={(r["scenario"],r["K"]):r for r in historical["pairs"]}
    full_k10=["| 场景 | "+" | ".join(MODELS.values())+" |",
              "|---|"+"---:|"*4]
    by_scene=["| 场景 | 两者 Coverage | Δ Coverage | Δ Early | 新增 / 丢失 | Δ 提醒 | Δ Precision | 中位提前量 | 95% 配对区间 |",
              "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for scene,label in SCENARIOS.items():
        full_k10.append("| "+label+" | "+" | ".join(f"{lookup(scene,10,m)['known_late_coverage']:.4%}" for m in MODELS)+" |")
        e=lookup(scene,10,"enhanced")
        w=lookup(scene,10,"order_weighted")
        p=pair[(scene,10)]
        by_scene.append(f"| {label} | {e['known_late_coverage']:.4%} → {w['known_late_coverage']:.4%} | "
                        f"{p['coverage_delta_pp']:+.4f} | {p['early_delta_pp']:+.4f} | {p['newly_hit']} / {p['lost_hit']} | "
                        f"{w['alerts']-e['alerts']:+,d} | "
                        f"{100*(w['known_alert_precision']-e['known_alert_precision']):+.4f} | "
                        f"{e['median_lead_minutes']:g} → {w['median_lead_minutes']:g} min | "
                        f"[{p['ci_low_pp']:+.4f}, {p['ci_high_pp']:+.4f}] |")
    overall=["| K | Δ Coverage | Δ Early | Δ Precision | Δ 提醒 | Δ 中位提前量（分钟） |",
             "|---:|---:|---:|---:|---:|---:|"]
    for k in [5,10,20]:
        rows=[(lookup(s,k,"enhanced"),lookup(s,k,"order_weighted")) for s in SCENARIOS]
        changes=[mean(w[key]-e[key] for e,w in rows) for key in (
            "known_late_coverage","early_coverage_60min","known_alert_precision","alerts","median_lead_minutes")]
        overall.append(f"| {k} | {100*changes[0]:+.4f} | {100*changes[1]:+.4f} | "
                       f"{100*changes[2]:+.4f} | {changes[3]:+,.1f} | {changes[4]:+.1f} |")
    speed=["| 模型 | 第 1/2/3 次（秒） | 中位数（秒） | 行/秒 | 模型字节 | 树数 | 拟合秒数 |",
           "|---|---:|---:|---:|---:|---:|---:|"]
    for x in timing["models"]:
        attempts=" / ".join(f"{x[f'measurement_{i}_seconds']:.3f}" for i in (1,2,3))
        speed.append(f"| {MODELS[x['model']]} | {attempts} | {x['median_seconds']:.4f} | "
                     f"{x['snapshots_per_second']:,.0f} | {x['model_bytes']:,} | {x['trees']} | "
                     f"{x['training_seconds']:.2f} |")
    return lookup,pair,{"test_coverage":"\n".join(full_k10), "core_comparison":"\n".join(by_scene),
                       "budgets":"\n".join(overall),"timing":"\n".join(speed)}


def key_points(lookup,pair,stress,ranking,timing):
    h10=[pair[(s,10)] for s in SCENARIOS]
    inc=sum(p["coverage_delta_pp"]>0 for p in h10)
    dec=sum(p["coverage_delta_pp"]<0 for p in h10)
    change=mean(p["coverage_delta_pp"] for p in h10)
    enhanced_gain=mean(100*(lookup(s,10,"enhanced")["known_late_coverage"]-
                            lookup(s,10,"original")["known_late_coverage"]) for s in SCENARIOS)
    ranker_gain=mean(100*(lookup(s,10,"lambdarank")["known_late_coverage"]-
                          lookup(s,10,"enhanced")["known_late_coverage"]) for s in SCENARIOS)
    ranker_below=sum(lookup(s,10,"lambdarank")["identified_late"]<lookup(s,10,"enhanced")["identified_late"]
                     for s in SCENARIOS)
    train={m:100*(lookup("clean",10,m)["known_late_coverage"]-lookup("mixed",10,m)["known_late_coverage"])
           for m in MODELS}
    n=stress["overall_weighted_minus_enhanced"]["10"]
    a=stress["paired_primary"]
    best=ranking["ranking"][0]
    speed={r["model"]:r["median_seconds"] for r in timing["models"]}
    cost=100*(speed["order_weighted"]/speed["enhanced"]-1)
    pointwise=[p for p in h10 if not p["includes_zero"]]
    mixed=pair["mixed",10]
    missing=pair["missing_only",10]
    return [
        f"**受扰训练。** 在 Historical Test 的五场景 K=10 等权均值下，重拟合 Enhanced 相对重拟合 Original 的 "
        f"Coverage 差值为 {enhanced_gain:+.4f} 个百分点。完整逐场景数据保留在正式表里。",
        f"**订单等权。** 两窗选模的最小和平均增量分别为 {best['min_delta_pp']:+.4f} 和 "
        f"{best['mean_delta_pp']:+.4f} 个百分点。Validation 压力测试的 K=10 平均 Coverage、Early Coverage "
        f"差值为 {n['mean']['delta_known_late_coverage']:+.4f}、{n['mean']['delta_early_coverage_60min']:+.4f} 个百分点，"
        f"{n['coverage_negative']} 个扰动视图退化。Historical Test 五场景中 {inc} 个改善、{dec} 个退化，"
        f"等权平均为 {change:+.4f} 个百分点。Mixed 的 Coverage、Early Coverage 分别 "
        f"{mixed['coverage_delta_pp']:+.4f}、{mixed['early_delta_pp']:+.4f} 个百分点，"
        f"Missing Only 的 Coverage 为 {missing['coverage_delta_pp']:+.4f} 个百分点。",
        f"**同轮排序。** LambdaRank 的 Historical Test K=10 Coverage 在 {ranker_below}/5 个场景低于 Enhanced，"
        f"五场景平均差值 {ranker_gain:+.4f} 个百分点。Validation 选模阶段还触发窗口 2 Clean 和 Mixed Early 约束。",
        "**干净至混合输入。** Historical Test K=10 的 Coverage 下降（百分点）为 "
        + "，".join(f"{MODELS[m]} {train[m]:.4f}" for m in MODELS)+"。",
        f"**推理。** 本机实测 Order-weighted 相对 Enhanced 的中位用时变化为 {cost:+.2f}%。"
        "订单权重只用于训练。线上特征处理仍是原七项，当前单机三次计时只说明本次测量。",
        f"**统计边界。** Validation 主配对 95% 区间为 [{a['ci_low_pp']:+.4f}, {a['ci_high_pp']:+.4f}] 个百分点，"
        f"包含零。Historical Test 的五个 K=10 逐场景区间有 {len(pointwise)} 个不包含零，区间均按场景单列。"
    ]


def limitations():
    return [
        "Historical Test 是 2022-09-25 至 10-31 的已用历史时期。当前评分先封存再开启结局，只保证本轮程序顺序，该时期仍是回溯评估。",
        "随机缺失在 Validation 压力测试中出现两次订单等权 Coverage 退化。K=10 的验证中位提前量缩短与 Early Coverage 提升同时发生，两者衡量的订单集合不同。",
        "Validation 主案例的区间包含零。7 天块有效独立性受时序相关和有限时间块约束，历史与验证多场景区间均未调整多重比较。扰动种子共享订单，禁止将其作为独立数据集叠加样本。",
        "重新分配训练权重的幅度已核验。换位案例区分实际未提醒池与共同池排序，特征分组差异属于描述性关联，无法证明订单受益机制。",
        "NDCG@10 评估单轮已知标签候选的排序，订单级 Coverage 依赖跨轮去重、补位和预算。本次 LambdaRank 是一个固定配置，结论仅适用于这个实现与现有数据。",
        "扰动由模拟器设定。两套依赖环境间造成旧输入生成差异的单一依赖尚未分离，已锁定可逐行复现的生成环境。",
        "当前没有可验证的未查看时期。若小组获得新时期，可以复用冻结方案另作盲测。"
    ]


def build_report(historical,stress,selection,timing,case,boundary):
    lookup,pair,tables=data_tables(historical,stress,selection,timing)
    points=key_points(lookup,pair,stress,selection,timing)
    anchor=[r for r in historical["paired_weeks"] if r["scenario"]=="mixed" and r["K"]==10]
    worst=min(anchor,key=lambda t:t["coverage_delta_pp"])
    focal=pair["mixed",10]
    begin=[
        "# Member C 最终研究报告","",
        "LaDe-P 上海取件。每区域每半小时按预算选择待取候选，每订单在整期最多提醒一次。"
        "以订单级 Coverage 和记为至少 60 分钟的 Early Coverage 衡量预警效果。",
        "", "## 研究发现","",
        *[f"- {point}" for point in points],"",
        "## Historical Test 五场景","",
        "2022-09-25 至 10-31，K=10，每场景 8,170 个已知超时订单。以下比较使用四个 Window 2 重拟合模型。"
        "归档基线另列于 Historical Test 目录。", "", tables["test_coverage"],"",
        "Coverage、Early Coverage 和 Precision 差值为百分点。提醒差值为条数，中位提前量以分钟计。","",
        tables["core_comparison"],"",
        "## 三档预算","",
        "以下为 Order-weighted 减去重拟合 Enhanced 的五场景等权均值。每个场景复用同一批历史订单。","",
        tables["budgets"],"",
        "## 逐单与区间","",
        f"Historical Test Mixed、K=10 共同命中 {focal['both_hit']:,} 单、共同漏报 {focal['both_miss']:,} 单，"
        f"新增 {focal['newly_hit']} 单、丢失 {focal['lost_hit']} 单，净差 {focal['net_hit_difference']:+d} 单。"
        f"Early Coverage 的新增 / 丢失为 {focal['early_newly_hit']} / {focal['early_lost_hit']} 单。"
        f"Mixed 最差首次入组周从 {worst['start_inclusive']} 开始，分母 {worst['known_late']:,}，"
        f"Coverage 差 {worst['coverage_delta_pp']:+.4f} 个百分点。",
        "与 B 一致，每场景与预算以种子 42 做 5,000 次成对循环 7 天重采样，按首次符合资格日聚合，"
        "截齐 37 天。最后一周是两日队列。15 个区间均为逐场景预算区间。","",
        "## 验证诊断","",
    ]
    for c in case["cases"]:
        begin.append(f"- {c['case']} 订单 {c['order_id']}，区域 {c['region_id']}，{c['snapshot']}。"
                     f"实际动态名次 {c['enhanced_dynamic_rank']} → {c['order_weighted_dynamic_rank']}，"
                     f"共同未提醒池辅助名次 {c['enhanced_common_rank']} → {c['order_weighted_common_rank']}。")
    for w in boundary["pools"]:
        begin.append(f"- {w['window']} 移除 {w['removed_orders']} 个期初带入订单，并用 A 重新分配名额，"
                     f"已知超时分母 {w['full_known_late']:,} → {w['reduced_known_late']:,}。")
    begin+=["","## 推理成本","",
            f"{timing['hardware']['cpu']}，{timing['hardware']['physical_memory_bytes']/1024**3:.1f} GiB。"
            "同一批等距抽取的 100,000 条 Historical Mixed 快照，4 线程，预热后轮换三次，含特征处理。", "",
            tables["timing"],"","## 局限性","",*[f"- {a}" for a in limitations()],""]
    return "\n".join(begin)


def group_brief(historical,stress,selection,timing):
    lookup,pair,tables=data_tables(historical,stress,selection,timing)
    return "\n".join([
        "# 小组速览｜Member C","",
        "Order-weighted C 按 Validation 冻结规则入选。下列结果来自同一批已知超时订单和原版 A Grader。"
        "Historical Test 为回溯时期。","",
        *[f"- {p}" for p in key_points(lookup,pair,stress,selection,timing)],"",
        "## Historical Test，K=10，分母 8,170","",tables["test_coverage"],"",
        "## Order-weighted 与重拟合 Enhanced","",tables["core_comparison"],"",
        "Coverage、Early Coverage、Precision 和区间单位为百分点。", "",
    ])
