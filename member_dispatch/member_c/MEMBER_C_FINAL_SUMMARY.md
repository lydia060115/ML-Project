# Member C 最终成果总结

## 分工与研究问题

原 LaDe-P 部分完成 LightGBM、订单等权训练、Top-K 优化及噪声与中断鲁棒性，成果保留在原 `c` 分支。新增 Solomon 部分接收 B 的初始路线，使用 D 型服务后停顿，对原停顿车尚未执行且未锁定的风险订单进行转派。两条线使用不同数据集，未验证真实 LaDe 订单预测到转派的端到端表现。Solomon 的 C-H2 是动态运筹启发式。

## 方法与阶段工作

- Phase 0 核查 A 评分与约束、B 初始路线、D 延误机制，提出动态评分适配。
- Phase 1 建立可按时刻查询的执行轨迹和延误无转派参考，确认 224 条冻结回归。
- Phase 2 完成 Basic C。用可见状态和预测时间裕量找风险，枚举可行接手车和插位，保持接手车原顺序并选合计路线增量最小的可行动作。
- Phase 3 做风险排序、稀缺性、接手车未锁后缀重排和反事实诊断。
- Phase 4 建立 Basic-first 的固定 200 候选联合搜索，用精确前缀缓存提前排除不满足约束的候选，仍计入原预算。Development 上 C-H1 和 C-H2 同样挽救 127 单，完整联合评估 764,037→17；adaptive 少挽救 3 单，双触发叠加版 C-H3 少 10 单。保留精确固定预算的 C-H2 进入正式评估。
- Phase 5A 冻结策略、保留集、场景和证据。Phase 5B 在获正式授权后评估 14 个保留实例，完成全量独立重算与 552 条策略轨迹的确定性复跑。

## 独立评估结果

| 实验 | Baseline / Basic / H2 按时 | Basic / H2 挽救 | H2 对 Basic 净收益（95% CI） | H2 增加路程 |
|---|---:|---:|---:|---:|
| A，主要泛化 | 16,434 / 16,584 / 16,593 | 150 / 159 | +9 [5, 13] | +415.62 |
| B，同车同站受控 | 16,384 / 16,557 / 16,572 | 173 / 188 | +15 [8, 22] | +663.01 |

A 中 C-H2 比 Basic C 新挽救 10 单、共同挽救 149 单、失去 1 单，累计迟到少 476.87，返仓超限量少 128.85。P95 为 Basic C 14.64 ms、C-H2 32.17 ms。B 的对应新、同、失为 17、171、2。两策略的新增迟到、未服务、相对同事件延误基线的返仓超限新增或恶化，以及逻辑违规均为零。单次时延随环境和负载变化。本研究支持默认 Basic C，有后缀重排权限且可接受边际距离和开销时使用 C-H2。

推荐在小组报告呈现 [按时与累计迟到](phase5/results/heldout_v1/figures/02_service_and_tardiness.png)、[挽救与额外路程](phase5/results/heldout_v1/figures/06_rescue_distance_pareto.png)、[配对区间](phase5/results/heldout_v1/figures/08_cluster_bootstrap.png) 和 [RC204 联合成功案例](phase5/results/heldout_v1/web_cases/joint_success.json)。A 对接公开快照提案入口，网页读取 `web_cases` 的离线结果。冻结复现命令和字段见 [README](README.md) · [接入说明](DISPATCH_INTERFACE.md) · [最终评价报告](phase5/PHASE5_FINAL_EVALUATION_REPORT.md)。

## 中文组内通知

Member C 的 Solomon 动态转派已完成。主要保留集实验中，Basic C 挽救 150 单，C-H2 挽救 159 单，净增 9 单（95% CI [5, 13]），相对同事件延误基线均未新增迟到、未服务或返仓违规。建议组内默认用 Basic C，需要展示联合重排时切换 C-H2。A 可以接入 `next_proposal`，网页可读取随包发布的四个真实回放。LaDe-P 成果和 Solomon 评估分别汇报。

## English presentation

We evaluated dynamic pickup reassignment after a courier interruption using fixed Solomon routes from Member B. On the main held-out experiment, Basic C rescued 150 late orders, and exact fixed-budget C-H2 rescued 159. The net gain was nine on-time orders, with a paired instance-cluster bootstrap interval of five to thirteen. C-H2 reduced total tardiness further, with more distance and higher decision latency. Both policies passed the operational checks against the matched delayed baseline. We recommend Basic C as the default and C-H2 when unlocked route reordering is allowed and extra rescues justify the cost.
