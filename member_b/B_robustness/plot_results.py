"""Render the validation robustness figures from the saved experimental tables."""

import argparse
import os
from pathlib import Path
import tempfile

os.environ.setdefault("MPLCONFIGDIR", str(Path(tempfile.gettempdir()) / "ds4023-matplotlib"))

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import MaxNLocator, PercentFormatter, StrMethodFormatter
import numpy as np
import pandas as pd


HERE = Path(__file__).resolve().parent
MODELS = ("B0", "B1", "B2", "B3")
BUDGETS = (5, 10, 20)
ENVIRONMENTS = ("clean", "corrupted")
ENV_COLORS = {"clean": "#236B9B", "corrupted": "#B05223"}
MODEL_COLORS = dict(zip(MODELS, ("#303C4A", "#196886", "#A54829", "#6752A1")))
MODEL_LABELS = {
    "B0": "B0 Original",
    "B1": "B1 Corrupted training",
    "B2": "B2 Mixed training",
    "B3": "B3 Missing indicators",
}
SCENARIOS = {
    "noise_only": "Noise only",
    "random_missing_only": "Random missing only",
    "continuous_outage_only": "Continuous outage only",
    "mixed_corruption": "Mixed corruption",
}
SEVERITIES = ("light", "moderate", "heavy")
COMPONENTS = {
    "corruption_aware_training": "Corrupted training vs. original",
    "mixed_vs_corrupted_training": "Mixed training vs. corrupted training",
    "mixed_vs_clean_training": "Mixed training vs. original",
    "missing_indicators": "Missing indicators vs. same mix",
}


def save(figure, folder, filename):
    figure.savefig(folder / filename, dpi=200, facecolor="white")
    plt.close(figure)
    print(f"Saved {folder / filename}", flush=True)


def main_tables(folder):
    raw = pd.read_csv(folder / "B_robustness_comparison.csv")
    main = raw.loc[raw.model.isin(MODELS)].set_index(["model", "environment", "K"])
    expected = pd.MultiIndex.from_product((MODELS, ENVIRONMENTS, BUDGETS))
    if not main.index.is_unique or set(main.index) != set(expected):
        raise ValueError("Expected all 24 primary model, condition, and budget comparisons")
    ablation = pd.read_csv(folder / "B_robustness_ablation.csv").set_index(
        ["component", "environment", "K"]
    )
    expected_ablation = pd.MultiIndex.from_product((COMPONENTS, ENVIRONMENTS, BUDGETS))
    if not ablation.index.is_unique or set(ablation.index) != set(expected_ablation):
        raise ValueError("Expected all 24 controlled ablation comparisons")
    return main, ablation


def plot_coverage(main, folder):
    figure, axes = plt.subplots(1, 3, figsize=(13.3, 4.8), sharey=True)
    for budget, ax in zip(BUDGETS, axes):
        covers = main.xs(budget, level="K").known_late_coverage * 100
        margin = max(0.22, (covers.max() - covers.min()) * 0.25)
        y = np.arange(len(MODELS))
        clean = covers.xs("clean", level="environment").reindex(MODELS)
        corrupted = covers.xs("corrupted", level="environment").reindex(MODELS)
        ax.hlines(y, np.minimum(clean, corrupted), np.maximum(clean, corrupted),
                  linewidth=1.6, color="#A3AEB8", zorder=2)
        tied = clean.eq(corrupted).to_numpy() * 0.075
        for values, environment, marker, shift in (
            (clean, "clean", "o", -tied), (corrupted, "corrupted", "D", tied)
        ):
            ax.scatter(values, y + shift, s=52, c=ENV_COLORS[environment], marker=marker,
                       label=environment.capitalize(), edgecolors="white", linewidth=0.6, zorder=3)
        ax.set(yticks=y, yticklabels=[MODEL_LABELS[model] for model in MODELS],
               xlim=(covers.min() - margin, min(100.15, covers.max() + margin)),
               title=f"K = {budget}")
        ax.xaxis.set_major_locator(MaxNLocator(nbins=4))
        ax.xaxis.set_major_formatter(PercentFormatter(100, decimals=2))
        ax.grid(axis="x", color="#DDE3E8", linewidth=0.8)
        ax.tick_params(axis="y", length=0)
        ax.set_ylim(-0.28, len(MODELS) - 0.72)
    axes[0].invert_yaxis()
    handles, labels = axes[0].get_legend_handles_labels()
    figure.legend(handles, labels, loc="upper center", bbox_to_anchor=(0.55, 0.88),
                  ncol=2, frameon=False)
    figure.suptitle("Late-order coverage in clean and corrupted validation", fontsize=17, y=0.98)
    figure.supxlabel("Known late coverage   •   Horizontal scales vary by alert budget", y=0.07)
    figure.subplots_adjust(left=0.20, right=0.98, bottom=0.19, top=0.74, wspace=0.24)
    save(figure, folder, "validation_coverage.png")


