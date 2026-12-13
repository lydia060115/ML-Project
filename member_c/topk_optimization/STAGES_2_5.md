# 阶段 2–5 复现

在仓库根目录打开 PowerShell。已封存的阶段 1 工件是运行依赖。

```powershell
$phase = Join-Path (git rev-parse --show-toplevel) 'member_c/topk_optimization'
$modelPython = Read-Host '模型环境的 Python 可执行文件'
$corruptionPython = Read-Host '扰动与制图环境的 Python 可执行文件'
& $modelPython -X utf8 -B (Join-Path $phase 'run_optimization.py') (Join-Path $phase 'runs\stages_2_5') --corruption-python $corruptionPython
```

通过 `--through smoke` 或 `--through fit` 可执行到对应检查点。重复同一命令会校验并复用已完成检查点。配置、源文件或环境发生变化时，使用新运行目录。需要前置回归时，[阶段 1 说明](PHASE1.md) 给出运行方式。

- `smoke/smoke.json` 仅包含合成正确性测试。
- 每窗 `data/clean/audit.json` 记录候选、结局和训练时间检查。各受扰视图目录包含生成配置、配对检查和输出哈希。
- `models`、`predictions`、`evaluations` 独立保存模型、全量评分及 A 回放结果。每个目录的检查点绑定冻结计划、相关环境、代码、输入及产物哈希。
- `results/results.md` 是人工汇总。逐种子、聚合、配对模型差值、八个模型训练记录、两窗审计及排名均有机器可读文件。训练记录中的耗时以模型拟合为边界，运行日志同时记录准备、推理和评价。
- NDCG@10 对所有模型使用同一组已知结局行及订单 ID 平手规则。全负组采用 LightGBM 的 NDCG=1 约定，另报正负标签共存组指标。业务回放使用原 A 代码，保留未知结局候选。

正式运行在选模发布后结束。已验收表格可在 [双窗结果](delivery/02_validation/) 查看。
