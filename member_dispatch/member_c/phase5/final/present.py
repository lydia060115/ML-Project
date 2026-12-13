"""Export representative real traces and create nine held-out figures."""
from argparse import ArgumentParser
from collections import defaultdict
from pathlib import Path
from statistics import mean

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from analyse_evaluation import FAMILIES, LEVELS, STRATEGIES, records
from dispatch_interface import export_case
from frozen import BASE, POLICIES, phase5_inputs, read, sha, upstream_default
from run import write_json
from replay import TIME_TOLERANCE

COLORS = {BASE:"#64748b","Basic C":"#00796b","C-H2":"#b34220"}
MARKERS = {BASE:"s","Basic C":"o","C-H2":"D"}


def pick_cases(out, data):
    pairs = defaultdict(dict)
    for row in records(out/"physical_metrics.csv"):
        pairs[row["physical_event_sha256"]][row["strategy"]] = row
    rank = {
        "simple_success": ("Basic C", lambda b,h: b["direct_simple_rescue"]>0,
                           lambda b,h: (-b["direct_simple_rescue"], b["extra_distance"])),
        "joint_success": ("C-H2", lambda b,h: h["direct_joint_rescue"]>0,
                          lambda b,h: (-h["gained_vs_basic"], -h["direct_joint_rescue"], h["extra_distance"])),
        "no_feasible": ("C-H2", lambda b,h: (not h["reassignments"] and h["baseline_failure_count"] and
                        h["simple_feasible_positions"]==0 and h["joint_feasible"]==0 and h["joint_search_calls"]>0),
                        lambda b,h: (-h["baseline_failure_count"], -h["joint_charged"])),
        "high_cost_or_worse": ("C-H2", lambda b,h: (h["basic_depot_overtime"] > b["basic_depot_overtime"]+TIME_TOLERANCE or
                                h["basic_tardiness"] > b["basic_tardiness"]+TIME_TOLERANCE or h["lost_vs_basic"]>0 or
                                h["extra_distance"]-b["extra_distance"]>TIME_TOLERANCE),
                                lambda b,h: (-h["lost_vs_basic"], -(h["basic_tardiness"]-b["basic_tardiness"]),
                                             -(h["basic_depot_overtime"]-b["basic_depot_overtime"]),
                                             -(h["extra_distance"]-b["extra_distance"]))),
    }
    directory = out/"web_cases"
    directory.mkdir(exist_ok=False)
    index, absent, payloads = [], [], {}
    used = set()
    for label,(strategy,include,priority) in rank.items():
        choices = []
        for physical, sub in pairs.items():
            b,h = (sub[s] for s in POLICIES)
            if physical not in used and include(b,h):
                choices.append((priority(b,h), physical))
        if not choices:
            absent.append(label)
            continue
        _, physical = min(choices)
        used.add(physical)
        row = data["index"][physical]
        case = data["bundle"].case(row["instance"])
        result = export_case(case, row["event"], strategy, verify_online=True)
        if result["strategy_fingerprint"]!=read(out/"fingerprints.json")[f"{strategy}|{physical}"]:
            raise ValueError("Illustration disagrees with official fingerprint")
        result["physical_event_sha256"] = physical
        result["case_label"] = label
        filename = f"web_cases/{label}.json"
        write_json(out/filename,result)
        blob = pairs[physical]
        index.append({"label":label,"strategy":strategy,"physical_event_sha256":physical,
                      "instance":row["instance"],"file":filename,"sha256":sha(out/filename),
                      "baseline_late":blob[BASE]["basic_late"],
                      "basic":blob["Basic C"],"c_h2":blob["C-H2"],
                      "transfer_actions":[{k:m[k] for k in ("order_id","source_id","receiver_id","decided_at",
                                         "phase","operation","i","j") if k in m} for m in result["transfers"]]})
        payloads[label] = result
    if "joint_success" in payloads:
        joint=payloads["joint_success"]
        event=joint["frozen_event"]
        keys=("affected_vehicle_id","station_id")
        notices=[{**{k:event[k] for k in keys},"event_type":kind,"observed_at":event[at]}
                 for kind,at in (("block_started","occurred_at"),("block_released","released_at"))]
        write_json(directory/"block_notices.json",notices)
        write_json(directory/"public_proposal_request.json",{
            "observation":joint["observations"][0]["observable"],"strategy":"C-H2","cursor":None})
    write_json(out/"representative_cases_index.json",index)
    write_json(out/"unavailable_case_types.json",absent)
    return payloads


