"""Render publication-ready validation charts from sealed stage 6–9 tables."""

import argparse
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import PercentFormatter
import numpy as np
import pandas as pd

from audit_support import HERE, check_plan, environment, read_json, write_json
from optimization_support import checkpoint, code_hashes
from stress_support import verified_checkpoint


PERIOD = "Shanghai Validation | 20 Aug – 24 Sep 2022"
MODEL_STYLE = {
    "original": ("Original C", "#6D6A77", "o"),
    "enhanced": ("Enhanced C", "#157A8C", "s"),
    "order_weighted": ("Order-weighted C", "#C0542E", "D"),
    "lambdarank": ("LambdaRank C", "#51468A", "^"),
}
SCENARIOS = {"noise_only": "Noise only", "random_missing_only": "Random missing only",
             "continuous_outage_only": "Continuous outage only", "mixed_corruption": "Mixed corruption",
             "clean": "Clean"}
LEVELS = ["light", "moderate", "heavy"]


def style():
    plt.rcParams.update({
        "figure.facecolor": "#FFFFFF", "axes.facecolor": "#FFFFFF", "font.family": "DejaVu Sans",
        "font.size": 10.5, "axes.labelcolor": "#273343", "text.color": "#192537", "axes.titleweight": "bold",
        "axes.spines.top": False, "axes.spines.right": False, "axes.edgecolor": "#B0B8C1",
        "grid.color": "#DCE1E7", "grid.linewidth": .8, "xtick.color": "#273343", "ytick.color": "#273343",
        "savefig.dpi": 190,
    })


def save(fig, out, name, caption):
    fig.text(.05,.028,caption,fontsize=9.1,color="#455363",va="bottom")
    fig.savefig(out / f"{name}.png", dpi=190)
    plt.close(fig)


def coverage_plot(agg, out, denom):
    fig, axes = plt.subplots(2, 2, figsize=(11, 7.5), sharex=True, sharey=True)
    fig.subplots_adjust(left=.095, right=.97, top=.79, bottom=.16, hspace=.30, wspace=.15)
    fig.suptitle("Coverage under increasing feature disturbance",x=.052,y=.97,ha="left",fontsize=22,fontweight="bold")
    fig.text(.052,.908,f"{PERIOD}  •  K=10  •  {denom:,} eligible known-late orders",fontsize=11)
    full = agg.loc[agg.K.eq(10)]
    valid = full[["known_late_coverage_min", "known_late_coverage_max"]].to_numpy()*100
    lim = (np.floor(np.min(valid)), np.ceil(np.max(valid)))
    for ax, (scenario, title) in zip(axes.flat, list(SCENARIOS.items())[:4]):
        for name, (label, color, marker) in MODEL_STYLE.items():
            series = full.loc[full.model.eq(name) & full.scenario.eq(scenario)].set_index("severity").loc[LEVELS]
            ref = full.loc[full.model.eq(name)&full.scenario.eq("clean")].iloc[0]
            means = np.r_[ref.known_late_coverage_mean,series.known_late_coverage_mean]*100
            minima = np.r_[ref.known_late_coverage_min,series.known_late_coverage_min]*100
            maxima = np.r_[ref.known_late_coverage_max,series.known_late_coverage_max]*100
            ax.plot(range(4),means,marker=marker,label=label,color=color,linewidth=2,markersize=5)
            ax.fill_between(range(4),minima,maxima,color=color,alpha=.11,linewidth=0)
        ax.set_title(title,loc="left",fontsize=13)
        ax.set_ylim(*lim)
        ax.set_xticks(range(4),["Clean","Light","Moderate","Heavy"])
        ax.yaxis.set_major_formatter(PercentFormatter(100, decimals=1))
        ax.grid(axis="y")
        ax.set_axisbelow(True)
    handles, labels = axes[0,0].get_legend_handles_labels()
    fig.legend(handles,labels,loc="upper left",ncol=4,bbox_to_anchor=(.047,.872),frameon=False)
    save(fig,out,"coverage_by_severity",
         f"Each disturbed point is the mean of seeds 20261124–26. Bands show the observed range. Shared orders.\n"
         f"Zoomed y-axis {lim[0]:.0f}%–{lim[1]:.0f}% across all panels. Models are refits from Window 2.")


def difference_plot(frame,out,denom):
    f = frame.loc[frame.K.eq(10) & frame.scenario.ne("clean")].reset_index(drop=True)
    y = np.arange(len(f))
    fig,ax = plt.subplots(figsize=(11, 8.1))
    fig.subplots_adjust(left=.265,right=.965,bottom=.16,top=.80)
    fig.suptitle("Order-weighted C minus Enhanced C",x=.052,y=.97,ha="left",fontsize=22,fontweight="bold")
    fig.text(.052,.916,f"{PERIOD}  •  K=10  •  {denom:,} eligible known-late orders",fontsize=11)
    ax.axvline(0,color="#65717F",linewidth=1)
    for metric,label,color,shift,marker in (
        ("known_late_coverage","Coverage","#C0542E",-.14,"D"),
        ("early_coverage_60min","Early Coverage ≥60 min","#157A8C",.14,"s")):
        mean = f[f"delta_{metric}_mean"]
        errors = np.maximum(0, np.stack([mean-f[f"delta_{metric}_min"],f[f"delta_{metric}_max"]-mean]))
        ax.errorbar(mean,y+shift,xerr=errors,fmt=marker,color=color,label=label,capsize=3,markersize=5,linewidth=1.4)
    ax.set_yticks(y,[f"{SCENARIOS[r.scenario]} · {r.severity}" for r in f.itertuples()])
    ax.invert_yaxis()
    ax.set_xlabel("Difference (percentage points)")
    ax.grid(axis="x")
    ax.set_axisbelow(True)
    handles, labels = ax.get_legend_handles_labels()
    fig.legend(handles,labels,loc="upper left",bbox_to_anchor=(.047,.882),ncol=2,frameon=False)
    save(fig,out,"coverage_and_early_delta",
         "Markers show the mean paired difference across seeds 20261124–26. Whiskers show min–max observed differences.\n"
         "All seeds use the same order cohort. The early threshold uses A Grader's first-alert remaining minutes.")


