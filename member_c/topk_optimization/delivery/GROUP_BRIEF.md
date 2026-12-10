# 小组速览｜Member C

Order-weighted C 按 Validation 冻结规则入选。下列结果来自同一批已知超时订单和原版 A Grader。Historical Test 为回溯时期。

- **受扰训练。** 在 Historical Test 的五场景 K=10 等权均值下，重拟合 Enhanced 相对重拟合 Original 的 Coverage 差值为 +0.4798 个百分点。完整逐场景数据保留在正式表里。
- **订单等权。** 两窗选模的最小和平均增量分别为 +0.2371 和 +0.4110 个百分点。Validation 压力测试的 K=10 平均 Coverage、Early Coverage 差值为 +0.3829、+1.3793 个百分点，2 个扰动视图退化。Historical Test 五场景中 5 个改善、0 个退化，等权平均为 +0.7368 个百分点。Mixed 的 Coverage、Early Coverage 分别 +0.5630、+0.7099 个百分点，Missing Only 的 Coverage 为 +0.8813 个百分点。
- **同轮排序。** LambdaRank 的 Historical Test K=10 Coverage 在 5/5 个场景低于 Enhanced，五场景平均差值 -0.7956 个百分点。Validation 选模阶段还触发窗口 2 Clean 和 Mixed Early 约束。
- **干净至混合输入。** Historical Test K=10 的 Coverage 下降（百分点）为 Refitted Original C 0.6487，Refitted Enhanced C 0.2693，Order-weighted C 0.4039，LambdaRank C 0.5386。
- **推理。** 本机实测 Order-weighted 相对 Enhanced 的中位用时变化为 +10.76%。订单权重只用于训练。线上特征处理仍是原七项，当前单机三次计时只说明本次测量。
- **统计边界。** Validation 主配对 95% 区间为 [-0.0949, +0.5658] 个百分点，包含零。Historical Test 的五个 K=10 逐场景区间有 5 个不包含零，区间均按场景单列。

## Historical Test，K=10，分母 8,170

| 场景 | Refitted Original C | Refitted Enhanced C | Order-weighted C | LambdaRank C |
|---|---:|---:|---:|---:|
| Clean | 92.9253% | 93.3537% | 94.0514% | 92.7050% |
| Noise Only | 92.7540% | 93.1334% | 93.9412% | 92.3378% |
| Missing Only | 92.9988% | 93.3660% | 94.2472% | 92.3990% |
| Outage Only | 92.8886% | 93.3048% | 94.0392% | 92.6561% |
| Mixed | 92.2766% | 93.0845% | 93.6475% | 92.1665% |

## Order-weighted 与重拟合 Enhanced

| 场景 | 两者 Coverage | Δ Coverage | Δ Early | 新增 / 丢失 | Δ 提醒 | Δ Precision | 中位提前量 | 95% 配对区间 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Clean | 93.3537% → 94.0514% | +0.6977 | +0.8568 | 115 / 58 | -632 | +0.0480 | 120 → 120 min | [+0.5044, +0.9525] |
| Noise Only | 93.1334% → 93.9412% | +0.8078 | +0.9302 | 125 / 59 | -626 | +0.0529 | 120 → 120 min | [+0.5535, +1.0248] |
| Missing Only | 93.3660% → 94.2472% | +0.8813 | +0.5141 | 149 / 77 | -856 | +0.0620 | 120 → 120 min | [+0.6320, +1.1863] |
| Outage Only | 93.3048% → 94.0392% | +0.7344 | +1.0037 | 117 / 57 | -677 | +0.0508 | 120 → 120 min | [+0.5733, +0.9173] |
| Mixed | 93.0845% → 93.6475% | +0.5630 | +0.7099 | 124 / 78 | -665 | +0.0424 | 120 → 120 min | [+0.2141, +1.0083] |

Coverage、Early Coverage、Precision 和区间单位为百分点。
