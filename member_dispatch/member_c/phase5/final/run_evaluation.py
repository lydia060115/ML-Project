"""Run approved Phase 5B holds from the immutable, offline manifests."""
from argparse import ArgumentParser
from collections import Counter
from pathlib import Path
import json
from time import perf_counter

from frozen import HERE, PHASE5, MEMBER, POLICIES, BASE, APPROVAL, CONFIG, phase5_inputs, read, sha, upstream_default
from audit import audit_moves, check_public, rescore
from counterfactual import sink
from evaluation import cohort, compare
from hybrid import execute
from inputs import digest_json
from online import State, public_state, ticks
from replay import Block, simulate
from review import p99
from run import write_csv, write_json
from run_phase2 import raw_trace, read_jsonl, write_jsonl
from run_phase4 import observe_snapshot, stable
from scoring import score

MODES={name:method for name,method in zip(POLICIES,(None,"exact"),strict=True)}
STATS=("joint_charged","full_route_assessments","exact_rejected","prefix_hits","prefix_misses",
       "receiver_caps_exhausted","joint_search_calls","joint_feasible","simple_positions",
       "simple_feasible_positions")


def packed(archive,row):
    archive.write(json.dumps(row,ensure_ascii=False,separators=(",",":"),allow_nan=False)+"\n")


def actual_bad(metrics):
    return set(map(int,metrics["late_order_tardiness"])) | set(metrics["unserved_node_ids"])


def archive_record(row,strategy,state,metrics,reference,**additional):
    return {**{k:row[k] for k in ("instance","instance_family","physical_event_sha256","initial_route_sha256","instance_sha256","event")},
            "strategy":strategy,**raw_trace(state,metrics,reference),**additional}


def verify_early_baseline(data,out,cases):
    normals, references, base_scores, risks = {}, {}, {}, {}
    with sink(out/"normal_and_baseline_traces.jsonl.gz") as archive:
        for entry in data["normal"]:
            case=cases[entry["instance"]]
            trace=simulate(case.instance,case.routes)
            s=score(trace)
            if not s["integrity_ok"] or not s["time_constraints_met"] or s["served_on_time"]!=100:
                raise ValueError("Frozen Normal Reference fails no-delay validation")
            rescore(case,trace,s,None)
            normals[entry["instance"]]=s
            state=State(trace)
            packed(archive,{**archive_record(entry,"Normal Reference",state,s,state),"scenario_id":entry["scenario_id"]})
        for physical,row in sorted(data["index"].items()):
            case=cases[row["instance"]]
            if (case.route_sha256,case.input_sha256)!=(row["initial_route_sha256"],row["instance_sha256"]):
                raise ValueError("Physical event references a changed route or instance")
            event=row["event"]
            reference=State(simulate(case.instance,case.routes,Block.from_event(event)))
            references[physical]=reference
            s=score(reference.replay)
            if not s["integrity_ok"] or s["unserved"]:
                raise ValueError("No-transfer baseline integrity failed")
            rescore(case,reference.replay,s,event)
            for at in ticks(event):
                check_public(public_state(reference,at))
            orders,history=cohort(reference,event)
            risks[physical]={"physical_event_sha256":physical,"instance":row["instance"],
                             "eligible_risk_order_ids":sorted(orders),"history":history}
            base_scores[physical]=s
            packed(archive,archive_record(row,BASE,reference,s,reference))
    path=out/"shared_risk_cohorts.jsonl"
    write_jsonl(path,risks.values())
    digest=sha(path)
    write_json(out/"prepolicy_freeze.json",{"status":"FROZEN_BEFORE_FIRST_HELD_OUT_POLICY",
                "shared_risk_cohorts_sha256":digest,"approval_sha256":sha(APPROVAL),"evaluation_config_sha256":sha(CONFIG),
                "input_freeze_sha256":sha(PHASE5/"freeze"/"frozen_sha256.json"),
                "snapshot_rule":data["config"]["selection"],"normal_count":len(normals),
                "baseline_physical_count":len(references),"held_out_policy_runs_before_freeze":0})
    print("Normal + delayed controls complete; frozen shared cohorts:",len(risks),digest,flush=True)
    return normals,references,base_scores,risks,digest


