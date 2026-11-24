# DS4023 Member B · 取件 ETA 与超时预警

Member B 用 LightGBM 预测剩余取件时间，并按 `predicted_pickup_eta_minutes - remaining` 对可能超时的订单排序。以下实验各自保留数据范围、模型版本和运行记录。

| 分类 | 内容 |
|---|---|
| [原始实验](final%20project/part_b/) | 取件 ETA 原版代码、模型、早期实验及结果核验 |
| [组内 Validation](final%20project/part_b/group_validation/) | 原版 B0、组内评分与验证结果 |
| [独立改进](final%20project/part_b/improvements/) | 参数对照、ETA 诊断及历史交付 |
| [鲁棒性 Validation](B_robustness/) | B0–B3、分周和消融、36 组压力测试、图表及冻结 B2_c75 模型 |
| [正式 Test](B_robustness/test/B_test_report.md) | A 的五个固定情景、B0/B2 的十份逐行评分、回放结果和审计 |
| [噪音中断数据集](https://github.com/lydia060115/ML-Project/tree/main/datasets/noise_outage) | 原始 `含噪音中断数据.zip`、来源与校验信息 |

Test 提交的 `B_test_scores.parquet` 对应 B0 干净视图，`B2_test_clean_scores.parquet` 对应 B2_c75 干净视图。其余八份评分及 [Test 汇总](B_robustness/test/B_test_comparison.csv) 保留在正式 Test 目录。原 Test 总归档的各条目以独立文件发布，冻结模型和配置位于 `B_robustness/`。历史交付中用于复查的两份 B ZIP 保留原文件。

复现命令从 `member_b/` 运行。通过组内渠道取得 `DS4023_A_validation_bundle.zip` 和 `DS4023_test_A.zip`。如果要重算 ETA 误差，还需提供此前使用的上海 LaDe-P 原始 Parquet。Validation 的输入准备步骤见 [复现说明](B_robustness/README.md)，正式 Test 的预测与核验步骤见 [Test 报告](B_robustness/test/B_test_report.md)。发布版日志以占位符代替本机路径。
