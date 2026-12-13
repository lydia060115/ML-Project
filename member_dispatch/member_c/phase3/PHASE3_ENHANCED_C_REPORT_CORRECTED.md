> Reading copy with the omitted-candidate link corrected on 2026-12-12. The original report remains unchanged because it is a frozen Phase 5 dependency. See [integration instructions](../../../docs/DISPATCH_REPRODUCTION.md).

# Phase 3 · Enhanced C 稀缺性与局部重排

DS4023 Machine Learning｜Member C｜2026-11-29（北京时间）

## 1. 结论

**Basic C 仍是固定顺序下的推荐基线。** C-Risk、C-S1、C-S2 均挽救 113 单，比 Basic C 少 5 单。**C-S3 在开发集上的按时率与累计迟到最好**，挽救 124 单，较 Basic C 新挽救 17 单、失去 11 单、净增 6 单。其额外路程比 Basic C 多 **466.00**，决策 P95 从 **22.31 ms** 增至 **200.61 ms**。在观察到的挽救与距离权衡上，Basic C 的每单挽救成本最低，为 **22.49**，C-S3 为 **25.16**。

13 次已提交的局部重排各直接挽救一单，说明扩大动作空间可以修复部分简单插入失败。不过 C-S3 需要允许接手车重排未执行后缀，属于待确认的探索性策略。固定顺序实验没有证实按风险重排候选或保留 Slack 能增加挽救数。本阶段只完成 Development 比较。

## 2. 冻结、边界与复现

在独立的 `D:/ml_project/member_dispatch/member_c/phase3` 内开发。A/B/D 使用 Phase 1 锁定的三个提交 `9fa40c67dbdf2e0ea9c01c725d521d3dbe88cebc`、`3b17757b9293e95535f925e109efcbe9277f128a`、`7e0fd75ce2d0d0855ca95ad346871f1f8d1aa6ac`。B 的路线、D 种子 1 事件、42 个 Development 实例及 126 个延误场景全部沿用。14 个 Held-out 实例只参加 224 个无转派身份回归。此前 Phase 1 已查看过全量聚合基线，保留集的策略结果仍未运行。原 LaDe-P、A/B/D 与 Phase 0–2 既有文件的 **10,444** 份 SHA-256 匹配，`c` 的 HEAD 和 Git diff 检查通过，未提交、推送或合并。[参数配置](config.json) · [运行来源与哈希](results/enhanced_v1/provenance.json) · [保护核验](results/enhanced_v1/protection_verification.json)

Phase 2 `frozen_risk_cohorts.jsonl` 的 SHA-256 与归档完全一致，全策略直接复用它。`c-dynamic-v1`、`1e-7` 容差、锁定前缀、累计取货、原部署车池和每单一次均保持原义。停顿开始、每 10 单位及结束触发，释放同刻先更新状态。仍在停顿时用当前时刻加 30 估计释放。任何在线策略都只接收公开观测，策略之外的评估器独立重放、评分及归因。没有参数搜索，也没有运行额外种子。时长和路程是 Solomon 原单位。

在报告目录使用新输出路径复现。正式运行先校验诊断配置哈希并执行测试及回归。

```powershell
python -X utf8 -B counterfactual.py --out results/counterfactual_rerun
python -X utf8 -B run_phase3.py run --diagnosis results/counterfactual_rerun/summary.json --out results/enhanced_rerun
python -X utf8 -B run_phase3.py repeat --out results/enhanced_rerun
python -X utf8 -B visualize_phase3.py --results results/enhanced_rerun
```

## 3. 四种候选如何复用已验收接口

| 策略 | 排序与动作 |
|---|---|
| C-Risk | 按预计迟到降序、截止升序、原路线位置与订单 ID 排序。所有简单插位沿用 Phase 2 的 `choose()` / `assess()`，在可行插位中取两车最小合计距离，沿用稳定车 ID 与插位平局规则。每次提交刷新预测。额外审计确认该策略没有在同一时刻最终采用此前因无可行插位而跳过的订单 |
| C-S1 | 对可行订单按可接手车数 `V_i`、可行插位数 `F_i` 升序排序，然后使用 C-Risk 的次序。`V_i=0` 的订单等待后续状态或时钟变化。所有候选在每次提交后从新状态重算 |
| C-S2 | 继承 C-S1 的订单排序。预算为 `delta_min + 0.10 × abs(delta_min)`（只加冻结的数值容差），预算内最大化接手车的最小 Slack，即全部未完成订单的 `due − ETA_start` 与返仓 `due − ETA_return` 的最小值。之后按增量距离、车辆 ID、插位确定性选定。`delta_min=0` 时只允许数值等价，负值时按绝对值确定允许上浮，当前预算未优化 |
| C-S3 | 只有当前订单无简单可行插位时，才为接手车搜索一个 Relocate 或 Swap 加上该单的插入。对这种订单，用找到的联合候选计其 `V_i/F_i`；其他订单仍按简单插入。继续应用 C-S2 的距离与 Slack 规则。不动供车顺序（只删除被转订单），不动接手车已执行或已锁动作。每次联合提交以同一状态版本校验两车和订单守恒 |

