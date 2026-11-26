# 阶段 6–9 复现

在仓库根目录打开 PowerShell。需要阶段 1 和阶段 2–5 封存的全部输入、预测、指标和模型。以下命令写入独立的 `runs/stages_6_9`。相同环境和输入下重跑会复用通过哈希核验的检查点。

```powershell
$phase = Join-Path (git rev-parse --show-toplevel) 'member_c/topk_optimization'
$run = Join-Path $phase 'runs\stages_6_9'
$modelPython = Read-Host '模型环境的 Python 可执行文件'
$corruptionPython = Read-Host '扰动与制图环境的 Python 可执行文件'
& $modelPython -X utf8 -B (Join-Path $phase 'run_stress.py') $run --corruption-python $corruptionPython --workers 3
& $modelPython -X utf8 -B (Join-Path $phase 'run_diagnostics.py') $run
& $modelPython -X utf8 -B (Join-Path $phase 'run_paired.py') $run --workers 3
& $modelPython -X utf8 -B (Join-Path $phase 'run_outage_cohorts.py') $run --workers 2
& $modelPython -X utf8 -B (Join-Path $phase 'report_optimization.py') $run
& $corruptionPython -X utf8 -B (Join-Path $phase 'plot_stress.py') $run
```

- `stress/stress.json` 是 37 个视图的输入、评分与评价指纹清单。复用阶段 2–5 的七个视图和评分。新视图每次只生成一份，四模型共享。同一模型对特征未变动的行复用已验证的 Clean 分数。
- `reports/complete_stress.csv` 包含 444 条总体结果，包括已知提醒分母、中断暴露队列以及当轮中断命中。`stress/stress_weekly.csv` 保留 2,664 条 A 分周记录。`reports` 包含均值和最小、最大范围、业务指标、各模型最差周与退化视图。
- `cases/slot_10_cases.csv` 和 `slot_10_neighbors.csv` 分别记录关键订单及第 8–12 名附近的候选。实际动态池与共同未提醒池使用单独字段。两策略选择时刻不同的订单可能有两条换位事件。全部事件、逐单最终状态和机制统计均在 `cases`。
- `boundary_summary/boundary_by_seed.csv` 比较两窗全部预定选模视图的完整池和缩减池。缩减池对四模型重新排序、补位和去重。
- `paired_summary` 输出 37 个场景或种子各自的 K=10 配对计数、区间和分周数据。`pairs` 保留每份逐单状态及 Bootstrap 样本。Coverage 归属首次符合资格周，提醒、Precision 和中位提前量归属实际发出周。
- `figures` 包含四张 Validation 图及制图环境记录。`reports/results.md` 是跨强度结果的人工汇总。

所有阈值、干扰参数和统计方法来自已封存的实验计划。主案例为共享验证期 moderate Mixed、种子 20261124、K=10。训练快照数和验证期整窗快照数只用于事后描述订单。统计区间为逐视图区间，各扰动种子共享验证订单。
