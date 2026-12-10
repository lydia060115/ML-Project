# 任务书逐项验收

| 要求 | 状态 | 对应文件 | 实测验收证据 | 尚存局限 |
|---|---|---|---|---|
| 项目审计和历史保护 | 完成 | [证据](01_protocol/input_fingerprints.json) | 封存 27 项源输入，复核八个训练模型和既有历史成果。 | 原始数据保留在组内。 |
| 历史 Mixed 基线复现 | 完成 | [证据](02_validation/baseline_reproduction.json) | 共享窗重新预测的两个提交与已归档评分逐字节相同，A 三档复评分一致。 | 与新重拟合基线分别报告。 |
| 三个可解释对照和相同输入 | 完成 | [证据](02_validation/training_summary.json) | Clean 对 Mixed 研究受扰训练，两个候选各自对同一 Mixed Enhanced 基线。 | 两个候选各自单独拟合。 |
| 订单等权 | 完成 | [证据](02_validation/training_summary.json) | 按训练窗订单计数实现 N/(M×n)，权重均值 1，逐单总量误差约 5×10⁻¹⁴。 | 具体受益机制仍属描述性。 |
| LambdaRank 连续组及 NDCG | 完成 | [证据](02_validation/training_summary.json) | 240 树，截断 13，二值增益，保留全部训练组，同轮查询维度为区域和快照。 | 未知结局仅从辅助 NDCG 中排除。 |
| 窗口和标签可知规则 | 完成 | [证据](02_validation/window_audits.json) | 两个预定窗口各重拟合四模型。训练和验证订单交集为零，核对边界及未知结局。 | 窗口 1 先筛行再生成扰动。 |
| 冻结规则、四模型排名及退化 | 完成 | [证据](01_protocol/selection.json) | 四格 Maximin 与 Clean、Early 约束使用原整数比较。入选 order_weighted。 | 阈值和随机种子在结果前冻结。 |
| 36 视图压力测试 | 完成 | [证据](03_stress/complete_stress.csv) | 4 类、3 档、3 种子及 Clean 共 444 条总体记录，逐种子保留。 | 种子共用订单。 |
| 每周、最差视图、K=5 退化 | 完成 | [证据](03_stress/stress_weekly.csv) | 2664 条周记录，另有最差周与 tradeoff_views.csv。 | 末尾保留按实际日期计的短周。 |
| A 统一回放及三档预算 | 完成 | [证据](04_historical/historical_test_all.csv) | 复用原 A 候选和去重补位，覆盖分母、Precision 分母及中断当轮命中全部保存。 | Precision 与提前量均遵循 A 定义。 |
| 真实第 10 名额新增/丢失 | 完成 | [证据](05_diagnostics/slot_10_cases.csv) | moderate Mixed seed 20261124、K=10 各有一单实例，实际候选池与共同池名次均可追溯。 | 完整换位订单放本地或 Release。 |
| 跨界敏感性 | 完成 | [证据](05_diagnostics/boundary_aggregate.csv) | 两个窗口排除各自全部期初带入订单，四模型对同一缩减池完整重放。 | 覆盖全部预定选模视图。 |
| 验证按订单配对、Bootstrap | 完成 | [证据](05_diagnostics/validation_paired_by_view.csv) | 37 个逐视图区间，主配对新增 78、丢失 59 单，95% 区间 [-0.0949, +0.5658] pp。 | 主区间包含零，多场景无校正。 |
| 历史模型冻结和输入哈希 | 完成 | [证据](01_protocol/frozen_models.json) | 四个 Window 2 产物重新核对签名和哈希，训练截止 2022-08-20 00:00。 | 使用原模型字节，不新增拟合。 |
| 仅快照评分、先封存再开启结局 | 完成 | [证据](01_protocol/outcome_gate.json) | 20 份评分先封存。结局门控时间 2026-11-26T06:19:59.497+00:00。 | 评分文件放本地或 Release。 |
| 五场景历史结果及归档参照 | 完成 | [证据](04_historical/historical_test_all.csv) | 60 条重拟合记录，2,600,831 候选行和 8,170 超时单。归档结果在 archived_reference 表。 | Historical Test 为回溯比较。 |
| 历史配对和分周区间 | 完成 | [证据](04_historical/historical_test_pairs.csv) | 15 组，均 5,000 次有效抽样且新增减丢失满足命中恒等式。 | 循环截至 37 天，尾周两天。 |
| 新时期盲测条件 | 条件未触发 | [证据](FINAL_REPORT.md) | 现有任务包只有已经使用的 Historical Test 期。 | 待有未查看的新时期数据。 |
| 同机四线程测速 | 完成 | [证据](06_runtime/inference_benchmark.json) | 同一 100,000 行、4 线程、预热并轮换三次，保存样本哈希和每次耗时。 | 单机短测，未做速度显著性推断。 |
| 图表、分母及缩放注释 | 完成 | [证据](FIGURES.md) | 八张最终图及四张验证图，真实名额换位表与覆盖及提前覆盖差值图齐全。 | 压力总览明确标出 92%–96% 纵轴。 |
| 可复现自查及脚本入口 | 完成 | [证据](../README.md) | 已实跑各阶段，检查 README 命令语法与 15 个 CLI 入口，并重建清单及精简交付包。 | 未在另一干净检出或新机器独立执行完整冷启动。 |
| 交付清单及大文件约定 | 完成 | [证据](GITHUB_PREP.md) | 必要模型及精简结果列入建议清单，本地清单、完整评分和原始数据排除。 | 本轮为本地交付，发布须由组员确认。 |
