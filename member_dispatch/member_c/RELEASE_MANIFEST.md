# Member C Solomon 发布清单

目标分支为 `c-solomon`，新增范围为 `member_dispatch/member_c/`。**251 个文件，共 114,393,315 字节**，按 Git 文件原始字节计。交付内容为 249 个文件、114,330,740 字节，另计本清单和机器可读清单。最大文件为 `phase2/results/basic_v1/decisions_and_candidates.jsonl`，43,927,359 字节。GitHub 常规 Git 的单文件硬上限为 100 MiB，文件均低于 50 MiB 提醒线，总原始字节也低于单次 push 的 2 GiB 限额。[GitHub 文件限制](https://docs.github.com/en/repositories/working-with-files/managing-large-files/about-large-files-on-github) · [GitHub push 限制](https://docs.github.com/en/get-started/using-git/troubleshooting-the-2-gb-push-limit)

## 实际上传清单

[RELEASE_FILES.json](RELEASE_FILES.json) 枚举每个交付文件的实际路径、字节数、SHA-256 和用途，并登记省略的原始归档。两个发布清单本身由发布提交内容与 Git 树验证。阶段原件按字节保留，Git 的文件级空白规则允许冻结的 Phase 5A 生成器保留既有文件末尾空行。发布所需的复现代码、旧阶段冻结与消融结果、正式压缩轨迹、逐单配对表、技术收据、图表和四个真实网页案例均在本次新增范围内。

| 用途 | 文件数 |
|---|---:|
| 历史实验、消融、回归与溯源归档 | 113 |
| 回放、策略、依赖、协议或评分 | 38 |
| 正式统计、轨迹或验收证据 | 35 |
| 冻结输入、正式实验与集成入口 | 18 |
| 阶段或交付文档 | 15 |
| 测试与回归证据 | 15 |
| 正式图表 | 9 |
| 真实网页回放或公开输入示例 | 6 |

## 冻结上游和复现输入

| 角色 | 提交 |
|---|---|
| A 数据解析、基线和评估 | 9fa40c67dbdf2e0ea9c01c725d521d3dbe88cebc |
| B 初始路线 | 3b17757b9293e95535f925e109efcbe9277f128a |
| D 延误锚点和场景生成 | 7e0fd75ce2d0d0855ca95ad346871f1f8d1aa6ac |

发布父提交为 D 的冻结版本，包含 A/B 提交。复现输入为父树中的 A 56 个 Solomon 实例及代码、B 完整 `b_100.json`（Git blob `7e4d3f264f2bd6b896febcd101ebf8bf7339446c`）、D 生成代码、C 的阶段归档与 Phase 5 冻结清单。依赖和字节哈希见 [上游数据来源](../data/source.json) · [依赖锁](dependency_lock.json) · [正式输入锁](phase5/freeze/input_sha256.json) · [复现命令](README.md)。

## 关键文件 SHA-256

| 文件 | SHA-256 |
|---|---|
| [README.md](README.md) | a48d9aa7bda336c1b8249298600698a95d459ba02587835c59c3a66a10520c39 |
| [dependency_lock.json](dependency_lock.json) | 7be5c2973b784536c46884d338106a3ff80f4c7d760e56ef8ccae35300a4ce39 |
| [phase5/PHASE5_FINAL_EVALUATION_REPORT.md](phase5/PHASE5_FINAL_EVALUATION_REPORT.md) | b01306b615a67e3529fb7fa9c8aef1277b1af1efce99972f1474d9608c0df330 |
| [phase5/freeze/frozen_sha256.json](phase5/freeze/frozen_sha256.json) | 589735de7f52bd50ce324687edec887de763d68ebb0f39c0dfef67a87378bf78 |
| [phase4/hybrid.py](phase4/hybrid.py) | fe046353cadba31d573b539179e6179e2ff0b434f1f65c399c4b30f5299afcec |
| [phase4/search.py](phase4/search.py) | 00d3e3a5016bbcb12c217b857178e9388a2f361a33d73ff91428e98dd9f97b19 |
| [phase5/final/dispatch_interface.py](phase5/final/dispatch_interface.py) | bc1d217a2b6236beb27725d5674ca405ac399f46db8d917c8e66223b70fc2a09 |
| [phase5/results/heldout_v1/fingerprints.json](phase5/results/heldout_v1/fingerprints.json) | a57f5cb60c2849302ef29dfa535e84dae4f269466b39117e7a26ae5ddf43a8ad |
| [phase5/results/heldout_v1/portability_preflight.json](phase5/results/heldout_v1/portability_preflight.json) | 0c2d7a6982b7a030af4999c6229d997290966847cb16eacafcc2df4e10913f59 |

## 本地保留的归档

| 相对路径 | 字节数 | 理由 |
|---|---:|---|
| phase2/protected_before.json | 1,631,567 | 含原工作区路径的本地保护清单。提交验收摘要和源归档指纹 |
| phase3/protected_before.json | 1,636,609 | 含原工作区路径的本地保护清单。提交验收摘要和源归档指纹 |
| phase3/results/enhanced_v1/candidates.jsonl.gz | 64,751,108 | 大型 Phase 3 候选原始归档，在本地完整保留。冻结脚本可重建 |
| phase4/protected_before.json | 1,632,841 | 含原工作区路径的本地保护清单。提交验收摘要和源归档指纹 |
| phase5/protected_before.json | 1,640,156 | 含原工作区路径的本地保护清单。提交验收摘要和源归档指纹 |

Phase 3 可按 README 的 `run_phase3.py run --upstream member_dispatch --out c_p3_ablations` 重建大候选归档。保留正式评估的完整候选快照验证、逐订单和路线归档，以及开发期消融、轨迹和回归证据。所有本地保护清单仅在原工作区使用，[保护核验结果](phase5/results/heldout_v1/protection_verification.json) 记录了 10,540 个已有文件及 25 项历史 Phase 5A 输出的 SHA-256 校验。缓存、虚拟环境、临时检出和其他项目资料在此次增量之外。原始 LaDe-P 分支的文件沿其原分支管理。

## 发布前验证

在从冻结 D 提交建立的独立检出使用 Python 3.13.13，复跑 75 项单元测试、全部 276 个独立延误事件和两条正式策略。552 个策略指纹、Bootstrap、正式轨迹、逐单结果与六份网页输入或输出 JSON 与归档一致。解析了 9 张 PNG，并单独运行公开提案及历史通知的 CLI。[可移植性收据](phase5/results/heldout_v1/portability_preflight.json)
