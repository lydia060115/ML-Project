# DS4023 Member C：直接预测取件超时

本目录是 Member C 的 GitHub 交付副本，包含 LightGBM 二分类训练与验证、A 最新五场景正式 Test 结果、受干扰训练的鲁棒性实验，以及名额控制 Demo。正式数据年份为 **2022**，统一回放协议为 `lade-p-sh-pickup-alert-v1`。所有分数、模型与指标均来自已完成的实际实验。

## 目录

```text
member_c/
├─ README.md, requirements.txt
├─ train_classifier.py, predict_and_evaluate.py
├─ score_a_test_scenarios.py, build_demo_data.py
├─ results/          原始 C 模型、统一验证结果与边界敏感性分析
├─ test_results/     A 最新五场景正式 Test 的分数、指标及说明
├─ robustness/       受干扰训练的新模型与四组验证对比
└─ demo/             名额控制模块与预生成的验证演示数据
```

提交副本只收录现有 C 文件；未收录 A/B/D 数据与模型、虚拟环境、临时调参目录或预览截图。复现时需由组内另行提供 A 的统一验证包和最新 Test 包，并放在脚本默认的同级路径，或按脚本参数指定路径。

## 数据流与职责

1. `../DS4023_A_validation_bundle/outputs/pickup_benchmark/train_snapshots.parquet`：5,453,640 个训练快照。`late` 是布尔训练标签；`pickup_eta_target` **不是** C 的输入。
2. `validation_snapshots.parquet`：2,568,244 个验证候选，只含决策时可用的特征。模型对每行输出 `P(late=True | features)`。
3. `validation_outcomes.parquet`：只供 A 的回放评估程序使用，训练和预测脚本均不读取。
4. `C_scores.parquet`：全部验证候选的 `region_id:int64, snapshot:int64, order_id:int64, score:float64`。三个键逐行对齐 B；`score` 为超时概率。
5. A 的 `work/pickup_benchmark.py score` 原样执行 K=5/10/20 的排序回放，写出 `C_metrics.json`。每区域每半小时最多 K 单；同一订单在同一策略的全验证期内只提醒一次；同分按订单 ID 升序。

七项模型特征为 `remaining, waiting, clock_sin, clock_cos, window_minutes, region_id, courier_open_orders`。与 B 一样，`region_id` 使用训练集 `region_id.unique()` 定义 `pd.CategoricalDtype`，验证集没有新类别。`courier_open_orders` 由 A 根据快照时点及之前的接单、完成事件构造。训练标签仅在实际取件时间**严格晚于**预约结束时为真。

原始上海 `dataset.csv` 和原始 Parquet、A 的验证包、B 的结果均只读。A 的统一候选池保留 566 笔验证开始前接单、验证零点仍待取的订单；它们在训练集中均不存在。主实验保留它们；`C_boundary_sensitivity.json` 另对 A/B/C 全部策略从候选池排除同一批订单并重新回放。

## 环境与运行

在 `D:\ml_project` 的 PowerShell 中运行：

```powershell
python -m venv member_c\.venv
member_c\.venv\Scripts\python.exe -m pip install -r member_c\requirements.txt
member_c\.venv\Scripts\python.exe -X utf8 member_c\train_classifier.py --n-estimators 240 --learning-rate 0.05
member_c\.venv\Scripts\python.exe -X utf8 member_c\predict_and_evaluate.py
member_c\.venv\Scripts\python.exe -X utf8 member_c\build_demo_data.py
```

`train_classifier.py` 使用 `LGBMClassifier`，固定随机种子 42、31 叶、`min_child_samples=20`、4 线程、无类别权重，并用 `predict_proba` 检查验证概率。它保存 `results/C_model.txt`、`C_model.joblib` 和 `C_training_record.json`，不使用验证真值。`predict_and_evaluate.py` 从保存的模型重新 `predict_proba`，保存完整分数、统一指标、未知结果补充指标和边界敏感性结果。可用 `--bundle`、`--output` 等参数指定路径。后续 D 可用 `--exclude-feature courier_open_orders` 复用训练接口，但应独立输出到 D 的目录。

### 已完成的有限参数试验

按验证集主指标 K=10 覆盖率选择模型，没有使用测试期：

