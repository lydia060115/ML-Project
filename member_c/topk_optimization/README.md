# DS4023 Member C｜限额取件超时预警

上海 LaDe-P 的取件任务每半小时、每区域只有有限提醒名额。Member C 直接预测超时，研究训练扰动、订单等权和同轮排序能否提高跨轮去重后的订单级覆盖率，并保持足够的提前量。主预算 K=10，另报 5 和 20。

## 四种方法

| 方法 | 输入视图 | 训练目标 |
|---|---|---|
| Original C | Clean | LightGBM 二分类 |
| Enhanced C | Mixed | 同参数二分类 |
| Order-weighted C | 与 Enhanced 完全相同的 Mixed 行 | 每条快照权重 N/(M×nᵢ)，N 为训练行数、M 为训练订单数、nᵢ 为该单合格快照数 |
| LambdaRank C | 与 Enhanced 完全相同的 Mixed 行 | 二值相关性，同一区域和快照时刻为连续查询组，截断 13，NDCG@10 供辅助比较 |

共同特征顺序为 `remaining, waiting, clock_sin, clock_cos, window_minutes, region_id, courier_open_orders`。只用在训练截止前完成取件且标签已知的订单。四模型使用相同稳定行序及区域类别映射，240 树、4 线程、种子 42。窗口 1 先截到 2022-07-16，再在合格训练池生成扰动。窗口 2 以 2022-08-20 为训练截止，使用已核验的原受扰训练输入。两窗验证分别为 07-16 至 08-19、08-20 至 09-24，均含末日。

选择规则在开跑前锁定。分别对两窗 moderate Noise 和 Mixed 的匹配种子求均值，每格与较强的 Original / Enhanced 比较。两窗 Clean 相对 Original 至多降 1 个百分点，两窗 Mixed Early Coverage@60min 至少达到 Enhanced。以最小增量、平均增量、提醒更少和固定方案顺序排序。新增方案需四格最小增量非负且平均增量严格为正。A 每单全期最多提醒一次，按同轮分数降序、订单 ID 升序排序并补位。Early Coverage 使用距截止至少 60 分钟提醒的已知超时订单数，除以全部符合资格的已知超时单。

## 实际结果

- **受扰训练。** 在 Historical Test 的五场景 K=10 等权均值下，重拟合 Enhanced 相对重拟合 Original 的 Coverage 差值为 +0.4798 个百分点。完整逐场景数据保留在正式表里。
- **订单等权。** 两窗选模的最小和平均增量分别为 +0.2371 和 +0.4110 个百分点。Validation 压力测试的 K=10 平均 Coverage、Early Coverage 差值为 +0.3829、+1.3793 个百分点，2 个扰动视图退化。Historical Test 五场景中 5 个改善、0 个退化，等权平均为 +0.7368 个百分点。Mixed 的 Coverage、Early Coverage 分别 +0.5630、+0.7099 个百分点，Missing Only 的 Coverage 为 +0.8813 个百分点。
- **同轮排序。** LambdaRank 的 Historical Test K=10 Coverage 在 5/5 个场景低于 Enhanced，五场景平均差值 -0.7956 个百分点。Validation 选模阶段还触发窗口 2 Clean 和 Mixed Early 约束。
- **干净至混合输入。** Historical Test K=10 的 Coverage 下降（百分点）为 Refitted Original C 0.6487，Refitted Enhanced C 0.2693，Order-weighted C 0.4039，LambdaRank C 0.5386。
- **推理。** 本机实测 Order-weighted 相对 Enhanced 的中位用时变化为 +10.76%。订单权重只用于训练。线上特征处理仍是原七项，当前单机三次计时只说明本次测量。
- **统计边界。** Validation 主配对 95% 区间为 [-0.0949, +0.5658] 个百分点，包含零。Historical Test 的五个 K=10 逐场景区间有 5 个不包含零，区间均按场景单列。

Historical Test K=10 分母为每场景 8,170 单。时期为 2022-09-25 至 10-31。

| 场景 | Refitted Original C | Refitted Enhanced C | Order-weighted C | LambdaRank C |
|---|---:|---:|---:|---:|
| Clean | 92.9253% | 93.3537% | 94.0514% | 92.7050% |
| Noise Only | 92.7540% | 93.1334% | 93.9412% | 92.3378% |
| Missing Only | 92.9988% | 93.3660% | 94.2472% | 92.3990% |
| Outage Only | 92.8886% | 93.3048% | 94.0392% | 92.6561% |
| Mixed | 92.2766% | 93.0845% | 93.6475% | 92.1665% |

完整 Coverage、提前覆盖、提醒、Precision、三档预算和区间见 [最终研究报告](delivery/FINAL_REPORT.md) 与 [小组速览](delivery/GROUP_BRIEF.md)。真实提醒案例见 [第 10 名额表](delivery/05_diagnostics/slot_10_cases.csv)。

