"""Create Phase 4 follow-up evidence and publication figures from frozen development outputs."""
from argparse import ArgumentParser
from collections import defaultdict
from pathlib import Path
import csv
import gzip
import json

from run_phase4 import PHASE2_RESULTS, PHASE3_RESULTS, read, sha, write_csv, write_json
from run_phase2 import read_jsonl


def records(path):
    with gzip.open(path,"rt",encoding="utf-8") as stream:
        for line in stream:
            yield json.loads(line)


def pareto(points):
    return [p for p in points if not any(q["cost"]<=p["cost"] and q["benefit"]>=p["benefit"] and
            (q["cost"]<p["cost"] or q["benefit"]>p["benefit"]) for q in points)]


def extract(out):
    groups=read(out/"summary.json")
    overview={r["strategy"]:r for r in groups if not r["duration"] and r["instance_family"]=="all"}
    with (out/"paired_metrics.csv").open(encoding="utf-8",newline="") as f:
        rows=list(csv.DictReader(f))
    lookup={(r["strategy"],r["scenario_id"]):r for r in rows}
    focus={r["scenario_id"] for r in rows if r["strategy"]=="Basic C" and r["actual_rescued"]=="0"
           and float(r["extra_distance"])>1e-7}
    if len(focus)!=7:
        raise ValueError("Phase 2 zero-rescue cost group changed")
    fields=("scenario_id","instance","duration","strategy","actual_rescued","extra_distance",
            "baseline_ontime_transfers","basic_tardiness","basic_depot_overtime")
    write_csv(out/"phase2_seven_cases.csv",[{k:r[k] for k in fields} for r in rows if r["scenario_id"] in focus])
    labels={(r["strategy"],r["scenario_id"]):r for r in read_jsonl(out/"order_diagnostics.jsonl")}
    oldlabels={r["scenario_id"]:r for r in read_jsonl(PHASE3_RESULTS/"rescue_sets_by_scenario.jsonl") if r["strategy"]=="C-S3"}
    subsets={}
    for strategy in overview:
        entries=[r for (v,_),r in labels.items() if v==strategy]
        subsets[strategy]={key:sum(len(r[key]) for r in entries) for key in (
            "phase3_lost_basic_recovered_ids","phase3_new_rescues_retained_ids","phase2_ontime_moves_repeated_ids")}
        subsets[strategy]["phase2_seven_rescued"]=sum(int(lookup[strategy,sid]["actual_rescued"]) for sid in focus)
        subsets[strategy]["phase2_seven_distance"]=sum(float(lookup[strategy,sid]["extra_distance"]) for sid in focus)
    def value(strategy,k):
        return overview[strategy][k]
    def effect(k):
        return (value("C-H3",k)-value("C-H2",k))-(value("C-E",k)-value("Basic C",k))
    interaction={k:effect(k) for k in ("actual_rescued","basic_tardiness","basic_depot_overtime","extra_distance")}
    interaction["formula"]="(C-H3 minus C-H2) minus (C-E minus Basic C), all paired cases"
    write_json(out/"factorial_interaction.json",interaction)
    write_json(out/"prior_bottleneck_cohorts.json",subsets)

    stages=("Baseline","Basic C","C-S3","C-H1","C-H2","C-E","C-H3")
    names=("Delayed Baseline",*stages[1:])
    focus_cases={}
    for instance,duration in (("RC201",120),("RC208",120),("C101",30)):
        sid=next(r["scenario_id"] for r in rows if r["instance"]==instance and float(r["duration"])==duration)
        focus_cases[sid]=f"{instance}/{duration}"
    def delta(sid,after,before="Basic C"):
        return int(lookup[after,sid]["actual_rescued"])-int(lookup[before,sid]["actual_rescued"])
    ids=sorted({sid for _,sid in lookup})
    best=max(ids,key=lambda sid:(delta(sid,"C-H2"),float(lookup["C-H2",sid]["tardiness_reduction"]),sid))
    worst=min(ids,key=lambda sid:(delta(sid,"C-E"),-int(lookup["C-E",sid]["lost_vs_basic"]),sid))
    focus_cases[best]=focus_cases.get(best,f"{lookup['C-H2',best]['instance']}/{int(float(lookup['C-H2',best]['duration']))}")+" · search success"
    focus_cases[worst]=focus_cases.get(worst,f"{lookup['C-E',worst]['instance']}/{int(float(lookup['C-E',worst]['duration']))}")+" · trigger trade-off"

    raw={(r["strategy"],r["scenario_id"]):r for r in records(out/"development_traces.jsonl.gz")
         if r["scenario_id"] in focus_cases}
    raw.update({("C-S3",r["scenario_id"]):r for r in records(PHASE3_RESULTS/"dynamic_traces.jsonl.gz")
                if r["strategy"]=="C-S3" and r["scenario_id"] in focus_cases})
    raw.update({("Delayed Baseline",r["scenario_id"]):r for r in read_jsonl(
        PHASE2_RESULTS.parents[2]/"results"/"phase1_v1"/"delayed_baseline.jsonl") if r["scenario_id"] in focus_cases})
    moves=defaultdict(list)
    for archive in (out/"transfers.jsonl",PHASE3_RESULTS/"transfers.jsonl"):
        for move in read_jsonl(archive):
            if move["scenario_id"] in focus_cases and (archive.parent==out or move["strategy"]=="C-S3"):
                moves[move["strategy"],move["scenario_id"]].append(move)
    alias=read(out/"search_profile.json")["C-H2_trace_alias"]
    audit={r["scenario_id"]:r for r in read_jsonl(out/"adaptive_budget_audit.jsonl") if r["strategy"]=="C-H2-adaptive"}
    cases=[]
    for sid,caption in focus_cases.items():
        case_record={"scenario_id":sid,"name":caption,"metrics":{},"strategies":{},"phase3_sets":oldlabels[sid],
                     "adaptive_budget_audit":audit[sid]}
        for strategy in names:
            t=alias if strategy=="C-H2" else strategy
            trace=raw.get((t,sid))
            cohort=labels[strategy,sid]
            case_record["metrics"][strategy]=lookup[strategy,sid]
            case_record["strategies"][strategy]={"trace":trace,"transfers":moves[t,sid],
                "waited":cohort["trigger_diagnostics"],"rescues":cohort["actual_rescued"],
                "joint_rescues":cohort["joint_direct_rescue"],
                "gained_vs_basic":cohort["gained_vs_basic"],"lost_vs_basic":cohort["lost_vs_basic"]}
        cases.append(case_record)
    write_json(out/"representative_cases.json",cases)

    safe=[name for name in names if not any(overview[name][k] for k in ("integrity_violations","newly_unserved",
             "newly_late","newly_overtime_vehicles","worsened_inherited_overtime_vehicles"))]
    axes_def={"rescue_vs_distance":("actual_rescued","extra_distance"),
              "rescue_vs_decision_p95":("actual_rescued","decision_p95_seconds"),
              "tardiness_vs_cost_per_rescue":("tardiness_reduction","distance_cost_per_rescued")}
    fronts={}
    for name,(benefit,cost) in axes_def.items():
        pts=[{"strategy":v,"benefit":overview[v][benefit],"cost":overview[v][cost]} for v in safe if overview[v][cost] is not None]
        fronts[name]={"axes":{"benefit":benefit,"cost":cost},"points":pts,"nondominated":pareto(pts)}
    write_json(out/"pareto.json",fronts)
    return overview,groups,fronts


