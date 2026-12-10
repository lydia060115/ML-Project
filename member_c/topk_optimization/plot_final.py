"""Build the final Historical Test and model-method figures from sealed tables."""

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
from plot_stress import MODEL_STYLE as VALIDATION_STYLE, style

MODEL_STYLE = {
    key: (f"Refitted {name}" if key in ("original","enhanced") else name,color,marker)
    for key,(name,color,marker) in VALIDATION_STYLE.items()
}
from stress_support import FIT, verified_checkpoint


TEST = "Historical Test | Shanghai | 25 Sep – 31 Oct 2022"
VAL = "Validation | Shanghai"
SCENES = ["clean","noise_only","missing_only","outage_only","mixed"]
LABELS = ["Clean","Noise only","Missing only","Outage only","Mixed"]
COLORS = ["#5974AA","#687E87","#AB7438","#80658C","#C0542E"]


def canvas(title, subtitle, width=10.3, height=5.7):
    fig,ax=plt.subplots(figsize=(width,height))
    fig.subplots_adjust(top=.75,bottom=.20,left=.10,right=.96)
    fig.text(.05,.935,title,fontsize=20,fontweight="bold")
    fig.text(.05,.855,subtitle,fontsize=10.5)
    return fig,ax


def save(fig,path,caption):
    fig.text(.05,.035,caption,fontsize=8.8,color="#455363",va="bottom")
    fig.savefig(path,dpi=180)
    plt.close(fig)


def validation(out):
    source=pd.read_csv(FIT / "results" / "validation_aggregate.csv")
    fig,ax=canvas("Model design comparison on validation",
                  "Windows 1 and 2, 2022  •  K=10  •  Noise only and Mixed, moderate severity")
    data=source.loc[source.K.eq(10)&source.scenario.ne("clean")]
    groups=[(w,s) for w in ("window_1","window_2") for s in ("noise_only","mixed_corruption")]
    x=np.arange(4)
    for i,(name,(label,color,marker)) in enumerate(MODEL_STYLE.items()):
        cells=[]
        for w,s in groups:
            group=data.loc[data.window.eq(w)&data.scenario.eq(s)].set_index("model")
            cells.append((group.at[name,"known_late_coverage"]-group.at["enhanced","known_late_coverage"])*100)
        ax.bar(x+(i-1.5)*.19,cells,width=.18,color=color,label=label)
    ax.axhline(0,color="#516174",lw=.8)
    ax.set_xticks(x,["W1 Noise","W1 Mixed","W2 Noise","W2 Mixed"])
    ax.set_ylabel("Coverage change vs Enhanced C (pp)")
    ax.grid(axis="y",alpha=.8)
    ax.legend(ncol=4,loc="upper center",bbox_to_anchor=(.5,1.17),frameon=False)
    save(fig,out/"validation_methods.png",
         "Stage 2 refits. W1: 16 Jul–19 Aug, 4,006 known-late orders and 2 seeds.\n"
         "W2: 20 Aug–24 Sep, 7,218 known-late orders and 3 seeds. Seeds are paired within each window.")


def weights(out):
    path=HERE / "runs" / "stages_6_9" / "cases" / "training_exposure.csv"
    f=pd.read_csv(path).query('window=="window_2"')
    fig,ax=canvas("Order weighting redistributes training influence",
                  "Window 2 training  •  3 May – 19 Aug 2022  •  714,095 orders and 5,453,640 snapshots")
    x=np.arange(len(f))
    for offsets,key,label,color in ((-.18,"enhanced_share","Enhanced C","#157A8C"),
                                    (.18,"order_weighted_share","Order-weighted C","#C0542E")):
        values=f[key]*100
        bars=ax.bar(x+offsets,values,width=.34,color=color,label=label)
        ax.bar_label(bars,labels=[f"{v:.1f}%" for v in values],fontsize=9,padding=2)
    ax.set_xticks(x,f.snapshots_per_order.tolist())
    ax.set_xlabel("Eligible snapshots per training order")
    ax.set_ylabel("Share of total training weight")
    ax.yaxis.set_major_formatter(PercentFormatter(100))
    ax.set_ylim(0,50)
    ax.legend(frameon=False)
    ax.grid(axis="y",alpha=.8)
    save(fig,out/"training_weight_distribution.png",
         "Shares are measured using the Window 2 eligible sample. Enhanced gives one unit per row.\n"
         "Order-weighted uses N/(M × snapshots of the order). This chart describes training, with no reminder budget.")


