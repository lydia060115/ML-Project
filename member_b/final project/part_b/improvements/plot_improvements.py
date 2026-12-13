"""Render the ETA diagnostic and measured alert-volume frontier from result CSVs."""

import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=Path(__file__).resolve().parent / "results")
    args = parser.parse_args()
    out = args.results
    chosen = json.loads((out / "B_selected_config.json").read_text())["selected_model"]
    points = pd.read_csv(out / "B_C_budget_points.csv")
    segments = pd.read_csv(out / "B_error_by_segment.csv")
    sample = pd.read_csv(out / "B_eta_plot_sample.csv")
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10, "axes.spines.top": False, "axes.spines.right": False})

    fig, axes = plt.subplots(1, 2, figsize=(11.5, 4.8), layout="constrained")
    ax = axes[0]
    ax.scatter(sample.actual_eta_min, sample.predicted_eta_min, s=5, alpha=0.12, color="#245986", rasterized=True)
    maximum = max(sample.actual_eta_min.max(), sample.predicted_eta_min.max())
    ax.plot([0, maximum], [0, maximum], color="#333333", linestyle="--", linewidth=1)
    ax.set(xscale="symlog", yscale="symlog", xlabel="Actual remaining pickup time (minutes)",
           ylabel="Predicted remaining pickup time (minutes)", title=f"{chosen}: first eligible snapshot per order")
    ax.text(0.03, 0.97, f"Fixed-seed sample: {len(sample):,} orders\nSymmetric log axes retain negative predictions", transform=ax.transAxes, va="top", fontsize=8)
    ax.grid(alpha=0.2)
    tail = segments[(segments.model == chosen) & (segments.dimension == "actual_eta_min")].copy()
    tail["left"] = tail.segment.str.extract(r"\[([^,]+)")[0].astype(float)
    tail = tail.sort_values("left")
    x = np.arange(len(tail))
    for column, label, marker in [("median_ae_minutes", "Median absolute error", "o"), ("p90_ae_minutes", "90th percentile", "s"), ("p95_ae_minutes", "95th percentile", "^")]:
        axes[1].plot(x, tail[column], marker=marker, label=label)
    axes[1].set(xticks=x, xticklabels=["<60", "60–180", "180–720", "720–1440", "≥1440"],
                xlabel="Actual remaining pickup time (minutes)", ylabel="Absolute prediction error (minutes)",
                yscale="log", title="Long-tail errors on all observable snapshots")
    axes[1].legend(frameon=False, fontsize=8)
    axes[1].grid(alpha=0.2)
    fig.savefig(out / "B_eta_error_plot.png", dpi=240)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(8, 5.3), layout="constrained")
    styles = {"B120": ("#245986", "o"), "B240": ("#d26929", "s"), "C_existing240": ("#4b7e54", "^")}
    for name, group in points.groupby("model", sort=False):
        group = group.sort_values("K")
        color, marker = styles[name]
        ax.plot(group.alerts, group.known_late_coverage * 100, marker=marker, color=color,
                label=name.replace("_", " "), linewidth=1.5)
        for row in group.itertuples():
            offset = (5, -14) if name == "B240" else (5, 7)
            ax.annotate(f"K={row.K}", (row.alerts, row.known_late_coverage * 100), xytext=offset, textcoords="offset points", fontsize=8, color=color)
    ax.set(xlabel="Actual alerts over the validation period", ylabel="Known late-order coverage (%)",
           title="Measured cost–coverage points on the same validation queue", ylim=(74, 101))
    ax.ticklabel_format(axis="x", style="plain")
    ax.grid(alpha=0.2)
    ax.legend(frameon=False, loc="lower right")
    fig.savefig(out / "B_C_budget_frontier.png", dpi=240)
    plt.close(fig)
    print("Saved both diagnostic figures")


if __name__ == "__main__":
    main()
