"""Development-only paired summaries, trigger diagnostics and clustered bootstrap."""
from collections import Counter, defaultdict
from random import Random
from statistics import quantiles

from evaluation import classify, summarize
from replay import TIME_TOLERANCE


def p99(times):
    return quantiles(times,n=100,method="inclusive")[98] if len(times)>1 else times[0] if times else None


def trigger_diagnostic(decisions,moves,baseline_failed,basic_rescued,new_rescued):
    by_order=defaultdict(list)
    locked_at=defaultdict(list)
    for tick in decisions:
        for order in tick.get("initial_locked",[]):
            locked_at[order].append(tick["at"])
        for r in tick["confirmation"]:
            by_order[r["order"]].append({"at":tick["at"],**r})
    moved={m["order_id"] for m in moves}
    waited,feasible,locked,missed,not_rescued=set(),set(),set(),set(),set()
    for order,ticks in by_order.items():
        withheld=[t for t in ticks if t["decision"]=="WAIT_FOR_SECOND_TICK" and not t["locked"]]
        if not withheld:
            continue
        waited.add(order)
        first=min(x["at"] for x in withheld)
        if any(t.get("feasible_simple_when_waiting",0)>0 for t in withheld):
            feasible.add(order)
        if any(at>first for at in locked_at.get(order,[])):
            locked.add(order)
        after=[t for t in ticks if t["at"]>first and "feasible_simple_when_allowed" in t]
        if order in feasible and order not in moved and (order in locked or any(
                t["feasible_simple_when_allowed"]==0 for t in after)):
            missed.add(order)
        if order in baseline_failed and order in basic_rescued and order not in new_rescued:
            not_rescued.add(order)
    return {"waited_ids":sorted(waited),"withheld_despite_simple_slot_ids":sorted(feasible),
            "locked_after_wait_ids":sorted(locked-moved),"missed_simple_slot_ids":sorted(missed),
            "basic_rescues_lost_after_wait_ids":sorted(not_rescued),
            "confirmation_by_order":dict(by_order)}


def aggregate(metrics,clocks,strategies):
    result=[]
    extra=("simple_direct_rescue","local_direct_rescue","direct_rescue","indirect_rescue",
           "gained_vs_basic","lost_vs_basic","shared_vs_basic","net_rescues_vs_basic",
           "baseline_ontime_transfers","joint_charged","full_route_assessments","exact_rejected",
           "heuristic_omissions","joint_feasible","receiver_caps_exhausted","joint_search_calls",
           "joint_calls_feasible","prefix_hits","prefix_misses","waited","withheld_with_slot",
           "locked_after_wait","missed_simple_slot","basic_rescues_lost_after_wait")
    for strategy in strategies:
        rows=[r for r in metrics if r["strategy"]==strategy]
        for g in summarize(rows,clocks[strategy]):
            members=[r for r in rows if (not g["duration"] or g["duration"]==r["duration"])
                     and (g["instance_family"]=="all" or g["instance_family"]==r["instance_family"])]
            t=[v for r in members for v in clocks[strategy][r["scenario_id"]]]
            sums={k:(sum(r[k] for r in members) if all(r[k] is not None for r in members) else None) for k in extra}
            cache_total=(sums["prefix_hits"] or 0)+(sums["prefix_misses"] or 0)
            result.append({"strategy":strategy,**g,**sums,
                           "cache_hit_rate":sums["prefix_hits"]/cache_total if cache_total else None,
                           "joint_search_success_rate":sums["joint_calls_feasible"]/sums["joint_search_calls"] if sums["joint_search_calls"] else None,
                           "decision_p99_seconds":p99(t)})
    return result


