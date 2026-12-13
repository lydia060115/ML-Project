# Phase 1 · Solomon 动态回放与无转派延误基线

DS4023 Machine Learning｜Member C｜2026-11-29（北京时间）

## 1. 验收结果

完成 **56 组 Normal Reference + 168 组 Delayed Baseline**。零延误回放复现 B 的 5,600 单全部按时、448 车次及原始总路程 63,623.28065076759。168 组延误使用同一批原始路线、不转派，按时率随 30、60、120 三档分别为 **98.64%、97.14%、95.43%**，返仓超限分别为 **14、21、27 车次**。四组的未服务、重复、缺单和容量违反均为 0。

本阶段通过 18 项单元测试、56 例 B 零延误检查、27 格 D 小样本复现。正式 224 个场景各重复回放一次，相同输入下的轨迹和分数指纹均一致（排除实测耗时）。Phase 2 已具备在开发集上搭建 Basic C 原型的技术条件。正式策略对比仍需确认第 8 节的协议。未实施转派、重训模型、修改上游文件、合并、提交或推送。

## 2. 工作区、依赖和复现

原本地仓库位于 `D:\ml_project\ML-Project-c-upload`，HEAD `4e84430bd289299ada6aa99ad9bad308ab68a109`。开发交付位于独立的 `D:\ml_project\member_dispatch\member_c`，依赖来自 Phase 0 的 bare 库下 `phase0_snapshot\d-solomon\member_dispatch`。原仓库的工作树状态仍为 `## c...origin/c`，`git diff --exit-code HEAD --`、`git diff --check` 与 `git diff --name-status` 均无变更。上游快照内容按 Git blob 与 SHA-256 校验，代码只写入 Member C Solomon 目录。

| 依赖 | Git 提交及用途 |
|---|---|
| A `dispatch` | `9fa40c67dbdf2e0ea9c01c725d521d3dbe88cebc`。56 个 `data/*.txt`、`source.json`；`code/solomon_dispatch_baselines.py` 的 `load_instance()` 和 `grade()` |
| B `b-solomon` | `3b17757b9293e95535f925e109efcbe9277f128a`。直接读取 `results/b_100.json` 的 `instances.<实例>.member_b`；计划 Git blob `7e4d3f264f2bd6b896febcd101ebf8bf7339446c` |
| D `d-solomon` | `7e0fd75ce2d0d0855ca95ad346871f1f8d1aa6ac`。`travel_table()`、`block_plan()` 和验收用的官方响应。`results/d_100.json` 的 Git blob `08af0cef80ef49779d0363549404ffb98e65422b` |

[依赖锁](dependency_lock.json) 记录 62 个文件的来源分支、Git blob、原始字节与本机快照的 SHA-256，以及评分容差。运行环境为 Windows 11、Python 3.13.13、Matplotlib 3.11.2、jsonschema 4.26.0。数据读取、回放、评分和统计由 Python 标准库实现，Matplotlib 用于 PNG，jsonschema 用于测试观测契约。A 的 OR-Tools 和 B 的求解器 (包括 `plan()`) 未进入运行路径。实验 [provenance.json](results/phase1_v1/provenance.json) 记录运行环境、评分版本、冻结清单摘要及代码哈希。

从此报告所在目录运行以下命令。现有清单由每次运行验证。若用不同机器，可在两条 `run.py` 命令末尾加 `--upstream <被冻结的 member_dispatch 路径>`。所有复跑输出使用新名称。

```powershell
python -X utf8 -B test_phase1.py --report test_results_rerun.json
python -X utf8 -B run.py verify --out results/validation_rerun
python -X utf8 -B run.py run --out results/phase1_rerun
```

如需独立重生清单，执行 `python -X utf8 -B run.py freeze --manifests manifests_rerun`，再给上面的 `verify` 和 `run` 增加 `--manifests manifests_rerun`。`run` 每次先验收 B 和 D，小样本若不匹配会立即失败。单元测试可单独留存输入、期望、实际和通过状态。

## 3. 冻结场景和数据划分