## 解释边界

- Historical Test 是 2022-09-25 至 10-31 的已用历史时期。当前评分先封存再开启结局，只保证本轮程序顺序，该时期仍是回溯评估。
- 随机缺失在 Validation 压力测试中出现两次订单等权 Coverage 退化。K=10 的验证中位提前量缩短与 Early Coverage 提升同时发生，两者衡量的订单集合不同。
- Validation 主案例的区间包含零。7 天块有效独立性受时序相关和有限时间块约束，历史与验证多场景区间均未调整多重比较。扰动种子共享订单，禁止将其作为独立数据集叠加样本。
- 重新分配训练权重的幅度已核验。换位案例区分实际未提醒池与共同池排序，特征分组差异属于描述性关联，无法证明订单受益机制。
- NDCG@10 评估单轮已知标签候选的排序，订单级 Coverage 依赖跨轮去重、补位和预算。本次 LambdaRank 是一个固定配置，结论仅适用于这个实现与现有数据。
- 扰动由模拟器设定。两套依赖环境间造成旧输入生成差异的单一依赖尚未分离，已锁定可逐行复现的生成环境。
- 当前没有可验证的未查看时期。若小组获得新时期，可以复用冻结方案另作盲测。

## 目录和阶段索引

- [交付索引](delivery/INDEX.md) 并列历史归档参照、Validation、压力测试和 Historical Test。各表由实际运行输出生成。
- [冻结计划](experiment_plan.json) 与 [SHA-256](experiment_plan.sha256)，[四个最终冻结模型](delivery/models)，[评分封存](delivery/01_protocol/score_seal.json)，[验收对照表](delivery/ACCEPTANCE.md)。
- [阶段 1](PHASE1.md)、[阶段 2–5](STAGES_2_5.md)、[阶段 6–9](STAGES_6_9.md) 说明每阶段的入口与诊断。主脚本和本说明给出参数化完整复现。
- `runs/phase1`、`runs/stages_2_5`、`runs/stages_6_9`、`runs/stages_10_12` 是本地运行目录，含独立检查点、大型预测、逐单数据、日志和原始封存。小组提交使用 `delivery/`。

## 准备输入和两套环境

