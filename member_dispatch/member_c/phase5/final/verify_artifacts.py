"""Audit the persisted trajectories, per-order labels and paired tables without a policy run."""
from argparse import ArgumentParser
from collections import defaultdict
from math import isclose
from pathlib import Path
from time import perf_counter

from analyse_evaluation import json_lines, records, STRATEGIES
from audit import rescore
from enhanced import cheapest, pool
from evaluation import compare
from frozen import BASE, PHASE5, POLICIES, phase5_inputs, read, sha, upstream_default
from replay import Block, Leg, Replay, Stop, TIME_TOLERANCE, VehicleTrace
from run import write_json
from search import scan
from verify_phase5a import verify_protection


def verify_phase5a_index(*, require_local=False):
    historical=read(PHASE5/"output_sha256.json")
    matched=0
    for rel,item in historical["files"].items():
        p=PHASE5/rel
        if rel=="protected_before.json" and not p.exists() and not require_local:
            continue
        if sha(p)!=item["sha256"] or p.stat().st_size!=item["bytes"]:
            raise ValueError(f"Historical Phase 5A output changed: {rel}")
        matched+=1
    return matched


def persisted_replay(case,row):
    instance=case.instance
    depot=instance["nodes"][0]
    vehicles=tuple(VehicleTrace(v["vehicle_id"],tuple(v["actual_customer_ids"]),
                    tuple(Stop(**s) for s in v["stops"]),tuple(Leg(**leg) for leg in v["legs"]),
                    tuple(Block(**b) for b in v["blocks"]),v["depot_return_at"]) for v in row["vehicles"])
    return Replay(row["instance"],depot["ready"],depot["due"],instance["capacity"],len(vehicles),
                  tuple(instance["nodes"]),vehicles)


def same(a,b):
    return (isclose(a,b,rel_tol=0,abs_tol=TIME_TOLERANCE)
            if isinstance(a,(int,float)) and isinstance(b,(int,float)) else a==b)


def verify_tables(upstream,out):
    data=phase5_inputs(upstream)
    cases={name:data["bundle"].case(name) for name in {r["instance"] for r in data["normal"]}}
    normal,delayed,current={},{},{}
    for filename in ("normal_and_baseline_traces.jsonl.gz","strategy_traces.jsonl.gz"):
        for row in json_lines(out/filename):
            case=cases[row["instance"]]
            stored=row["score"]
            stored["late_order_tardiness"]={int(i):v for i,v in stored["late_order_tardiness"].items()}
            ident=row["physical_event_sha256"]
            if row["strategy"]=="Normal Reference":
                event=None
                table,key=normal,row["instance"]
            elif row["strategy"]==BASE:
                event=data["index"][ident]["event"]
                table,key=delayed,ident
            else:
                event=data["index"][ident]["event"]
                table,key=current,(row["strategy"],ident)
            if ident and event is not None and row["event"]!=event:
                raise ValueError("Persisted event differs from frozen event")
            if key in table:
                raise ValueError("Duplicate persisted trajectory")
            rescore(case,persisted_replay(case,row),stored,event)
            table[key]=stored
    if (len(normal),len(delayed),len(current))!=(14,276,552):
        raise ValueError("Persisted trajectory coverage changed")
    risk={r["physical_event_sha256"]:r for r in json_lines(out/"shared_risk_cohorts.jsonl")}
    labels={(r["strategy"],r["physical_event_sha256"]):r for r in json_lines(out/"order_outcomes.jsonl")}
    transfers=defaultdict(list)
    for action in json_lines(out/"transfers.jsonl"):
        transfers[action["strategy"],action["physical_event_sha256"]].append(action)
    timing=read(out/"decision_runtime_seconds.json")
    metrics={}
    order_slots=0
    for physical,row in data["index"].items():
        scores={BASE:delayed[physical],**{s:current[s,physical] for s in POLICIES}}
        before=scores[BASE]
        for strategy in STRATEGIES:
            history=risk[physical]
            actions=transfers[strategy,physical]
            calc,expected=compare(row,normal[row["instance"]],before,scores[strategy],
                     set(history["eligible_risk_order_ids"]),history["history"],[],actions,timing[f"{strategy}|{physical}"])
            stored=labels[strategy,physical]
            keys=("actual_rescued","directly_rescued","rescued_without_transfer","newly_late","newly_unserved",
                  "newly_overtime_vehicles","worsened_inherited_overtime_vehicles","baseline_late_ids","basic_late_ids")
            if any(expected[k]!=stored[k] for k in keys):
                raise ValueError("Order or vehicle outcome disagrees with the saved legs")
            for kind,name in ((False,"direct_simple_rescue"),(True,"direct_joint_rescue")):
                calc[name]=len(set(expected["actual_rescued"]) & {a["order_id"] for a in actions if bool(a.get("operation"))==kind})
            basic_bad=set(scores["Basic C"]["late_order_tardiness"])|set(scores["Basic C"]["unserved_node_ids"])
            basic_rescued=(set(before["late_order_tardiness"])|set(before["unserved_node_ids"]))-basic_bad
            rescued=set(expected["actual_rescued"])
            for key,orders in (("gained_vs_basic",rescued-basic_rescued),("lost_vs_basic",basic_rescued-rescued),
                               ("shared_vs_basic",rescued&basic_rescued)):
                if sorted(orders)!=stored[key]:
                    raise ValueError("Paired order rescue classification changed")
                calc[key]=len(orders)
            calc.update(indirect_rescue=len(expected["rescued_without_transfer"]),
                        hard_constraint_violations=scores[strategy]["logic_violation_count"],
                        max_tardiness=scores[strategy]["worst_lateness_minutes"])
            metrics[strategy,physical]=calc
            order_slots+=calc["orders"]
    count=0
    for arm,designed in data["groups"].items():
        design={r["scenario_id"]:r for r in designed}
        table=list(records(out/f"{arm}_paired_metrics.csv"))
        if len(table)!=len({(r["scenario_id"],r["strategy"]) for r in table}) or len(table)!=504:
            raise ValueError("Duplicated or missing result table row")
        for stored in table:
            frozen=design[stored["scenario_id"]]
            if any(stored[k]!=frozen[k] for k in ("experiment","seed","duration","physical_event_sha256","instance")):
                raise ValueError("Result table no longer matches frozen design")
            calc=metrics[stored["strategy"],stored["physical_event_sha256"]]
            for k,v in calc.items():
                if k not in ("scenario_id","split") and not same(stored[k],v):
                    raise ValueError(f"Paired field mismatch {stored['scenario_id']}/{stored['strategy']}/{k}")
            count+=1
    payload={"status":"PASS","pure_archive_reconstructed_trajectories":14+276+552,
             "physical_strategy_order_slots_rechecked":order_slots,"paired_design_metric_rows_rechecked":count,
             "paired_fields_checked":"All route-derived and rescue-set indicators, including signed distance and overtime",
             "phase5a_index_files_matched":verify_phase5a_index()}
    return payload


