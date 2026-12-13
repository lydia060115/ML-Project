# Member A · 超时预警基线与统一评估

本部分使用 LaDe-P 上海取件数据，建立最早截止优先、逻辑回归两条基线，并提供全组共用的历史回放评分程序和干扰数据生成器。

训练期为 2022-05-03 至 08-19，验证期为 08-20 至 09-24，测试期为 09-25 至 10-31。模型输入来自评分时已经可见的信息，每个区域每半小时最多提醒 K 单，每种策略在同一评估期内对每单最多提醒一次。主预算 K=10，另外报告 K=5、20。

## 已有验证结果

| 方法，K=10 | 提醒数 | 命中超时单 | 覆盖率 | 中位提前量 |
|---|---:|---:|---:|---:|
| 最早截止优先 | 184,320 | 6,660 | 92.27% | 120 分钟 |
| 逻辑回归 | 183,777 | 6,733 | 93.28% | 120 分钟 |

完整及分周结果保存在 `results/A_validation_metrics.json`。本目录交付的 A 基线成绩为验证结果，`data_manifests/test_manifest.json` 记录已生成的测试输入范围及数量。

## 文件与数据

- `code/pickup_benchmark.py` 构建统一数据并给验证、测试分数表评分。
- `code/pickup_pilot.py` 包含候选构建、时点工作量、逻辑回归和跨轮去重逻辑。
- `code/make_corrupted_pickup_dataset.py` 对等待时间和待取单量模拟噪音、随机缺失及连续中断。
- `data_manifests/` 记录数据文件哈希、测试区间和干扰设定，供核对组内输入版本。

训练、验证和测试 Parquet 请使用 A 已交付的组内数据包。原始上海文件可从 [LaDe-P 官方数据集](https://huggingface.co/datasets/Cainiao-AI/LaDe-P) 获取。仓库 main 分支的 `datasets/noise_outage` 有原干扰数据归档入口。

## 运行

在仓库根目录使用自己的 Python 环境运行。

```powershell
python -m pip install -r member_a/code/member_a/requirements.txt
python member_a/code/member_a/code/pickup_benchmark.py build 'D:/path/0000.parquet' 'D:/path/new_validation_bundle'
python member_a/code/member_a/code/pickup_benchmark.py build-test 'D:/path/0000.parquet' 'D:/path/new_test_bundle'
python member_a/code/member_a/code/pickup_benchmark.py score 'D:/path/new_test_bundle' 'D:/path/model_scores.parquet' 'D:/path/test_metrics.json' --split test
```

模型提交四列 `region_id, snapshot, order_id, score`，分数越高越优先，每个候选键恰好出现一次。生成独立测试扰动时，使用生成器的 `--splits test` 参数。

截至当前，原始与模型输入数据、运行环境及大体积分数文件通过组内原数据包交接。本目录包含可读代码、验证成绩与输入指纹。

以上命令相对于整合仓库根目录；本文其他 `code/`、`results/` 等相对路径均相对于本文件所在目录。数据获取和原始 ZIP 字节约束见根目录 `DATA_ACCESS.md`。

## RankETPA 适配资料

根目录两个历史 ZIP 是独立研究归档。受限共同候选（每配送员每轮最多 24 单）上的结果不能与全量 W2 混为同一实验，也不是原论文分数的复现。完整受控实验的所有权重和运行输入未全部包含在两个 ZIP 中。可分享副本和外部输入要求见 `docs/RANKETPA_PORTABILITY.md`；保留原件，不以修改后的归档替换原实验指纹。

## 解释范围

覆盖率以进入过候选名单的已知超时订单为分母。命中率只在结果已知的提醒中计算，未知结果提醒另报。历史回放衡量提前识别能力，真实减少超时的效果需要干预评估。干扰比例属于模拟设定，多轮查看过的历史测试时期应如实标注为回溯评估。
