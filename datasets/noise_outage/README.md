# 含噪音中断数据集

[下载含噪音中断数据.zip](含噪音中断数据.zip)。归档为课程项目原始交付文件，大小 72,622,051 字节。

```text
SHA-256  5318ae6482ec044ca43a5403e21c1bfb89ce781c836814b7b5fbbb632087b715
```

数据来自 Cainiao LaDe-P 的上海取件子集。课程项目在训练和验证快照上模拟了 `waiting` 和 `courier_open_orders` 的噪声、随机缺失和 60 分钟的连续中断。归档包含扰动后的快照、验证结局、模拟脚本和审计资料。干扰标记用于核验和事后分析。正式 Test 实验使用 A 发布的独立 Test 快照。 [LaDe-P 数据卡](https://huggingface.co/datasets/Cainiao-AI/LaDe-P) · [Apache 2.0 许可证](LICENSE-2.0.txt)

验证期复现实验的输入准备命令见 [B 鲁棒性说明](https://github.com/lydia060115/ML-Project/blob/b/member_b/B_robustness/README.md)。
