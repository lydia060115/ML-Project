# Phase 0 · Solomon 动态订单转派审查

审查日期 2026-11-29（北京时间）｜DS4023 Machine Learning · Member C

## 1. 结论与启动条件

**Phase 1 的适配与回放开发具备启动条件。** 可冻结 B 已交付的 56 份初始路线，使用 A 解析实例和检查静态计划，按 D 的 `courier_block` 生成随机事件，然后从共同的时钟重放出全体配送员状态。正式比较前，需要组内确认停顿结束时间的可见性、订单锁定与可用车辆范围，以及动态时间窗与返仓的评分规则。第一轮以 D 的单车停顿为范围，普通路段按原 Solomon 耗时回放。

**现有 D 汇总适合做服务指标的回归参照。** C 应对延误后的已执行前缀和剩余路线增加状态回放与评分层。A 的 `grade()` 遇到迟到或超时返仓会拒绝整份方案。D 的 `as_is` 会继续执行并计客户迟到，但它的实例汇总不记录返仓超限；`resplit` 的备用车可从仓库开放时刻起算，无法直接参加固定车队的因果在线对照。已实测 RC101、60、种子 1 的受影响车在 263.809 返仓，超过 240 的期限 23.809，存档仍只列客户服务类及距离指标。

本阶段交付本文及其中的候选 JSON Schema。已执行只读检查和小样本回放，未运行求解器、重新训练模型、运行全量延误实验、合并分支、提交或推送。

## 2. Git 状态与冻结输入

工作目录 `D:\ml_project` 是资料目录。本地 Git 工作树为 `D:\ml_project\ML-Project-c-upload`，`git status --short --branch` 返回 `## c...origin/c`，无待提交条目。`git worktree list --porcelain` 仅列出这份工作树；其 HEAD 与本地 `origin/c` 均为下表的远程 `c`。在 `D:\ml_project\_phase0_dispatch_audit.git` 建立独立 bare 审查库，并仅提取各提交的 `member_dispatch/` 到该目录的 `phase0_snapshot/`。原工作树与已有 Member C 产物未改动。报告放在资料根目录。