def historical_coverage(out,test):
    fig,ax=canvas("Coverage across five Historical Test scenes",
                  f"{TEST}  •  K=10  •  8,170 eligible known-late orders")
    f=test.loc[test.K.eq(10)]
    x=np.arange(5)
    for i,(name,(label,color,marker)) in enumerate(MODEL_STYLE.items()):
        vals=f.loc[f.model.eq(name)].set_index("scenario").loc[SCENES,"known_late_coverage"]*100
        bars=ax.bar(x+(i-1.5)*.2,vals,width=.185,color=color,label=label)
        ax.bar_label(bars,labels=[f"{v:.2f}" for v in vals],padding=2,fontsize=7.4)
    ax.set_ylim(0,108)
    ax.set_yticks(np.arange(0,101,20))
    ax.yaxis.set_major_formatter(PercentFormatter(100))
    ax.set_xticks(x,LABELS)
    ax.set_ylabel("Coverage")
    ax.grid(axis="y",alpha=.8)
    ax.legend(ncol=4,loc="upper center",bbox_to_anchor=(.5,1.17),frameon=False)
    save(fig,out/"historical_coverage.png",
         "Four frozen Window 2 models on all five official views. Bar labels are percentages.\n"
         "Refitted Original and Enhanced are shown. The separate archived reference does not enter this figure.")


def budgets(out,test):
    fig,axes=plt.subplots(1,3,figsize=(12.6,5.4))
    fig.subplots_adjust(left=.08,right=.96,top=.73,bottom=.22,wspace=.34)
    fig.text(.05,.94,"Reminder budget and business outcomes",fontsize=20,fontweight="bold")
    fig.text(.05,.85,f"{TEST}  •  Equal-weight average of all five released scenes",fontsize=10.5)
    for ax,(field,title,ymax) in zip(axes,(
        ("known_late_coverage","Coverage",100),("early_coverage_60min","Early Coverage ≥60 min",100),
        ("known_alert_precision","Precision",8))):
        for name,(label,color,marker) in MODEL_STYLE.items():
            g=test.loc[test.model.eq(name)].groupby("K")[field].mean().reindex([5,10,20])
            ax.plot([5,10,20],g*100,marker=marker,color=color,label=label)
        ax.set_title(title,fontsize=12)
        ax.set_ylim(0,ymax)
        ax.set_xticks([5,10,20])
        ax.set_xlabel("Reminders per round")
        ax.yaxis.set_major_formatter(PercentFormatter(100))
        ax.grid(axis="y",alpha=.8)
    handles,labels=axes[0].get_legend_handles_labels()
    fig.legend(handles,labels,loc="lower center",bbox_to_anchor=(.5,.766),ncol=4,frameon=False)
    save(fig,out/"historical_budget_sensitivity.png",
         "Coverage and Early Coverage use 8,170 known-late orders per scene. Precision uses known-outcome reminders.\n"
         "These scene averages are descriptive for a common set of historical orders.")


