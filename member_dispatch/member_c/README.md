# Member C · Solomon 动态订单转派

基于 B 的固定初始计划，在 D 型配送员服务后停顿的公开状态下，将有风险且未锁定的订单转给仍可接单的配送员。这里交付调度回放、决策、评分和实验。原 LaDe-P 风险预测及其权重位于小组的 `c` 开发线。

| 策略 | 用途 |
|---|---|
| **Basic C** | 默认正式基础策略。按原顺序计算风险与可行插入，接手车保留原订单相对顺序 |
| **C-H2** | 正式改进候选。先普通插入，失败后尝试未锁后缀的 Relocate / Swap。每单每接手车最多计入 200 个候选，精确筛查，按最小合计路程提交 |
| C-Risk、C-S1、C-S2、C-S3、C-H1、C-H2-adaptive、C-E、C-H3 | 开发期和模块消融。保留代码与记录供复查 |

主要独立实验 A 中，Basic C 挽救 150 单，C-H2 挽救 159 单。A 的 C-H2 净收益区间为 [5, 13] 单，增加 415.62 路程单位。A/B 的方案对照、适用边界及技术验收见 [最终报告](phase5/PHASE5_FINAL_EVALUATION_REPORT.md) · [Member C 总结](MEMBER_C_FINAL_SUMMARY.md)。

## 整合仓库正式入口（2026-12-12）

整合后的 D 已更新；下文旧命令是历史记录，不应直接使用默认上游。请先运行 `python -X utf8 -B tools/recheck_dispatch.py --out ../c-smoke-new --stage smoke`（仓库根目录），它自动导出 `7e0fd75` 的 62 项冻结输入，验证全部原锁，并跑 75 项单测和 4 个策略指纹。完整复现命令、Phase 3 修正阅读版与结果范围见 [整合说明](../../docs/DISPATCH_REPRODUCTION.md)。原实现、锁和结果均未改动。

## 环境与输入

使用 Python 3.13.13 验证。建议使用 Python 3.13 的独立虚拟环境。项目依赖从仓库 `member_dispatch` 读取，入口均可显式传 `--upstream`。在仓库根运行下面的命令，虚拟环境启用后使用 `python`。代码、归档和接口按 UTF-8 读取，压缩 JSONL 用 Python `gzip.open(..., "rt", encoding="utf-8")` 逐行读取。

```bash
python -m venv .venv-member-c
# Windows PowerShell: . .venv-member-c/Scripts/Activate.ps1
# Linux/macOS: source .venv-member-c/bin/activate
python -m pip install -r member_dispatch/member_c/requirements-release.txt
```

A 的 `data/` 含 56 个 Solomon 文本实例，数据来源与原归档哈希见 [上游来源](../data/source.json)。B 的 `results/b_100.json` 提供正式完整路线，D 提供延误锚点。Git 依赖、B blob 及对照字节的 SHA-256 见 [依赖锁](dependency_lock.json) · [Phase 5 输入锁](phase5/freeze/input_sha256.json)。复现使用已检入的 B 路线，既有 A/B/D 文件作为发布提交的父树继承。C 的实验入口不需要重新运行路线优化、安装 OR-Tools 或使用 LaDe 数据。

## 接入与评分

Python 服务入口 `phase5/final/dispatch_interface.py` 的 `next_proposal(observation, strategy, cursor)` 从公开状态返回单个可提交动作。历史回放调用 `export_case(case, event, strategy)` 或下列 CLI，浏览器读取现成 JSON 即可。实时时钟与历史事件走独立入口。[字段、提交顺序和示例](DISPATCH_INTERFACE.md) · [网页案例索引](phase5/results/heldout_v1/representative_cases_index.json)

```bash
python -X utf8 -B member_dispatch/member_c/phase5/final/recheck.py smoke --results member_dispatch/member_c/phase5/results/heldout_v1 --with-unit-tests
python -X utf8 -B member_dispatch/member_c/phase5/final/dispatch_interface.py offline --physical-id ddc4cc36a4d8bf2b24b3b1cbad022cb516d6cc0919e1b88a892d1a5d66ecf735 --strategy C-H2 --out c_rc204_replay.json
```

