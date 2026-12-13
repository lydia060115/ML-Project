# 最终交付索引

| 目录 | 内容 |
|---|---|
| [01_protocol](01_protocol/) | 冻结计划、选择、输入指纹、模型配置、评分封存与结局门控 |
| [02_validation](02_validation/) | 历史基线复现、四模型双窗逐种子、聚合、训练和审计 |
| [03_stress](03_stress/) | 444 条总体、2,664 条分周、种子范围与退化 |
| [04_historical](04_historical/) | 60 条重拟合结果、单列的归档基线、配对和分周 |
| [05_diagnostics](05_diagnostics/) | 两窗缩减池、真实名额、权重迁移和逐单汇总 |
| [06_runtime](06_runtime/) | 三轮推理、吞吐、训练耗时和平台 |
| [models](models/) | 四个锁定的 Window 2 文本模型 |
| [FIGURES](FIGURES.md) | Validation 与 Historical Test 分开标注的 12 张图 |

[研究报告](FINAL_REPORT.md) · [小组速览](GROUP_BRIEF.md) · [任务书验收](ACCEPTANCE.md) · [Git 提交准备](GITHUB_PREP.md) · [哈希清单](CHECKSUMS.sha256)

完整分数和逐单结果在 `../runs` 下。保留原始清单以便本机回放。`01_protocol/score_seal.json` 的评分路径基于 `runs/stages_10_12`。精简模型记录标明原本机冻成文件的哈希，环境记录省略机器上的解释器绝对位置。