[场景清单](manifests/scenarios.json) 与 [实例划分](manifests/instance_split.json) 在查看正式结果前写入。56 个实例的每条部署路线均有至少一个客户，可以直接采用 D 的代码。每例无延误 1 组，再各取 D 的 `courier_block` 30.0、60.0、120.0、种子 1 各一组。保持 D 的浮点种子字符串（如 `60.0`）与调用顺序。档位参与 D 的设种，同一实例的三档可能选到不同车和停顿站。因此每档是冻结事件样本，跨策略可按完全相同的场景配对。跨档汇总同时反映停顿时长和取样位置变化；单种子结果不能解释为同一停顿位置下的纯时长效应。

车辆 ID `b:<route_index>` 在实例内对齐 B 的原始 0 基下标。`inputs.py:87` 调用 D 的事件生成器，`scenario_manifest()`（119 行）提供唯一 `scenario_id`、实例与路线哈希、车/站、绝对触发和释放时间、持续时长和种子。停顿在该站服务完成后生效，站点可以是最后一单。原始计划哈希对冻结 JSON 的 `routes` 序列计算，包含仓库、原车辆顺序和每车客户顺序。时间和距离分别使用 **Solomon time units** 与 **Solomon distance units**，沿用 A 的双精度欧氏距离和单位速度。D 源字段 `minutes` 及沿用的 `lateness_minutes` 是兼容命名，其数值按基准时间单位记录。

划分单位为整个实例。Phase 0 已查看的 C101、R101、RC101 固定归 Development。各实例族内对其余实例用 `SHA-256(protocol + "|split|" + instance)` 排序，从头选 `round(组大小 / 4)` 个为 Held-out。

| 组 | C1 | C2 | R1 | R2 | RC1 | RC2 | 合计 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Development | 7 | 6 | 9 | 8 | 6 | 6 | 42 |
| Held-out | 2 | 2 | 3 | 3 | 2 | 2 | 14 |

同一实例的四组均进入同一部分。Held-out 汇总另存 [held_out_metrics.csv](results/phase1_v1/held_out_metrics.csv)（14 零延误、42 延误），逐站记录可由原始文件的 `split` 和 `scenario_id` 连接。Phase 2 的规则、阈值与耗时约束应只用 Development 设定。

## 4. 回放、时点观测与接口

| 入口 | 调用和产物 |
|---|---|
| `inputs.Bundle.case(name)`（`inputs.py:78`） | 用 A 解析 Solomon 实例，按 B 原顺序把客户 ID 转为 A 节点索引，构造原始路线与校验信息 |
| `simulate(instance, routes, blocks=())`（`replay.py:66`） | 从 `depot.ready` 计算每车全量 `Leg`、`Stop`、`Block` 和实际返仓。返回仅供模拟/评估内部持有的 `Replay` |
| `observe(replay, as_of)`（`replay.py:196`） | 返回脱离内部数据的时点观测。各车含位置/相位、已完成订单、已执行弧、锁定订单、待执行序列、负载/容量、停顿、预计和已发生返仓信息 |
| `score(replay, runtime_seconds=...)`（`scoring.py:8`） | 从实际执行记录重算指标，时间与结构完整性分开输出 |
| `run.py:51,66,118` | 验收上游，运行冻结清单，产出逐单和逐车辆的离线 JSONL、逐场景和分层 CSV/JSON、指纹及图表 |

每段按 `arrival = departure + distance`、`start = max(arrival, ready)`、`finish = start + service` 计算。停顿锁住下一次发车，后续等待可逐站吸收部分或全部延误。累计需求在服务完毕时计入已取；已取负载随车直到返仓。返仓后当前车上负载归零，`picked_up_load` 保留累计量。位置为原始节点坐标或当前弧按等速直线插值。`executed_legs` 只列完结弧，`distance_so_far` 还计入当下正在经过的弧的已行部分。`pending_ids` 排除已锁的下一单，`remaining_route` 包含待完成的锁定单和返仓节点。半开时间区间确保同刻先记录完成和载荷，再进入停顿，释放后才允许下一弧。同刻跨车事件可独立发生，观测按事件时刻、车 ID、站 ID 稳定排序。