数据来自 Cainiao LaDe-P 的上海取件地理子集。标签、候选、A Grader 和模拟扰动以小组交付为准。公开数据从 [LaDe-P 数据卡](https://huggingface.co/datasets/Cainiao-AI/LaDe-P) 获取，发布方标记为 [Apache-2.0](../../datasets/noise_outage/LICENSE-2.0.txt)。交付中的真实案例是基于 LaDe-P 上海取件记录计算的限额回放衍生示例，保留公开订单 ID、区域和轮次供核验。向小组取得正好与 [输入指纹清单](delivery/01_protocol/input_fingerprints.json) 匹配的以下输入并放到指定数据根目录，保留这些相对名称。

| 相对路径 | 内容 |
|---|---|
| `final project/final project/0000 (1).parquet` | 上海 Parquet，保留原始时刻字段 |
| `DS4023_A_validation_bundle/` | 解包后的 `outputs/pickup_benchmark/` 和 `work/` |
| `含噪音中断数据/pickup_corrupted_v1/` | 解包后的原扰动快照、结局、标记、清单与模拟器 |
| `DS4023_test_A.zip` 及解包的 `DS4023_test_A/code/` | A 历史官方输入和评分源码，保留 ZIP 原字节 |
| Git `member_c/results` 和 `member_c/robustness` | `c` 分支已有基线模型、训练记录与历史评分，保持原路径 |

用 Python 3.13.13 创建两个独立环境。模型环境按 [requirements-model.txt](requirements-model.txt) 安装，扰动生成和制图环境按 [requirements-corruption.txt](requirements-corruption.txt) 安装。原机使用已验证的 Anaconda 扰动环境与 C 虚拟环境。若包索引缺少锁定构建，向组内取得一致的环境或轮文件。环境不匹配时入口会明确失败。生成环境需通过 moderate Mixed seed 20261124 的逐行回归。

```powershell
# 在仓库根目录运行。使用固定版本 Python，在实验目录的忽略路径建立两个独立环境。
$Phase = Join-Path (git rev-parse --show-toplevel) 'member_c/topk_optimization'
$Python313 = Read-Host 'Python 3.13.13 可执行文件路径'
$NewModelEnvironment = Join-Path $Phase '.venv/model'
$NewCorruptionEnvironment = Join-Path $Phase '.venv/corruption'
& $Python313 -m venv $NewModelEnvironment
& $Python313 -m venv $NewCorruptionEnvironment
& (Join-Path $NewModelEnvironment 'Scripts/python.exe') -m pip install -r (Join-Path $Phase 'requirements-model.txt')
& (Join-Path $NewCorruptionEnvironment 'Scripts/python.exe') -m pip install -r (Join-Path $Phase 'requirements-corruption.txt')
```

## 复现测试范围

在当前两套锁定环境中实际运行了各阶段，验证了 README 的 PowerShell 语法和 15 个命令行入口，独立重建了 27 项输入清单，并从同一批封存结果重建至新交付目录，核对了总表和 README。尚未在另一干净检出或新机器上独立完成从依赖安装、数据配置到报告生成的全流程冷启动。归档输入需由小组提供。

## 从数据到报告

在仓库根目录打开 PowerShell，按提示输入本机实际的数据和解释器路径。全新检出从生成本机输入清单开始。已完成运行时，相同配置下的重复调用会核对文件指纹并复用检查点。整个目录移动后，在独立的新工作树重新生成本机清单与运行缓存。避免在已有运行内更换输入、模型或环境。

```powershell
$DataRoot = Read-Host '组内数据根目录'
$Phase = Join-Path (git rev-parse --show-toplevel) 'member_c/topk_optimization'
$ModelPython = Read-Host '模型环境的 Python 可执行文件'
$CorruptionPython = Read-Host '扰动与制图环境的 Python 可执行文件'

$Phase1 = Join-Path $Phase 'runs/phase1'
$Validation = Join-Path $Phase 'runs/stages_2_5'
$Stress = Join-Path $Phase 'runs/stages_6_9'
$Historical = Join-Path $Phase 'runs/stages_10_12'

function Invoke-Stage($Interpreter, $Script, [string[]] $StageArgs) {
    & $Interpreter -X utf8 -B (Join-Path $Phase $Script) @StageArgs
    if ($LASTEXITCODE -ne 0) { throw "Stage failed: $Script" }
}

if (!(Test-Path -LiteralPath (Join-Path $Phase 'input_manifest.json'))) {
    Invoke-Stage $ModelPython 'freeze_inputs.py' @($DataRoot)
}
if (!(Test-Path -LiteralPath (Join-Path $Phase1 'baselines/reproduction.json'))) {
    Invoke-Stage $ModelPython 'reproduce_baselines.py' @((Join-Path $Phase1 'baselines'))
}
if (!(Test-Path -LiteralPath (Join-Path $Phase1 'corruption/regression.json'))) {
    Invoke-Stage $CorruptionPython 'verify_corruption.py' @((Join-Path $Phase1 'corruption'))
}
Invoke-Stage $ModelPython 'run_optimization.py' @($Validation,'--corruption-python',$CorruptionPython)
Invoke-Stage $ModelPython 'run_stress.py' @($Stress,'--corruption-python',$CorruptionPython,'--workers','3')
Invoke-Stage $ModelPython 'run_diagnostics.py' @($Stress)
Invoke-Stage $ModelPython 'run_paired.py' @($Stress,'--workers','3')
Invoke-Stage $ModelPython 'run_outage_cohorts.py' @($Stress,'--workers','2')
Invoke-Stage $ModelPython 'report_optimization.py' @($Stress)
Invoke-Stage $CorruptionPython 'plot_stress.py' @($Stress)
Invoke-Stage $ModelPython 'run_historical.py' @($Historical,'--through','score')
Invoke-Stage $ModelPython 'run_historical.py' @($Historical)
Invoke-Stage $CorruptionPython 'plot_final.py' @($Historical)
$Published = Join-Path $Phase 'delivery'
if ((Test-Path -LiteralPath $Published) -and !(Test-Path -LiteralPath (Join-Path $Published 'checkpoint.json'))) {
    # Git 中已含精简交付且没有本机检查点时，重新生成到新目录。
    $Rebuilt = Join-Path $Historical 'rebuilt_delivery'
    Invoke-Stage $ModelPython 'publish_final.py' @($Historical,'--output',$Rebuilt)
} else {
    Invoke-Stage $ModelPython 'publish_final.py' @($Historical)
}
```

`run_optimization.py --through smoke` 可单独验证 Smoke Test。`run_historical.py --through score` 只产生模型冻结及 20 份评分快照封存，接着正常调用才打开结局并回放。其默认步骤也门控评分先于结局。评估或生成中断时复用原运行目录和配置继续。阶段 1 使用独立输出目录，若失败留下未完成文件，可在新工作树复现或通过新目录保留失败现场。正式报告不以 Smoke 结果代替正式指标。

仅核对 Git 中的冻结模型时，通过 `Get-FileHash` 对照 `delivery/CHECKSUMS.sha256` 即可。
在仓库根检查建议提交范围，`delivery/CHECKSUMS.sha256` 列出交付文件的 SHA-256。运行 `publish_final.py <Historical运行目录> --verify-only` 复核实验文件、封存顺序和交付产物。`delivery/GITHUB_PREP.md` 区分 Git、Release 和私有输入。