def official(upstream,out):
    data=phase5_inputs(upstream)
    bundle=data["bundle"]
    cases={row["instance"]:bundle.case(row["instance"]) for row in data["normal"]}
    out.mkdir(parents=True,exist_ok=False)
    normals, refs, baseline, risk, risk_hash = verify_early_baseline(data,out,cases)
    result_rows={}
    fingerprints={}
    replay_certificates=[]
    action_count=0
    proofs=[]
    timing={}
    outcomes=[]
    started=perf_counter()
    with sink(out/"strategy_traces.jsonl.gz") as trace_archive, sink(out/"decisions_and_searches.jsonl.gz") as log_archive, \
         (out/"transfers.jsonl").open("x",encoding="utf-8",newline="\n") as actions:
        for k,(physical,row) in enumerate(sorted(data["index"].items()),1):
            event=row["event"]
            case=cases[row["instance"]]
            reference=refs[physical]
            cohort_record=risk[physical]
            before=baseline[physical]
            evaluation={}
            for name in (BASE,*POLICIES):
                if name==BASE:
                    r={"state":reference,"moves":[],"decisions":[],"searches":[],"counts":{},"profile":{},"timings":[]}
                    current=before
                else:
                    r=execute(case,event,method=MODES[name],confirm=False,collect_snapshots=int(name=="C-H2"))
                    current=score(r["state"].replay)
                    if not current["integrity_ok"] or current["unserved"] or current["couriers"]!=before["couriers"]:
                        raise ValueError(f"{name}/{physical}: structural integrity failure")
                    audit_moves(case,event,r)
                    rebuilt=rescore(case,r["state"].replay,current,event)
                    replay_certificates.append({"physical_event_sha256":physical,"strategy":name,"independent_score":rebuilt,
                                                "confirmed_action_count":len(r["moves"])})
                    action_count+=len(r["moves"])
                    fingerprints[f"{name}|{physical}"]=stable(r["state"],r["moves"],r["decisions"],r["searches"])
                    packed(trace_archive,archive_record(row,name,r["state"],current,reference))
                    packed(log_archive,{"instance":row["instance"],"physical_event_sha256":physical,"strategy":name,
                                        "ticks":r["decisions"],"searches":r["searches"]})
                    for move in r["moves"]:
                        packed(actions,{"instance":row["instance"],"physical_event_sha256":physical,"strategy":name,**move})
                    if r["snapshots"]:
                        snap=r["snapshots"][0]
                        check_public(snap["public"])
                        p=observe_snapshot(snap)
                        proofs.append({"physical_event_sha256":physical,"instance":row["instance"],**p})
                rescued=actual_bad(before)-actual_bad(current)
                set_joint={m["order_id"] for m in r["moves"] if m.get("operation")}
                set_simple={m["order_id"] for m in r["moves"] if not m.get("operation")}
                scalar,outer=compare(row,normals[row["instance"]],before,current,
                            set(cohort_record["eligible_risk_order_ids"]),cohort_record["history"],[],r["moves"],r["timings"])
                cols={key:r["counts"].get(key,0) for key in STATS}
                data_row={k:row[k] for k in ("instance","instance_family","physical_event_sha256","duration")}
                data_row.update(strategy=name,**{k:v for k,v in scalar.items() if k not in
                                                 (*data_row.keys(),"scenario_id","split")},
                                direct_simple_rescue=len(rescued & set_simple),
                                direct_joint_rescue=len(rescued & set_joint),
                                indirect_rescue=len(rescued-set_simple-set_joint),
                                max_tardiness=current["worst_lateness_minutes"],
                                hard_constraint_violations=current["logic_violation_count"],**cols,decision_p99_seconds=p99(r["timings"]))
                timing[f"{name}|{physical}"]=r["timings"]
                evaluation[name]=(data_row,outer,current,rescued)
            basic_set=evaluation["Basic C"][3]
            for name,(values,labels,current,rescued) in evaluation.items():
                values.update(gained_vs_basic=len(rescued-basic_set),lost_vs_basic=len(basic_set-rescued),
                              shared_vs_basic=len(rescued&basic_set))
                result_rows[name,physical]=values
                outcomes.append({"strategy":name,"physical_event_sha256":physical,"instance":row["instance"],
                                 "score":current,
                                 **{k:labels[k] for k in ("actual_rescued","directly_rescued","rescued_without_transfer",
                                     "newly_late","newly_unserved","newly_overtime_vehicles","worsened_inherited_overtime_vehicles",
                                     "baseline_late_ids","basic_late_ids")},
                                 "gained_vs_basic":sorted(rescued-basic_set),"lost_vs_basic":sorted(basic_set-rescued),
                                 "shared_vs_basic":sorted(rescued&basic_set)})
            if k%28==0 or k==276:
                print(f"Held-out physical events processed: {k}/276",flush=True)
    if sha(out/"shared_risk_cohorts.jsonl")!=risk_hash:
        raise ValueError("Shared risk cohort changed after the freeze")
    write_csv(out/"physical_metrics.csv",list(result_rows.values()))
    for group,design in data["groups"].items():
        selected=[{**result_rows[name,row["physical_event_sha256"]],"experiment":group,
                   "scenario_id":row["scenario_id"],"seed":row["seed"],
                   "affected_vehicle_id":row["event"]["affected_vehicle_id"],"station_id":row["event"]["station_id"],
                   "occurred_at":row["event"]["occurred_at"]} for row in design for name in (BASE,*POLICIES)]
        write_csv(out/f"{group}_paired_metrics.csv",selected)
    write_jsonl(out/"order_outcomes.jsonl",outcomes)
    write_json(out/"decision_runtime_seconds.json",timing)
    write_json(out/"fingerprints.json",fingerprints)
    write_jsonl(out/"public_pruning_proofs.jsonl",proofs)
    write_jsonl(out/"independent_rebuild.jsonl",replay_certificates)
    checks=Counter()
    of_violations=[]
    for name in POLICIES:
        entries=[r for (strategy,_),r in result_rows.items() if name==strategy]
        for field in ("newly_late","newly_unserved","newly_overtime_vehicles","worsened_inherited_overtime_vehicles",
                      "hard_constraint_violations"):
            checks[f"{name}:{field}"]=sum(r[field] for r in entries)
        for r in entries:
            if any(r[k] for k in ("newly_late","newly_unserved","newly_overtime_vehicles",
                                  "worsened_inherited_overtime_vehicles","hard_constraint_violations")):
                of_violations.append({k:r[k] for k in ("strategy","instance","physical_event_sha256",
                    "newly_late","newly_unserved","newly_overtime_vehicles","worsened_inherited_overtime_vehicles",
                    "hard_constraint_violations")})
    write_json(out/"execution_audit.json",{"normal_rescored":14,"delayed_baseline_rescored":276,
              "strategy_trajectories_rescored":len(replay_certificates),"actions_reapplied_and_prefix_checked":action_count,
              "future_fields_absent_from_audited_observable_states":True,"physical_delayed_events":276,
              "held_out_strategy_runs":len(fingerprints),"violation_totals":dict(checks),
              "violating_events":of_violations,"release_gate_on_actual_constraints":"PASS" if not of_violations else "REVIEW",
              "execution_seconds_including_io":perf_counter()-started,
              "candidate_equivalence_snapshots":len(proofs),"phase5b_python_source_sha256":{p.name:sha(p) for p in HERE.glob("*.py")}})
    print("Official outcomes and audits saved.",flush=True)