def tradeoffs(out,test,pairs):
    fig,axes=plt.subplots(1,2,figsize=(12.4,6.1))
    fig.subplots_adjust(left=.08,right=.96,top=.70,bottom=.18,wspace=.31)
    fig.text(.05,.94,"Coverage, lead time, and reminder trade-offs",fontsize=20,fontweight="bold")
    fig.text(.05,.86,f"{TEST}  •  K=10  •  8,170 known-late orders per scene",fontsize=10.5)
    f=test.loc[test.K.eq(10)]
    p=pairs.loc[pairs.K.eq(10)].set_index("scenario").loc[SCENES]
    ax=axes[0]
    y=np.arange(5)
    ax.barh(y-.18,p.coverage_delta_pp,height=.32,color="#C0542E",label="Coverage")
    ax.barh(y+.18,p.early_delta_pp,height=.32,color="#157A8C",label="Early Coverage ≥60 min")
    ax.axvline(0,color="#516174",lw=.8)
    ax.set_yticks(y,LABELS)
    ax.invert_yaxis()
    ax.set_xlabel("Order-weighted C − Enhanced C (pp)")
    ax.legend(ncol=2,loc="upper center",bbox_to_anchor=(.5,1.18),frameon=False)
    ax.grid(axis="x",alpha=.8)
    ax=axes[1]
    base=f.loc[f.model.eq("enhanced")].set_index("scenario").loc[SCENES]
    candidate=f.loc[f.model.eq("order_weighted")].set_index("scenario").loc[SCENES]
    savings=(base.alerts-candidate.alerts).to_numpy()
    spans=[f"{old:g} → {new:g} min" for old,new in
           zip(base.median_lead_minutes,candidate.median_lead_minutes)]
    bars=ax.barh(y,savings,height=.37,color="#516E97")
    for bar, lead in zip(bars,spans):
        right=bar.get_width()
        center=bar.get_y()+bar.get_height()/2
        ax.annotate(f"{right:,.0f} fewer", (right,center), xytext=(5,0),textcoords="offset points",
                    va="center",fontsize=8.8)
        ax.text(16,center,lead,va="center",color="white",fontsize=9)
    ax.axvline(0,color="#516174",lw=.8)
    ax.set_xlim(min(0,min(savings)*1.1),max(savings)*1.28)
    ax.set_yticks(y,LABELS)
    ax.invert_yaxis()
    ax.set_xlabel("Fewer reminders (count)")
    ax.set_title("Reminders saved and median lead time",fontsize=12)
    ax.grid(axis="x",alpha=.8)
    save(fig,out/"historical_tradeoffs.png",
         "Left: signed differences in percentage points. Right: reminder savings against refitted Enhanced C.\n"
         "Bar text shows Enhanced C → Order-weighted C median lead time with minutes as the unit.")

def timing(out,data):
    fig,axes=plt.subplots(1,2,figsize=(11.4,5.8))
    fig.subplots_adjust(left=.21,right=.94,top=.75,bottom=.20,wspace=.31)
    fig.text(.05,.94,"Inference time and model footprint",fontsize=20,fontweight="bold")
    fig.text(.05,.86,"Historical Test Mixed  •  Same 100,000 candidate snapshots  •  4 CPU threads",fontsize=10.5)
    order=list(MODEL_STYLE)
    f=data.set_index("model").loc[order]
    colors=[MODEL_STYLE[m][1] for m in order]
    labels=[MODEL_STYLE[m][0] for m in order]
    for ax,key,label,scale in ((axes[0],"median_seconds","Median elapsed time (seconds)",1),
                               (axes[1],"model_bytes","Model size (KiB)",1024)):
        y=np.arange(4)
        values=f[key].to_numpy()/scale
        bars=ax.barh(y,values,color=colors,height=.59)
        ax.bar_label(bars,labels=[f"{v:.3f}" if scale==1 else f"{v:.1f}" for v in values],padding=3,fontsize=9)
        ax.set_yticks(y,labels if scale==1 else [""]*4)
        ax.invert_yaxis()
        ax.set_xlim(0,max(values)*1.19)
        ax.set_xlabel(label)
        ax.grid(axis="x",alpha=.8)
    save(fig,out/"inference_and_model_size.png",
         "Benchmark includes feature preparation and prediction, after 2,048-row warm-up and three rotating repetitions.\n"
         "Disk I/O and model loading are outside the timer. A reminder budget does not enter inference.")