`enhanced.py` 复用 `eta.predict()`、Phase 2 约束与 `public_state()`，`joint.py` 使用 Phase 2 的 `splice()` 仅替换可编辑后缀。联合候选以升序下标交错生成 Relocate/Swap，插位从低到高去重，**每订单、每接手车最多评估 200 个唯一联合后缀**。先排除容量超限及从当前承诺点直达目标也迟到的接手车，简单插入完整枚举。只有在两辆车的新状态均验证成功后才发布一个新版本，错误或旧版本不会留下中间修改。所有策略都维持原事件车辆、站点、时刻、时长和部署车数。

## 4. 六策略配对实验

全部 126 组、12,600 单。挽救统计以同一 Delayed Baseline 最终迟到或未服务的 396 个订单为分母。Phase 2 的冻结风险队列含 494 单，覆盖这 396 个失败订单，因此本轮风险队列挽救率与整体挽救率相等。宏平均排除零分母，微平均按总分子分母。所有策略新引入的迟到、未服务、新增返仓超限、相对 Delayed Baseline 的既有返仓超限恶化和逻辑违规均为 **0**。这仍允许相对 Basic C 丢掉个别已挽救订单或使某辆车的返仓表现变差。

| 策略 | 挽救（直接 / 间接） | 挽救率微 / 宏 | 按时率 | 累计迟到 | 返仓超限车次 / 总量 | 额外路程 | 每单成本 | 决策 P95 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Delayed Baseline | 0（0 / 0） | 0.00% / 0.00% | 96.86% | 20,101.19 | 42 / 2,293.80 | 0.00 | — | — |
| Basic C | 118（105 / 13） | 29.80% / 31.45% | 97.79% | 14,493.39 | 28 / 1,388.54 | 2,653.96 | 22.49 | 22.31 ms |
| C-Risk | 113（102 / 11） | 28.54% / 30.91% | 97.75% | 14,722.91 | 28 / 1,385.81 | 2,686.56 | 23.77 | 23.14 ms |
| C-S1 | 113（102 / 11） | 28.54% / 30.91% | 97.75% | 14,722.91 | 28 / 1,385.81 | 2,669.63 | 23.63 | 23.43 ms |
| C-S2 | 113（102 / 11） | 28.54% / 30.91% | 97.75% | 14,707.71 | 28 / 1,385.81 | 2,696.88 | 23.87 | 23.40 ms |
| C-S3（探索） | 124（112 / 12） | 31.31% / 34.34% | 97.84% | 14,023.27 | 28 / 1,389.29 | 3,119.96 | 25.16 | 200.61 ms |

各策略的转派次数依次为 0、118、115、115、116、122。所有策略同样使用 B 的固定车队，距离合计为 Delayed Baseline 的 146,104.20 加表中增量。无挽救时单场景每单成本为 `null`。运行 P50 / P95 / Max 全部保存在正式汇总，C-S3 的 P50 约 2.13 ms、Max 约 1.52 s，比较 Basic C 的 P50 约 3.36 ms、Max 约 89.17 ms。Basic C 使用同机 Phase 2 的存档耗时，新增策略计时包括候选扫描和状态更新，排除 JSON 文件写入，属于本机观测。

| 配对比较 | 按时数改善 / 持平 / 恶化 | 净挽救变化 | 累计迟到变化 | 距离变化 |
|---|---:|---:|---:|---:|
| Basic C → C-Risk | 0 / 124 / 2 | −5 | +229.52 | +32.60 |
| C-Risk → C-S1 | 0 / 126 / 0 | 0 | 0.00 | −16.94 |
| C-S1 → C-S2 | 0 / 126 / 0 | 0 | −15.20 | +27.26 |
| C-S2 → C-S3 | 11 / 115 / 0 | +11 | −684.44 | +423.08 |
| Basic C → C-S1 | 0 / 124 / 2 | −5 | +229.52 | +15.66 |
| Basic C → C-S2 | 0 / 124 / 2 | −5 | +214.31 | +42.92 |
| Basic C → C-S3 | 10 / 114 / 2 | +6 | −470.13 | +466.00 |

