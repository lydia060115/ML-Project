# GitHub 提交准备

## 建议纳入 Git

按照 [明细](suggested_git_files.txt) 精确暂存。包括独立目录的源代码、规范、README、固定依赖、精简表、四个封存模型和图。目录内的 .gitattributes 固定交付文件字节，便于不同平台检出后复核 SHA-256。模型文本约 3.4 MB，保留四份便于完整复现历史对照。新模型与各阶段本地副本的字节相同，Git 建议仅保留精简交付副本。

建议提交说明为 `feat(member_c): add order-weighted classification and top-k optimization study`。

## 建议留在本地或按小组权限用于 Release

- `runs/stages_10_12/predictions/` 中的 20 份完整评分及原始 score seal 检查点。
- `runs/stages_6_9/` 的完整模拟视图、逐单换位、逐单 Bootstrap 和原子缓存。
- 历史与验证逐单文件、候选全量表、大型数据和中间特征。目录路径、生成命令和哈希保留在复现说明。
- 运行日志和完整本地冻结信息仅按小组需要分享，其中有本机路径。

## 仅本地输入及环境

- 原始 LaDe-P 上海数据、A 数据包、临时文件、虚拟环境和机器特定配置。
- `input_manifest.json` 及其校验文件由本地数据路径生成，精简交付保留相对路径及内容指纹。
- 既有归档原模型与历史产物继续保存在原目录。

本次只准备本地文件和提交建议。