经 `git ls-remote --symref origin HEAD 'refs/heads/*'` 查询，[GitHub 仓库](https://github.com/lydia060115/ML-Project) 的默认分支为 `main`。远程分支头如下。

| 远程分支 | HEAD | 审查结果 |
|---|---|---|
| `dispatch` | `9fa40c67dbdf2e0ea9c01c725d521d3dbe88cebc` | A 的调度代码、56 实例和静态试跑，与参考提交相同 |
| `b-solomon` | `3b17757b9293e95535f925e109efcbe9277f128a` | 父提交为 A 的调度头，新增 B 交付，与参考提交相同 |
| `d-solomon` | `7e0fd75ce2d0d0855ca95ad346871f1f8d1aa6ac` | 父提交为 B 的调度头，新增 D 交付，与参考提交相同 |
| `a` | `73988716833ef63857978f8673b08a6a472d61fd` | 分支头无 `member_dispatch/` |
| `b` | `b825d8fa185d1a02f9b2ccfbe24f3fb1933be6ac` | 分支头无 `member_dispatch/`，为 A 调度头的父提交 |
| `c` | `4e84430bd289299ada6aa99ad9bad308ab68a109` | 既有 Member C 工作，无 `member_dispatch/` |
| `d` | `065f4557ba0a03b292f318df79f3441dbbd49dbd` | 分支头无 `member_dispatch/` |
| `main` | `510557c939d2fb378ebe1b1fed05f343422f44ed` | 默认分支，分支头无 `member_dispatch/` |

A 的核心求解器、数据和试跑文件在三份调度快照里的 Git blob 均一致。B 的 `member_dispatch/results/b_100.json` 在 B、D 两份快照是同一 blob `7e4d3f264f2bd6b896febcd101ebf8bf7339446c`。D 的 `member_dispatch/results/d_100.json` blob 为 `08af0cef80ef49779d0363549404ffb98e65422b`。推荐实验清单记录这两个来源、每个实例文本的 Git blob、D 的提交和随机种子，便于日后精确回放。下文 A、B、D 的文件路径均相对于各自提交的仓库根目录。

## 3. A · 数据、静态基线和评分

| 实际文件 | 核心内容 |
|---|---|
| `member_dispatch/data/*.txt`、`data/source.json` | 56 个原始实例文本。`source.json` 记录官方 ZIP URL 和归档 SHA-256，本次直接审查仓库内文本 |
| `member_dispatch/code/download_solomon.py:12–32` | 下载 ZIP、提取小写文件名、检查 56 个不同实例、记录 SHA-256 |
| `member_dispatch/code/solomon_dispatch_baselines.py` | `load_instance()`、`route_details()`、三种求解器、`grade()`、CLI |
| `member_dispatch/results/pilot_25.json`、`results/pilot_summary.txt`、`README.md:7–42`、`requirements.lock.txt` | 三个 25 客户试跑的原始路线与摘要、复跑命令、依赖 |
| `member_dispatch/code/audit_dispatch_readiness.py:24–70`、`results/lade_readiness_summary.json` | LaDe 活动和位置历史的时点审计，用于理解项目沿革。Solomon 状态由本项目的实例与路线还原 |

### 3.1 文件布局及单位

实际解析了 C1 9 份、C2 8 份、R1 12 份、R2 11 份、RC1 8 份、RC2 8 份，均有仓库 0 与 100 个客户，ID 顺序为 0–100。所有实例车队上限均为 25；容量 200、700、1000 的实例分别有 29、8、19 份。`data/c101.txt:3–12` 的 `VEHICLE` 下是 `NUMBER CAPACITY`，`CUSTOMER` 下是 7 列；仓库坐标为 (40,50)，`ready=0`、`due=1236`、`demand=service=0`；订单 1 为 (45,68)、需求 10、窗口 [912,967]、服务 90。`data/r201.txt:5–11` 的容量为 1000、仓库截止为 1000；`data/rc101.txt:5–11` 的容量为 200、仓库截止为 240。

`load_instance(path, customer_limit)` 在 `solomon_dispatch_baselines.py:10–30` 以 `utf-8-sig` 读取，搜索两个段标题、取车队和容量的整数行、从客户段读取能转为浮点数的七列 `id, x, y, demand, ready, due, service`。正数限制保留首个仓库加前 N 个客户，`0` 读取全量。返回 `name/fleet/capacity/nodes/distance`。节点坐标为平面基准单位，需求与容量用相同的容量单位。距离矩阵为双精度欧氏距离 `hypot(Δx, Δy)`，A 和 B 用同一个距离数值作为行驶时间。服务、时间窗及返仓使用统一的实例时间单位；D 把该时间单位按分钟解释并直接累加，无换算。报告和网页采用「Solomon 时间单位（D 模拟中记分钟）」及「Solomon 距离单位」。SINTEF 的基准页也明确距离与时间比较使用双精度。 [SINTEF Solomon 100 客户基准](https://www.sintef.no/projectweb/top/vrptw/100-customers/)

### 3.2 求解器与调用

| 函数（`member_dispatch/code/solomon_dispatch_baselines.py`） | 输入、行为、输出 |
|---|---|
| `nearest_feasible(instance)`，50–66 | 按车辆顺序从仓库开始，取当前末站到最近可插入客户，以 `route_details()` 检查追加和返仓，距离相同按节点索引。返回非空闭合路线列表 |
| `cheapest_insertion(instance)`，69–98 | 遍历现有路线的所有插位，选择满足整条路线约束且几何路程增量最小的候选。无插位时在允许车数内开新路线，从离仓库最近的可行未分配客户开始。返回闭合路线列表 |
| `ortools_routes(instance, seconds)`，101–151 | 车队、时间与容量维度；弧距离以 `ceil(d × 1e6)` 转整数，行驶代价加车辆固定成本，服务时间计入离开弧，以时间上限限制搜索。无丢单惩罚项或可选客户；无解返回空路线和状态码。有解返回非空路线列表和 `solver_status_code`，之后再用浮点评分 |

三个求解器的内部路线均为 `nodes` 索引，首尾 0。CLI 装载数据后逐法调用 `grade()`，输出 `instances.<实例>.{nearest_feasible,cheapest_insertion,ortools}`；OR-Tools 项另有求解状态。仓库根目录下的入口示例，目标须为新文件（本次未运行）。

```powershell
python member_dispatch/code/solomon_dispatch_baselines.py --data member_dispatch/data --instances c101 --customers 25 --seconds 10 --out rerun/a_c101_25.json
```

### 3.3 评分语义与限制

`grade(instance, routes, elapsed)` 位于 `solomon_dispatch_baselines.py:154–175`。`elapsed` 是调用者提供的计算用时。结果含 `served_customers`、`unserved_customers`、`complete_feasible_solution`、`vehicles_used`、`total_distance`、`runtime_seconds`、`routes`（外部节点 ID）、`route_details`、`unserved_node_ids`。每条明细为 `distance/load/finish_time/visits`，`visits` 含 `node_id/service_start/time_window_end`，末次访问是仓库。`route_details(instance, route)` 位于 33–47 行。

- 支持提前到站等待。比较的是 **服务开始** 与 `due`，允许完成时刻大于 `due`。迟到判断为 `service_start > due + 1e-7`。在静态评分中出现迟到时，`route_details()` 返回 `None`，`grade()` 抛错，结果里没有迟到计数或迟到时长。
- 未服务是实例客户集合中没有出现在路线里的客户，缺失会返回列表及数量，`complete_feasible_solution=false`。成功评分的已服务客户均处于可行路线。
- 每条路线从 `depot.ready` 开始，仓库截止用最后一次仓库访问的 `due` 检查。容量按取件累加，检查车数、首尾仓库、合法客户和全局唯一性。时间窗、容量、返仓、车数、重复与非法路线均无软违反，`grade()` 直接拒绝。完全服务和静态可行性是两项检查。
- 评分器接收从仓库出发的完整路线，既无当前坐标或出发时刻参数，也无已取负载、停顿、变速、已锁定前缀和部分行驶路段。即使补上前缀，静态重放仍会重新计算并抹去实际延误。动态适配见第 6 节。

## 4. B · 冻结的初始路线

代码为 `member_dispatch/code/member_b_dispatch.py`。`savings_routes()`（16–34）按仓库边的路程节约尝试连路线两端。`plan()`（89–103）从 A 的最小插入和上述 savings 两套种子出发，先用 `close_route()`（45–60）尝试将某整条路线的单放入其他路线，再用 `shorten()`（63–86）选静态可行的最佳单点挪动。按服务单数优先、车数次之、路程最后选择。CLI（106–128）用 A 的 `grade()` 写结果。交付说明为 `member_dispatch/member_b.md:23–50`，数据为 `results/b_100.json`、`b_25.json`、`b_comparison.csv`，复核代码为 `code/check_member_b_results.py:19–50`。

| 项 | 已有字段与复用方式 |
|---|---|
| 选择方案 | `b_100.json` 的 `customer_limit=0`，`instances` 的键为大写实例名，覆盖 56/56。取 `instances.<实例>.member_b`。`cheapest_insertion` 是另列参照 |
| 车辆与顺序 | `routes[i]` 保存外部客户 ID，首尾 0；`route_details[i]` 对齐同一数组下标。无显式路线 ID、车辆 ID 或司机档案。D 用 Python 的 0 基下标；建议 C 在实例作用域映射为 `b:<route_index>`，如 `b:10` |
| 已存时间 | `visits[j].service_start` 和 `time_window_end`，以及路线的 `finish_time`。`visits[j]` 从路线中的首个客户起计，最后一站是返仓节点 0 |
| 已存负载和路程 | `route_details[i].load` 是整条路线总取件需求，`distance` 是往返总长。逐站和任意时刻负载需重建 |
| 可计算 | 从 `depot.ready` 发车，由前站服务完成加行驶时间算到达，取 `max(arrival, ready)` 算开始，开始加 `service` 算完成；累加已取订单的 `demand` 得当前货量，容量减当前货量得剩余物理容量 |
| 需确认或另作模拟规则 | 提前发车、道路级位置、司机真实遥测、货量生效时点、真实车辆身份、备用车可用时间和返仓后能否再发车。现有数据可确定模型内轨迹，实际运营状态需额外事件或遥测 |

例如 C101 的 `routes[0]` 以 `[0,20,24,25,…,21,0]` 排序，第一个客户 20 在 10 开始服务，路线总负载 170，路程 50.8035903，返仓 1040.8035903。C 读已发布 JSON，用 A 解析同名 `.txt`，建立 `{int(node['id']): index}`，按原顺序转换；无需调用 B 的 `plan()`，也无需调用 A 的三个求解器。最小的接入逻辑可参考 `member_d_robustness.py:195–207`。

**已复核。** 本次使用 A 的 `grade()` 对全部 56 实例的 B 与最小插入两套已存路线重算，共 112 条评分记录。除运行耗时沿用存档值外，所有返回字段与存档逐字段相等，包含访问时刻和返仓。每例各服务 100 单，B 合计 448 车次、63,623.28 距离单位；最小插入为 497、85,846.41。编码上的对应关系可见 B 的官方复核脚本。以下命令读取已发布数据，只把新 CSV 写到指定位置，父目录须先存在。

```powershell
python member_dispatch/code/check_member_b_results.py --results member_dispatch/results --out rerun/b_recheck.csv
```

## 5. D · 延误注入、回放与公平性

`member_dispatch/code/member_d_robustness.py` 是场景和三种响应的入口，其 `FAMILIES`（34–38）、`travel_table()`（42–58）、`block_plan()`（61–69）、`replay_instance()`（143–162）是主要复用点。`member_d_plan_compare.py:37–68` 把 A 最小插入与 B 的静态计划放入同一套种子和档位。`check_member_d_results.py:173–236` 另写回放并支持 `--instances` 限制复核范围。交付说明为 `member_dispatch/member_d.md:5–23,90–112`。

| 场景族 | 现有实现 |
|---|---|
| `travel_multiplier` | 1.10/1.25/1.50。每条有向弧抽一次 `distance × level × (1 + U(-0.15,0.15))`，同场景重复用同一弧耗时，系数较小时个别弧可能比标称更快。作用于路段（含返仓弧），没有单一中途触发点 |
| `arc_extra_minutes` | 10/20/30。每条有向弧抽一次 `distance + U(0,level)`，重复用同一值。路程仍为原欧氏几何距离 |
| `courier_block` | 30/60/120。先均匀选路线下标，再均匀选该路线的一个客户站，不选仓库，允许选最后一单。返回 `{'route': index, 'after_stops': j, 'minutes': level}`。完成第 `j+1` 个已服务客户后整段加 `level`，因此停顿发生在服务完成后、下一段出发前（也可能在返仓前）；停顿时位置为该客户节点 |

每个实例 9 档 × 5 种子。场景键 `(instance, family, level, seed)`。D 以 `random.Random(f"{instance['name']}|{family}|{level}|{seed}")` 设种，再调用 `travel_table()` 和 `block_plan()`。单车停顿档须保留 D 用的浮点字符串形式，如 `60.0`，直接用 `60` 会产生另一种子文本。档位也参与设种，同一整数 seed 的 30/60/120 可能选不同车或站，跨档效应须按档比较。每个 D 响应用同一冻结路线和种子重新生成真值。`block_plan()` 没有绝对时刻字段；固定 B 计划下，事件站是 `routes[route][after_stops+1]`，触发时刻为对应 `service_start + service`。现有回放用完成站数匹配停顿，通用适配应该在首次决策前将事件锚定到 B 前缀上的车、站、时刻，以免后续删除或改序改变停顿位置。

`member_dispatch/results/d_100.json` 根含 `setting/plan_source/customer_limit/seeds/families/responses/instances/runtime_seconds`；每实例为 `fleet/capacity/baseline/control/scenarios`；每场景为 `family/level/seed/responses`。每个响应的汇总为 `served_on_time/late_stops/lateness_minutes/worst_lateness_minutes/unserved/distance/couriers/unserved_node_ids`。其中 `served_on_time` 与 `late_stops` 都按客户服务开始时刻判定，阈值为 `due + 1e-9`；`unserved` 是被跳过的订单。存档没有事件的车辆、站点、时刻、已执行历史、逐单迟到 ID 或返仓时刻。`replay_route()`（72–104）的单车返回另含 `finish_time` 与 `order`，在 `replay_instance()` 的聚合中丢掉了。`d_comparison.csv` 有 7,560 行响应，`d_plan_compare.csv` 有 10,080 行，`d_plan_compare.json` 保存两套计划按档聚合的 `cells`。

| D 已完成策略 | 行为及对 C 的用途 |
|---|---|
| `as_is` | 沿 B 顺序执行，客户超窗照取。作为 C 的延误 Baseline 回归参照 |
| `shed` | 若预测到站后无法在窗内开始服务，则跳过该站，从上一站继续前往下一候选站。无跨车转派；若做在线对照，应使用与 C 相同的可见信息和锁定规则 |
| `resplit` | 将原路线切开，前车返仓，下一段把时钟重置到 `depot.ready`，容量清零，从仓库再评估剩余订单。代码未执行全车队限额和返仓时间检查，还允许从仓库直达也超窗的订单被丢弃。已存 2,520 场景中有 385 个超车队上限、95 个有未服务。可作为「加车需求」压力参照；固定车队比较需要另定义有可用时刻、有同等资源的版本 |

D 没有在线决策 API。D 模拟器在执行前持有整张路段真值表和完整停顿时长，停顿通过直接跳钟生效。后续首先采用事件在开始时可见、结束时收到释放通知的设置。当前动作只能使用当时的观测、已知路程及事先规定且共享的停顿预测。`level/seed/released_at` 仅在模拟器或离线评估侧可见。即使从档位推断真实时长也会泄露信息。一并提供完全已公告时长的对照时，单独标记「预告时长模拟」，并向所有有关决策组提供相同公告。

**能复用同一场景的条件。** 固定 B 路线、节点次序、种子字符串、D 代码版本，将车、站、触发与释放时刻生成一次后供所有有延误策略回放。在 B 以外的路线另调 `block_plan()` 时，车数、排序和站数可能改变实际事件；`member_d_plan_compare.py:40–55` 的同种子可配对弧噪声，两套计划的单车停顿未必对应同一物理事件。`shed`、`resplit` 的离线结果可展示，资源和因果配置对齐后才作为在线公平对照。

**小规模验证。** 使用 Python 3.13.13，读取了 D 存档的全部场景记录及 B 的全部路线静态评分。用 D 代码仅重放 C101、R101、RC101 的 `courier_block`，3 档、种子 1、3 响应共 27 格，汇总与 JSON 完全相等。D 存档中的 56 个零延误 `control` 均为 100 按时、0 迟到、路程与 B 一致。下表是在每个档位中重算的 R101 事件（均为种子 1）。

| 停顿 | 车下标 | 站下标 `after_stops` | 客户 ID | 触发 → 释放 | `as_is` 迟到 |
|---|---:|---:|---:|---|---:|
| 30 | 19 | 1 | 64 | 83 → 113 | 3 |
| 60 | 10 | 1 | 75 | 79 → 139 | 2 |
| 120 | 15 | 5 | 60 | 172 → 292 | 1 |

R101 的 60 档下，受影响路线为 `[0,72,75,41,54,0]`。触发时已取 72 和 75，已取负载 43、剩余容量 157；其他 19 辆中 10 辆服务中、6 辆行驶中、3 辆等待。`as_is` 汇总为 98 按时、2 迟到、0 未服务，累计超窗 73.7515694。返仓 216.493 未超过 230，因为路线中的等待会吸收部分停顿。RC101 的 60 档（种子 1）停在第 3 号下标车的客户 83（`t=45`），其实际返仓超期 23.809。

现有验证入口与可选的小样本生成命令如下。`member_d_robustness.py:242–250` 会覆盖给定输出，运行时须使用新的路径，或只用首条只读命令。

```powershell
python member_dispatch/code/check_member_d_results.py --data member_dispatch/data --plan member_dispatch/results/b_100.json --results member_dispatch/results --instances C101
python member_dispatch/code/member_d_robustness.py --data member_dispatch/data --plan member_dispatch/results/b_100.json --out rerun/d_c101_s1.json --csv rerun/d_c101_s1.csv --seeds 1 --instances C101
```

## 6. 运行状态与评分适配

### 6.1 从一次全局事件重建状态

1. 载入冻结 B 路线、A 节点和模拟时钟。各车从 `depot.ready` 起建立行驶、等待、服务、停顿、返仓的时间段。路段到达为出发加场景弧耗时，服务开始为到达和 `ready` 的最大值，完成为开始加 `service`。服务完成时记入已取、累计需求和执行历史。段用半开区间，故触发时同站先记录服务完成，再停顿，阻止下一段出发。
2. 将所有车推进到相同的 `as_of`。在节点时取 `x/y`，行驶中保存起点、终点及进度。第一轮用直线、段内等速插值生成可视化位置，跨越时点的部分弧距离计入已运行路程。后续扩展到随机弧延误时，政策侧的 ETA 与定位必须各自来自允许观察的输入。车的物理剩余容量为容量减已取负载，另记锁定站点的承诺需求；插入检查必须同时保留锁定站及剩余已分配订单的需求。
3. 订单状态至少区分「服务已完成」「已到站等待」「服务中」「正前往」「尚未开始前往」「最终未服务」。Phase 1 建议锁定已执行前缀、当前服务/等待、正在前往的下一站与已驶向仓库的返回段。余下未取且未锁订单是候选。已返仓车辆可显示但默认不重新激活。把当前站或承诺路段完成后的预计可用时刻与位置作为接手插入的起点。判断任何候选都在这个共同全局状态上进行。
4. 冻结当前时钟、实际前缀、锁定动作、已取负载。更新时原车删单和接手车插单原子提交，带状态版本防止基于旧快照再改派；每一步重新检查订单归属、时序、容量、车数和返仓。无动作时沿 B 尾段执行。最终到仓将车标记为结束；订单服务结果可继续追溯到原始任务 ID。

### 6.2 动态评分合约候选

- A 的 `grade()` 原样用于初始计划和零延误静态对照。动态适配器从原始任务集合、实际服务日志和完整车辆轨迹重算。服务完成后按其开始时刻分类，累计迟到为已服务超窗订单的 `Σ(start − due)`，单列最长迟到。终局未完成的客户归未服务，保存对应 ID，不能用丢单降低迟到而省略覆盖率。每例验证 `按时 + 迟到 + 未服务 = 100`。
- 冻结并公布判定容差。A 为 `1e-7`，D 为 `1e-9`。建议以 `1e-7` 做统一主评估，并以 D 原容差复核历史 Baseline 的服务统计，列出受容差影响的订单。返仓沿用 A 的时间容差，记录超期时长。允许外生延误造成迟到以供度量；候选动作建议禁止新增客户迟到，不得增加现有硬约束违例。外生返仓已超期且无法消除时保留并报告，动作不得恶化已超期程度。
- 硬约束分开校验容量、返仓期限、唯一归属、车数、非法节点/路线和历史锁定。按确定的违规记录去重计数，例如每个超载或超期路线各计一条、每个重复任务计一条，车数超限每场景计一次；同时记录受影响订单或配送员及严重程度的轨迹证据。这样能对无解或已违例的场景继续评分和配对比较。
- 总路程用所有车的实际已走路段和返仓路段的几何距离；执行轨迹已含决策前的已走距离，只计一次。额外路程为同一场景相对 `Baseline` 的有符号差。零延误对照自身距离和有延误 B 的消耗都保留，等待和延误分钟单列，禁止把停顿当路程。在固定 B 的单车停顿里，Baseline 的几何路线与 Normal Reference 相同。

## 7. Member C 候选接口

建议后续在独立的调度开发目录中以 D 快照为依赖，存放 `member_dispatch/member_c/`。已有 LaDe 的 `member_c/` 保持独立。建议子文件的职责如下，本文仅提供接口草案。

```text
member_dispatch/member_c/
  inputs.py                     # 读取冻结 B 计划、解析 A 数据、生成 D 场景清单
  replay.py                     # 全局时钟、可见事件和车辆轨迹
  scoring.py                    # 动态评分与静态/延误基线对照
  policies.py                   # 后续的 Basic C / Enhanced C
  schemas/dispatch_v0_1.json     # 本文附录的候选契约
  run.py                        # 后续实验入口
  results/                     # 按清单和运行 ID 写新结果
```

| 接口 | 已存在可复用 | 适配新增候选 | 需组员确认 |
|---|---|---|---|
| 初始路线 | `b_100.json` 的 `member_b.routes/route_details`、`load_instance()` | `initial_plan`，固定输入 blob、外部 ID 及 0 基车下标、归一为仅客户的序列 | B 确认作为冻结交付；A/D 确认同仓出发与单趟假设 |
| 延误事件 | D 场景键、`travel_table()`、`block_plan()` | `scenario_truth` 填充站点/绝对时刻；`observation.event` 提供已开始、持续中或释放的可见事件 | D 确认时长可见性和触发/等候时的决策频次 |
| 全局车辆状态 | B 计划时刻、A 的服务与负载字段 | `couriers[]` 的当前位置/相位、完成/锁定/待办、容量、可用时刻估计、已行路程 | A/B 确认容量何时生效、当前位置口径及车辆锁 |
| 风险订单 | `due`、可从计划或可见信息得到 ETA | `risk_orders[]` 记录 ETA 与 `slack = due − predicted_service_start`，预测未知用 `null` | C/小组确认估计规则、阈值与固定评价队列 |
| 可转派订单 | 现有输入能还原任务归属及状态 | `eligible_order_ids`，由未取、未锁和允许接手资源推导 | 确认哪些在途/等待订单可改派、是否开放备用或返仓车 |
| 剩余路线、转派记录 | B 的客户顺序、A 的节点与约束 | `remaining_routes` 表示每车调整后的未完成客户序列；`transfers` 记录订单、原车、接手车、插入下标和决策时刻，末站返仓隐含 | 组内确认多次转派、司机交接限制、结果记录面向谁 |
| 统一评分 | A `grade()`、D 的汇总字段与存档 | `evaluation.score` 兼容客户服务字段，追加差额、风险挽救、硬约束和求解耗时 | A/D 确认动态容差、硬约束和未服务口径 |
| 网页输出 | B 的路线/明细、D 的场景聚合、A 的坐标 | `evaluation` 提供实际弧和停顿时间段、坐标、逐单状态、对照前后路线和改派日志；浏览器按服务、行驶、等待及停顿时段绘制时间线 | 组内确认字段版本、前端坐标尺度与发布内容 |

附录字段均为候选，表中的源字段才是上游实际接口。`initial_plan.routes[].customer_ids` 和 `remaining_routes[].customer_ids` 都排除仓库；后者含待完成的锁定首站，服务中的当前站可作为锁定首站出现，实际前缀另由状态和日志保存。`insert_at` 是接手路线的 0 基客户下标，插入动作须位于锁定前缀之后。`scenario_id` 在在线侧使用无意义的标识，不能编码种子、档位或释放时间。`scenario_truth` 仅用于环境与评估，`announced_release_at` 仅用于有公告的实验。实际停顿结束可在离线 `evaluation.vehicles[].blocks` 中查看。Schema 负责结构约束，跨路线唯一性、状态集合互斥、时间顺序、总数守恒、下标范围、容量以及风险与转派资格的对应关系由回放适配层检查。

## 8. 后续实验计划

| 对照组 | 初始输入和处理 |
|---|---|
| Normal Reference | 冻结 B 路线，无延误、无转派，校验与 A 的静态评分一致 |
| Baseline | 冻结 B 路线、有固定事件、无转派，沿 B 顺序执行。核对 D `as_is` 可重现的服务和路程指标 |
| Basic C | 同一延误事件和车辆。在确定顺序下处理已识别的、未锁可转派的风险订单，选择满足约束的简单可行插入；先以最小路程增量、车 ID、插位作确定性选择 |
| Enhanced C | 同一延误事件、车辆及信息。按 `slack = due − ETA_start` 结合受影响站的时间余量排序，评估供车与接手车的余段，优先挽救原风险订单，再比较新增迟到、迟到总量和额外路程。阈值和停顿估计在验证实例上先冻结 |

主比较固定同一 B 计划、事件清单、车辆池和评分版本。Phase 1 建议只用 B 已部署且尚可接单的车；所有有延误政策共享同一观测时钟、历史锁、预测规则和触发机制。对照使用完全相同的事件实例，并由最终实际轨迹评分。预测余量低于预设阈值时列入风险集合，负余量为预测超窗。预测未知时使用事先规定的共享估计或等下一次观测。各策略记录拒绝插入原因，以区分没有可转派任务、无接手容量或时间窗不可行。

| 指标 | 统计口径 |
|---|---|
| 按时完成、迟到、未服务 | 以服务开始是否超窗分类已完成客户，终局未完成单为未服务 |
| 累计迟到 | 已服务但迟到客户的 `start − due` 之和；另保留最大迟到 |
| 风险订单挽救率 | 在共同决策快照上、用共享预测规则冻结评价队列。分母是该队列中 Baseline 最终迟到或未服务的订单数；分子是这些订单中策略最终按时的数量。分母为 0 时记 `null` 并报告样本数；Baseline 终局标签只用于离线评分 |
| 新增迟到订单数 | Baseline 按时而策略变迟到的订单数，另报告 Baseline 按时而策略变未服务的数量 |
| 总路程、额外路程 | 实际几何距离及相对同场景 Baseline 的差，包括返仓 |
| 转派次数 | 成功提交的跨车改派条数，另存日志用于复查 |
| 计算耗时 | 同机器，以单事件决策用时为主，报告中位数和 P95；回放与文件 I/O 单列 |
| 硬约束违反数 | 按第 6 节结构化记录计数，附原路线、类别、发生时刻供复核 |

后续分阶段执行。先实现只读接入、回放、评分，并用零延误与小样本 D 事件建立验收；覆盖事件与服务完成同刻、等待、行驶、最后一站停顿、容量边界、返仓超期和无可行接手人。待接口得到确认后，再实现 Basic C 和 Enhanced C，用六个实例族各取少量案例做配对验证。最后冻结参数，对 56 实例×3 档×5 种子跑单车停顿主实验（840 个有延误事件，各策略共享）。按实例族、延误档分层报告配对差及不确定性，实例内多个种子聚合后再跨实例比较。验证集用于选择阈值与预测规则，冻结后报告独立对照结果。两个有向弧延误族作为扩展，先确定扰动被发现的观测机制及决策时点，再比较。

## 9. 待确认与阻塞项

| 对接人 | 确认内容 | 影响 |
|---|---|---|
| A | 动态报告统一容差、客户超窗继续执行计分、返仓和车队上限的硬约束计数；已取货保留至返仓、动作不得恶化已有返仓违例 | 决定动态评分和候选验收口径 |
| B | 锁定 `b_100.json` 的 blob 与车辆下标语义；无额外发车表、车辆载重差异、卸载或运营状态输入 | 确定计划基准。现有原始数据足够还原模型内的静态时点状态 |
| D | 共享绝对触发的场景清单、未知停顿的可见信息和结束通知、触发和重决策时间；如纳入 `shed/resplit`，确认同资源因果版本 | 阻塞跨策略正式在线比较；`as_is` 的服务结果已可复验 |
| 小组 / 网页 | 固定已部署车池、在途/等待锁、无备用车和禁止已返仓车重新入场等策略边界；风险评价队列、页面用时单位和输出版本 | 决定哪些动作与指标在正式实验有效 |

**Phase 1 入口**是状态适配、受控回放和评分验证。B 冻结输入与 D 单车事件的复用已验证，现有技术材料支持这些事项启动。上表的评分和观测决议是正式策略对比及发布排名的验收前置条件。

## 附录 · 候选 JSON Schema（Draft 2020-12）

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "title": "Member C Solomon dispatch Phase 1 candidate",
  "oneOf": [{"$ref":"#/$defs/initialPlan"},{"$ref":"#/$defs/scenarioTruth"},{"$ref":"#/$defs/observation"},{"$ref":"#/$defs/decision"},{"$ref":"#/$defs/evaluation"}],
  "$defs": {
    "initialPlan": {
      "type": "object",
      "additionalProperties": false,
      "required": ["kind","schema_version","instance","plan_blob","instance_blob","method","routes","fleet_limit","vehicle_capacity"],
      "properties": {
        "kind": {"const":"initial_plan"},
        "schema_version": {"const":"0.1"},
        "instance": {"type":"string","minLength":1},
        "plan_blob": {"type":"string","pattern":"^[0-9a-f]{40}$"},
        "instance_blob": {"type":"string","pattern":"^[0-9a-f]{40}$"},
        "method": {"const":"member_b"},
        "routes": {"type":"array","items":{"$ref":"#/$defs/initialRoute"}},
        "fleet_limit": {"type":"integer","minimum":1},
        "vehicle_capacity": {"type":"number","minimum":0}
      }
    },
    "initialRoute": {
      "type": "object",
      "additionalProperties": false,
      "required": ["vehicle_id","route_index","customer_ids"],
      "properties": {
        "vehicle_id": {"type":"string","minLength":1},
        "route_index": {"type":"integer","minimum":0},
        "customer_ids": {"type":"array","items":{"type":"integer","minimum":1},"uniqueItems":true}
      }
    },
    "scenarioTruth": {
      "type": "object",
      "additionalProperties": false,
      "required": ["kind","schema_version","instance","scenario_id","plan_blob","d_commit","family","level","seed","affected_vehicle_id","after_stops","station_id","occurred_at","released_at"],
      "properties": {
        "kind": {"const":"scenario_truth"},
        "schema_version": {"const":"0.1"},
        "instance": {"type":"string","minLength":1},
        "scenario_id": {"type":"string","minLength":1},
        "plan_blob": {"type":"string","pattern":"^[0-9a-f]{40}$"},
        "d_commit": {"type":"string","pattern":"^[0-9a-f]{40}$"},
        "family": {"const":"courier_block"},
        "level": {"enum":[30,60,120]},
        "seed": {"type":"integer","minimum":1},
        "affected_vehicle_id": {"type":"string","minLength":1},
        "after_stops": {"type":"integer","minimum":0},
        "station_id": {"type":"integer","minimum":1},
        "occurred_at": {"type":"number","minimum":0},
        "released_at": {"type":"number","minimum":0}
      }
    },
    "observation": {
      "type": "object",
      "additionalProperties": false,
      "required": ["kind","schema_version","instance","scenario_id","as_of","state_revision","event","couriers","risk_orders","eligible_order_ids"],
      "properties": {
        "kind": {"const":"observation"},
        "schema_version": {"const":"0.1"},
        "instance": {"type":"string","minLength":1},
        "scenario_id": {"type":"string","minLength":1},
        "as_of": {"type":"number","minimum":0},
        "state_revision": {"type":"integer","minimum":0},
        "event": {"$ref":"#/$defs/visibleEvent"},
        "couriers": {"type":"array","items":{"$ref":"#/$defs/courier"}},
        "risk_orders": {"type":"array","items":{"$ref":"#/$defs/riskOrder"}},
        "eligible_order_ids": {"type":"array","items":{"type":"integer","minimum":1},"uniqueItems":true}
      }
    },
    "visibleEvent": {
      "type": "object",
      "additionalProperties": false,
      "required": ["event_type","affected_vehicle_id","station_id","occurred_at","observed_at"],
      "properties": {
        "event_type": {"enum":["block_started","block_ongoing","block_released"]},
        "affected_vehicle_id": {"type":"string","minLength":1},
        "station_id": {"type":"integer","minimum":1},
        "occurred_at": {"type":"number","minimum":0},
        "observed_at": {"type":"number","minimum":0},
        "announced_release_at": {"type":"number","minimum":0}
      }
    },
    "courier": {
      "type": "object",
      "additionalProperties": false,
      "required": ["vehicle_id","phase","position","active_order_id","completed_ids","locked_ids","pending_ids","onboard_load","remaining_capacity","available_at_estimate","committed_load","distance_so_far"],
      "properties": {
        "vehicle_id": {"type":"string","minLength":1},
        "phase": {"enum":["at_depot","traveling","waiting","serving","blocked","returned"]},
        "position": {"$ref":"#/$defs/position"},
        "active_order_id": {"anyOf":[{"type":"integer","minimum":1},{"type":"null"}]},
        "completed_ids": {"type":"array","items":{"type":"integer","minimum":1},"uniqueItems":true},
        "locked_ids": {"type":"array","items":{"type":"integer","minimum":1},"uniqueItems":true},
        "pending_ids": {"type":"array","items":{"type":"integer","minimum":1},"uniqueItems":true},
        "onboard_load": {"type":"number","minimum":0},
        "remaining_capacity": {"type":"number","minimum":0},
        "available_at_estimate": {"anyOf":[{"type":"number","minimum":0},{"type":"null"}]},
        "committed_load": {"type":"number","minimum":0},
        "distance_so_far": {"type":"number","minimum":0}
      }
    },
    "position": {"oneOf":[{"type":"object","additionalProperties":false,"required":["node_id","xy"],"properties":{"node_id":{"type":"integer","minimum":0},"xy":{"type":"array","items":{"type":"number"},"minItems":2,"maxItems":2}}},{"type":"object","additionalProperties":false,"required":["from_node_id","to_node_id","progress","xy"],"properties":{"from_node_id":{"type":"integer","minimum":0},"to_node_id":{"type":"integer","minimum":0},"progress":{"type":"number","minimum":0,"maximum":1},"xy":{"type":"array","items":{"type":"number"},"minItems":2,"maxItems":2}}}]},
    "riskOrder": {
      "type": "object",
      "additionalProperties": false,
      "required": ["order_id","vehicle_id","predicted_service_start","slack","eligible"],
      "properties": {
        "order_id": {"type":"integer","minimum":1},
        "vehicle_id": {"type":"string","minLength":1},
        "predicted_service_start": {"anyOf":[{"type":"number","minimum":0},{"type":"null"}]},
        "slack": {"anyOf":[{"type":"number"},{"type":"null"}]},
        "eligible": {"type":"boolean"}
      }
    },
    "decision": {
      "type": "object",
      "additionalProperties": false,
      "required": ["kind","schema_version","instance","scenario_id","as_of","base_revision","policy","remaining_routes","transfers","decision_runtime_seconds"],
      "properties": {
        "kind": {"const":"decision"},
        "schema_version": {"const":"0.1"},
        "instance": {"type":"string","minLength":1},
        "scenario_id": {"type":"string","minLength":1},
        "as_of": {"type":"number","minimum":0},
        "base_revision": {"type":"integer","minimum":0},
        "policy": {"enum":["basic_c","enhanced_c"]},
        "remaining_routes": {"type":"array","items":{"$ref":"#/$defs/remainingRoute"}},
        "transfers": {"type":"array","items":{"$ref":"#/$defs/transfer"}},
        "decision_runtime_seconds": {"type":"number","minimum":0}
      }
    },
    "remainingRoute": {
      "type": "object",
      "additionalProperties": false,
      "required": ["vehicle_id","customer_ids"],
      "properties": {
        "vehicle_id": {"type":"string","minLength":1},
        "customer_ids": {"type":"array","items":{"type":"integer","minimum":1},"uniqueItems":true}
      }
    },
    "transfer": {
      "type": "object",
      "additionalProperties": false,
      "required": ["order_id","from_vehicle_id","to_vehicle_id","insert_at","decided_at"],
      "properties": {
        "order_id": {"type":"integer","minimum":1},
        "from_vehicle_id": {"type":"string","minLength":1},
        "to_vehicle_id": {"type":"string","minLength":1},
        "insert_at": {"type":"integer","minimum":0},
        "decided_at": {"type":"number","minimum":0}
      }
    },
    "evaluation": {
      "type": "object",
      "additionalProperties": false,
      "required": ["kind","schema_version","instance","scenario_id","policy","scoring_version","score","stops","vehicles","transfers","coordinates"],
      "properties": {
        "kind": {"const":"evaluation"},
        "schema_version": {"const":"0.1"},
        "instance": {"type":"string","minLength":1},
        "scenario_id": {"type":"string","minLength":1},
        "policy": {"enum":["normal_reference","baseline","basic_c","enhanced_c"]},
        "scoring_version": {"type":"string","minLength":1},
        "score": {"$ref":"#/$defs/score"},
        "stops": {"type":"array","items":{"$ref":"#/$defs/stop"}},
        "vehicles": {"type":"array","items":{"$ref":"#/$defs/trace"}},
        "transfers": {"type":"array","items":{"$ref":"#/$defs/transfer"}},
        "coordinates": {"type":"array","items":{"$ref":"#/$defs/coordinate"}}
      }
    },
    "score": {
      "type": "object",
      "additionalProperties": false,
      "required": ["served_on_time","late_stops","unserved","lateness_minutes","worst_lateness_minutes","distance","extra_distance","couriers","risk_cohort_count","rescued_risk_count","risk_rescue_rate","newly_late_orders","newly_unserved_orders","transfer_count","decision_runtime_seconds","hard_violation_count","hard_violations"],
      "properties": {
        "served_on_time": {"type":"integer","minimum":0},
        "late_stops": {"type":"integer","minimum":0},
        "unserved": {"type":"integer","minimum":0},
        "lateness_minutes": {"type":"number","minimum":0},
        "worst_lateness_minutes": {"type":"number","minimum":0},
        "distance": {"type":"number","minimum":0},
        "extra_distance": {"type":"number"},
        "couriers": {"type":"integer","minimum":0},
        "risk_cohort_count": {"type":"integer","minimum":0},
        "rescued_risk_count": {"type":"integer","minimum":0},
        "risk_rescue_rate": {"anyOf":[{"type":"number","minimum":0,"maximum":1},{"type":"null"}]},
        "newly_late_orders": {"type":"integer","minimum":0},
        "newly_unserved_orders": {"type":"integer","minimum":0},
        "transfer_count": {"type":"integer","minimum":0},
        "decision_runtime_seconds": {"type":"number","minimum":0},
        "hard_violation_count": {"type":"integer","minimum":0},
        "hard_violations": {"type":"array","items":{"$ref":"#/$defs/violation"}}
      }
    },
    "violation": {
      "type": "object",
      "additionalProperties": false,
      "required": ["constraint","vehicle_id","order_id","at","excess"],
      "properties": {
        "constraint": {"enum":["capacity","depot_due","duplicate_order","fleet_limit","invalid_route","history_lock"]},
        "vehicle_id": {"anyOf":[{"type":"string","minLength":1},{"type":"null"}]},
        "order_id": {"anyOf":[{"type":"integer","minimum":1},{"type":"null"}]},
        "at": {"anyOf":[{"type":"number","minimum":0},{"type":"null"}]},
        "excess": {"anyOf":[{"type":"number","minimum":0},{"type":"null"}]}
      }
    },
    "stop": {
      "type": "object",
      "additionalProperties": false,
      "required": ["order_id","vehicle_id","status","arrived_at","service_started_at","service_finished_at","load_after"],
      "properties": {
        "order_id": {"type":"integer","minimum":1},
        "vehicle_id": {"anyOf":[{"type":"string","minLength":1},{"type":"null"}]},
        "status": {"enum":["on_time","late","unserved"]},
        "arrived_at": {"anyOf":[{"type":"number","minimum":0},{"type":"null"}]},
        "service_started_at": {"anyOf":[{"type":"number","minimum":0},{"type":"null"}]},
        "service_finished_at": {"anyOf":[{"type":"number","minimum":0},{"type":"null"}]},
        "load_after": {"anyOf":[{"type":"number","minimum":0},{"type":"null"}]}
      }
    },
    "trace": {
      "type": "object",
      "additionalProperties": false,
      "required": ["vehicle_id","initial_customer_ids","actual_customer_ids","depot_return_at","legs","blocks"],
      "properties": {
        "vehicle_id": {"type":"string","minLength":1},
        "initial_customer_ids": {"type":"array","items":{"type":"integer","minimum":1},"uniqueItems":true},
        "actual_customer_ids": {"type":"array","items":{"type":"integer","minimum":1},"uniqueItems":true},
        "depot_return_at": {"anyOf":[{"type":"number","minimum":0},{"type":"null"}]},
        "legs": {"type":"array","items":{"$ref":"#/$defs/leg"}},
        "blocks": {"type":"array","items":{"$ref":"#/$defs/blockTrace"}}
      }
    },
    "leg": {
      "type": "object",
      "additionalProperties": false,
      "required": ["from_node_id","to_node_id","departed_at","arrived_at","distance"],
      "properties": {
        "from_node_id": {"type":"integer","minimum":0},
        "to_node_id": {"type":"integer","minimum":0},
        "departed_at": {"type":"number","minimum":0},
        "arrived_at": {"type":"number","minimum":0},
        "distance": {"type":"number","minimum":0}
      }
    },
    "blockTrace": {
      "type": "object",
      "additionalProperties": false,
      "required": ["station_id","occurred_at","released_at"],
      "properties": {
        "station_id": {"type":"integer","minimum":1},
        "occurred_at": {"type":"number","minimum":0},
        "released_at": {"type":"number","minimum":0}
      }
    },
    "coordinate": {
      "type": "object",
      "additionalProperties": false,
      "required": ["node_id","xy"],
      "properties": {
        "node_id": {"type":"integer","minimum":0},
        "xy": {"type":"array","items":{"type":"number"},"minItems":2,"maxItems":2}
      }
    }
  }
}
```