def figures(out, payloads):
    groups=read(out/"summary.json")
    values={(r["experiment"],r["strategy"],r["stratum"],r["value"]):r for r in groups}
    overall=lambda a,s:values[a,s,"overall","all"]
    triplets=read(out/"controlled_triplets.json")["rows"]
    pairs=list(records_for_plots(out))
    directory=out/"figures"
    directory.mkdir(exist_ok=False)
    plt.rcParams.update({"font.size":10,"axes.spines.top":False,"axes.spines.right":False,
                         "axes.grid":True,"grid.alpha":.20,"figure.dpi":140})
    def save(fig,name):
        fig.savefig(directory/f"{name}.png",dpi=175,bbox_inches="tight",facecolor="white")
        plt.close(fig)

    fig,ax=plt.subplots(figsize=(7.5,4),layout="constrained")
    for i,s in enumerate(POLICIES):
        dev=(118,127)[i]/396
        spots=[j+.26*i for j in range(3)]
        nums=[dev,overall("A",s)["overall_micro"],overall("B",s)["overall_micro"]]
        bars=ax.bar(spots,[100*x for x in nums],.24,label=s,color=COLORS[s])
        ax.bar_label(bars,fmt="%.1f%%",padding=3)
    ax.set(xticks=[.13,1.13,2.13],xticklabels=["Development","Held-out A","Held-out B"],
           ylabel="Actual rescue rate (%)",ylim=(0,55),title="Rescues per delayed-baseline failure")
    ax.legend()
    save(fig,"01_rescue_dev_heldout")

    fig,axes=plt.subplots(1,2,figsize=(10,4),layout="constrained")
    for a,axis in zip(("A","B"),axes,strict=True):
        right=axis.twinx()
        axis.bar(range(3),[100*overall(a,s)["on_time_rate"] for s in STRATEGIES],color=list(COLORS.values()))
        right.plot(range(3),[overall(a,s)["basic_tardiness"] for s in STRATEGIES],"o-",color="#25223c")
        axis.set_ylim(96,100); right.set_ylim(0,20000)
        axis.set_xticks(range(3),["Delayed","Basic C","C-H2"])
        axis.set(title=f"Held-out {a}",ylabel="On-time service (%)")
        right.set_ylabel("Total tardiness (time units)"); right.grid(False)
    save(fig,"02_service_and_tardiness")

    fig,axes=plt.subplots(1,2,figsize=(10,4.8),sharey=True,layout="constrained")
    for a,axis in zip(("A","B"),axes,strict=True):
        table=[[values[a,"C-H2","duration_family",f"{d:.1f}|{f}"]["basic_on_time"]-
                values[a,"Basic C","duration_family",f"{d:.1f}|{f}"]["basic_on_time"] for d in LEVELS] for f in FAMILIES]
        img=axis.imshow(table,cmap="YlGnBu",vmin=0,vmax=max(8,max(map(max,table))))
        for y,row in enumerate(table):
            for x,n in enumerate(row):
                axis.text(x,y,str(n),ha="center",va="center",color="white" if n>=7 else "#152632")
        axis.grid(False)
        axis.set(xticks=range(3),xticklabels=LEVELS,yticks=range(6),yticklabels=FAMILIES,
                 title=f"Experiment {a}",xlabel="Simulated block duration")
    fig.suptitle("Extra on-time orders with C-H2 vs Basic C")
    fig.colorbar(img,ax=axes,label="Net orders",shrink=.75)
    save(fig,"03_family_by_duration")

    fig,axes=plt.subplots(1,2,figsize=(9,3.9),sharey=True,layout="constrained")
    for a,axis in zip(("A","B"),axes,strict=True):
        for s in POLICIES:
            axis.plot(range(2,6),[100*values[a,s,"seed",str(seed)]["overall_micro"] for seed in range(2,6)],
                      marker=MARKERS[s],color=COLORS[s],label=s)
        axis.set(title=f"Held-out {a}",xlabel="Frozen seed",xticks=range(2,6),ylabel="Rescue rate (%)",ylim=(0,65))
    axes[0].legend()
    save(fig,"04_seed_dependence")

    fig,axes=plt.subplots(1,3,figsize=(12,4),layout="constrained")
    for s in STRATEGIES:
        selected=[r for r in triplets if r["strategy"]==s]
        for axis,k,title in zip(axes,("late_orders","rescues","tardiness"),
                                ("Late orders","Actual rescues","Cumulative tardiness"),strict=True):
            axis.plot(LEVELS,[mean(r[k][i] for r in selected) for i in range(3)],marker=MARKERS[s],color=COLORS[s],label=s)
            axis.set(title=title,xlabel="Block time units",xticks=LEVELS,ylabel="Mean over 56 anchor triplets")
    axes[0].legend(fontsize=8)
    save(fig,"05_same_anchor_duration")

    fig,axes=plt.subplots(1,2,figsize=(9,3.9),layout="constrained")
    for a,axis in zip(("A","B"),axes,strict=True):
        for s in STRATEGIES:
            r=overall(a,s)
            axis.scatter(r["extra_distance"],r["actual_rescued"],color=COLORS[s],marker=MARKERS[s],label=s,s=58)
        axis.set(title=f"Held-out {a}",xlabel="Signed extra distance",ylabel="Actual rescues")
    axes[0].legend()
    save(fig,"06_rescue_distance_pareto")

    fig,axes=plt.subplots(1,2,figsize=(9,4),sharey=True,layout="constrained")
    for a,axis in zip(("A","B"),axes,strict=True):
        for s in POLICIES:
            r=overall(a,s)
            axis.plot(range(4),[1000*r[f"decision_{k}"] for k in ("p50","p95","p99","max")],
                      label=s,color=COLORS[s],marker=MARKERS[s])
        axis.set(xticks=range(4),xticklabels=["P50","P95","P99","Max"],title=f"Held-out {a}",ylabel="Decision wall time (ms)")
    axes[0].legend()
    save(fig,"07_decision_tail")

    fig,axes=plt.subplots(1,5,figsize=(14,4),sharey=True,layout="constrained")
    for axis,k,title in zip(axes,("net_on_time","rescue_rate_delta","tardiness_saved","depot_overtime_saved","distance_change"),
                           ("Net on-time","Rescue rate (pp)","Tardiness saved","Depot overtime saved","Extra distance"),strict=True):
        for i,(label,interval) in enumerate(pairs):
            r=interval[k]; multiplier=100 if k=="rescue_rate_delta" else 1
            axis.errorbar(multiplier*r["estimate"],i,xerr=[[multiplier*(r["estimate"]-r["lower_95"])],
                       [multiplier*(r["upper_95"]-r["estimate"])]],fmt="o",capsize=3,color="#395284")
        axis.axvline(0,color="#626670",linewidth=1)
        axis.set(title=title,yticks=range(len(pairs)),yticklabels=[label for label,_ in pairs])
    axes[0].invert_yaxis()
    fig.suptitle("Paired bootstrap, 95% percentile intervals")
    save(fig,"08_cluster_bootstrap")

    if not payloads:
        raise ValueError("Route plot needs at least one real case")
    fig,axes=plt.subplots(len(payloads),2,figsize=(8,3.0*len(payloads)),squeeze=False,layout="constrained")
    for (label,payload),row in zip(payloads.items(),axes,strict=True):
        xy=payload["coordinates"]; moves=payload["transfers"]
        donor=payload["frozen_event"]["affected_vehicle_id"]
        highlighted={donor,*[m["receiver_id"] for m in moves]}
        for axis,kind in zip(row,("baseline","actual"),strict=True):
            for v in payload[kind]["vehicles"]:
                color=COLORS["C-H2"] if v["vehicle_id"]==donor else COLORS["Basic C"] if v["vehicle_id"] in highlighted else "#a5aab0"
                track=[xy[k] for k in v["actual_route"]]
                axis.plot(*zip(*track),color=color,linewidth=1,alpha=.9 if v["vehicle_id"] in highlighted else .25)
            axis.scatter(*xy[0],marker="s",s=24,color="#172a36")
            station=payload["frozen_event"]["station_id"]
            axis.scatter(*xy[station],marker="x",s=38,color="#b34220",zorder=4)
            for m in moves:
                axis.scatter(*xy[m["order_id"]],facecolors="none",edgecolors="#00796b",s=28,zorder=4)
            axis.set(aspect="equal",title=f'{payload["instance"]} {label.replace("_"," ")} / {kind}')
    save(fig,"09_representative_routes")


def records_for_plots(out):
    for c in read(out/"bootstrap.json")["comparisons"]:
        a={"Delayed Baseline":"Delayed","Basic C":"Basic","C-H2":"H2"}
        yield f'{c["experiment"]}: {a[c["from"]]} → {a[c["to"]]}',c["metrics"]


def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("--results",type=Path,required=True)
    parser.add_argument("--upstream",type=Path,default=upstream_default())
    args=parser.parse_args()
    cases=pick_cases(args.results,phase5_inputs(args.upstream))
    figures(args.results,cases)
    print("Representative cases:",", ".join(cases))
    print("Nine figures saved.")


if __name__=="__main__":
    main()