def compare_pairs(rows,pairs):
    lookup={(r["scenario_id"],r["strategy"]):r for r in rows}
    result=[]
    for before,after in pairs:
        for (sid,v),ref in lookup.items():
            if v!=before:
                continue
            row=lookup[sid,after]
            delta_on=row["basic_on_time"]-ref["basic_on_time"]
            delta_late=ref["basic_tardiness"]-row["basic_tardiness"]
            depot=ref["basic_depot_overtime"]-row["basic_depot_overtime"]
            result.append({k:row[k] for k in ("scenario_id","instance","instance_family","duration")}|{
                "from":before,"to":after,"net_on_time":delta_on,"on_time_outcome":classify(delta_on),
                "tardiness_reduction":delta_late,"tardiness_outcome":classify(delta_late),
                "depot_overtime_reduction":depot,"depot_outcome":classify(depot),
                "distance_change":row["basic_distance"]-ref["basic_distance"]})
    return result


def summarize_pairs(rows):
    by=defaultdict(list)
    for row in rows:
        by[row["from"],row["to"]].append(row)
    return [{"from":a,"to":b,"cases":len(members),**{k:sum(r[k] for r in members)
               for k in ("net_on_time","tardiness_reduction","depot_overtime_reduction","distance_change")},
             "outcomes":{k:dict(Counter(r[k+"_outcome"] for r in members)) for k in ("on_time","tardiness","depot")}}
            for (a,b),members in by.items()]


def percentile(ordered,p):
    at=(len(ordered)-1)*p
    base=int(at)
    remainder=at-base
    return ordered[base]*(1-remainder)+ordered[min(base+1,len(ordered)-1)]*remainder


def bootstrap(rows,iterations,seed):
    groups=defaultdict(lambda:defaultdict(lambda:defaultdict(lambda:[0.0]*3)))
    fields=("net_on_time","tardiness_reduction","distance_change")
    for row in rows:
        accum=groups[row["from"],row["to"]][row["instance_family"]][row["instance"]]
        for i,k in enumerate(fields):
            accum[i]+=row[k]
    summaries=[]
    for (a,b),families in groups.items():
        rng=Random(seed)
        collection=[list(by_instance.values()) for group,by_instance in sorted(families.items())]
        observed=[sum(values[i] for members in collection for values in members) for i in range(3)]
        samples=[[] for _ in fields]
        for _ in range(iterations):
            draw=[rng.choice(members) for members in collection for _ in members]
            for i in range(3):
                samples[i].append(sum(v[i] for v in draw))
        result={}
        for i,k in enumerate(fields):
            ordered=sorted(samples[i])
            result[k]={"point":observed[i],"lower_95":percentile(ordered,.025),
                       "upper_95":percentile(ordered,.975)}
        summaries.append({"from":a,"to":b,"estimates":result})
    return {"seed":seed,"iterations":iterations,
            "design":"paired bootstrap resampling entire instances within the six families; all three levels stay together",
            "results":summaries}


def select_h2(metrics,clocks):
    def data(name):
        rows=[r for r in metrics if r["strategy"]==name]
        return {"rescued":sum(r["actual_rescued"] for r in rows),
                "distance":sum(r["extra_distance"] for r in rows),
                "tardiness":sum(r["basic_tardiness"] for r in rows),
                "depot_overtime":sum(r["basic_depot_overtime"] for r in rows),
                "safety_violations":sum(sum(r[k] for k in ("integrity_violations","newly_unserved","newly_late",
                   "newly_overtime_vehicles","worsened_inherited_overtime_vehicles")) for r in rows),
                "p95":quantiles([v for r in rows for v in clocks[name][r["scenario_id"]]],
                                n=100,method="inclusive")[94]}
    exact=data("C-H1-exact")
    adaptive=data("C-H2-adaptive")
    checks={"no_rescue_loss":adaptive["rescued"]>=exact["rescued"],
            "no_tardiness_deterioration":adaptive["tardiness"]<=exact["tardiness"]+TIME_TOLERANCE,
            "no_extra_distance":adaptive["distance"]<=exact["distance"]+TIME_TOLERANCE,
            "no_depot_deterioration":adaptive["depot_overtime"]<=exact["depot_overtime"]+TIME_TOLERANCE,
            "no_safety_violations":adaptive["safety_violations"]==0,"lower_p95":adaptive["p95"]<exact["p95"]}
    return {"chosen":"adaptive" if all(checks.values()) else "exact",
            "checks":checks,"exact":exact,"adaptive":adaptive}
