"""Deterministic figures and shareable examples from the completed development run."""
from argparse import ArgumentParser
from collections import defaultdict
from pathlib import Path
from hashlib import sha256

from run_phase2 import P1_RESULTS, read_json, read_jsonl, write_json


def route_payload(raw, vehicle, basic=False):
    row = next(v for v in raw["vehicles"] if v["vehicle_id"]==vehicle)
    stops = row["stops"] if basic else [s for s in raw["stops"] if s["vehicle_id"]==vehicle]
    ids = row["actual_customer_ids"]
    detail = {"route":[0,*ids,0],"legs":row["legs"],"blocks":row["blocks"],
              "distance":sum(l["distance"] for l in row["legs"]),"total_load":stops[-1]["load_after"],
              "return_at":row["depot_return_at"],"return_due":raw["score"]["depot_return_due"],
              "depot_overtime":raw["score"]["depot_overtime_by_vehicle"].get(vehicle,0.0),
              "stops":stops}
    return detail


def cases(out, rows):
    meta = {r["scenario_id"]:r for r in rows}
    successful = max(rows,key=lambda r:(r["actual_rescued"],r["tardiness_reduction"],r["instance"],r["duration"]))
    if successful["actual_rescued"] < 2:
        raise ValueError("No development example rescues multiple orders")
    unsuccessful = max((r for r in rows if not r["reassignments"] and r["baseline_failure_count"]),
                       key=lambda r:(r["baseline_failure_count"],r["baseline_tardiness"],r["instance"]))
    labels = {r["scenario_id"]:r for r in read_jsonl(out/"diagnostics_by_order.jsonl")}
    trade = max((r for r in rows if r["reassignments"] and r["scenario_id"] != successful["scenario_id"]),
                key=lambda r:(r["newly_late"]+r["newly_unserved"],r["newly_overtime_vehicles"],
                              not r["actual_rescued"],
                              len(labels[r["scenario_id"]]["baseline_on_time_transferred"]),
                              r["distance_cost_per_rescued"] or r["extra_distance"],r["instance"]))
    names = {successful["scenario_id"]:"multi_rescue",unsuccessful["scenario_id"]:"no_feasible_transfer",
             trade["scenario_id"]:"cost_tradeoff"}
    baseline = {r["scenario_id"]:r for r in read_jsonl(P1_RESULTS/"delayed_baseline.jsonl") if r["scenario_id"] in names}
    basic = {r["scenario_id"]:r for r in read_jsonl(out/"development_traces.jsonl") if r["scenario_id"] in names}
    decisions = {r["scenario_id"]:r["decisions"] for r in read_jsonl(out/"decisions_and_candidates.jsonl")
                 if r["scenario_id"] in names}
    transfers = defaultdict(list)
    for transfer in read_jsonl(out/"transfers.jsonl"):
        if transfer["scenario_id"] in names:
            transfers[transfer["scenario_id"]].append(transfer)
    capacities = {}
    from inputs import Bundle
    bundle = Bundle()
    for sid in names:
        name = meta[sid]["instance"]
        capacities[name] = bundle.case(name).instance["capacity"]

    examples = []
    for sid,purpose in names.items():
        actual = basic[sid]
        vehicle_ids = {actual["event"]["affected_vehicle_id"]}
        vehicle_ids.update(t["receiver_id"] for t in transfers[sid])
        shown_attempts = []
        for d in decisions[sid]:
            for order in d["orders"]:
                if not order["predicted_risk"] or order["outcome"]=="SUCCESSFUL_TRANSFER":
                    continue
                if len(shown_attempts)>=4 or order["order_id"] in {a["order_id"] for a in shown_attempts}:
                    continue
                example = min(order["candidates"],key=lambda c:c["projected_target_start"],default=None)
                shown_attempts.append({**{k:v for k,v in order.items() if k!="candidates"},"at":d["at"],
                                       "earliest_rejected_or_unselected_insertion":example})
                if purpose=="no_feasible_transfer" and example:
                    vehicle_ids.add(example["receiver_id"])
        details = {vehicle:{"baseline":route_payload(baseline[sid],vehicle),
                            "basic_c":route_payload(actual,vehicle,True)} for vehicle in sorted(vehicle_ids)}
        examples.append({"selection":purpose,"pair":meta[sid],"event":actual["event"],
                         "initial_route_sha256":actual["initial_route_sha256"],"coordinates":actual["coordinates"],
                         "vehicle_capacity":capacities[meta[sid]["instance"]],"vehicles":details,
                         "transfers":transfers[sid],"risk_attempt_examples":shown_attempts,
                         "offline_labels":labels[sid],"decision_timeline":[{"at":d["at"],"notice":d["notice"],
                                                                           "outcome":d["outcome"]} for d in decisions[sid]]})
    return examples


