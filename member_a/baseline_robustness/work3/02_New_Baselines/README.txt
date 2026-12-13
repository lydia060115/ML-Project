Speaker 3 | DS4023
主图 figures/1_mixed.png。文档第 11 页为英文讲稿。LR = Logistic Regression + Imputation（重拟合）。所有百分比列按 0–100 表示。完整表 168 行，历史 120 行、验证 48 行。展示包仅含报告、图和汇总表，逐单数据保留在本地。

在本目录用 PowerShell 顺序执行。重跑会更新本目录的派生文件。仅重绘时从 plots.py 开始。
$env:PYTHONPATH="$pwd/runtime"
python -B scripts/run.py
python -B scripts/combine.py
python -B scripts/validation.py
python scripts/plots.py
& "$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe" scripts/report.py
python scripts/check.py

如需切换测试包位置，预先设置 HYBRID_TEST_A 指向 DS4023_test_A.zip。要求 SHA256 c359f3dbfbce090bab431c05a0ff54f907bc2651d776e9ffcbbb87db0f1b3cbc。版本见 source_data/environment.txt。report.py 只需 python-docx。PDF 由 Word 导出。
基线训练与验证输入在 ../B_robustness/inputs/{clean,corrupted}。测试包内路径为场景名/test_snapshots.parquet 和 test_outcomes.parquet。原始种子清单已复制。A 代码来自固定提交，回放调用其选择与统计函数，另按 remaining>=60 计算早期覆盖。逐行分数在 source_data/{test,validation}_场景.parquet。audit.json 中每个 EDF/LR 加预算字段为按选择顺序的提醒三键摘要。
B/C 历史成绩取 ../Hybrid-ML/member_hybrid/evaluation_results.csv，对照 ../speaker3_visualization/source_data/historical.csv。配对使用 cache/historical/mixed/scores.parquet 和原 historical.py 中的 paired 函数。验证 K=10 取 validation_results.csv 的 w2，逐帧核对 cache/w2。额外预算来自同一目录 experiment.py 的冻结模型推断，核对 K=10 六指标后写入 validation_extra.csv。combine.py 产生中间汇总，务必接着执行 validation.py。保留原项目缓存、.member-b-github 和模型路径。迁移时按 models.json 中 SHA256 定位冻结文件并更新工作副本的 cache/models.json 路径。无需训练 B/C/D。
