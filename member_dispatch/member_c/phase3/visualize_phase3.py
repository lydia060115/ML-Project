"""Development-only figures and representative observed outcomes."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from pathlib import Path
import csv
import gzip
from hashlib import sha256
import json

from run_phase3 import ARCHIVE, STRATEGIES, VARIANTS, read
from run_phase2 import P1_RESULTS, read_jsonl
from run import write_csv, write_json


def compressed(path):
    with gzip.open(path,"rt",encoding="utf-8") as stream:
        for line in stream:
            yield json.loads(line)


def describe(case,purpose,alternatives,lookup,transfers,labels,reason):
    return {"purpose":purpose,"scenario_id":case,"status":"observed","reason":reason,
            "metrics":{v:lookup[case,v] for v in alternatives},
            "sets":{v:labels[case,v] for v in alternatives if (case,v) in labels},
            "transfers":{v:transfers[case,v] for v in alternatives}}


def pick_cases(out,lookup,transfers):
    labels={(x["scenario_id"],x["strategy"]):x for x in read_jsonl(out/"rescue_sets_by_scenario.jsonl")}
    ids=sorted({sid for sid,_ in lookup})
    def gain(sid,before,after):
        return int(lookup[sid,after]["basic_on_time"])-int(lookup[sid,before]["basic_on_time"])
    def key(sid,v):
        return (lookup[sid,v]["instance"],float(lookup[sid,v]["duration"]),sid)

    result=[]
    ascending=[sid for sid in ids if gain(sid,"C-Risk","C-S1")>0
               and any(m["risk_rank"] and m["risk_rank"][0]!=m["order_id"] for m in transfers[sid,"C-S1"])]
    if ascending:
        sid=max(ascending,key=lambda sid:(gain(sid,"C-Risk","C-S1"),key(sid,"C-S1")))
        result.append(describe(sid,"scarcity_gain",("Basic C","C-Risk","C-S1"),lookup,transfers,labels,
                               "C-S1 changes the top risk order and increases actual on-time count versus C-Risk"))
    else:
        result.append({"purpose":"scarcity_gain","status":"not_observed",
                       "reason":"No development case with both a scarcity priority switch and higher on-time count"})

        cost_only=[sid for sid in ids if gain(sid,"C-Risk","C-S1")==0
                   and float(lookup[sid,"C-S1"]["extra_distance"]) < float(lookup[sid,"C-Risk"]["extra_distance"])-1e-7
                   and any(m["risk_rank"] and m["risk_rank"][0]!=m["order_id"] for m in transfers[sid,"C-S1"])]
        if cost_only:
            case_id=min(cost_only,key=lambda sid:(float(lookup[sid,"C-S1"]["extra_distance"])
                        -float(lookup[sid,"C-Risk"]["extra_distance"]),key(sid,"C-S1")))
            example=describe(case_id,"scarcity_cost_only",("C-Risk","C-S1"),lookup,transfers,labels,
                             "Scarcity changed the decision order and lowered distance with identical service")
            example["highlight"]=next(m for m in transfers[case_id,"C-S1"]
                                      if m["risk_rank"] and m["risk_rank"][0]!=m["order_id"])
            result.append(example)

    candidates=[(sid,m) for sid in ids for m in transfers[sid,"C-S2"] if m["differs_from_shortest"]]
    if candidates:
        sid,move=max(candidates,key=lambda item:(len(item[1]["slack_only_followups_executed"]),
                     gain(item[0],"C-S1","C-S2"),item[1]["distance_premium"],key(item[0],"C-S2")))
        case=describe(sid,"slack_tradeoff",("C-S1","C-S2"),lookup,transfers,labels,
                      "Observed deviation from the shortest distance action under Slack selection")
        case["highlight"]=move
        result.append(case)
    else:
        result.append({"purpose":"slack_tradeoff","status":"not_observed",
                       "reason":"C-S2 selected the same option as the shortest-distance rule on every executed transfer"})

    candidates=[(sid,m) for sid in ids for m in transfers[sid,"C-S3"] if m.get("operation")]
    if candidates:
        sid,move=max(candidates,key=lambda item:(item[1]["actual_target_rescued"],
                     gain(item[0],"C-S2","C-S3"),key(item[0],"C-S3")))
        case=describe(sid,"local_joint",("Delayed Baseline","C-S2","C-S3"),lookup,transfers,labels,
                      "Simple insertion had no feasible slot at this decision; joint move was committed")
        case["highlight"]=move
        result.append(case)
    else:
        result.append({"purpose":"local_joint","status":"not_observed",
                       "reason":"No joint reordering was executed in the 126 frozen development cases"})

    non_gain=[(sid,v) for sid in ids for v in VARIANTS if gain(sid,"Basic C",v)<=0]
    if non_gain:
        sid,variant=min(non_gain,key=lambda x:(gain(x[0],"Basic C",x[1]),
                        -int(lookup[x[0],x[1]]["lost_vs_basic"]),key(x[0],x[1])))
        result.append(describe(sid,"tie_or_worse",("Basic C",variant),lookup,transfers,labels,
                               "Smallest on-time difference among all tied or worse cases"))
    else:
        result.append({"purpose":"tie_or_worse","status":"not_observed"})

    attached={item["scenario_id"] for item in result if item["status"]=="observed"}
    traces={(item["scenario_id"],item["strategy"]):item for item in compressed(out/"dynamic_traces.jsonl.gz")
            if item["scenario_id"] in attached}
    for variant,path in (("Basic C",ARCHIVE/"development_traces.jsonl"),
                         ("Delayed Baseline",P1_RESULTS/"delayed_baseline.jsonl")):
        traces.update({(row["scenario_id"],variant):row for row in read_jsonl(path) if row["scenario_id"] in attached})
    for case in result:
        if case["status"]!="observed":
            continue
        sid=case["scenario_id"]
        case["trajectories"]={v:traces[sid,v] for v in case["metrics"]}
    return result


def figures(out,overview,groups,mechanisms,cases):
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import pyplot as plt

    target=out/"figures"
    target.mkdir()
    labels=["Delayed\nBaseline","Basic C","C-Risk","C-S1","C-S2","C-S3"]
    colors=["#737982","#48627c","#6a5990","#248273","#426fb2","#b36647"]
    def clean(ax):
        ax.spines[["top","right"]].set_visible(False)
        ax.grid(axis="y",alpha=.20)
        ax.set_axisbelow(True)
    def save(fig,name):
        fig.savefig(target/name,dpi=145)
        plt.close(fig)
    def bars(ax,values,fmt="%.1f"):
        bars_=ax.bar(labels,values,color=colors)
        ax.bar_label(bars_,fmt=fmt,padding=4,fontsize=8)
        ax.set_ylim(0,max(1,max(values)*1.19))
        clean(ax)

    fig,ax=plt.subplots(figsize=(9,4.5),layout="constrained")
    bars(ax,[100*overview[v]["overall_rescue_micro"] for v in STRATEGIES])
    ax.set(title="Actual rescued orders as a share of delayed baseline failures",ylabel="Micro rescue rate (%)")
    save(fig,"01_rescue_rates.png")

    fig,axes=plt.subplots(1,2,figsize=(12,4.6),layout="constrained")
    bars(axes[0],[overview[v]["basic_tardiness"] for v in STRATEGIES],"%.0f")
    bars(axes[1],[overview[v]["basic_depot_overtime"] for v in STRATEGIES],"%.0f")
    axes[0].set(title="Customer tardiness",ylabel="Solomon time units, summed")
    axes[1].set(title="Depot overtime",ylabel="Solomon time units, summed")
    save(fig,"02_time_losses.png")

    fig,ax=plt.subplots(figsize=(9,4.5),layout="constrained")
    costs=[overview[v]["distance_cost_per_rescued"] for v in STRATEGIES]
    plotted=ax.bar(labels,[c or 0 for c in costs],color=colors)
    ax.bar_label(plotted,labels=[f"{c:.2f}" if c is not None else "N/A" for c in costs],padding=4,fontsize=8)
    ax.set_ylim(0,max(c or 0 for c in costs)*1.19)
    clean(ax)
    ax.set(title="Additional distance per actual rescue",ylabel="Solomon distance units")
    save(fig,"03_cost_per_rescue.png")

    fig,ax=plt.subplots(figsize=(9,4.6),layout="constrained")
    for key,marker in (("p50","o"),("p95","s"),("max","^")):
        ax.plot(labels[1:],[1000*overview[v][f"decision_{key}_seconds"] for v in STRATEGIES[1:]],marker+"-",label=key.upper())
    ax.legend(frameon=False)
    ax.set(title="Online decision latency",ylabel="Milliseconds per event tick",yscale="log")
    clean(ax)
    save(fig,"04_runtime.png")

    flags=("OTHER_ORDER_TIME_WINDOW_CONFLICT","TARGET_ORDER_LATE","DEPOT_DEADLINE_CONFLICT","CAPACITY_INFEASIBLE")
    fig,axes=plt.subplots(1,2,figsize=(13,4.8),layout="constrained")
    strategy_names=STRATEGIES[1:]
    records=[mechanisms[v] for v in strategy_names]
    scales=[sum(r.get(f"{k}_examined",0) for k in ("simple","relocate","swap")) for r in records]
    feasible=[sum(r.get(f"{k}_feasible",0) for k in ("simple","relocate","swap")) for r in records]
    marks=axes[0].bar(labels[1:],[100*x/y for x,y in zip(feasible,scales,strict=True)],color=colors[1:])
    axes[0].bar_label(marks,labels=[f"{x:,} / {y:,}" for x,y in zip(feasible,scales,strict=True)],padding=3,fontsize=7)
    axes[0].set(title="Feasible candidates per search workload",ylabel="Feasible candidates (%)")
    axes[0].margins(y=.19)
    for a,flag in enumerate(flags):
        x=[i+(a-1.5)*.19 for i in range(len(records))]
        axes[1].bar(x,[100*r.get("failure_"+flag,0)/s for r,s in zip(records,scales,strict=True)],
                    width=.18,label=("Other order window","Target late","Depot deadline","Capacity")[a])
    axes[1].set(title="Candidate rejection flags (can overlap)",ylabel="% of assessed candidates",
                xticks=range(len(records)),xticklabels=labels[1:])
    axes[1].legend(frameon=False,fontsize=8)
    for ax in axes:
        clean(ax)
    save(fig,"05_candidate_diagnostics.png")

    grid_data={}
    groups_by={(g["strategy"],g["duration"],g["instance_family"]):g for g in groups}
    families=("C1","C2","R1","R2","RC1","RC2")
    levels=(30,60,120)
    for variant in VARIANTS:
        grid_data[variant]=[[100*(groups_by[variant,d,f]["basic_on_time_rate"]
                                  -groups_by["Basic C",d,f]["basic_on_time_rate"]) for d in levels] for f in families]
    bound=max(.15,max(abs(x) for grid in grid_data.values() for row in grid for x in row))
    fig,axes=plt.subplots(1,4,figsize=(13.5,5.1),layout="constrained",sharey=True)
    for ax,variant in zip(axes,VARIANTS,strict=True):
        grid=grid_data[variant]
        tile=ax.imshow(grid,cmap="BrBG",vmin=-bound,vmax=bound,aspect="auto")
        for i,each in enumerate(grid):
            for j,val in enumerate(each):
                ax.text(j,i,f"{val:+.2f}",ha="center",va="center",
                        color="white" if abs(val)>.65*bound else "#232323",fontsize=8)
        ax.set(xticks=range(3),xticklabels=levels,yticks=range(6),yticklabels=families,title=variant,xlabel="Block units")
    fig.colorbar(tile,ax=axes,label="Percentage points vs Basic C")
    fig.suptitle("On-time-rate change by family and block duration")
    save(fig,"06_family_level_gain.png")

    fig,ax=plt.subplots(figsize=(9,5),layout="constrained")
    coords=[(overview[v]["extra_distance"],overview[v]["actual_rescued"],v) for v in STRATEGIES]
    nondominated=[p for p in coords if not any(q[0]<=p[0] and q[1]>=p[1] and (q[0]<p[0] or q[1]>p[1]) for q in coords)]
    frontier=sorted(set((x,y) for x,y,_ in nondominated))
    ax.plot([p[0] for p in frontier],[p[1] for p in frontier],"--",color="#7b848a",linewidth=1,label="Observed frontier")
    for i,(dist,rescues,v) in enumerate(coords):
        ax.scatter(dist,rescues,color=colors[i],s=58,label=v)
    ax.set(title="Rescue versus additional distance on matched development cases",
           xlabel="Additional distance vs Delayed Baseline (Solomon units)",ylabel="Actual orders rescued")
    ax.legend(ncols=2,frameon=False,loc="lower right")
    inset=ax.inset_axes([.065,.55,.46,.37])
    for i,(distance,rescues,_) in enumerate(coords):
        if 2500<distance<2900:
            inset.scatter(distance,rescues,color=colors[i],s=33)
    inset.set(xlim=(2638,2712),ylim=(111.0,120.0),title="Fixed-order policies · detail")
    inset.tick_params(labelsize=8)
    inset.title.set_fontsize(9)
    inset.grid(alpha=.18)
    clean(ax)
    save(fig,"07_pareto.png")

    joint=next(c for c in cases if c["purpose"]=="local_joint")
    if joint["status"]=="observed":
        fig,axes=plt.subplots(1,2,figsize=(11,5),layout="constrained",sharex=True,sharey=True)
        move=joint["highlight"]
        highlight=move["order_id"]
        for ax,v in zip(axes,("C-S2","C-S3"),strict=True):
            data=joint["trajectories"][v]
            coords_local=data["coordinates"]
            for vehicle_id in (move["source_id"],move["receiver_id"]):
                trace=next(t for t in data["vehicles"] if t["vehicle_id"]==vehicle_id)
                path=[coords_local[str(i)] for i in trace["actual_route"]]
                ax.plot([p[0] for p in path],[p[1] for p in path],"o-",markersize=3,label=vehicle_id)
            ax.scatter(*coords_local[str(highlight)],zorder=8,facecolors="white",edgecolors="black",s=60)
            ax.annotate(str(highlight),coords_local[str(highlight)],xytext=(6,5),textcoords="offset points")
            ax.set(title=v,xlabel="Solomon x",aspect="equal")
            ax.legend(frameon=False)
        axes[0].set_ylabel("Solomon y")
        fig.suptitle(f"{joint['trajectories']['C-S3']['instance']} · order {highlight} · recipient {move['operation']}")
    else:
        fig,ax=plt.subplots(figsize=(8,4.4),layout="constrained")
        scans=mechanisms["C-S3"]
        values=[scans.get("local_probes",0),scans.get("local_probe_feasible",0)]
        rect=ax.bar(["Bounded fallback scans","With feasible joint move"],values,color=[colors[1],colors[-1]])
        ax.bar_label(rect,padding=3)
        ax.set(title="Local reordering evidence · no executed joint case",ylabel="Order–decision probes",ylim=(0,max(values)*1.18 or 1))
        clean(ax)
    save(fig,"08_local_reordering.png")



def secondary_tables(out,lookup):
    pairs=defaultdict(list)
    with (out/"pairwise_contrasts.csv").open(encoding="utf-8",newline="") as source:
        for row in csv.DictReader(source):
            pairs[row["from"],row["to"]].append(row)
    write_json(out/"pairwise_summary.json",[{"from":a,"to":b,"cases":len(rows),
        "net_on_time_gain":sum(int(x["on_time_gain"]) for x in rows),
        "total_tardiness_reduction":sum(float(x["tardiness_reduction"]) for x in rows),
        "total_depot_overtime_reduction":sum(float(x["depot_overtime_reduction"]) for x in rows),
        "extra_distance":sum(float(x["extra_distance"]) for x in rows),
        "outcomes":{k:dict(Counter(x[k+"_outcome"] for x in rows)) for k in ("on_time","tardiness","depot")}}
        for (a,b),rows in pairs.items()])
    focus={sid for (sid,v),r in lookup.items() if v=="Basic C" and r["actual_rescued"]=="0"
           and float(r["extra_distance"])>1e-7}
    columns=("scenario_id","instance","duration","strategy","actual_rescued","extra_distance",
             "tardiness_reduction","depot_overtime_change")
    write_csv(out/"phase2_zero_rescue_cost_cases.csv",
              [{k:r[k] for k in columns} for (sid,v),r in lookup.items() if sid in focus])


def main():
    parser=ArgumentParser()
    parser.add_argument("--results",type=Path,required=True)
    args=parser.parse_args()
    out=args.results
    groups=read(out/"summary.json")
    overview={r["strategy"]:r for r in groups if not r["duration"] and r["instance_family"]=="all"}
    with (out/"paired_metrics.csv").open(encoding="utf-8",newline="") as source:
        lookup={(r["scenario_id"],r["strategy"]):r for r in csv.DictReader(source)}
    transfers=defaultdict(list)
    for row in read_jsonl(out/"transfers.jsonl"):
        transfers[row["scenario_id"],row["strategy"]].append(row)
    for row in read_jsonl(ARCHIVE/"transfers.jsonl"):
        transfers[row["scenario_id"],"Basic C"].append(row)
    cases=pick_cases(out,lookup,transfers)
    secondary_tables(out,lookup)
    write_json(out/"representative_cases.json",cases)
    diagnostics=read(out/"mechanisms.json")
    p2=read(ARCHIVE/"diagnostics_summary.json")
    diagnostics["Basic C"]={"simple_examined":p2["candidate_counts"]["evaluated_positions"],
                            "simple_feasible":p2["candidate_counts"]["feasible_positions"],
                            **{"failure_"+k:v for k,v in p2["candidate_rejection_flags"].items()}}
    figures(out,overview,groups,diagnostics,cases)
    write_json(out/"visualization_provenance.json",{"script_sha256":sha256(Path(__file__).read_bytes()).hexdigest(),
              "summary_sha256":sha256((out/"summary.json").read_bytes()).hexdigest()})
    print("Eight figures and observed or absent case records generated")


if __name__=="__main__":
    main()