def plot_ablation(ablation, folder):
    figure, axes = plt.subplots(1, 3, figsize=(13.6, 5.1), sharex=True, sharey=True)
    y = np.arange(len(COMPONENTS))
    data = ablation.delta_known_late_coverage_pp
    limit = max(abs(data.min()), abs(data.max()), 0.5) * 1.10
    for budget, ax in zip(BUDGETS, axes):
        ax.axvline(0, color="#667583", linewidth=1)
        for environment, shift in (("clean", -0.18), ("corrupted", 0.18)):
            effect = data.xs((environment, budget), level=("environment", "K")).reindex(COMPONENTS)
            ax.barh(y + shift, effect, height=0.31, color=ENV_COLORS[environment],
                    label=environment.capitalize(), zorder=3)
            zeros = y[effect.eq(0).to_numpy()]
            ax.scatter(np.zeros(len(zeros)), zeros + shift, s=11,
                       color=ENV_COLORS[environment], zorder=4)
        ax.set(yticks=y, yticklabels=list(COMPONENTS.values()),
               xlim=(-limit, limit), title=f"K = {budget}")
        ax.xaxis.set_major_locator(MaxNLocator(nbins=5, symmetric=True))
        ax.grid(axis="x", color="#DDE3E8", linewidth=0.8)
        ax.tick_params(axis="y", length=0)
    axes[0].invert_yaxis()
    handles, labels = axes[0].get_legend_handles_labels()
    figure.legend(handles, labels, loc="upper center", bbox_to_anchor=(0.60, 0.88),
                  ncol=2, frameon=False)
    figure.suptitle("Coverage effects of each model change", fontsize=17, y=0.97)
    figure.supxlabel("Treatment minus control coverage (percentage points)", y=0.07)
    figure.subplots_adjust(left=0.28, right=0.98, bottom=0.18, top=0.74, wspace=0.18)
    save(figure, folder, "coverage_ablation.png")


def plot_tradeoffs(main, folder):
    fields = (
        ("mae_minutes", "ETA MAE", "Minutes", "{x:,.2f}"),
        ("rmse_minutes", "ETA RMSE", "Minutes", "{x:,.0f}"),
        ("known_alert_precision", "Known alert precision", "Percent", "{x:.2f}%"),
        ("alerts", "Total alerts", "Alerts", "{x:,.0f}"),
        ("identified_late", "Identified late orders", "Orders", "{x:,.0f}"),
        ("median_lead_minutes", "Median lead time for late hits", "Minutes", "{x:,.0f}"),
    )
    figure, axes = plt.subplots(2, 3, figsize=(13.5, 7.2))
    x = np.arange(len(MODELS))
    data = main.xs(10, level="K")
    for ax, (field, title, ylabel, tickformat) in zip(axes.flat, fields):
        for condition, shift, marker in (("clean", -0.08, "o"), ("corrupted", 0.08, "D")):
            values = data.xs(condition, level="environment")[field].reindex(MODELS)
            if field == "known_alert_precision":
                values = values * 100
            ax.scatter(x + shift, values, label=condition.capitalize(), color=ENV_COLORS[condition],
                       s=54, marker=marker, zorder=3)
        ax.set(xticks=x, xticklabels=MODELS, title=title, ylabel=ylabel)
        ax.yaxis.set_major_locator(MaxNLocator(nbins=5))
        if field == "median_lead_minutes" and data[field].nunique() == 1:
            lead = data[field].iloc[0]
            ax.set_yticks([lead - 5, lead, lead + 5])
        ax.yaxis.set_major_formatter(StrMethodFormatter(tickformat))
        ax.grid(axis="y", color="#DDE3E8", linewidth=0.8)
    handles, labels = axes[0, 0].get_legend_handles_labels()
    figure.legend(handles, labels, loc="upper center", bbox_to_anchor=(0.52, 0.91),
                  ncol=2, frameon=False)
    figure.suptitle("ETA error and alert outcomes at K = 10", fontsize=17, y=0.98)
    figure.subplots_adjust(left=0.075, right=0.98, bottom=0.08, top=0.79, hspace=0.52, wspace=0.30)
    save(figure, folder, "eta_and_alert_outcomes.png")


