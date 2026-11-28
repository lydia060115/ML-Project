# Member C 调度接入

对接入口在 [dispatch_interface.py](phase5/final/dispatch_interface.py)。`Basic C` 为默认值，`C-H2` 明确开启同意范围内的接手车未锁后缀重排。接口版本为 `member-c.dispatch.v1`。

## 在线提案

小组运行时维护当前车池、车辆位置、已服务及承诺状态，接收公开停顿开始/持续/释放通知，发布到 `online.public_state(state, as_of)` 兼容快照。一个已知停顿开始后，每 10 Solomon 单位及收到释放通知时请求提案。释放同刻先更新车辆状态。在线入口只传当前 JSON，完整的模拟事件档案留给离线回放。

```python
from dispatch_interface import next_proposal

result = next_proposal(observation, strategy="Basic C", cursor=None)
proposal = result["proposal"]
```

调用方可将仓库 `member_dispatch/member_c/phase5/final` 加入 Python 模块搜索路径，也可在仓库根使用 CLI。

```bash
python -X utf8 -B member_dispatch/member_c/phase5/final/dispatch_interface.py propose --input public_request.json --out public_proposal.json
```

| 输入 | 类型及语义 |
|---|---|
| `observation` | `online.public_state` 的 `0.2-phase2` 公开对象。字段为 `kind`、`schema_version`、`instance`、`as_of`、`events`、`couriers`、`risk_orders`、`eligible_order_ids`、`known_orders`、`state_revision`、`transferred_ids`、`capacity`、`nodes`。可由下方真实示例的 `observations[].observable` 获取结构 |
| `events[]` | `event_type` 为 `block_started`、`block_ongoing` 或 `block_released`。记录 `affected_vehicle_id`、`station_id`、`occurred_at`、`observed_at`、`elapsed_duration`，最多一个停顿 |
| `couriers[]` | 包含 `vehicle_id`、`phase`、`position`、`active_order_id`、`completed_ids`、`locked_ids`、`pending_ids`、`remaining_route`、`executed_legs`、负载与剩余容量、可接单状态及名义预计。站点坐标在 `position.xy`，在途位置还带弧段和比例 |
| `strategy` | `Basic C` 或 `C-H2`，无此字段默认 `Basic C` |
| `cursor` | 同一决策时刻的续传状态。新时间传 `null` 或省略，同一时刻提交成功后原样返传上一响应 `cursor` |

响应含 `schema_version`、`as_of`、`phase`、`proposal`、`cursor`。`proposal=null` 表示本拍没有后续动作。动作必有 `base_revision`、`order_id`、`source_id`、`receiver_id`、`insert_at`。联合动作另有 `operation`（`relocate` / `swap`）及 `i`、`j`。两者均从接手车未锁后缀零基索引。联合动作先按 `i`、`j` 重排，再按 `insert_at` 插入。遇到并行提交或状态变化，旧版提案要作废并用最新快照重算。冻结回放中分别通过 `online.apply` 或 `joint.apply_joint` 原子复核两车及 `base_revision`。接入实际系统时，使用相同校验和事务语义。提交后刷新观测并带续传游标再次请求，直至本拍 `proposal=null`。[公开观测](replay.py#L196) · [原子普通插入](phase2/online.py#L62) · [原子联合编辑](phase3/joint.py#L90)

## 历史回放与可视化

离线入口读取冻结的 Solomon 实例和 B 路线。可传预注册的 `--physical-id`，也可传 `--instance RC204 --notices c_notices.json`。通知文件是已发生的两条公开历史记录，顺序为开始、释放。`observed_at` 是通知实际发生的历史时刻，起点为该车在指定客户的服务完成。下面的回放命令使用正式联合重排案例。可同时查看 [公开提案请求](phase5/results/heldout_v1/web_cases/public_proposal_request.json) · [历史通知](phase5/results/heldout_v1/web_cases/block_notices.json)。

```bash
python -X utf8 -B member_dispatch/member_c/phase5/final/dispatch_interface.py offline --physical-id ddc4cc36a4d8bf2b24b3b1cbad022cb516d6cc0919e1b88a892d1a5d66ecf735 --strategy C-H2 --out c_replay.json
```

| 结果字段 | 网页用法 |
|---|---|
| `mode`、`instance`、`strategy`、`initial_route_sha256` | 识别版本、展示标题和核对基础计划。`mode=historical_offline` 允许回看完整历史 |
| `coordinates`、`initial_routes[]` | 坐标以节点 ID 为键，值为 `[x, y]`。整数键在 JSON 中为字符串。基础路线含客户 ID 顺序和车辆 ID |
| `baseline.vehicles[]`、`actual.vehicles[]` | 各车 `actual_route`、原始/实际客户 ID、累计取货量、里程、`depot_return_at`。`legs[]` 含起终节点、出发/到达与路程，可对车在腿上的位置线性插值 |
| `stops[]` | 客户、车辆、到达、服务开始、服务完成、截止和服务后载重。可在同节点显示等待和服务 |
| `observations[]` | 每拍 `at`、`when=before/after`、`observable`。用 `completed_ids` / `locked_ids` / `pending_ids` 及 `phase` 更新时间轴和实时位置 |
| `transfers[]` | 操作前后状态版本、时刻、两车、订单、插位、可选的 Relocate / Swap、接手车未锁后缀变化、预计服务变化和有符号额外路程 |
| `frozen_event`、`vehicles[].blocks[]` | 历史锚点、受影响车、站、起止，仅供离线回放 |
| `baseline.score`、`actual.score`、`constraint_checks` | 同事件的动态评分和审计。失败订单、返仓超限车和累计时间各自可从两套评分复核。`integrity_ok` 和 `time_constraints_met` 分别显示结构完整性与实际时间损失 |
| `strategy_fingerprint` | 不含计时的实际轨迹、动作及搜索指纹 |

取件服务完成后载重保留到仓库。可区分 `serving`、`waiting`、在途、停顿及返仓。历史文件中未来服务时刻和事件真实释放可用于播放，线上调用仅选 `observations[].observable` 同类公开对象。浏览器可直接加载四个实际案例的 JSON。[案例索引](phase5/results/heldout_v1/representative_cases_index.json) · [普通成功](phase5/results/heldout_v1/web_cases/simple_success.json) · [联合成功](phase5/results/heldout_v1/web_cases/joint_success.json) · [无解](phase5/results/heldout_v1/web_cases/no_feasible.json) · [成本与局部恶化](phase5/results/heldout_v1/web_cases/high_cost_or_worse.json)
