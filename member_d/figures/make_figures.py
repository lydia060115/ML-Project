# -*- coding: utf-8 -*-
"""Two figures the review asks for, drawn from the shipped JSON only.

fig1_group_panel.png    paired gap of the with-load arm over region competition x personal load,
                        every cell labelled with its denominator
fig2_column_panel.png   four-view single-column comparison, with the outage-only Test view
                        attached as the blackout case

Both read this package's newest result files, i.e. the order-weighted model C ships
(`latest_c/`), so the pictures and the tables quote the same model.

Usage:  python make_figures.py            (writes both PNGs next to this file)
"""
from pathlib import Path

import json
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

PKG = Path(__file__).resolve().parents[1]
FIG = Path(__file__).resolve().parent
LATEST = PKG / "latest_c"
FIG.mkdir(exist_ok=True)

REGION_ORDER = ["1-20", "21-50", "51-100", "101+"]
LOAD_ORDER = ["1", "2-3", "4-7", "8-15", "16+", "missing"]


def group_figure():
    data = json.loads((LATEST / "D_group_cross_test_mixed_ow.json").read_text(encoding="utf-8"))
    cells = [c for c in data["cells"] if c["rule"] == "first_eligible"]
    grid = np.full((len(LOAD_ORDER), len(REGION_ORDER)), np.nan)
    den = np.zeros_like(grid, dtype=int)
    for c in cells:
        i, j = LOAD_ORDER.index(c["courier_load_bin"]), REGION_ORDER.index(c["region_volume_bin"])
        grid[i, j] = c["gap_pp"]
        den[i, j] = c["denominator"]

    fig, ax = plt.subplots(figsize=(8.2, 5.4), dpi=200)
    vmax = np.nanmax(np.abs(grid))
    im = ax.imshow(grid, cmap="RdBu_r", vmin=-vmax, vmax=vmax, aspect="auto")
    for i in range(len(LOAD_ORDER)):
        for j in range(len(REGION_ORDER)):
            if den[i, j] == 0:
                ax.text(j, i, "empty", ha="center", va="center", fontsize=9, color="#666666")
                continue
            colour = "white" if abs(grid[i, j]) > vmax * 0.6 else "#111111"
            ax.text(j, i - 0.08, f"{grid[i, j]:+.2f} pp", ha="center", va="center", fontsize=11, color=colour,
                    fontweight="bold")
            ax.text(j, i + 0.22, f"n = {den[i, j]:,}", ha="center", va="center", fontsize=8, color=colour)
    ax.set_xticks(range(len(REGION_ORDER)))
    ax.set_xticklabels(REGION_ORDER)
    ax.set_yticks(range(len(LOAD_ORDER)))
    ax.set_yticklabels(LOAD_ORDER)
    ax.set_xlabel("Region candidate volume in the deciding round")
    ax.set_ylabel("Courier's open orders at that moment")
    ax.set_title("With-load minus without-load, Test mixed, K = 10\n"
                 "(order-weighted refit, first-eligible attribution, paired by order)",
                 fontsize=11)
    cbar = fig.colorbar(im, ax=ax, shrink=0.85)
    cbar.set_label("coverage gap (percentage points)")
    fig.tight_layout()
    out = FIG / "fig1_group_panel.png"
    fig.savefig(out)
    plt.close(fig)
    print(out)


def column_figure():
    cells = json.loads((LATEST / "D_order_weighted_single_column.json").read_text(encoding="utf-8"))["cells"]
    sync = json.loads((LATEST / "D_order_weighted_sync.json").read_text(encoding="utf-8"))
    views = [("d_clean", "clean"), ("d_wait_corrupted", "waiting\ncorrupted"),
             ("d_orders_corrupted", "workload\ncorrupted"), ("d_both_corrupted", "both\ncorrupted")]

    fig, axes = plt.subplots(1, 2, figsize=(12.2, 4.6), dpi=200, gridspec_kw={"width_ratios": [3, 1.35]})
    ax = axes[0]
    x = np.arange(len(views))
    width = 0.32
    series = (("with", "#1f4e79", ""), ("without", "#9aa7b1", "//"))
    for k, (arm, colour, hatch) in enumerate(series):
        vals = [cells[f"{arm}_{v}"]["10"]["coverage_pct"] for v, _ in views]
        ax.bar(x + (k - 0.5) * width, vals, width, color=colour, hatch=hatch, edgecolor="white", linewidth=0.6,
               label=f"{arm} workload")
        for xi, v in zip(x + (k - 0.5) * width, vals):
            ax.text(xi, v + 0.12, f"{v:.2f}", ha="center", fontsize=7, rotation=90, va="bottom", color="#222222")
    for i, (v, _) in enumerate(views):
        gap = cells[f"with_{v}"]["10"]["coverage_pct"] - cells[f"without_{v}"]["10"]["coverage_pct"]
        ax.text(i, 95.85, f"{gap:+.2f} pp", ha="center", fontsize=8.5, color="#1f4e79", fontweight="bold")
    ax.set_xticks(x)
    ax.set_xticklabels([label for _, label in views])
    ax.set_ylabel("known-late coverage, K = 10 (%)")
    ax.set_ylim(90.5, 96.4)
    ax.set_title("Validation, one column disturbed at a time\n"
                 "(order-weighted refit; gap in blue on top, bar labels are coverage)",
                 fontsize=10)
    ax.legend(fontsize=7, ncol=2, loc="upper center", bbox_to_anchor=(0.5, -0.13), frameon=False)
    ax.grid(axis="y", alpha=0.25)

    ax2 = axes[1]
    outage = sync["views"]["test/outage_only"]["arms"]
    cov = {arm: outage[arm]["10"]["coverage_pct"] for arm in ("with", "without")}
    bars = ax2.bar(["with", "without"], [cov["with"], cov["without"]], color=["#1f4e79", "#9aa7b1"])
    for b, v in zip(bars, [cov["with"], cov["without"]]):
        ax2.text(b.get_x() + b.get_width() / 2, v + 0.1, f"{v:.2f}%", ha="center", fontsize=9)
    ax2.set_ylim(90.5, 95.2)
    ax2.set_title("Test outage-only view, K = 10\n(courier-day blackouts, 60 min)", fontsize=10)
    ax2.set_ylabel("coverage (%)")
    ax2.grid(axis="y", alpha=0.25)

    caption_lines = []
    rounds_path = LATEST / "D_outage_rounds_test_mixed_ow.json"
    if rounds_path.exists():
        block = json.loads(rounds_path.read_text(encoding="utf-8"))["budgets"]["10"]
        with_during, without_during = block["with"], block["without"]
        caption_lines.append(
            "while the feed is down: "
            f"{with_during['alerts_during_outage']:,} alerts / {with_during['hits_during_outage']} hits "
            f"({with_during['precision_during_outage_pct']:.2f}%) vs "
            f"{without_during['alerts_during_outage']:,} / {without_during['hits_during_outage']} "
            f"({without_during['precision_during_outage_pct']:.2f}%)"
        )
    caption_lines.append(
        "blackout case 10,496: rescued, 362 -> 161 places, alerted 90 min ahead  |  "
        "case 20,536: crowded out, 250 -> 277 places, alerted only without the column"
    )
    fig.text(
        0.02, 0.015, "\n".join(caption_lines),
        fontsize=6.6, va="bottom", ha="left", color="#444444",
    )

    fig.tight_layout()
    fig.subplots_adjust(bottom=0.26)
    out = FIG / "fig2_column_panel.png"
    fig.savefig(out)
    plt.close(fig)
    print(out)


if __name__ == "__main__":
    group_figure()
    column_figure()