相对延误 Baseline，Basic C、C-Risk、C-S1、C-S2 都是 57 / 69 / 0，C-S3 是 61 / 65 / 0。相对 Basic C，C-Risk/C-S1/C-S2 各新挽救 6 单、丢掉 11 单、共同挽救 107 单；C-S3 新挽救 17 单、丢掉 11 单，共同挽救 107 单。C-S3 相对 Basic C 的累计迟到分布为 12 / 108 / 6，返仓超限量分布为 1 / 123 / 2。返仓最小总超限量由 C-Risk、C-S1、C-S2 并列取得。分档下 Basic C 挽救 23 / 46 / 49，C-Risk、C-S1、C-S2 均为 23 / 45 / 45，C-S3 为 25 / 47 / 52。C-S3 仍在 RC2 120 档比 Basic C 低 0.17 个百分点，收益具有场景差异。[各档各族汇总](results/enhanced_v1/summary.csv) · [逐场景配对指标](results/enhanced_v1/paired_metrics.csv) · [模块间比较](results/enhanced_v1/pairwise_summary.json) · [逐单挽救集合](results/enhanced_v1/rescue_sets_by_scenario.jsonl)

## 5. 反事实与改进机制

**Basic C 的资源竞争确有实例，但排序本身未提高服务。** 先行诊断找到 27 个同时有多个可行风险单的快照，13 个改变首单后存在一次额外可行转派。其中 4 个快照的另一个风险单确实与首单争用唯一接手车。只换首订单的插位未观察到单独增加第二转派的证据。C-S1 共改变 12 次风险排序的队首，选择了 69 个唯一接手车订单、实际挽救其中 58 单，均与 C-Risk 数量相同。C-S1 与 C-Risk 在全部 126 个场景中按时数、累计迟到及返仓超限量相同，累计距离少 16.94。不能由已观察的资源竞争推断该优先级能在实际轨迹中普遍避免抢占。[先行诊断](COUNTERFACTUAL_DIAGNOSIS.md)

**保留 Slack 有实测裕量变化，后续挽救机会未增加。** C-S2 有 5 次选项与最短插位不同，预测最小裕量合计多 29.99，立即多走 1.23。用同一观测状态对两个选择重算后续简单插位，没发现只在 Slack 选项下可行并被执行的后续单。最终相对 C-S1 少 15.20 累计迟到、多 27.26 路程，按时和返仓指标持平。直接选择的成本和全程路径变化分别记录，后者也包含后续重新决策。

**局部重排确实扩展可行空间，代价主要在尾延迟。** 完整实验有 2,633 个触发兜底的订单-决策探查，17 次找到可行联合插位，对应 **16 个去重订单-场景**。共评估 493,686 个 Relocate 和 410,556 个 Swap，可行 32 与 11 个。最终执行 9 次 Relocate、4 次 Swap，13 单均实际按时且在延误基线中失败。4,025 次接手车扫描耗尽上限，至少一个车耗尽的去重订单-场景为 263 个。另有 145 个订单-场景曾在某时点被当前的容量或目标直达时限下界排除所有可接手车，这种证明只对该公开状态有效。未搜索完的分支不能称为无解。C-S3 的 P95 约为 Basic C 的九倍，迭代前优先减少无效探查并监测最坏决策延迟。[候选计数与剪枝](results/enhanced_v1/mechanisms.json) · [订单级去重与实际裕量](results/enhanced_v1/mechanism_verification.json)

**Phase 2 的七个成本场景和十三笔原本按时的转派。** 七例下 C-Risk/C-S1/C-S2 和 Basic C 都是 0 挽救、总计多走 92.31。C-S3 只在 R107/120 多挽救一单，七例总额外路程 106.33。十三笔原本按时的动作逐笔单独禁用并用相同历史与策略继续真实回放，13 个分支的挽救集合均不变，没有发现该动作对间接挽救有必需贡献。12 个分支距离下降，1 个反而多走；2 个分支的累计迟到增加，说明原动作仍可能缩短别的迟到单。逐个分支路程差之和为 −185.64，不能当作同时去除的效果或在线规则。[七例逐项结果](results/enhanced_v1/phase2_zero_rescue_cost_cases.csv) · [逐笔独立禁用回放](results/enhanced_v1/baseline_ontime_transfer_counterfactuals.jsonl)

## 6. 代表案例

完整的决策、原始事件、车队轨迹、逐单集合和路线可从 [代表案例 JSON](results/enhanced_v1/representative_cases.json) 复查。