def plot(out, rows, groups, diagnosis, examples):
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import pyplot as plt

    figures=out/"figures"
    figures.mkdir(exist_ok=False)
    levels=(30,60,120)
    overall = {r["duration"]:r for r in groups if r["instance_family"]=="all"}
    navy, green, orange = "#355b7d","#0d7f70","#b55531"
    def clean(ax):
        ax.spines[["top","right"]].set_visible(False)
        ax.grid(axis="y",alpha=.18)
        ax.set_axisbelow(True)
    def grouped(ax, fields, labels, colors, scale=1):
        for i,(field,label,color) in enumerate(zip(fields,labels,colors,strict=True)):
            x=[j+(i-.5)*.35 for j in range(3)]
            values=[overall[level][field]*scale for level in levels]
            bars=ax.bar(x,values,.32,label=label,color=color)
            ax.bar_label(bars,fmt="%.1f",padding=3,fontsize=9)
        ax.set(xticks=range(3),xticklabels=levels,xlabel="Block duration (Solomon time units)")
        ax.legend(frameon=False)
        clean(ax)
    def save(fig, name):
        fig.savefig(figures/name,dpi=155)
        plt.close(fig)

    fig,ax=plt.subplots(figsize=(8,4.4),layout="constrained")
    for key,label,color in (("baseline_on_time_rate","Delayed Baseline",navy),("basic_on_time_rate","Basic C",green)):
        values = [overall[level][key]*100 for level in levels]
        ax.plot(levels,values,"o-",label=label,color=color)
        for level,val in zip(levels,values,strict=True):
            ax.annotate(f"{val:.2f}%",(level,val),xytext=(-9 if color==navy and level==30 else 0,8 if color==green else -15),
                        textcoords="offset points",ha="center",color=color)
    rate_values = [overall[level][key]*100 for level in levels
                   for key in ("baseline_on_time_rate","basic_on_time_rate")]
    ax.set(xticks=levels,xlim=(22,128),ylim=(min(rate_values)-.48,max(rate_values)+.48),
           xlabel="Block duration (Solomon time units)",ylabel="% of all orders",
           title="On-time rate on the frozen development set")
    ax.legend(frameon=False)
    clean(ax)
    save(fig,"01_on_time_comparison.png")

    fig,ax=plt.subplots(figsize=(8,4.4),layout="constrained")
    grouped(ax,["overall_rescue_micro","risk_cohort_rescue_micro"],["All baseline failures","Eligible-risk cohort"],
            [navy,green],100)
    ax.set(title="Actual order rescue rates (micro-average)",ylabel="Rescued %",ylim=(0,max(50,ax.get_ylim()[1]*1.12)))
    save(fig,"02_actual_rescue_rates.png")

    fig,ax=plt.subplots(figsize=(8,4.4),layout="constrained")
    grouped(ax,["baseline_tardiness","basic_tardiness"],["Delayed Baseline","Basic C"],[navy,green])
    ax.set(title="Total customer tardiness before and after reassignment",ylabel="Solomon time units")
    save(fig,"03_tardiness_comparison.png")

    fig,ax=plt.subplots(figsize=(8,4.4),layout="constrained")
    for level,color in zip(levels,(navy,green,orange),strict=True):
        pairs=[r for r in rows if r["duration"]==level]
        ax.scatter([r["actual_rescued"] for r in pairs],[r["extra_distance"] for r in pairs],
                   s=34,alpha=.54,label=str(level),color=color)
    ax.axhline(0,linewidth=.8,color="#5d6269")
    ax.set(title="Total extra distance and actual orders rescued",
           xlabel="Actual orders rescued per scenario",ylabel="Signed distance change (Solomon units)")
    ax.legend(title="Block duration",frameon=False)
    clean(ax)
    save(fig,"04_distance_vs_rescue.png")

    fig, axes=plt.subplots(1,2,figsize=(11,4.6),layout="constrained")
    categories=(("candidate_rejection_flags","Flags across rejected insertion positions"),
                ("distinct_predicted_risk_order_outcomes","Distinct risk orders per scenario"))
    short={"TARGET_ORDER_LATE":"Target late","OTHER_ORDER_TIME_WINDOW_CONFLICT":"Other order window",
           "CAPACITY_INFEASIBLE":"Capacity","DEPOT_DEADLINE_CONFLICT":"Depot deadline",
           "no_feasible_insertion":"No feasible insertion","transferred":"Transferred",
           "no_available_courier":"No vehicle available","locked_only":"Locked only"}
    for ax,(key,title) in zip(axes,categories,strict=True):
        values=sorted(diagnosis[key].items(),key=lambda pair:pair[1])
        bars=ax.barh([short.get(label,label) for label,_ in values],[count for _,count in values],color=navy)
        ax.bar_label(bars,padding=4,fontsize=9)
        ax.set(title=title,xlim=(0,max(count for _,count in values)*1.17))
        ax.spines[["top","right"]].set_visible(False)
    save(fig,"05_rejection_diagnostics.png")

    families=("C1","C2","R1","R2","RC1","RC2")
    table={(r["duration"],r["instance_family"]):100*r["net_on_time_gain"]/r["orders"]
           for r in groups if r["duration"] and r["instance_family"]!="all"}
    grid=[[table[level,family] for level in levels] for family in families]
    bound=max(.05,max(abs(x) for values in grid for x in values))
    fig,ax=plt.subplots(figsize=(8,4.8),layout="constrained")
    tile=ax.imshow(grid,cmap="BrBG",vmin=-bound,vmax=bound,aspect="auto")
    for i, values in enumerate(grid):
        for j,val in enumerate(values):
            ax.text(j,i,f"{val:+.2f}",ha="center",va="center",color="white" if abs(val)>.72*bound else "#20262b")
    ax.set(xticks=range(3),xticklabels=levels,yticks=range(6),yticklabels=families,
           title="Net on-time gain by Solomon family",xlabel="Block duration (Solomon time units)")
    fig.colorbar(tile,ax=ax,label="Percentage points")
    save(fig,"06_family_gain_heatmap.png")

    case=examples[0]
    coords=case["coordinates"]
    fig,axes=plt.subplots(1,2,figsize=(11,5.2),sharex=True,sharey=True,layout="constrained")
    for ax,scenario in zip(axes,("baseline","basic_c"),strict=True):
        for i,(vehicle,record) in enumerate(case["vehicles"].items()):
            path=[coords[str(stop)] for stop in record[scenario]["route"]]
            ax.plot([p[0] for p in path],[p[1] for p in path],"o-",markersize=3,label=vehicle,color=f"C{i%10}",alpha=.84)
        for move in case["transfers"]:
            xx,yy=coords[str(move["order_id"])]
            ax.scatter(xx,yy,marker="o",facecolor="white",edgecolor="#20262b",s=46,zorder=5)
            ax.annotate(str(move["order_id"]),(xx,yy),xytext=(5,4),textcoords="offset points",fontsize=8,zorder=6)
        ax.scatter(*coords["0"],marker="*",color="#20262b",s=98,label="Depot",zorder=7)
        ax.set(title="Delayed Baseline" if scenario=="baseline" else "Basic C",xlabel="Solomon x",aspect="equal")
        ax.legend(frameon=False,fontsize=8)
    axes[0].set_ylabel("Solomon y")
    fig.suptitle(f"{case['pair']['instance']} · {int(case['pair']['duration'])}-unit block · affected routes and transferred orders")
    save(fig,"07_route_comparison.png")


def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("--results",type=Path,required=True)
    args=parser.parse_args()
    out=args.results
    import csv
    with (out/"paired_metrics.csv").open(encoding="utf-8",newline="") as stream:
        raw=list(csv.DictReader(stream))
    rows=[{k:(float(v) if k not in ("scenario_id","instance","instance_family","split")
                       and not k.endswith("_outcome") and v else v or None) for k,v in row.items()} for row in raw]
    examples=cases(out, rows)
    write_json(out/"representative_cases.json",examples)
    plot(out,rows,read_json(out/"summary.json"),read_json(out/"diagnostics_summary.json"),examples)
    write_json(out/"visualization_provenance.json",{"code_sha256":sha256(Path(__file__).read_bytes()).hexdigest(),
               "dependency":"Same frozen replay and development-only outcome artifacts"})
    print("Generated seven visualizations and three representative case histories")


if __name__=="__main__":
    main()
