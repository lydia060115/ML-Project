# DS4023 Member B 鲁棒性实验

使用 LightGBM 回归预测订单剩余取件分钟数，按 `predicted_pickup_eta - remaining` 从高到低排序。实验比较原始模型 B0、受干扰训练 B1、等样本量混合训练 B2，以及在同一 B2 配方上加入输入缺失指示的 B3。模型选择与所有评估限于已经交付的 Train 和 Validation。

冻结交付模型为 B2。它在原有训练键中使用 25% 干净视图和 75% 受干扰视图，具体选择依据见[研究报告](B_robustness_report.md)。

后续 B4 实验以每区域每半小时 10 个预警名额选模，并在同一批 Test 订单上逐单比较 B0、B2 和 B4。模型配置、结果与打分命令见 [B4 取件时间预测与限额预警](top10/README.md)。

## 输入和环境

- `inputs/clean/` 保存 A 的干净训练快照、验证快照、验证结果、协议清单和统一回放代码。`inputs/corrupted/` 保存干扰包原始文件，包括脚本、说明、审计记录和示例。两个目录已准备好。
- 原 B 模型及其已发布 Validation 结果位于 `final project/part_b/group_validation/results/`。原始上海 Parquet `final project/0000 (1).parquet` 用于离线计算验证 ETA 误差。评估阶段限取验证结束前已真实取件的候选订单，训练和打分仅读取特征及训练目标。
- 下列 PowerShell 命令从包含 `B_robustness` 和 `final project` 的工作区根目录运行。实验使用 Python 3.13 和 `requirements.txt` 记录的依赖版本。

```powershell
python -m pip install -r B_robustness/requirements.txt
```

若需在另一份工作区从压缩包恢复输入，把路径换成两份原始 ZIP 的位置。脚本按文件清单提取，共 19 个文件，并核验已存在的文件与 ZIP 内容相同。

```powershell
python -X utf8 B_robustness/prepare_inputs.py --a-bundle "D:/path/DS4023_A_validation_bundle.zip" --corruption-bundle "D:/path/含噪音中断数据.zip"
```

## 复现实验

```powershell
New-Item -ItemType Directory -Force B_robustness/logs | Out-Null
python -X utf8 B_robustness/data_audit.py 2>&1 | Tee-Object B_robustness/logs/00_data_audit.log
python -X utf8 B_robustness/run_experiments.py --smoke
python -X utf8 B_robustness/run_experiments.py
python -X utf8 B_robustness/run_sensitivity.py --check-generator 2>&1 | Tee-Object B_robustness/logs/04_sensitivity_smoke.log
python -X utf8 B_robustness/run_sensitivity.py 2>&1 | Tee-Object -Append B_robustness/logs/04_sensitivity.log
python -X utf8 B_robustness/plot_results.py
python -X utf8 B_robustness/verify_delivery.py --recompute-scores 2>&1 | Tee-Object B_robustness/logs/06_delivery_verification.log
```

- 完整性核验逐行检查候选键、受保护字段、训练标签和两份验证结果，复核所有故障标记、时间窗口、示例及清单哈希。小规模运行使用 2022 年 7 月 1–2 日训练快照和 8 月 20–21 日验证快照，输出位于 `logs/smoke/`。
- 主实验加载原 `B_model.txt`，核验其 Validation 得分及 A 的整体和分周指标。B1、B2、B3 都拟合相同数量的训练候选，用同一组 LightGBM 超参数。B2 的三个受干扰样本比例为 25%、50%、75%，通过同一固定种子在对齐后的候选键上选取。B3 的三个缺失指示由当前样本的两列实际缺失值计算。
- 评分只允许 `waiting` 和 `courier_open_orders` 有缺失，交由 LightGBM 原生处理。模型输入仅限保存的特征清单。`corruption_flags` 和 `outage_windows` 用于输入审计、模拟分组和事后分层计算。验证 outcomes 及真实取件字段用于回放和误差评估。
- 主实验与敏感性实验比较 K=5、10、20。`experiment_plan.json` 记录候选范围、干净环境约束和选择顺序。敏感性实验在模型冻结以后运行，四类情景、三个强度与三个随机种子构成 36 组输入。四个模型共用每一组受干扰快照，敏感性脚本在输入和配置匹配时从已完整写出的情景续跑。可用 `--output` 指定新的输出目录。
- `--raw-data` 可用于指定同一份上海来源数据的其他本地路径。敏感性模拟使用验证候选内的订单到快递员对应关系，验证 MAE 和 RMSE 另用验证截点前可观测的真实取件记录。
- 交付核验检查表格完整性、历史基线文件、模型配置、评分文件和图表。`--recompute-scores` 另外对全部干净及受干扰验证候选重新评分并逐行核对。

## 交付文件

| 文件 | 内容 |
| --- | --- |
| [研究报告](B_robustness_report.md) | 实验结果、图表、局限性及可用于英文汇报的总结 |
| [数据审计](B_robustness_audit.json) | 行数、候选键、标签、时间范围、缺失和中断窗口核验 |
| [主比较](B_robustness_comparison.csv) | 各训练变体在两种 Validation 环境和三个 K 下的回放指标、ETA 误差和百分点差值 |
| [分周结果](B_robustness_weekly.csv) 与 [中断子组](B_robustness_outage.csv) | A 的分周口径及主场景中断子组的事后分析 |
| [消融比较](B_robustness_ablation.csv) | 每个组件相对于对应对照的指标差值 |
| [敏感性实验](B_corruption_sensitivity.csv) 与 [分周结果](B_corruption_sensitivity_weekly.csv) | 各情景、强度、种子、模型及提醒名额的结果 |
| [敏感性配置](corruption_sensitivity_config.json) | 干扰概率、误差幅度、中断时长、种子和输入及模型哈希 |
| [原始模型复核](B0_verification.json) 与 [训练记录](training_record.json) | 与已发布结果的核验、运行版本、样本数和模型选择 |
| [模型](B_robust_model.txt) 与 [模型配置](model_config.json) | 冻结模型、特征顺序、区域类别编码、缺失处理和评分公式 |
| [干净评分](B_robust_scores_clean.parquet) 与 [受干扰评分](B_robust_scores_corrupted.parquet) | 每个 Validation 候选一行，全组接口为 `region_id, snapshot, order_id, score` |
| [`figures/`](figures/) 与 [`logs/`](logs/) | 可视化、数据审计、试跑及正式 Validation 实验的运行记录 |

主表的 Coverage 和 Precision 字段为 0–1 比例，字段后缀 `_pp` 表示百分点，MAE、RMSE 和提前量单位为分钟。回归误差按候选快照计算，表中的 `eta_snapshot_count` 和 `eta_order_count` 给出相应分母。

## 正式 Test 获得授权后的打分命令

将参数替换为组内正式 Test 候选快照和新的输出路径。评分脚本验证模型哈希和特征顺序，输出与组内一致的四列评分文件，由组内统一回放程序完成后续评估。

```powershell
python -X utf8 B_robustness/predict.py "D:/path/test_snapshots.parquet" "D:/path/B_test_scores.parquet"
```

## 整合仓库的命令目录

本文以 `B_robustness/` 开始的命令相对于 `member_b/`。整合仓库根目录示例见根 README。`predict.py` 不指定配置时加载 B2；B4 必须显式传 `--config member_b/B_robustness/top10/results/model_config.json`。固定 W2 Mixed 验证包、K=10 的 B4 命中为 6,907；这不是多种子平均。