def compare_search_clock(out):
    proofs=list(json_lines(out/"public_pruning_proofs.jsonl"))
    elapsed={"legacy":0.0,"exact":0.0}
    for i,r in enumerate(proofs):
        snapshot=r["snapshot"]
        donor_id,order=snapshot["source"],snapshot["order"]
        public=snapshot["public"]
        public["nodes"]={int(k):v for k,v in public["nodes"].items()}
        donor=pool(public)[donor_id]
        results={}
        modes=("legacy","exact") if i%2==0 else ("exact","legacy")
        for method in modes:
            started=perf_counter()
            results[method]=scan(public,donor,order,method)
            elapsed[method]+=perf_counter()-started
        if results["legacy"][:2]!=results["exact"][:2]:
            raise ValueError("Offline timing check changed candidate outcomes")
        if results["exact"][0] and cheapest(results["exact"][0])!=cheapest(results["legacy"][0]):
            raise ValueError("Deterministic tie-break selection differed")
    clocks=read(out/"decision_runtime_seconds.json")
    return {"snapshots":len(proofs),"positive_candidate_snapshots":sum(r["charged"]>0 for r in proofs),
            "feasible_candidate_snapshots":sum(bool(r["feasible_actions"]) for r in proofs),
            "charged_each_method":sum(r["charged"] for r in proofs),
            "legacy_full_route_assessments":sum(r["charged"] for r in proofs),
            "exact_full_route_assessments":sum(r["assessed"] for r in proofs),
            "exact_screen_rejected":sum(r["charged"]-r["assessed"] for r in proofs),
            "ordered_feasible_candidate_sets_and_deterministic_choice_match":True,
            "same_snapshot_scan_seconds":elapsed,
            "timing_notes":"Separate offline scan of the identical stored public states; method order alternated. Excludes parsing and scoring.",
            "official_design_decision_seconds":{
                f"{arm}|{strategy}":sum(sum(clocks[f"{strategy}|{f['physical_event_sha256']}"])
                  for f in read(PHASE5/"freeze"/f"experiment_{arm}.json"))
                for arm in ("A","B") for strategy in POLICIES}}


def main():
    p=ArgumentParser(description=__doc__)
    p.add_argument("--upstream",type=Path,default=upstream_default())
    p.add_argument("--results",type=Path,required=True)
    p.add_argument("--local-protection",action="store_true",help="Check the original local workspace inventory")
    a=p.parse_args()
    results=a.results
    write_json(results/"persisted_archive_verification.json",verify_tables(a.upstream,results))
    write_json(results/"pruning_measurements.json",compare_search_clock(results))
    if a.local_protection:
        status=verify_protection()
        status["phase5a_index_files_matched"]=verify_phase5a_index(require_local=True)
        write_json(results/"protection_verification.json",status)
    print("Persisted archives, order outcomes, paired rows and public search recheck passed")


if __name__=="__main__":
    main()