def weekly_plot(primary,out):
    f = pd.DataFrame(primary["weeks"])
    x = np.arange(len(f))
    fig,ax = plt.subplots(figsize=(10.5, 5.4))
    fig.subplots_adjust(left=.10,right=.97,bottom=.24,top=.75)
    fig.suptitle("Weekly coverage difference",x=.052,y=.96,ha="left",fontsize=22,fontweight="bold")
    fig.text(.052,.882,f"{PERIOD}  •  K=10  •  Moderate Mixed, seed {primary['seed']}",fontsize=10.7)
    fig.text(.052,.829,"Order-weighted C minus Enhanced C",fontsize=10.7)
    ax.axhline(0,color="#65717F",linewidth=1)
    ax.plot(x,f.coverage_delta_pp,marker="D",linewidth=2,color="#C0542E")
    for i,value in enumerate(f.coverage_delta_pp):
        ax.annotate(f"{value:+.2f}",(i,value),xytext=(0,9 if value>=0 else -14),textcoords="offset points",
                    ha="center",fontsize=9)
    ax.margins(y=.27)
    ax.set_xticks(x,[f"{r.start_inclusive[5:]}\nn={r.known_late:,}" for r in f.itertuples()])
    ax.set_xlabel("First-eligibility cohort start (month-day)")
    ax.set_ylabel("Coverage change (pp)")
    ax.grid(axis="y")
    ax.set_axisbelow(True)
    save(fig,out,"weekly_coverage_delta",
         f"Denominators above are counts of eligible known-late orders in each cohort, {primary['known_late']:,} total. "
         "The last cohort contains one day.")


def bootstrap_plot(frame,out,primary):
    f = frame.reset_index(drop=True)
    y = np.arange(len(f))
    fig,ax = plt.subplots(figsize=(11.2, 12))
    fig.subplots_adjust(left=.35,right=.96,bottom=.09,top=.89)
    fig.suptitle("Paired coverage differences and 95% intervals",x=.052,y=.975,ha="left",fontsize=21,fontweight="bold")
    fig.text(.052,.941,f"{PERIOD}  •  K=10  •  Order-weighted C minus Enhanced C",fontsize=10.7)
    fig.text(.052,.913,f"{primary['known_late']:,} known-late eligible orders per view  •  Each perturbation seed shown separately",fontsize=10.2)
    ax.axvline(0,color="#65717F",linewidth=1)
    labels = []
    for i,row in f.iterrows():
        focus = row["view"] == primary["view"]
        c = "#C0542E" if focus else "#157A8C" if row["ci_low_pp"] > 0 else "#727B88"
        ax.hlines(i,row["ci_low_pp"],row["ci_high_pp"],color=c,linewidth=2 if focus else 1.2)
        ax.scatter(row["coverage_delta_pp"],i,color=c,marker="D" if focus else "o",s=26 if focus else 14,zorder=3)
        label = SCENARIOS[row["scenario"]]
        if pd.notna(row["seed"]):
            label += f" · {row['severity']} · {int(row['seed'])}"
        labels.append(label)
    ax.set_yticks(y,labels,fontsize=8)
    ax.invert_yaxis()
    ax.set_xlabel("Coverage difference (percentage points)")
    ax.grid(axis="x")
    ax.set_axisbelow(True)
    save(fig,out,"paired_bootstrap_intervals",
         "5,000 paired draws per view, circular 7-day blocks, seed 42. Separate percentile intervals without multiplicity adjustment.\n"
         "Orange diamond marks the preregistered moderate Mixed case. Different seeds use the same observed orders.")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("run", type=Path)
    args = p.parse_args()
    run = args.run.resolve()
    if run.parent != HERE / "runs" or run.name in ("phase1", "stages_2_5"):
        raise ValueError("Use the independent stress run directory")
    plan,h = check_plan()
    reports = verified_checkpoint(run / "reports")
    pairs = verified_checkpoint(run / "paired_summary")
    env = environment(plan,"corruption")
    env["matplotlib"] = matplotlib.__version__
    sig={"plan":h,"env":env,"code":code_hashes("plot_stress.py"),"reports":reports["files"],"paired":pairs["files"]}
    def draw(out):
        style()
        summary = read_json(run / "reports" / "summary.json")
        primary = summary["paired_primary"]
        coverage_plot(pd.read_csv(run / "reports" / "stress_mean_range.csv"),out,primary["known_late"])
        difference_plot(pd.read_csv(run / "reports" / "weighted_vs_enhanced_mean_range.csv"),out,primary["known_late"])
        weekly_plot(primary,out)
        bootstrap_plot(pd.read_csv(run / "paired_summary" / "paired_by_view.csv"),out,primary)
        write_json(out / "environment.json",env)
    checkpoint(run / "figures",sig,draw)
    print("Four sealed validation figures", flush=True)


if __name__ == "__main__":
    main()
