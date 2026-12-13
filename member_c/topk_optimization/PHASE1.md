# Member C 第二阶段优化

阶段 1 在 2022-08-20 至 2022-09-24 的完整 Mixed 验证池对两个历史模型重新打分。A 的原版 Grader 以 K=5、10、20 回放。Early Coverage@60min 使用 A 选中的首次提醒，由已知超时订单中提前至少 60 分钟的命中数除以全部已知超时且符合候选资格的订单数。

## 冻结记录

- [实验计划](experiment_plan.json)与其 [SHA-256](experiment_plan.sha256)定义后续实验，包括两个时间窗、扰动口径、排名、入选门槛、回退、统计与 Historical Test 截止。
- 本机输入清单由复现命令生成。[交付输入指纹](delivery/01_protocol/input_fingerprints.json)提供相对路径和内容指纹。迁移到其他机器时，用相同交付文件另建路径清单，核对文件内容哈希。历史数据和产物保持只读。
- 两套运行环境的版本包含在 [最终冻结记录](delivery/01_protocol/frozen_models.json) 中。本地运行目录保留完整环境清单。生成环境和模型环境分别封存。两套环境中的具体依赖归因仍未定位，逐行产物比对是扰动环境验收条件。

## 在本机复跑阶段 1

在仓库根目录打开 PowerShell。现有清单已封存，运行命令使用新的输出路径。

```powershell
$phase = Join-Path (git rev-parse --show-toplevel) 'member_c/topk_optimization'
$modelPython = Read-Host '模型环境的 Python 可执行文件'
$corruptionPython = Read-Host '扰动与制图环境的 Python 可执行文件'
& $modelPython -X utf8 -B (Join-Path $phase 'reproduce_baselines.py') (Join-Path $phase 'runs\phase1_recheck\baselines')
& $corruptionPython -X utf8 -B (Join-Path $phase 'verify_corruption.py') (Join-Path $phase 'runs\phase1_recheck\corruption')
```

`freeze_inputs.py <工作区根目录> --output <新清单路径>` 可生成独立的路径和 SHA-256 清单，命令拒绝覆盖现有文件。预测和扰动脚本要求新运行目录。回放报告会区分浮点数变化、同轮排名变化和最终提醒事件变化。

## 实验产物

- [基线复现结果](delivery/02_validation/baseline_reproduction.json)。本地基线运行目录含日志和 A 原版评分器的两份结果。
- 本地扰动回归结果记录环境、参数、输出指纹、逐行差异与故障标记。重生成的 Parquet 与两份模型评分 Parquet 保留在本地运行目录，由本目录的 Git 忽略规则排除。
- 阶段 1 仅使用共享验证期回放，Historical Test 归档只计算了整个文件的指纹。