def sensitivity_table(folder):
    table = pd.read_csv(folder / "B_corruption_sensitivity.csv")
    index = ["scenario", "severity", "model", "budget"]
    expected = pd.MultiIndex.from_product((SCENARIOS, SEVERITIES, MODELS, BUDGETS))
    grouped = table.groupby(index, sort=False)
    if (table.duplicated(index + ["seed"]).any() or set(grouped.groups) != set(expected)
            or table.seed.nunique() != 3 or not grouped.seed.nunique().eq(3).all()):
        raise ValueError("Sensitivity plots require all 36 scenarios and all 432 model-budget results")
    if not np.isfinite(table.coverage_drop_vs_clean_pp).all():
        raise ValueError("Sensitivity coverage changes must be finite")
    return grouped.coverage_drop_vs_clean_pp.agg(["mean", "min", "max"])


def plot_sensitivity(summary, folder):
    figure, axes = plt.subplots(3, 4, figsize=(14.5, 9.4), sharex=True, sharey="row")
    handles = []
    x = np.arange(len(SEVERITIES))
    for i, budget in enumerate(BUDGETS):
        for j, (scenario, title) in enumerate(SCENARIOS.items()):
            ax = axes[i, j]
            ax.axhline(0, color="#95A1AC", linewidth=0.8, zorder=1)
            for model, color in MODEL_COLORS.items():
                data = summary.xs((scenario, model, budget), level=("scenario", "model", "budget"))
                data = data.reindex(SEVERITIES)
                line_style = {"linestyle": "--", "marker": "x", "linewidth": 1.3} if model == "B3" else {
                    "linestyle": "-", "marker": "o", "linewidth": 1.8
                }
                (line,) = ax.plot(x, data["mean"], color=color, label=MODEL_LABELS[model],
                                  markersize=3.5, zorder=3, **line_style)
                ax.fill_between(x, data["min"], data["max"], color=color, alpha=0.13, linewidth=0)
                if i == j == 0:
                    handles.append(line)
            if i == 0:
                ax.set_title(title, pad=10, fontsize=11)
            if j == 0:
                ax.set_ylabel(f"K = {budget}", fontweight="semibold")
            ax.set(xticks=x, xticklabels=[severity.capitalize() for severity in SEVERITIES])
            ax.yaxis.set_major_locator(MaxNLocator(nbins=5))
            ax.grid(axis="y", color="#DDE3E8", linewidth=0.8)
    figure.suptitle("Coverage loss across disruption profiles and severity", fontsize=17, y=0.98)
    figure.text(0.53, 0.94, "Lines show means across three seeds and bands show the observed ranges",
                horizontalalignment="center", fontsize=10)
    figure.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.53, 0.915),
                  ncol=4, frameon=False)
    figure.supylabel("Clean minus corrupted coverage (percentage points)", x=0.024)
    figure.subplots_adjust(left=0.105, right=0.98, bottom=0.07, top=0.825, hspace=0.25, wspace=0.15)
    save(figure, folder, "corruption_sensitivity.png")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=HERE)
    parser.add_argument("--output", type=Path, default=HERE / "figures")
    parser.add_argument("--main-only", action="store_true", help="Render the main figures before sensitivity finishes")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update({
        "font.family": "DejaVu Sans", "font.size": 10, "text.color": "#182631",
        "axes.labelcolor": "#31414D", "axes.spines.top": False, "axes.spines.right": False,
        "axes.edgecolor": "#ADB8C1", "xtick.color": "#31414D", "ytick.color": "#31414D",
    })
    main, ablation = main_tables(args.input)
    plot_coverage(main, args.output)
    plot_ablation(ablation, args.output)
    plot_tradeoffs(main, args.output)
    if not args.main_only:
        plot_sensitivity(sensitivity_table(args.input), args.output)


if __name__ == "__main__":
    main()