`scoring.score(replay)` 使用 `c-dynamic-v1`，按实际服务开始判客户时窗，返仓超限单列，逻辑违规独立计数。客户、容量、锁和可用车池等实际约束见 [评分](scoring.py#L8) · [线上状态与原子动作](phase2/online.py#L22) · [共同协议](phase5/PHASE5_PREREGISTRATION.md)。

## 复现正式保留集

从仓库根运行。`c_heldout_reproduction` 应为新的路径。会先写正常和延误基线及风险队列哈希，再运行策略。CPU 实测时间可随运行环境变化，确定性指纹排除计时。

```bash
python -X utf8 -B member_dispatch/member_c/phase5/final/run_evaluation.py run --out c_heldout_reproduction
python -X utf8 -B member_dispatch/member_c/phase5/final/analyse_evaluation.py --results c_heldout_reproduction
python -X utf8 -B member_dispatch/member_c/phase5/final/run_evaluation.py repeat --out c_heldout_reproduction
python -X utf8 -B member_dispatch/member_c/phase5/final/recheck.py technical --out c_heldout_reproduction/technical
python -X utf8 -B member_dispatch/member_c/phase5/final/present.py --results c_heldout_reproduction
python -X utf8 -B member_dispatch/member_c/phase5/final/verify_artifacts.py --results c_heldout_reproduction
```

将 `c_heldout_reproduction/fingerprints.json` 与发布的 [指纹](phase5/results/heldout_v1/fingerprints.json) 按键比较。`A_paired_metrics.csv` 和 `B_paired_metrics.csv` 包含独立的场景映射及配对观测。用 `summary.csv`、`bootstrap.json`、`controlled_triplets.json` 和实际轨迹复核统计。带 `decision_` 和 `seconds` 的测量字段需按独立运行解释。正式记录仅给实测延迟分位。`verify_artifacts.py --local-protection` 专供原开发环境，检查本地保护清单。

## 复现开发实验与历史证据

```bash
python -X utf8 -B member_dispatch/member_c/run.py run --upstream member_dispatch --out c_p1_reference
python -X utf8 -B member_dispatch/member_c/phase2/run_phase2.py --upstream member_dispatch --out c_p2_development
python -X utf8 -B member_dispatch/member_c/phase3/run_phase3.py run --upstream member_dispatch --out c_p3_ablations
python -X utf8 -B member_dispatch/member_c/phase4/run_phase4.py run --upstream member_dispatch --out c_p4_refinements
```

开发集使用冻结的 42 实例 × 3 档 × 种子 1。历史入口会复用仓库中已有的上一阶段归档。Phase 5B 在 14 个保留实例、种子 2–5 上评估，A、B 分开汇报。

| 文件 | 说明 |
|---|---|
| [Phase 0](PHASE0_DISPATCH_AUDIT.md) · [Phase 1](PHASE1_DISPATCH_REPORT.md) | 上游审计、动态回放、无转派回归 |
| [Phase 2](phase2/PHASE2_BASIC_C_REPORT.md) · [Phase 3](phase3/PHASE3_ENHANCED_C_REPORT.md) · [Phase 4](phase4/PHASE4_REFINEMENT_REPORT.md) | Basic C、候选策略、搜索消融和选择 |
| [Phase 5 预注册](phase5/PHASE5_PREREGISTRATION.md) · [Phase 5A 验收](phase5/PHASE5A_TECHNICAL_ACCEPTANCE.md) · [Phase 5B 授权](phase5/APPROVAL_STATUS_PHASE5B.md) | 协议、冻结与正式执行记录 |
| [完整正式结果](phase5/results/heldout_v1/) · [发布清单](RELEASE_MANIFEST.md) | 图表、报表、逐单轨迹与发布文件 SHA-256 |
