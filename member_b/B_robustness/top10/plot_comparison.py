"""Plot paired coverage changes and absolute ETA errors from the completed Test."""

import argparse
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("result_dir", type=Path)
    folder = parser.parse_args().result_dir
    order = ["clean", "noise_only", "missing_only", "outage_only", "mixed"]
    labels = ["干净输入", "仅噪声", "仅随机缺失", "仅连续中断", "混合干扰"]
    pairs = pd.read_csv(folder / "paired_hits.csv").query("control == 'B0'").set_index("scenario").loc[order]
    rows = pd.read_csv(folder / "comparison.csv").query("K == 10")
    mae = rows.pivot(index="scenario", columns="model", values="mae_minutes").loc[order]
    plt.rcParams.update({"font.sans-serif": ["Microsoft YaHei", "Noto Sans CJK SC", "SimHei", "DejaVu Sans"],
                         "axes.unicode_minus": False, "font.size": 11, "axes.spines.top": False,
                         "axes.spines.right": False, "axes.spines.left": False})
    fig, (coverage, error) = plt.subplots(1, 2, sharey=True, figsize=(11.7, 5.3))
    fig.subplots_adjust(left=.14, right=.96, top=.73, bottom=.21, wspace=.36)
    fig.text(.055, .905, "B4 与原模型 B0 的取件预警表现", size=19, weight="bold")
    late = int(pairs.known_late_orders.iloc[0])
    fig.text(.055, .825, f"上海历史回放   ·   {late:,} 个已知超时订单   ·   每个区域每半小时最多提醒 10 单",
             color="#475569")
    y = np.arange(len(order))
    teal, gray = "#007969", "#677586"
    coverage.axvline(0, color="#77828e", ls="--", lw=1)
    coverage.hlines(y, pairs.block95_low_pp, pairs.block95_high_pp, color=teal, lw=2)
    coverage.scatter(pairs.coverage_change_pp, y, s=55, color=teal, zorder=3)
    coverage.set_yticks(y, labels)
    coverage.invert_yaxis()
    coverage.set_title("超时覆盖率变化", loc="left", size=13, weight="bold", pad=13)
    coverage.set_xlabel("B4 减 B0（百分点）", labelpad=7)
    coverage.margins(x=.12, y=.13)
    error.hlines(y, mae[["B0", "B4"]].min(axis=1), mae[["B0", "B4"]].max(axis=1), color="#c1cad0", lw=2)
    error.scatter(mae.B0, y, s=46, color=gray, label="原模型 B0", zorder=3)
    error.scatter(mae.B4, y, s=52, color=teal, marker="D", label="新模型 B4", zorder=3)
    error.set_title("取件时间平均绝对误差", loc="left", size=13, weight="bold", pad=13)
    error.set_xlabel("分钟", labelpad=7)
    error.margins(x=.14)
    error.legend(loc="upper right", bbox_to_anchor=(1.02, 1.31), ncol=2, frameon=False,
                 handletextpad=.35, columnspacing=1.1, fontsize=10)
    for ax in (coverage, error):
        ax.tick_params(axis="y", length=0)
        ax.grid(axis="x", color="#e2e8eb", lw=.8)
        ax.set_axisbelow(True)
        ax.spines["bottom"].set_color("#c1cad0")
    fig.text(.055, .055, "覆盖率误差线为按首次符合资格日连续 7 天成块配对重采样的 95% 区间。输入干扰来自模拟。",
             size=9, color="#475569")
    fig.savefig(folder / "comparison.png", dpi=160, facecolor="white")
    plt.close(fig)


if __name__ == "__main__":
    main()
