"""Paired held-out analysis, separate arms and instance-cluster bootstrap."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from pathlib import Path
from random import Random
from statistics import mean, median, quantiles
import csv
import gzip
import json

from frozen import BASE,POLICIES,read,sha
from replay import TIME_TOLERANCE
from run import write_json,write_csv

STRATEGIES=(BASE,*POLICIES)
FAMILIES=("C1","C2","R1","R2","RC1","RC2")
LEVELS=(30,60,120)
PAIRS=((BASE,"Basic C"),("Basic C","C-H2"),(BASE,"C-H2"))
TEXT_FIELDS={"instance","scenario_id","experiment","strategy","affected_vehicle_id","instance_family",
             "physical_event_sha256","on_time_outcome","tardiness_outcome","depot_outcome"}


def records(path):
    with Path(path).open(encoding="utf-8",newline="") as f:
        for row in csv.DictReader(f):
            yield {k:v if k in TEXT_FIELDS else None if v=="" else float(v) if "." in v or "e" in v.lower() else int(v)
                   for k,v in row.items()}


def optional_ratio(a,b):
    return a/b if b else None


def clock_summary(samples):
    if not samples:
        return dict(decision_count=0,decision_p50=None,decision_p95=None,decision_p99=None,decision_max=None)
    q=quantiles(samples,n=100,method="inclusive") if len(samples)>1 else [samples[0]]*99
    return dict(decision_count=len(samples),decision_p50=median(samples),decision_p95=q[94],
                decision_p99=q[98],decision_max=max(samples))


def aggregate(rows,runtimes):
    sums=("orders","baseline_on_time","basic_on_time","baseline_late","basic_late","baseline_unserved","basic_unserved",
          "actual_rescued","direct_simple_rescue","direct_joint_rescue","indirect_rescue","baseline_failure_count",
          "risk_cohort_size","risk_cohort_failures","risk_cohort_rescued","newly_late","newly_unserved",
          "net_on_time_gain","baseline_tardiness","basic_tardiness","tardiness_reduction",
          "baseline_depot_overtime_vehicles","basic_depot_overtime_vehicles","baseline_depot_overtime","basic_depot_overtime",
          "depot_overtime_change","newly_overtime_vehicles","worsened_inherited_overtime_vehicles","baseline_distance",
          "basic_distance","extra_distance","reassignments","hard_constraint_violations","joint_charged",
          "full_route_assessments","exact_rejected","prefix_hits","prefix_misses","receiver_caps_exhausted",
          "joint_search_calls","joint_feasible","simple_positions","simple_feasible_positions",
          "gained_vs_basic","lost_vs_basic","shared_vs_basic")
    grouped=defaultdict(list)
    for r in rows:
        group,strategy=r["experiment"],r["strategy"]
        for field,value in (("overall","all"),("duration",str(r["duration"])),("family",r["instance_family"]),
                            ("seed",str(r["seed"])),("duration_family",f"{r['duration']}|{r['instance_family']}")):
            grouped[group,strategy,field,value].append(r)
    result=[]
    for (group,name,field,value),members in grouped.items():
        pooled={k:sum(r[k] for r in members) for k in sums}
        observed={key:[r[key] for r in members if r[key] is not None] for key in ("overall_rescue_rate","risk_cohort_rescue_rate")}
        outcomes={f"{kind}_{status}":sum(r[kind+"_outcome"]==status for r in members)
                  for kind in ("on_time","tardiness","depot") for status in ("improved","tied","worsened")}
        clocks=[x for r in members for x in runtimes[f"{name}|{r['physical_event_sha256']}"]]
        result.append(dict(experiment=group,strategy=name,stratum=field,value=value,design_rows=len(members),
                     unique_events=len({r["physical_event_sha256"] for r in members}),**pooled,**outcomes,
                     on_time_rate=optional_ratio(pooled["basic_on_time"],pooled["orders"]),
                     overall_micro=optional_ratio(pooled["actual_rescued"],pooled["baseline_failure_count"]),
                     overall_macro=mean(observed["overall_rescue_rate"]) if observed["overall_rescue_rate"] else None,
                     risk_micro=optional_ratio(pooled["risk_cohort_rescued"],pooled["risk_cohort_failures"]),
                     risk_macro=mean(observed["risk_cohort_rescue_rate"]) if observed["risk_cohort_rescue_rate"] else None,
                     max_tardiness=max(r["max_tardiness"] for r in members),
                     cost_per_rescue=optional_ratio(pooled["extra_distance"],pooled["actual_rescued"]),
                     prefix_hit_rate=optional_ratio(pooled["prefix_hits"],pooled["prefix_hits"]+pooled["prefix_misses"]),
                     **clock_summary(clocks)))
    return result


def order(delta):
    return "improved" if delta>TIME_TOLERANCE else "worsened" if delta<-TIME_TOLERANCE else "tied"


def pair_rows(rows):
    lookup={(r["strategy"],r["scenario_id"]):r for r in rows}
    result=[]
    for (name,sid),origin in lookup.items():
        for first,second in PAIRS:
            if first!=name:
                continue
            end=lookup[second,sid]
            on=end["basic_on_time"]-origin["basic_on_time"]
            tard=origin["basic_tardiness"]-end["basic_tardiness"]
            depot=origin["basic_depot_overtime"]-end["basic_depot_overtime"]
            dist=end["basic_distance"]-origin["basic_distance"]
            resc=end["actual_rescued"]-origin["actual_rescued"]
            result.append({k:end[k] for k in ("experiment","scenario_id","physical_event_sha256","instance","instance_family","seed","duration")}|
                {"from":first,"to":second,"net_on_time":on,"rescue_count_delta":resc,
                 "baseline_failure_count":end["baseline_failure_count"],"tardiness_saved":tard,
                 "depot_overtime_saved":depot,"distance_change":dist,
                 "on_time_outcome":order(on),"tardiness_outcome":order(tard),"depot_outcome":order(depot),
                 "marginal_distance_per_net_rescue":dist/resc if resc>0 else None})
    return result


def percentile(values,fraction):
    values=sorted(values)
    at=(len(values)-1)*fraction
    i=int(at)
    return values[i]+(values[min(i+1,len(values)-1)]-values[i])*(at-i)


def bootstrap(rows):
    groups=defaultdict(lambda:defaultdict(lambda:defaultdict(lambda:[0.0]*6)))
    keys=("net_on_time","rescue_count_delta","baseline_failure_count","tardiness_saved","depot_overtime_saved","distance_change")
    for row in rows:
        unit=groups[row["experiment"],row["from"],row["to"]][row["instance_family"]][row["instance"]]
        for i,k in enumerate(keys):
            unit[i]+=row[k]
    as_stat=("net_on_time","rescue_rate_delta","tardiness_saved","depot_overtime_saved","distance_change")
    def values(items):
        masses=[sum(v[i] for v in items) for i in range(6)]
        return [masses[0],optional_ratio(masses[1],masses[2]),*masses[3:]]
    totals=[]
    for (arm,a,b),families in groups.items():
        if tuple(sorted(families))!=FAMILIES or sum(len(v) for v in families.values())!=14:
            raise ValueError("Bootstrap must be six-family, 14-instance clustered")
        populations=[list(families[f].values()) for f in FAMILIES]
        anchor=values([v for cohort in populations for v in cohort])
        rng=Random(4204)
        result=[[] for _ in as_stat]
        for _ in range(2000):
            sampled=[rng.choice(cohort) for cohort in populations for _ in cohort]
            for i,num in enumerate(values(sampled)):
                if num is not None:
                    result[i].append(num)
        totals.append({"experiment":arm,"from":a,"to":b,"instances":14,
                       "metrics":{k:{"estimate":anchor[i],"lower_95":percentile(result[i],.025) if result[i] else None,
                                    "upper_95":percentile(result[i],.975) if result[i] else None,"draws":len(result[i])}
                                  for i,k in enumerate(as_stat)}})
    return dict(method="six-family stratified paired whole-instance percentile bootstrap; arms separate",
                iterations=2000,seed=4204,comparisons=totals)


def pair_summary(pairs):
    result=[]
    groups=defaultdict(list)
    for p in pairs:
        groups[p["experiment"],p["from"],p["to"]].append(p)
    for (arm,a,b),selected in groups.items():
        totals={k:sum(r[k] for r in selected) for k in ("net_on_time","rescue_count_delta","tardiness_saved",
                    "depot_overtime_saved","distance_change","baseline_failure_count")}
        result.append({"experiment":arm,"from":a,"to":b,"records":len(selected),**totals,
                       "marginal_distance_per_net_rescue":(totals["distance_change"]/totals["rescue_count_delta"]
                                                      if totals["rescue_count_delta"]>0 else None),
                       "outcomes":{k:dict(Counter(r[k+"_outcome"] for r in selected))
                                    for k in ("on_time","tardiness","depot")}})
    return result


def controlled(rows):
    grouped=defaultdict(dict)
    for r in rows:
        if r["experiment"]=="B":
            grouped[r["instance"],r["seed"],r["strategy"]][r["duration"]]=r
    results=[]
    for (instance,seed,name),trio in sorted(grouped.items()):
        if set(trio)!=set(LEVELS) or len({(r["affected_vehicle_id"],r["station_id"],r["occurred_at"]) for r in trio.values()})!=1:
            raise ValueError("Controlled triplet violates frozen anchor")
        results.append({"instance":instance,"seed":seed,"strategy":name,
                        "late_orders":[trio[d]["basic_late"] for d in LEVELS],
                        "rescues":[trio[d]["actual_rescued"] for d in LEVELS],
                        "tardiness":[trio[d]["basic_tardiness"] for d in LEVELS],
                        "simple_feasible_slots":[trio[d]["simple_feasible_positions"] for d in LEVELS],
                        "joint_feasible_slots":[trio[d]["joint_feasible"] for d in LEVELS],
                        "budget_exhaustions":[trio[d]["receiver_caps_exhausted"] for d in LEVELS]})
    monotone={}
    for v in STRATEGIES:
        seq=[r for r in results if r["strategy"]==v]
        monotone[v]={k:sum(row[k]==sorted(row[k]) for row in seq) for k in ("late_orders","rescues","tardiness")}
        monotone[v]["total_triplets"]=len(seq)
    return {"levels":list(LEVELS),"nondecreasing_triplets":monotone,"rows":results}


def json_lines(path):
    opener=gzip.open if Path(path).suffix==".gz" else open
    with opener(path,"rt",encoding="utf-8") as f:
        yield from (json.loads(line) for line in f)


def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("--results",type=Path,required=True)
    args=parser.parse_args()
    out=args.results
    rows=[row for arm in ("A","B") for row in records(out/f"{arm}_paired_metrics.csv")]
    if (len(rows),len({(r["scenario_id"],r["strategy"]) for r in rows}))!=(1008,1008):
        raise ValueError("Comparison must retain every design record")
    runtimes=read(out/"decision_runtime_seconds.json")
    groups=aggregate(rows,runtimes)
    pair=pair_rows(rows)
    write_csv(out/"summary.csv",groups)
    write_json(out/"summary.json",groups)
    write_csv(out/"pairwise_contrasts.csv",pair)
    write_json(out/"pairwise_summary.json",pair_summary(pair))
    write_json(out/"bootstrap.json",bootstrap(pair))
    write_json(out/"controlled_triplets.json",controlled(rows))
    maxima={}
    for arm in ("A","B"):
        for name in POLICIES:
            m=max((r for r in rows if r["experiment"]==arm and r["strategy"]==name),
                  key=lambda r:r["decision_max_seconds"])
            ts=runtimes[f"{name}|{m['physical_event_sha256']}"]
            maxima[arm,name]={"scenario_id":m["scenario_id"],"instance":m["instance"],"seed":m["seed"],
                         "duration":m["duration"],"elapsed_seconds":max(ts),"decision_index_zero_based":ts.index(max(ts))}
    write_json(out/"worst_decisions.json",{f"{a}|{n}":p for (a,n),p in maxima.items()})
    print("Design summaries, controlled triplets and separate held-out bootstrap saved")


if __name__=="__main__":
    main()