| 机制 | 实例 | 实际结果 |
|---|---|---|
| 稀缺排序 | RC203 / 30，`sc-7708af667952e5974576` | `t=380.85`，有唯一接手车的 66 排到风险顺序首位的 68 前。C-S1 与 C-Risk 都挽救 4 单，C-S1 多走 93.43，C-Risk 多走 114.38，节省 20.96。全量没有稀缺排序同时增加按时数的案例 |
| Slack 成本 | C201 / 30，`sc-a3b9bb0863181d1195fa` | `t=2,972.43`，90 由 `b:2` 转出。C-S1 的最短动作接手车为 `b:1`，实际 3,119.00 服务。C-S2 选 `b:0`，实际 3,183.65 服务，订单截止 3,279。接手路线预测最小裕量从备选的 78.72 提高到 79.02，多走 0.82，无额外挽救 |
| 联合重排 | RC208 / 120，`sc-1fcaf2ce4daccec77ee8` | `t=556.64`，`b:1` 的 57 无简单可行插位。`b:0` 在未锁后缀交换 60 与 3，再将 57 插至第 2 个零基位置。实际服务从 724.41 提前到 678.74，满足截止 686。累计迟到 463.71 → 412.68，额外路程 +146.02。两车返仓时刻分别为 924.98 和 859.90 |
| 相对 Basic C 恶化 | RC201 / 120，`sc-7a7bbdc76b4ee7f7f4b1` | C-Risk 首轮先转 50，Basic C 先转 6。C-Risk 实际挽救 50、54 共 2 单，Basic C 为 3、6、32、46、54、96 共 6 单。净少 4 单、累计迟到多 159.76、路程多 53.76 |

## 7. 验收、文件和图表

- 18 项 Phase 1、23 项 Phase 2、18 项 Phase 3 单元测试全部通过。224 个无转派回归和 126 个 Basic C 冻结指纹逐项匹配。四个候选策略在**独立进程**复跑，候选、动作和最终轨迹共 **504** 个指纹逐项相同，耗时除外。相同公开历史但不同真实未来停顿的四种策略均产生相同释放前决策。[Phase 1 测试](results/enhanced_v1/test_phase1.json) · [Phase 2 测试](results/enhanced_v1/test_phase2.json) · [Phase 3 测试](results/enhanced_v1/test_phase3.json) · [224 个回归](results/enhanced_v1/phase1_regression.json) · [Basic C 回归](results/enhanced_v1/basic_c_regression.json) · [独立复跑](results/enhanced_v1/independent_repeat.json)
- 原始输出包括 756 组策略场景指标、882 组模块对比、504 份候选策略新轨迹。Basic C 与 Delayed Baseline 走冻结归档引用。[评分汇总 JSON](results/enhanced_v1/summary.json) · [完整候选及拒绝](../RELEASE_MANIFEST.md#本地保留的归档) · [转派与重排记录](results/enhanced_v1/transfers.jsonl) · [开发集实际轨迹](results/enhanced_v1/dynamic_traces.jsonl.gz)
- 八张图：[挽救率](results/enhanced_v1/figures/01_rescue_rates.png) · [客户迟到和返仓超期](results/enhanced_v1/figures/02_time_losses.png) · [单均成本](results/enhanced_v1/figures/03_cost_per_rescue.png) · [运行时间](results/enhanced_v1/figures/04_runtime.png) · [候选诊断](results/enhanced_v1/figures/05_candidate_diagnostics.png) · [分族分档热力图](results/enhanced_v1/figures/06_family_level_gain.png) · [Pareto 对比](results/enhanced_v1/figures/07_pareto.png) · [局部重排案例](results/enhanced_v1/figures/08_local_reordering.png)

## 8. Phase 4 候选与协议依赖

**保留 Basic C 作为固定顺序主线，保留 C-S3 作为有条件的探索候选。** 若小组允许重排，值得先研究直接下界与时窗增量剪枝，以及把有限联合搜索只用于确有额外服务机会的订单。以服务质量和返仓约束为验收，再看额外距离及尾延迟。C-S1 的小幅路程收益可作分析参照，现有证据不支持单独作为替换。C-S2 有额外路程和极小迟到改善，暂缓把 Slack 选项作为正式默认。正式评估前冻结策略级选择、动作权限和额外场景，不应按每个场景的事后结果择优。

A 需确认动态返仓与已有外生超期的验收。B 和小组需确认锁定范围、车池及**接手车剩余后缀重排权限**；若不批准，C-S3 继续仅作探索性结果。D 需确认真实恢复时间不可见、停顿开始及释放通知、同刻顺序、10 单位检查和 30 单位估计可作为共同协议。当前只用种子 1、固定 Development 实例，改进并不等同于 Held-out 的效果。Phase 4 尚未开始。