模拟器内部掌握完整事件与所有轨迹。策略侧 [观测 Schema](schemas/dispatch_v0_1.json) 以 Phase 0 草案为基础，版本为 `0.1-phase1`。实现使用 `events[]` 表达空历史和多个同刻事件，补充了 `elapsed_duration`、`executed_legs`、`remaining_route`、`estimated_depot_return_at`、`depot_return_at`。观测省略离线 `scenario_id`、档位、种子、未来事件表及未来已实现时刻；`risk_orders` 在当前阶段始终为空。没有发布预计恢复点时，停顿中的可用时刻和预计返仓为 `null`，其他车辆预测使用当前承诺点和标称行驶时间。`depot_return_at` 只在已返仓后出现。业务侧必须只收到 `observe()` 的返回值；离线 JSONL 与内部 `Replay` 不进入策略接口。

暂定锁定规则为已取件、服务中、到站等待、当前在途目的单和已驶向仓库的返回弧不可更改。无新增车，已返仓车不再出发，已执行前缀不重置。`eligible_order_ids` 是未锁且未取订单集合，接手车是否可行留给后续策略校验。`can_receive_more` 仅表示车辆当前可列入接单评估，最终仍需检查余段和容量。本阶段没有转派动作或路线更新接口。

## 5. 动态评分定义

主评分版本 `c-dynamic-v1`。客户和返仓用 A 的 `1e-7` 时间容差，容量沿用 A 直接比较，距离全精度计算。D 回归另用 D 的 `1e-9`；这批正式场景与其分类一致。A 的静态 `grade()` 保留为零延误门槛。动态输出含以下指标（字段名沿用 D 或补充）。

| 指标 | 字段与定义 |
|---|---|
| Total Orders / On-time Orders | `total_orders` 为原实例客户数。`served_on_time` 为实际完成且服务开始 ≤ 客户截止 + 容差的订单数 |
| Late / Unserved Orders | `late_stops` 为已完成且实际开始超过客户截止 + 容差。`unserved` 原始任务中最终无完成记录的数量。三类加总为 Total Orders |
| On-time Rate | `on_time_rate` = On-time Orders / Total Orders；每个正式实例分母为 100 |
| Total / Mean / Maximum Tardiness | `lateness_minutes`、`mean_tardiness_late_orders`、`worst_lateness_minutes`。只对迟到订单用实际开始减截止。均值分母为迟到单数；没有迟到时均值 `null`，总量与最大值 0 |
| Total Distance / Deployed Vehicles | `distance` 为已行闭合路线的所有欧氏弧之和（含返仓，不把停顿算成路程）；`couriers` 为部署的 B 车辆数 |
| Depot Overtime Vehicles / Total / Maximum Depot Overtime | `depot_overtime_vehicles`、`total_depot_overtime`、`maximum_depot_overtime`。实际返仓超过仓库截止 + 容差的车辆计数、返仓差值合计及最大值，无超限为 0 |
| Capacity Violations / Duplicate Orders / Missing Orders | `capacity_violations` 对任一取件点出现超载的车辆每车计一次。`duplicate_orders` 按重复分配或重复执行的客户 ID 计；`missing_orders` 是原计划中漏分配的原始任务数。另记执行丢失 `lost_order_ids`、陌生 ID 和超车队 |
| Runtime | `runtime_seconds` 为单场景仿真及评分实测耗时，排除载入、校验、文件输出与作图 |

完整性错误进 `logic_violation_count`，任一正式场景出现这类错误或未服务就停止生成。客户或仓库时间不达标时 `time_constraints_met=false`。固定路线已通过零延误门槛，且延误回放保留全部任务、车次和路线，故对应时间损失标记 `external_delay`。不按仓库截止截断路线，也不把最终完成的迟到单改记为未服务。动态可行性口径须由 A 确认；产物没有笼统的「可行=true」标记。

## 6. 验证

**B 零延误。** 56 个实例各 100 单，部署合计 448，路程按原始精度合计 63,623.28065076759。逐实例路程与 B 存档最大差为 0，包含返仓在内的逐站时刻最大差为 `4.55 × 10⁻¹³`，在 A 的容差内。没有迟到、未服务、重复、缺单、容量违反或返仓超限。验收明细见 [b_zero_validation.json](results/validation/b_zero_validation.json)。

**D 复现。** C101、R101、RC101 × 30/60/120 × 种子 1 × 三响应，共 27 格通过。9 格 `as_is` 使用 C 回放，同时核对 D 原代码、存档及按 D 规则独立计算的逐站到达、服务开始/完成、负载与返仓。18 格 `shed` / `resplit` 调用 D 原代码，仅作外部压力参照。`resplit` 的加车从仓库开放时刻重新计时，未用作固定车池基线。验收见 [d_small_sample.json](results/validation/d_small_sample.json) 和 [representative_observations.json](results/validation/representative_observations.json)。

