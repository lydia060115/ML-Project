# 图表索引

| 主题 | 直接查看 | 口径 |
|---|---|---|
| 四方法 | [双窗方法对照](figures/validation_methods.png) | Validation，K=10、固定配对种子 |
| 权重 | [训练权重迁移](figures/training_weight_distribution.png) | Window 2 训练，使用相同训练行 |
| 轻中重 | [Coverage](figures/coverage_by_severity.png) | Validation，四类扰动、三种子范围、明确标注 92%–96% 纵轴 |
| 覆盖与提前覆盖 | [Validation 差值](figures/coverage_and_early_delta.png) · [Historical Test 差值](figures/historical_tradeoffs.png) | 百分点，均相对重拟合 Enhanced |
| 五场景 | [Historical Test Coverage](figures/historical_coverage.png) | K=10，每视图 8,170 已知超时单 |
| 预算 | [K=5、10、20](figures/historical_budget_sensitivity.png) | Historical Test 五场景等权描述 |
| 提醒和提前量 | [Historical Test 权衡](figures/historical_tradeoffs.png) | 实际提醒量与中位提前量 |
| 推理 | [时间和模型大小](figures/inference_and_model_size.png) | Historical Mixed 同批 100,000 行、4 线程 |
| 真实换位 | [第 10 个名额](figures/validation_slot_10.png) | Validation，moderate Mixed seed 20261124 |
| 配对 | [Validation 区间](figures/paired_bootstrap_intervals.png) · [Historical Test 区间](figures/historical_paired_intervals.png) | 逐视图区间，未调整多重比较 |
| 分周 | [Validation 主案例分周](figures/weekly_coverage_delta.png) | 首次符合资格周和各周分母 |
