# Member C Robustness Enhancement Experiment（验证集）

**数据年份：2022。** 本目录是新增实验，与 `member_c/results` 的原模型、原验证结果及 `member_c/test_results` 的五场景正式测试结果相互独立。本实验没有读取正式 Test 数据用于训练、调参或选模；这里的所有指标只来自 **2022-08-20 至 2022-09-24 验证集**。

## 输入与实验设计

- 干净 Train/Validation：`DS4023_A_validation_bundle/outputs/pickup_benchmark/`。
- 受干扰 Train/Validation：`含噪音中断数据/pickup_corrupted_v1/`。A 的《使用说明.txt》及 `corruption_manifest.json` 规定了一组模拟噪音、随机缺失和连续 60 分钟中断；比例并非真实故障率。
- 四个组合：Original C × Clean Validation、Original C × Corrupted Validation、Improved C × Clean Validation、Improved C × Corrupted Validation。
- **增强训练只用受干扰 Train 的 5,453,640 行，不混合干净 Train。** 它与原 Train 一行对应一个相同历史快照，因此不存在把同一快照同时放入训练两次或改变样本权重的问题。训练包含 714,095 个订单、202,690 条超时快照。
- Improved C 保持原 C 的 `LGBMClassifier`、七项特征、类别顺序和全部超参数：`n_estimators=240, learning_rate=0.05, num_leaves=31, min_child_samples=20, n_jobs=4, random_state=42`；未设类别权重。LightGBM 原生处理 NaN，未根据验证结果另加填补器。

实查受干扰与干净数据的 Train/Validation 候选键逐行一致且无重复；训练 `late` 标签和其余五项特征逐行相等，`validation_outcomes.parquet` 逐字节相同。只有 `waiting` 和 `courier_open_orders` 发生模拟干扰。受干扰训练两列分别缺失 575,219 / 577,591 行，受干扰验证分别缺失 269,117 / 265,385 行。manifest 的源文件、输出文件及答案 SHA256 均核对通过。

生成代码用订单 ID、快递员 ID、快照时刻和这两项特征抽样干扰，不读取结果标签；审计 flags、窗口和例子不进入模型。快递员 ID 是接单时已知属性。中断窗口抽样利用整段日期的候选快照确定可抽样位置，这是**模拟故障的位置选择**，并未成为预测特征。未发现结果标签或取件后信息进入模型输入。

## 验证回放结果

所有组合由 A 的 `code/pickup_benchmark.py score ... --split validation` 按同一规则回放，覆盖率分母均为 7,218 笔已知超时且曾进入候选池的订单。Precision 只统计结果已知的提醒；未知提醒数另见每份指标 JSON。

| 模型 × 验证输入 | K | Coverage | 命中超时单 | Alert Count | Precision | Median Lead Time |
|---|---:|---:|---:|---:|---:|---:|
| Original × Clean | 5 | 77.94% | 5,626 | 108,844 | 5.20% | 120 分钟 |
| Original × Corrupted | 5 | 77.13% | 5,567 | 109,974 | 5.09% | 101 分钟 |
| Improved × Clean | 5 | 78.54% | 5,669 | 108,630 | 5.25% | 101 分钟 |
| Improved × Corrupted | 5 | 77.78% | 5,614 | 109,221 | 5.17% | 96.5 分钟 |
| Original × Clean | 10 | 94.50% | 6,821 | 173,334 | 3.95% | 150 分钟 |
| Original × Corrupted | 10 | 93.61% | 6,757 | 173,581 | 3.91% | 150 分钟 |
| Improved × Clean | 10 | 94.75% | 6,839 | 173,290 | 3.96% | 150 分钟 |
| Improved × Corrupted | 10 | 94.39% | 6,813 | 173,562 | 3.94% | 150 分钟 |
| Original × Clean | 20 | 99.52% | 7,183 | 243,923 | 2.95% | 180 分钟 |
| Original × Corrupted | 20 | 99.27% | 7,165 | 242,258 | 2.96% | 180 分钟 |
| Improved × Clean | 20 | 99.47% | 7,180 | 244,025 | 2.95% | 180 分钟 |
| Improved × Corrupted | 20 | 99.39% | 7,174 | 243,767 | 2.95% | 180 分钟 |

### 判断

主指标 K=10 下，Original C 遇干扰后覆盖率从 **94.50% 降至 93.61%**，下降 **0.89 个百分点**、少命中 64 单。Improved C 在相同受干扰验证集达到 **94.39%**，比 Original 多命中 56 单，恢复约 **0.78 个百分点**；相对原始干净表现仍低 **0.11 个百分点**。Improved C 在干净验证集为 **94.75%**，比 Original 高 **0.25 个百分点**、多命中 18 单。

代价与非一致性也应报告：K=5 时 Improved 的中位提前量在干净与受干扰输入下分别为 101 和 96.5 分钟，低于 Original 对应的 120 和 101 分钟；K=20 时 Improved 在干净输入少命中 3 单。K=10 的分周改善并不均匀，例如 9/10–9/16 受干扰覆盖率由 89.51% 升至 91.30%，但仅含 9/24 一天的末组由 91.09% 降至 89.53%。完整六组分周指标见四份 metrics JSON。

这组验证结果说明在**当前预设混合干扰、单一种子**下，受干扰训练有恢复效果，且 K=10 未损害干净验证表现；还不足以证明其他干扰强度、随机种子或正式 Test 上都有同样收益。正式 Test 数据不得用于本实验的后续模型选择。

## 复现与文件

在 `D:\ml_project` 运行：

```powershell
member_c\.venv\Scripts\python.exe -X utf8 member_c\robustness\run_robustness.py train
member_c\.venv\Scripts\python.exe -X utf8 member_c\robustness\run_robustness.py predict
member_c\.venv\Scripts\python.exe -X utf8 DS4023_test_A\code\pickup_benchmark.py score DS4023_A_validation_bundle\outputs\pickup_benchmark member_c\robustness\Original_C_clean_scores.parquet member_c\robustness\Original_C_clean_metrics.json --split validation
```

其余三个组合分别将分数、指标和 bundle 改为对应名字；`Corrupted` 使用 `含噪音中断数据\pickup_corrupted_v1`。为避免误覆盖，训练和预测脚本遇到已有目标文件会停止；重跑请指定独立实验副本目录或先按实验管理流程归档现有结果。

文件：`Improved_C_model.txt` / `.joblib` 为新增模型，`Improved_C_training_record.json` 记录训练样本和 SHA256；`Original_C_*_scores.parquet`、`Improved_C_*_scores.parquet` 为四份逐候选概率，四份同名 `*_metrics.json` 为 A 的统一回放结果。Original × Clean 的指标与原 `member_c/results/C_metrics.json` 完全一致；原 `C_model.txt` 与先前交付 ZIP 逐字节一致。