R101 60 档中，`b:10` 在 79 完成客户 75 后停顿，已完成 72、75，已取 43、剩余容量 157。当时其他车辆有 10 辆服务中、6 辆行驶、3 辆等待。RC101 60 档中，`b:3` 在 `t=45` 完成客户 83 后停至 `t=105`。下一单 64 的服务开始由 53.0622577483 移到 113.0622577483，截止 83。之后的等待吸收部分停顿，最终返仓 263.8090593062，较期限 240 超出 **23.8090593062**。支持独立检查车辆日志与 [RC101 逐站图](results/phase1_v1/figures/05_rc101_timeline.png)。

**正式原始文件核验。** 回读全部 224 个 JSONL 记录，校验与冻结清单、订单守恒、原路线和重复运行指纹一致。168 个延误场景与 D 存档的同种子 `as_is` 逐格核对，最大累计迟到差 `1.14 × 10⁻¹³`、最大距离差 `2.27 × 10⁻¹³`。正式回放的单场景耗时中位数约 0.37 ms、P95 约 0.57 ms（本机测量）。

**单元测试 18/18。** [逐项测试报告](test_results.json) 为每项保存输入、完整预期、实际和 PASS/FAIL。下表列出主要检查值。

| 测试 | 输入与期望 | 实际 |
|---|---|---|
| 01 零延误 | 三单直线，开始 [1,4,6]，返仓 10，距离 6 | 相符，PASS |
| 02 完全吸收 | 订单 2 在 10 开窗，停 4，开始 [1,10,12]，返仓 16 | 相符，PASS |
| 03 部分吸收 | 同窗口停 8，后两个开始和返仓各推迟 2 | 相符，PASS |
| 04 传播 | 无等待停 5，后两单开始 9、11，返仓 15 | 相符，PASS |
| 05 客户截止边界 | 服务恰在 4 开始、5 完成，按时 | 3 单按时，PASS |
| 06 单车多车状态 | t=0.5 在弧上；t=2.5 两车分别服务、等待 | 相符，PASS |
| 07 容量边界 | 取件总量 9，限额 9 与 8 | 0 违反和超 1，PASS |
| 08 仓库截止边界 | 返仓恰等于期限 10 | 0 超限，PASS |
| 09 返仓超限 | 停 5；返仓与客户各超 5，迟到单继续完成 | 相符，PASS |
| 10 历史不可变 | 修改已经返回的观测再查询 | 已完成历史未变，PASS |
| 11 锁定 | 在途、等待、服务锁定当前单，返仓后不可接单 | 相符，PASS |
| 12 唯一性和完整性 | 人为重复订单 2 并去掉订单 3 | 重复 1、缺 1、未服务 1，PASS |
| 13 路程不变 | 最后一站停 5，返回弧锁定 | 距离皆为 6，PASS |
| 14 隐藏未来 | 相同开始、真实持续 4/8，在停顿前和持续中观测相同 | 相符，只在首次释放后分化，PASS |
| 15 重复回放 | 相同输入两次 | 轨迹、评分、观测相等，PASS |
| 16 同刻事件 | 两车在 3 同时完成并停顿，在 4 释放 | 先记完成，再停顿，释放后行驶，PASS |
| 17 A 容差 | 时间差 5e-8 和 2e-7 | 内侧为零违反，外侧各一项，PASS |
| 18 Schema 隔离 | 验证不同时点，人工添加未发生的 `released_at` | 正常观测通过，泄露字段被拒，PASS |

## 7. 正式无转派基线

每档 56 场景、5,600 个订单。车辆超期和场景超期在本实验数值相同，每例只停一辆车。距离在每档都是 **63,623.28**，总车次在每档都是 **448**。

| 停顿时长 | 平均按时率 | 迟到单 | 累计迟到 | 返仓超限车次 | 累计返仓超限 | 有迟到场景 | 有损失场景 |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 | 100.00% | 0 | 0.00 | 0 | 0.00 | 0 | 0 |
| 30 | 98.64% | 76 | 1,192.17 | 14 | 265.32 | 35 | 38 |
| 60 | 97.14% | 160 | 5,538.84 | 21 | 745.72 | 39 | 42 |
| 120 | 95.43% | 256 | 17,812.52 | 27 | 2,198.23 | 50 | 51 |