def repeat(upstream,out):
    data=phase5_inputs(upstream)
    expected=read(out/"fingerprints.json")
    observed={}
    cache={}
    for k,(physical,row) in enumerate(sorted(data["index"].items()),1):
        name=row["instance"]
        if name not in cache:
            cache[name]=data["bundle"].case(name)
        case=cache[name]
        for policy in POLICIES:
            r=execute(case,row["event"],method=MODES[policy],confirm=False)
            digest=stable(r["state"],r["moves"],r["decisions"],r["searches"])
            key=f"{policy}|{physical}"
            if digest!=expected[key]:
                raise ValueError(f"Independent repeat mismatch: {key}")
            observed[key]=digest
        if k%46==0:
            print(f"Independent repeat {k}/276",flush=True)
    if observed!=expected:
        raise ValueError("Independent repeat coverage differs")
    write_json(out/"determinism.json",{"status":"PASS","matching_strategy_physical_pairs":len(observed),
        "actions_candidates_and_actual_trajectories":True,"timing_excluded":True,"source_sha256":sha(out/"fingerprints.json")})
    print("Independent repeated fingerprints:",len(observed),flush=True)


def main():
    p=ArgumentParser(description=__doc__)
    p.add_argument("stage",choices=("run","repeat"))
    p.add_argument("--upstream",type=Path,default=upstream_default())
    p.add_argument("--out",required=True,type=Path)
    a=p.parse_args()
    (official if a.stage=="run" else repeat)(a.upstream,a.out)


if __name__=="__main__":
    main()
