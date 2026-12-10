# Member C：A 最新五场景正式 Test 结果

本次只使用冻结的 `member_c/results/C_model.txt`，没有重新训练、调参或选择模型。测试区间为 **2022-09-25 至 2022-10-31**。A 提供的 `DS4023_test_A` 为唯一测试输入及评估口径；原有训练、验证文件均未修改。五个场景各有 2,600,831 个候选快照、332,319 笔订单，候选键逐行一致，`test_outcomes.parquet` 文件逐字节相同。模型预测阶段只读取 `test_snapshots.parquet`；之后对每个场景使用 A 的 `code/pickup_benchmark.py score ... --split test` 评分。

## 正式测试指标

覆盖率是被提前提醒的不同超时单占曾进入候选池的已知超时单的比例；本次统一分母为 **8,170 单**。Precision 是命中超时单数除以结果已知的提醒数。五个场景的未知结果提醒均为 0。

| 场景 | K | Coverage | 命中超时单 | Alert Count | Precision | Median Lead Time |
|---|---:|---:|---:|---:|---:|---:|
| clean | 5 | 77.29% | 6,315 | 112,343 | 5.62% | 91 分钟 |
| clean | 10 | 93.04% | 7,601 | 176,302 | 4.31% | 120 分钟 |
| clean | 20 | 99.63% | 8,140 | 248,753 | 3.27% | 180 分钟 |
| noise_only | 5 | 76.44% | 6,245 | 112,386 | 5.56% | 90 分钟 |
| noise_only | 10 | 92.99% | 7,597 | 176,268 | 4.31% | 120 分钟 |
| noise_only | 20 | 99.61% | 8,138 | 248,600 | 3.27% | 180 分钟 |
| missing_only | 5 | 76.73% | 6,269 | 112,956 | 5.55% | 90 分钟 |
| missing_only | 10 | 93.02% | 7,600 | 176,584 | 4.30% | 120 分钟 |
| missing_only | 20 | 99.53% | 8,132 | 247,339 | 3.29% | 180 分钟 |
| outage_only | 5 | 77.15% | 6,303 | 112,368 | 5.61% | 90 分钟 |
| outage_only | 10 | 93.00% | 7,598 | 176,259 | 4.31% | 120 分钟 |
| outage_only | 20 | 99.63% | 8,140 | 248,650 | 3.27% | 180 分钟 |
| mixed | 5 | 76.12% | 6,219 | 113,077 | 5.50% | 90 分钟 |
| mixed | 10 | 92.40% | 7,549 | 176,514 | 4.28% | 120 分钟 |
| mixed | 20 | 99.40% | 8,121 | 247,407 | 3.28% | 180 分钟 |

## 比较与解释

原验证集 K=10 覆盖率 94.50%、Precision 3.95%、中位提前量 150 分钟。干净正式测试 K=10 覆盖率下降 **1.46 个百分点**，中位提前量减少 **30 分钟**；Precision 升至 4.31%。命中数和提醒数涉及不同日期、订单与基数，不应直接当作同一批订单的增减。

相对 clean，mixed 在 K=10 少命中 **52 单**，覆盖率下降 **0.64 个百分点**；K=5 少命中 **96 单**，覆盖率下降 **1.18 个百分点**。小幅噪音、随机缺失和一小时中断分别造成较小变化。LightGBM 使用原生缺失值处理，未因测试数据改变预处理或模型。

K=10 的 clean 分周覆盖率依次为：9/25–10/1 **94.84%**、10/2–10/8 **97.36%**、10/9–10/15 **92.97%**、10/16–10/22 **90.11%**、10/23–10/29 **89.93%**、10/30–10/31 **95.76%**。每个指标 JSON 均保存全部六段分周结果。后两周表现较低，最终报告应说明这一波动；最后一段只有两天。

A 的干扰强度和随机种子是预设的一组模拟条件，因此本次只能描述在这组条件下的敏感性。历史回放不能证明提醒会实际减少超时。

## 复现和交付文件

在 `D:\ml_project` 中用 C 的独立虚拟环境运行：

```powershell
member_c\.venv\Scripts\python.exe -X utf8 member_c\score_a_test_scenarios.py
member_c\.venv\Scripts\python.exe -X utf8 DS4023_test_A\code\pickup_benchmark.py score DS4023_test_A\clean member_c\test_results\C_test_clean_scores.parquet member_c\test_results\C_test_clean_metrics.json --split test
```

其余场景把 `clean` 同时替换为 `noise_only`、`missing_only`、`outage_only` 或 `mixed`。五份 `C_test_*_scores.parquet` 均为 `region_id:int64, snapshot:int64, order_id:int64, score:float64`，覆盖所有候选；五份 `C_test_*_metrics.json` 是 A 的正式输出。`C_test_scoring_record.json` 记录模型 SHA256 与输入协议。向 A 交付这 **11 个结果文件**及 `score_a_test_scenarios.py`、本报告即可。