def charts(out,overview,groups,fronts):
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import pyplot as plt
    import matplotlib.ticker as mticker
    target=out/"figures"
    target.mkdir()
    names=("Delayed Baseline","Basic C","C-S3","C-H1","C-H2","C-E","C-H3")
    colors=("#879096","#365c7b","#a85a47","#888654","#18907a","#77699f","#c48536")
    def save(fig,name):
        fig.savefig(target/name,dpi=145)
        plt.close(fig)
    def tidy(ax):
        ax.spines[["top","right"]].set_visible(False)
        ax.grid(axis="y",alpha=.20)
        ax.set_axisbelow(True)

    fig,axes=plt.subplots(1,2,figsize=(12,4.8),layout="constrained")
    for ax,k,label in zip(axes,("actual_rescued","basic_tardiness"),("Actual orders rescued","Customer tardiness (time units)"),strict=True):
        vals=[overview[v][k] for v in names]
        bars=ax.bar(names,vals,color=colors)
        ax.bar_label(bars,labels=[f"{v:,.0f}" for v in vals],fontsize=8,padding=3)
        ax.set(title=label,ylim=(0,max(vals)*1.17))
        ax.tick_params(axis="x",rotation=24)
        tidy(ax)
    fig.suptitle("Phase 4 ablation on the same 126 development cases")
    save(fig,"01_service_ablation.png")

    data=read(out/"search_profile.json")
    modes=("C-H1","C-H1-exact","C-H2-adaptive","C-H3")
    fig,axes=plt.subplots(1,2,figsize=(12,5),layout="constrained")
    for field,label,color in (("joint_charged","Charged","#48627c"),
                              ("full_route_assessments","Full route evaluations","#1b8978")):
        i=int(field.startswith("full"))
        rect=axes[0].bar([j+(i-.5)*.38 for j in range(len(modes))],[data["counters"][v].get(field,0) for v in modes],
                         .35,label=label,color=color)
        axes[0].bar_label(rect,fmt="%.0f",fontsize=7,padding=2)
    axes[0].set(title="Joint search workload",xticks=range(len(modes)),xticklabels=modes,yscale="symlog",ylim=(0,2e6))
    axes[0].legend(frameon=False,loc="lower left")
    for metric,marker in (("p50","o"),("p95","s"),("p99","^")):
        axes[1].plot(names[1:],[overview[v][f"decision_{metric}_seconds"]*1000 for v in names[1:]],marker+"-",label=metric.upper())
    axes[1].set(title="Decision latency",ylabel="Milliseconds per decision",yscale="log")
    axes[1].legend(frameon=False)
    for ax in axes:
        ax.tick_params(axis="x",rotation=25)
        tidy(ax)
    save(fig,"02_search_workload.png")

    fig,axes=plt.subplots(1,3,figsize=(14,4.6),layout="constrained")
    titles=(("Extra geometry","Solomon distance units","Actual rescues"),
            ("Tail decision time","Decision P95 (ms)","Actual rescues"),
            ("Cost effectiveness","Distance per rescue","Tardiness avoided (time units)"))
    for ax,(name,graph),(title,x,y) in zip(axes,fronts.items(),titles,strict=True):
        factor=1000 if "p95" in name else 1
        shared=defaultdict(list)
        for pt in graph["points"]:
            shared[(pt["cost"],pt["benefit"])].append(pt["strategy"])
        for i,((cost,benefit),strategies) in enumerate(shared.items()):
            ax.scatter(cost*factor,benefit,s=40,zorder=3)
            if "Delayed Baseline" in strategies:
                name_="Baseline"
            else:
                name_="/".join(strategies)
            ax.annotate(name_,(cost*factor,benefit),xytext=(4,7+5*(i%3)),textcoords="offset points",fontsize=7)
        frontier=sorted(set((p["cost"]*factor,p["benefit"]) for p in graph["nondominated"]))
        ax.plot([x for x,y in frontier],[y for x,y in frontier],"--",color="#888",linewidth=.8)
        ax.margins(.22)
        ax.set(title=title,xlabel=x,ylabel=y)
        tidy(ax)
    fig.suptitle("Observed Pareto trade-offs on development data")
    save(fig,"03_pareto_tradeoffs.png")

    data=read(out/"bootstrap.json")["results"]
    pairs=[r for r in data if r["from"]=="Basic C"]
    fig,axes=plt.subplots(1,3,figsize=(13,4.7),layout="constrained",sharey=True)
    fields=("net_on_time","tardiness_reduction","distance_change")
    labels=("Net on-time orders","Tardiness avoided","Extra distance")
    for ax,key,label in zip(axes,fields,labels,strict=True):
        for i,row in enumerate(pairs):
            r=row["estimates"][key]
            ax.errorbar(r["point"],i,xerr=[[r["point"]-r["lower_95"]],[r["upper_95"]-r["point"]]],
                        fmt="o",capsize=3,color="#248273")
        ax.axvline(0,color="#999",linewidth=.8,linestyle="--")
        ax.set(yticks=range(len(pairs)),yticklabels=[r["to"] for r in pairs],xlabel=label)
        ax.xaxis.set_major_locator(mticker.MaxNLocator(5))
        tidy(ax)
    fig.suptitle("95% exploratory paired bootstrap intervals vs Basic C · resample instances")
    save(fig,"04_bootstrap.png")

    selected=[r for r in groups if r["strategy"]=="C-H2" and r["duration"] and r["instance_family"]!="all"]
    lookup={(r["instance_family"],r["duration"]):r["net_rescues_vs_basic"] for r in selected}
    families=("C1","C2","R1","R2","RC1","RC2")
    levels=(30,60,120)
    grid=[[lookup[f,d] for d in levels] for f in families]
    b=max(abs(x) for row in grid for x in row) or 1
    fig,ax=plt.subplots(figsize=(7.5,4.7),layout="constrained")
    heat=ax.imshow(grid,cmap="BrBG",vmin=-b,vmax=b,aspect="auto")
    for i,row in enumerate(grid):
        for j,n in enumerate(row):
            ax.text(j,i,f"{n:+d}",ha="center",va="center",color="white" if abs(n)>.65*b else "black")
    ax.set(xticks=range(3),xticklabels=levels,yticks=range(6),yticklabels=families,
           title="C-H2 net rescued orders vs Basic C",xlabel="Block duration (Solomon time units)")
    fig.colorbar(heat,ax=ax,label="Additional orders rescued")
    save(fig,"05_family_level.png")


def main():
    parser=ArgumentParser()
    parser.add_argument("--results",required=True,type=Path)
    args=parser.parse_args()
    overview,groups,fronts=extract(args.results)
    charts(args.results,overview,groups,fronts)
    write_json(args.results/"analysis_provenance.json",{"script_sha256":sha(Path(__file__)),
               "primary_summary_sha256":sha(args.results/"summary.json")})
    print("Phase 4 focus cohorts, cases and five figures written")


if __name__=="__main__":
    main()
