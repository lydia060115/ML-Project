"""Final README and task-book acceptance checklist."""

from final_delivery_summary import data_tables, key_points, limitations


def acceptance(historical, stress, case, benchmark, selection, manifest_count):
    prereg = stress["paired_primary"]
    outcome = historical["outcome_provenance"]
    seed = case["summary"]["seed"]
    k = case["summary"]["K"]
    return [
        ("项目审计和历史保护","完成","01_protocol/input_fingerprints.json",
         f"封存 {manifest_count} 项源输入，复核八个训练模型和既有历史成果。","原始数据保留在组内。"),
        ("历史 Mixed 基线复现","完成","02_validation/baseline_reproduction.json",
         "共享窗重新预测的两个提交与已归档评分逐字节相同，A 三档复评分一致。","与新重拟合基线分别报告。"),
        ("三个可解释对照和相同输入","完成","02_validation/training_summary.json",
         "Clean 对 Mixed 研究受扰训练，两个候选各自对同一 Mixed Enhanced 基线。","两个候选各自单独拟合。"),
        ("订单等权","完成","02_validation/training_summary.json",
         "按训练窗订单计数实现 N/(M×n)，权重均值 1，逐单总量误差约 5×10⁻¹⁴。","具体受益机制仍属描述性。"),
        ("LambdaRank 连续组及 NDCG","完成","02_validation/training_summary.json",
         "240 树，截断 13，二值增益，保留全部训练组，同轮查询维度为区域和快照。","未知结局仅从辅助 NDCG 中排除。"),
        ("窗口和标签可知规则","完成","02_validation/window_audits.json",
         "两个预定窗口各重拟合四模型。训练和验证订单交集为零，核对边界及未知结局。","窗口 1 先筛行再生成扰动。"),
        ("冻结规则、四模型排名及退化","完成","01_protocol/selection.json",
         f"四格 Maximin 与 Clean、Early 约束使用原整数比较。入选 {selection['winner']}。","阈值和随机种子在结果前冻结。"),
        ("36 视图压力测试","完成","03_stress/complete_stress.csv",
         f"4 类、3 档、3 种子及 Clean 共 {stress['counts']['budget_records']} 条总体记录，逐种子保留。","种子共用订单。"),
        ("每周、最差视图、K=5 退化","完成","03_stress/stress_weekly.csv",
         f"{stress['counts']['weekly_records']} 条周记录，另有最差周与 tradeoff_views.csv。","末尾保留按实际日期计的短周。"),
        ("A 统一回放及三档预算","完成","04_historical/historical_test_all.csv",
         "复用原 A 候选和去重补位，覆盖分母、Precision 分母及中断当轮命中全部保存。","Precision 与提前量均遵循 A 定义。"),
        ("真实第 10 名额新增/丢失","完成","05_diagnostics/slot_10_cases.csv",
         f"moderate Mixed seed {seed}、K={k} 各有一单实例，实际候选池与共同池名次均可追溯。","完整换位订单放本地或 Release。"),
        ("跨界敏感性","完成","05_diagnostics/boundary_aggregate.csv",
         "两个窗口排除各自全部期初带入订单，四模型对同一缩减池完整重放。","覆盖全部预定选模视图。"),
        ("验证按订单配对、Bootstrap","完成","05_diagnostics/validation_paired_by_view.csv",
         f"37 个逐视图区间，主配对新增 {prereg['newly_hit']}、丢失 {prereg['lost_hit']} 单，"
         f"95% 区间 [{prereg['ci_low_pp']:+.4f}, {prereg['ci_high_pp']:+.4f}] pp。","主区间包含零，多场景无校正。"),
        ("历史模型冻结和输入哈希","完成","01_protocol/frozen_models.json",
         "四个 Window 2 产物重新核对签名和哈希，训练截止 2022-08-20 00:00。","使用原模型字节，不新增拟合。"),
        ("仅快照评分、先封存再开启结局","完成","01_protocol/outcome_gate.json",
         f"{outcome['all_score_files_verified_before_outcomes']} 份评分先封存。"
         f"结局门控时间 {outcome['outcomes_opened_at_utc']}。","评分文件放本地或 Release。"),
        ("五场景历史结果及归档参照","完成","04_historical/historical_test_all.csv",
         f"{historical['budget_records']} 条重拟合记录，{outcome['candidate_rows_per_scene']:,} 候选行和 {outcome['known_late']:,} 超时单。"
         "归档结果在 archived_reference 表。","Historical Test 为回溯比较。"),
        ("历史配对和分周区间","完成","04_historical/historical_test_pairs.csv",
         f"{historical['case_count']} 组，均 5,000 次有效抽样且新增减丢失满足命中恒等式。","循环截至 37 天，尾周两天。"),
        ("新时期盲测条件","条件未触发","FINAL_REPORT.md",
         "现有任务包只有已经使用的 Historical Test 期。","待有未查看的新时期数据。"),
        ("同机四线程测速","完成","06_runtime/inference_benchmark.json",
         f"同一 {benchmark['rows']:,} 行、{benchmark['threads']} 线程、预热并轮换三次，保存样本哈希和每次耗时。","单机短测，未做速度显著性推断。"),
        ("图表、分母及缩放注释","完成","FIGURES.md",
         "八张最终图及四张验证图，真实名额换位表与覆盖及提前覆盖差值图齐全。","压力总览明确标出 92%–96% 纵轴。"),
        ("可复现自查及脚本入口","完成","../README.md",
         "已实跑各阶段，检查 README 命令语法与 15 个 CLI 入口，并重建清单及精简交付包。","未在另一干净检出或新机器独立执行完整冷启动。"),
        ("交付清单及大文件约定","完成","GITHUB_PREP.md",
         "必要模型及精简结果列入建议清单，本地清单、完整评分和原始数据排除。","本轮为本地交付，发布须由组员确认。"),
    ]


def acceptance_text(rows):
    return "\n".join(["# 任务书逐项验收","",
        "| 要求 | 状态 | 对应文件 | 实测验收证据 | 尚存局限 |",
        "|---|---|---|---|---|",
        *["| "+" | ".join([name,state,f"[证据]({file})",fact,limit])+" |"
          for name,state,file,fact,limit in rows],""])


def root_readme(historical,stress,selection,timing):
    lookup,pair,tables=data_tables(historical,stress,selection,timing)
    points=key_points(lookup,pair,stress,selection,timing)
    preamble="""# DS4023 Member C｜限额取件超时预警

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

"""
    results="\n".join([
        *[f"- {p}" for p in points],"",
        "Historical Test K=10 分母为每场景 8,170 单。时期为 2022-09-25 至 10-31。","",tables["test_coverage"],"",
        "完整 Coverage、提前覆盖、提醒、Precision、三档预算和区间见 [最终研究报告](delivery/FINAL_REPORT.md) 与 [小组速览](delivery/GROUP_BRIEF.md)。"
        "真实提醒案例见 [第 10 名额表](delivery/05_diagnostics/slot_10_cases.csv)。","",
        "## 解释边界","",*[f"- {x}" for x in limitations()],"",
    ])
    appendix=r"""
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
"""
    return preamble+results+appendix