有损失指出现客户迟到或返仓超限，避免遗漏客户全按时、但仓库超时的场景。在有损失的子集中，按时率分别为 **98.00%、96.19%、94.98%**。166/168 场景至少一个服务开始或返仓时刻推迟，131/168 出现损失。完全吸收定义为下游所有服务开始以及实际返仓均与正常对照一致。30、60、120 各有 **1、1、0** 场景完全吸收，分别是 R204 和 R207。若只看最终返仓时刻，分别有 **14、11、4** 场景完全抵消了返仓推迟，部分仍有中途客户迟到。

| 实例族（实例数） | 30 档迟到订单率 / 返仓超限车次 | 60 档 | 120 档 |
|---|---:|---:|---:|
| C1（9） | 0.56% / 1 | 1.89% / 2 | 3.44% / 1 |
| C2（8） | 0.50% / 2 | 2.13% / 2 | 4.00% / 4 |
| R1（12） | 2.08% / 6 | 2.42% / 9 | 4.42% / 11 |
| R2（11） | 1.09% / 0 | 2.73% / 1 | 4.64% / 2 |
| RC1（8） | 1.63% / 5 | 2.63% / 7 | 4.38% / 8 |
| RC2（8） | 2.13% / 0 | 5.75% / 0 | 6.75% / 1 |

在冻结样本中，RC2 的 120 档客户迟到率最高（6.75%），同时仅 1 辆车返仓超限。R1 同档有 11 辆超限。这两类损失需要分开汇报。

原始结果与图表均可从报告打开。

- 原始逐单及车辆轨迹：[Normal Reference JSONL](results/phase1_v1/normal_reference.jsonl)、[Delayed Baseline JSONL](results/phase1_v1/delayed_baseline.jsonl)。
- 指标：[逐场景 CSV](results/phase1_v1/scenario_metrics.csv)、[分层汇总 CSV](results/phase1_v1/summary.csv)、[分层汇总 JSON](results/phase1_v1/summary.json)、[重复运行指纹](results/phase1_v1/repeatability.json)。
- 图表：[按时率](results/phase1_v1/figures/01_on_time_rate.png)、[累计迟到](results/phase1_v1/figures/02_total_tardiness.png)、[实例族热力图](results/phase1_v1/figures/03_family_heatmap.png)、[返仓超限](results/phase1_v1/figures/04_depot_overtime.png)、[RC101 逐站图](results/phase1_v1/figures/05_rc101_timeline.png)。

## 8. 已知限制、待确认与 Phase 2 入口

| 对接 | 待确认事项 |
|---|---|
| A | 动态可行性是否允许外生客户晚开始继续服务，以及外生返仓超限如何计罚；确认主评分 `1e-7`、容量生效和返仓卸载口径 |
| B | 继续以原部署车、首尾仓库和累积取件载荷作为唯一资源定义；车辆下标仅为当前冻结路线的 ID |
| D | 确认停顿开始即通知、真实释放时刻未知且释放时发通知，明确重决策时机及共享预测。D 当前模拟器事前知道完整时长，旧 `resplit` 的时钟更早，故只用于压力参照 |
| 小组 | 确认锁定范围、固定车池及已返仓车辆不可重新出发；确定风险阈值、在线动作预算和正式评估口径 |

Phase 1 覆盖标称行驶时间和服务后停顿。路线按平面直线、单位速度还原，实际运营里程和 GPS 需要额外数据。D 的另两类逐段扰动需要先定义何时观测到弧延误，尚未纳入。单种子能冻结基线，若要估计随机性应预注册更多种子，并对所有策略共用这批事件。

**Phase 2 技术入口**为 `observe()`、观测 Schema、冻结场景，以及 `score()` 和固定路线基线。Basic C 可先在 Development 上用可见状态和共享 ETA 估计识别 `slack = due − estimated_service_start` 较低的未锁订单，并在固定车池内枚举可行插位。比较时应从观测中的当前点、承诺动作和车上货量起算，使用统一回放来验证客户开始、接手车剩余容量与返仓。阈值和接受规则冻结后，再在 Held-out 用相同场景验证。本报告的指标衡量外生延误损失。