def slot(out):
    data=read_json(HERE / "runs" / "stages_6_9" / "cases" / "cases.json")
    fig,ax=canvas("Actual order switches at the tenth slot",
                  f"{VAL} | 20 Aug – 24 Sep 2022  •  Moderate Mixed, seed 20261124  •  K=10",
                  width=12.5,height=4.6)
    ax.axis("off")
    values=[]
    for c in data["cases"]:
        values.append([c["case"].replace("_"," ").title(),str(c["order_id"]),str(c["region_id"]),
                       c["snapshot"][5:16],f"{c['remaining_minutes']:.0f} min",
                       f"{c['enhanced_dynamic_rank']} → {c['order_weighted_dynamic_rank']}",
                       f"{c['enhanced_common_rank']} → {c['order_weighted_common_rank']}"])
    table=ax.table(cellText=values,colLabels=["Outcome","Order ID","Region","Round","Lead if alerted","Actual rank","Common-pool rank"],
                   colWidths=[.14,.13,.09,.15,.14,.15,.20],loc="center",cellLoc="center")
    table.auto_set_font_size(False)
    table.set_fontsize(11)
    table.scale(1,2.1)
    for (i,j),cell in table.get_celld().items():
        cell.set_edgecolor("#E0E7EC")
        cell.set_facecolor("#E5EEF4" if i==0 else "#F8FAFB")
    save(fig,out/"validation_slot_10.png",
         "Ranks shown as refitted Enhanced C → Order-weighted C. Common-pool ranks are auxiliary.\n"
         "These are two observed cases among 7,218 eligible known-late validation orders. Full scores and alerts are in the CSV.")


def intervals(out,pairs):
    fig,axes=plt.subplots(1,3,figsize=(12.7,5.7),sharex=True)
    fig.subplots_adjust(left=.134,right=.97,top=.73,bottom=.20,wspace=.28)
    fig.text(.05,.94,"Historical Test paired coverage differences",fontsize=20,fontweight="bold")
    fig.text(.05,.86,f"{TEST}  •  Order-weighted C minus refitted Enhanced C",fontsize=10.5)
    for ax,k in zip(axes,[5,10,20]):
        frame=pairs.loc[pairs.K.eq(k)].set_index("scenario").loc[SCENES]
        y=np.arange(5)
        lo=frame.ci_low_pp.to_numpy()
        hi=frame.ci_high_pp.to_numpy()
        point=frame.coverage_delta_pp.to_numpy()
        for i in range(len(y)):
            color="#157A8C" if lo[i]>0 else "#C0542E" if hi[i]<0 else "#737E8B"
            ax.hlines(i,lo[i],hi[i],color=color,lw=2)
            ax.scatter(point[i],i,color=color,marker="D",s=22)
        ax.axvline(0,color="#516174",lw=.8)
        ax.set_title(f"K={k}",fontsize=12)
        ax.set_yticks(y,LABELS if k==5 else [""]*5)
        ax.invert_yaxis()
        ax.set_xlabel("Coverage change (pp)")
        ax.grid(axis="x",alpha=.8)
    save(fig,out/"historical_paired_intervals.png",
         "8,170 eligible known-late orders per scene. 5,000 paired 7-day circular blocks with seed 42.\n"
         "Pointwise 95% percentile intervals, no multiplicity adjustment. Full intervals and order counts are in the CSV.")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("run",type=Path)
    args=p.parse_args()
    run=args.run.resolve()
    if run.parent!=HERE/"runs":
        raise ValueError("Use a run directory under runs")
    plan,h=check_plan()
    env=environment(plan,"corruption")
    env["matplotlib"]=matplotlib.__version__
    stages=HERE/"runs"/"stages_6_9"
    ready={name:verified_checkpoint(folder)["files"] for name,folder in (
        ("val",FIT/"results"),("test",run/"test_summary"),("timing",run/"benchmark"),
        ("validation_figures",stages/"figures"),("cases",stages/"cases"))}
    sig={"plan":h,"env":env,"inputs":ready,"code":code_hashes("plot_final.py","plot_stress.py")}
    def draw(out):
        style()
        test=pd.read_csv(run/"test_summary/historical_test_all.csv")
        pairs=pd.read_csv(run/"test_summary/historical_test_pairs.csv")
        bench=pd.read_csv(run/"benchmark/inference_benchmark.csv")
        validation(out)
        weights(out)
        historical_coverage(out,test)
        budgets(out,test)
        tradeoffs(out,test,pairs)
        timing(out,bench)
        slot(out)
        intervals(out,pairs)
        write_json(out/"environment.json",env)
    checkpoint(run/"figures",sig,draw)
    print("Eight final figures generated; four validation figures verified",flush=True)


if __name__=="__main__":
    main()