| 树数 / 学习率 / 叶数 / 最小叶样本 | 命中超时单 | 覆盖率 |
|---|---:|---:|
| 120 / 0.08 / 31 / 20（基础） | 6,811 | 94.36% |
| **240 / 0.05 / 31 / 20（选定）** | **6,821** | **94.50%** |
| 240 / 0.05 / 63 / 40 | 6,789 | 94.06% |

训练快照中 202,690 / 5,453,640（3.72%）为超时。当前不设置 `class_weight`，保留概率解释；本项目用概率排序，不用 0.5 阈值决定提醒。

### 统一验证结果

| K | C 命中 | C 覆盖率 | C 提醒 | 已知结果命中率 | 中位提前量 |
|---:|---:|---:|---:|---:|---:|
| 5 | 5,626 | 77.94% | 108,844 | 5.20% | 120 分钟 |
| 10 | 6,821 | 94.50% | 173,334 | 3.95% | 150 分钟 |
| 20 | 7,183 | 99.51% | 243,923 | 2.95% | 180 分钟 |

K=10 时，A 最早截止、A 逻辑回归、B ETA 的覆盖率分别为 92.27%、93.28%、95.54%。C 比 B 少命中 75 单、少发 10,365 条提醒；原报告的“超越最强基线 5 个百分点”目标**未达到**。B 与 C 的中位提前量均为 150 分钟。

覆盖率分母为曾进入候选池、结果已知的 7,218 个超时订单。A/B 的 `known_alert_precision` 分母只含结果已知的提醒。`C_supplemental_metrics.json` 另列未知结果提醒数、占全部提醒比例和 `confirmed_hit_share_all_alerts`；后者是**确认命中数 ÷ 全部提醒数**的保守补充比例，不称为标准 Precision。K=10 的未知提醒为 560 条（0.323%），保守确认命中比例为 3.935%。

排除 566 笔边界订单及其 20,766 条快照后，已知超时订单分母由 7,218 降为 7,203。C 的 K=10 覆盖率为 94.488%，主实验为 94.500%；这组敏感性分析始终使用相同的缩减候选池重新排序、补位和去重。

## 正式 Test：A 最新五场景

`score_a_test_scenarios.py` 使用冻结的 `results/C_model.txt`，对 A 最新 `DS4023_test_A` 的 clean、noise_only、missing_only、outage_only、mixed 五组测试快照分别输出全部候选概率。随后使用 A 的 `code/pickup_benchmark.py score ... --split test` 生成 `test_results/` 中的五份指标 JSON。**未重新训练或根据 Test 结果调参。**

每个场景均有 332,319 笔订单、2,600,831 个候选快照；五组候选键逐行一致。K=10 时，clean 的覆盖率为 **93.04%**、命中 7,601 单，mixed 的覆盖率为 **92.40%**、命中 7,549 单。三档名额的完整指标、分周结果及文件解释见 [正式测试说明](test_results/C_test_report.md)。`test_results/C_test_scoring_record.json` 记录模型哈希与预测输入协议。

## 鲁棒性增强实验

`robustness/` 中的 `run_robustness.py` 只用 A 提供的受干扰 **Train** 快照训练 Improved C；七项特征、`LGBMClassifier` 和原 C 的固定超参数保持一致，不混合重复的干净快照。Original/Improved 两个模型分别在干净与受干扰验证集上评分，四组 K=5/10/20 指标均由 A 的统一回放程序生成。主指标 K=10 下，原 C 在受干扰验证集覆盖率为 **93.61%**，Improved C 为 **94.39%**。设计、全部结果与限制见 [鲁棒性说明](robustness/README.md)。正式 Test 数据未用于这项增强训练或模型选择。

## Demo 接入

`demo/preview.html` 是可直接打开的独立预览。`build_demo_data.py` 从已保存的 C 分数、A 的历史回放和真值生成三个真实的区域/时刻样例至 `demo/demo_data.js`；课堂展示不会重新训练。调整 K 会更换该轮按对应名额回放的优先名单，并更新全验证集覆盖率、实际提醒数和额外发现超时单数。点击“揭晓实际结果”才显示样例真值。

现有工程没有组内网页框架。最终网页可加载 `demo/quota_module.css`、`demo/demo_data.js`、`demo/quota_module.js`，然后调用 `mountCQuotaModule(container, window.C_QUOTA_DEMO_DATA)`；这只接入 C 的模块，不修改 A/B/D 页面。**当前演示样例和总览曲线仍是验证集结果**，不能标成正式 Test 图表。

历史回放只能衡量提前识别，不能证明提醒后实际减少了多少超时。
