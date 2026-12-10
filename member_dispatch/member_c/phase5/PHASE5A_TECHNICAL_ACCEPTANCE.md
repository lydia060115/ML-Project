# Phase 5A 技术验收报告

DS4023 Machine Learning｜Member C｜2026-11-29（北京时间）

**Phase 5A 技术验收通过。** Basic C 与 C-H2 精确固定预算版的源代码、依赖、评分和场景已冻结。未运行 Phase 5B，未执行任何 Held-out 转派策略。协议及可运行策略等待用户确认。[技术状态](verification/acceptance_status.json) · [审批事项](APPROVAL_STATUS.md)

## 回归结果

| 检查 | 结果 |
|---|---|
| Phase 1–4 单元测试 | **75/75** 通过，分为 18、23、18、16 项。覆盖未来信息隔离、同可见历史不同真实时长、历史锁定、作用于两车的原子提交、版本校验、固定候选预算、缓存快照、订单完整性与事件锚点 |
| 无转派 | **224/224**。56 个正常和 168 个历史延误回放与 Phase 1 的轨迹及评分指纹完全一致，无策略调用 |
| Basic C Development | **126/126**。Phase 2 原日志与轨迹指纹匹配；Phase 4 禁用联合动作的入口逐动作与 Phase 2 一致，并匹配 Phase 4 冻结指纹 |
| C-H2 Development | **126/126**。精确固定 200 版的候选、动作、最终轨迹指纹与 Phase 4 匹配，实测耗时排除 |
| 精确剪枝等价 | **126/126** 个 Development 场景重跑旧 C-H1，全部候选访问顺序签名、计数、可行候选和已提交动作及轨迹与精确版一致。**18 个旧公开快照 / 5,447 个候选**另对照 Phase 3 原枚举复核；该小样本的候选均不可行，可行路径的等价还由全量 126 场景覆盖 |
| A/B 清单 | 14 正常、168 A、168 B，共 350 个唯一 Scenario ID。重复构建及重新加载一致，两组共含 276 个唯一物理延误配置，重合映射可复算 |
| 文件保护 | **10,540** 个既有文件 SHA-256 匹配，另核对 Phase 3 的 45 个、Phase 4 的 49 个归档条目。`c` 的 HEAD 为 `4e84430bd289299ada6aa99ad9bad308ab68a109`，状态 `## c...origin/c`，Git diff 为空 |

具体测试输出：[Phase 1](verification/unit_phase1.json) · [Phase 2](verification/unit_phase2.json) · [Phase 3](verification/unit_phase3.json) · [Phase 4](verification/unit_phase4.json) · [224 无转派](verification/zero_transfer_regression.json) · [公开快照](verification/candidate_equivalence.json) · [逐场景指纹](verification/development_fingerprints.json) · [保护校验](verification/protection_verification.json)。

## 开发集指标复现

以下为历史开发集的 126 个冻结场景，使用旧 Baseline 的配对分母。计时无需与旧报告逐字节一致。

| 策略 | 实际挽救 | 按时订单 | 累计迟到 | 新增路程 |
|---|---:|---:|---:|---:|
| Basic C | 118 | 12,322 | 14,493.39 | 2,653.96 |
| C-H2 精确固定预算 | 127 | 12,331 | 13,827.89 | 3,089.85 |

C-H2 保留了全部 **118** 个 Basic C 挽救订单，额外 9 个，损失 0 个。独立按原 `c-dynamic-v1` 对开发集终局评分，同时核对车辆数、完整性、未服务和已固定停顿。以上结果用于确认冻结无漂移。[开发集复现指标](verification/development_regression.json)

## 复现入口

从本目录运行，目标文件夹必须是新路径。这些入口生成离线事件，或仅执行既有单元、无转派和开发集回归。

```powershell
python -X utf8 -B prepare_phase5.py --out freeze_rerun
python -X utf8 -B verify_phase5a.py --freeze freeze_rerun --out verification_rerun
```

[正式预注册](PHASE5_PREREGISTRATION.md)记录了两组事件共享轨迹的方式、重新冻结基线风险队列、正式指标和统计方案。通过技术验收后，Phase 5B 仍需审批；若协议改变，先记录修订影响。未修改原 LaDe-P、A/B/D 或 Phase 0–4，无提交和推送。
