# Dispatch · 调度与路线基线原型

B 的初始分单策略、与三种基线的对照、完整实例验证及网页接入示例见 [B 的实验报告](member_b.md)。D 把 B 的时刻零计划放进三族延误里，测破窗速度与两种补救（退回、加车）的代价，见 [D 的实验报告](member_d.md)。

本部分先在标准 Solomon VRPTW 环境中比较三种静态任务分配和路线方法。给定客户位置、服务时间、容量和时间窗，所有请求在开始时已知，车辆从同一仓库出发并返仓。静态研究已扩展到 56 个完整实例；C 已完成 Phase 5 动态转派，D 保留新版延误压力测试。LaDe 预测与 Solomon 调度分别评估。正式入口见 [整合复现说明](../docs/DISPATCH_REPRODUCTION.md)。

## 已跑通的结果

每个实例使用原文件的前 25 个客户，OR-Tools 每实例限时 10 秒。所有九份方案均服务完全部客户，并通过独立浮点检查器的容量、时间窗、客户唯一性和返仓检查。

| 实例 | 最近可行分配，车辆 / 路程 | 最小新增路程插入，车辆 / 路程 | OR-Tools，车辆 / 路程 |
|---|---:|---:|---:|
| C101 | 6 / 370.23 | 3 / 259.15 | 3 / 191.81 |
| R101 | 14 / 947.15 | 8 / 764.78 | 8 / 618.33 |
| RC101 | 9 / 859.18 | 5 / 580.34 | 4 / 462.16 |

距离和时间采用基准定义单位。目标优先完整可行地服务所有客户，再减少车辆和路程。25 客户子集成绩应与相同子集比较。

## 数据来源

`data/` 包含从 [SINTEF 官方基准页面](https://www.sintef.no/projectweb/top/vrptw/100-customers/) 下载的 56 个 Solomon 原始文本实例。`data/source.json` 保存官方 ZIP 地址和归档 SHA-256。原始实例的字段包括仓库、客户坐标、需求、服务时间及时间窗。

## 运行

在仓库根目录建立独立环境，CPU 即可。已验证环境为 Windows、Python 3.14.4、OR-Tools 9.15.6755。

```powershell
python -m venv .venv-dispatch
& '.venv-dispatch/Scripts/python.exe' -m pip install -r member_dispatch/requirements.lock.txt
& '.venv-dispatch/Scripts/python.exe' member_dispatch/code/solomon_dispatch_baselines.py --data member_dispatch/data --out 'dispatch_rerun_25.json' --customers 25 --seconds 10
```

`--customers 0` 可切换到完整 100 客户实例。每次选择新输出文件名，避免覆盖已有结果。

## 文件

- `code/solomon_dispatch_baselines.py` 包含最近可行分配、最小插入、OR-Tools 及独立可行性检查。
- `code/download_solomon.py` 可重新下载官方数据。
- `results/pilot_25.json` 保存完整路线和每单开始服务时间。
- `results/pilot_summary.txt` 为便于阅读的结果摘要。
- `code/audit_dispatch_readiness.py` 是此前 LaDe 数据状态重建与候选接手人筛选审计，可指定原始上海文件单独运行。
- `results/lade_readiness_summary.json` 记录此前 2022-06-03 至 06-16 的数据可用性审计，该审计按截止时间抽查订单。
- `code/member_d_robustness.py` 把 B 的 `results/b_100.json` 作为固定计划，跑三族延误 × 三档 × 五种子下的三种响应，输出 `results/d_100.json` 与 `results/d_comparison.csv`。
- `code/member_d_plan_compare.py` 让 A 的最小插入与 B 的计划面对同一批场景，输出 `results/d_plan_compare.json` 与 `results/d_plan_compare.csv`。
- `code/check_member_d_results.py` 独立重放上述结果并逐格比对，同时复核 B 的计划本身。

## 后续方向和限制

上表仅是早期 25 客户试跑。正式静态实验覆盖 56 个完整实例，C 的 Phase 5 包含 Basic C 与 C-H2 固定车队转派及路线锁约束，详见 [最终报告](member_c/phase5/PHASE5_FINAL_EVALUATION_REPORT.md)。这些是模拟结果，不是实际转派记录。C 使用历史冻结 D 输入，新版 D 单独验证；不得把 LaDe 模型直接接入 Solomon 后宣称已有端到端证据。
