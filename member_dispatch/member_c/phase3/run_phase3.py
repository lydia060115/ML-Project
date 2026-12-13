"""Development-only Enhanced C comparisons and deterministic replay verification."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
import json
import platform
import subprocess
import sys

from enhanced import CONFIG, PHASE1, ROOT, VARIANTS, active_risks, pool, simulate_variant
from counterfactual import ARCHIVE, sink
from eta import HOLD_ESTIMATE, INTERVAL
from evaluation import compare, summarize, classify
from inputs import Bundle, DEFAULT_UPSTREAM, digest_json
from online import State, apply, public_state, run_online, ticks
from policy import Proposal, choose
from replay import Block, TIME_TOLERANCE, simulate
from run import frozen_inputs, write_csv, write_json
from run_phase2 import P1_RESULTS, raw_trace, read_jsonl, regression, write_jsonl
from scoring import SCORING_VERSION, score

FIXED = ("Delayed Baseline","Basic C")
STRATEGIES = (*FIXED,*VARIANTS)
CONTRASTS = (("Basic C","C-Risk"),("C-Risk","C-S1"),("C-S1","C-S2"),("C-S2","C-S3"),
             ("Basic C","C-S1"),("Basic C","C-S2"),("Basic C","C-S3"))
DEFAULT_DIAGNOSIS = ROOT/"results"/"counterfactual_v1"/"summary.json"


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def jsonline(row):
    return json.dumps(row,ensure_ascii=False,separators=(",",":"),allow_nan=False)+"\n"


def load_frozen(upstream):
    bundle=Bundle(upstream)
    part,manifest=frozen_inputs(bundle,PHASE1/"manifests")
    dev={row["instance"] for row in part["instances"] if row["split"]=="development"}
    rows=[r for r in manifest["scenarios"] if r["instance"] in dev and r["event"] is not None]
    if (len(dev),len(rows))!=(42,126) or any(r["split"]!="development" for r in rows):
        raise ValueError("Frozen development partition changed")
    if (INTERVAL,HOLD_ESTIMATE,TIME_TOLERANCE)!=(CONFIG["decision_interval"],CONFIG["hold_remaining_eta"],CONFIG["tolerance"]):
        raise ValueError("Phase 3 configuration differs from the shared protocol")
    return bundle,part,manifest,rows


def decision_fingerprint(instance,routes,event,variant,emit=None):
    digest=sha256()
    def handle(batch):
        line=jsonline(batch)
        digest.update(line.encode("utf-8"))
        if emit:
            emit(batch,line)
    state,moves,times=simulate_variant(instance,routes,event,variant,handle)
    final=asdict(state.replay)
    digest.update(digest_json({"replay":final,"moves":moves}).encode("ascii"))
    return state,moves,times,digest.hexdigest()


def enrich_moves(moves,trace,labels):
    stops={s["order_id"]:s for v in trace["vehicles"] for s in v["stops"]}
    vehicles={v["vehicle_id"]:v for v in trace["vehicles"]}
    rescued=set(labels["actual_rescued"])
    for i,move in enumerate(moves):
        receiver=move["receiver_id"]
        due=trace["score"]["depot_return_due"]
        future=move["forecast"]["receiver_after"]["order_slack"].keys()
        move["actual_receiver_min_slack"]=min([due-vehicles[receiver]["depot_return_at"],
                                                *(stops[o]["deadline"]-stops[o]["service_started_at"] for o in future)])
        move["actual_target_service_start"]=stops[move["order_id"]]["service_started_at"]
        move["actual_target_rescued"]=move["order_id"] in rescued
        if move.get("post_choice_resources"):
            resources=move["post_choice_resources"]
            a={i for i,v in resources["slack_choice"].items() if v}
            b={i for i,v in resources["shortest_choice"].items() if v}
            actual_followup={m["order_id"] for m in moves[i+1:] if m["decided_at"]==move["decided_at"]}
            move["slack_only_feasible_followups"]=sorted(a-b)
            move["shortest_only_feasible_followups"]=sorted(b-a)
            move["slack_only_followups_executed"]=sorted((a-b)&actual_followup)


def count_batch(counters,batch):
    if batch.get("selected") and batch["rank"] and batch["rank"][0]!=batch["risk_rank"][0]:
        counters["scarcity_changed_top_risk"]+=1
    for entry in batch["risks"]:
        for c in entry["candidates"]:
            mode=c.get("operation","simple")
            counters[f"{mode}_examined"]+=1
            if c["feasible"]:
                counters[f"{mode}_feasible"]+=1
            for reason in c["reasons"]:
                counters["failure_"+reason]+=1
        if entry["joint_scans"] and not entry["simple_feasible"]:
            counters["local_probes"]+=1
            if entry["F_i"]:
                counters["local_probe_feasible"]+=1
        for scan in entry["joint_scans"]:
            counters["budget_exhausted"]+=int(scan["exhausted"])
            if scan["pruned"]:
                counters["pruned_"+scan["pruned"]]+=1


def suppressed_basic(case,event,skip):
    state=State(simulate(case.instance,case.routes,Block.from_event(event)))
    for at in ticks(event):
        public=public_state(state,at)
        source=public["events"][-1]["affected_vehicle_id"]
        for initial in active_risks(public,source):
            order=initial["order_id"]
            if order==skip:
                continue
            public=public_state(state,at)
            donor=pool(public)[source]
            live={x["order_id"]:x for x in active_risks(public,source)}
            if order not in live or live[order]["locked"] or order not in donor["pending_ids"]:
                continue
            n,_,best=choose(public,donor,order)
            if n and best:
                state=apply(state,at,Proposal(state.revision,order,source,best["receiver_id"],best["insert_at"]))
    return state


def label_rescued(base,after):
    def bad(metrics):
        return set(map(int,metrics["late_order_tardiness"])) | set(metrics["unserved_node_ids"])
    return bad(base)-bad(after)


def aggregate(metrics, clocks):
    result=[]
    extra=("direct_rescue","indirect_rescue","gained_vs_basic","lost_vs_basic","shared_vs_basic","net_rescues_vs_basic")
    for strategy in STRATEGIES:
        rows=[r for r in metrics if r["strategy"]==strategy]
        for group in summarize(rows,clocks[strategy]):
            selected=[r for r in rows if (not group["duration"] or r["duration"]==group["duration"])
                      and (group["instance_family"]=="all" or r["instance_family"]==group["instance_family"])]
            result.append({"strategy":strategy,**group,**{k:sum(r[k] for r in selected) for k in extra}})
    return result


def contrasts(metrics):
    lookup={(r["scenario_id"],r["strategy"]):r for r in metrics}
    result=[]
    for before,after in CONTRASTS:
        for (sid,strategy), b in lookup.items():
            if strategy!=before:
                continue
            a=lookup[sid,after]
            delta=a["basic_on_time"]-b["basic_on_time"]
            late=b["basic_tardiness"]-a["basic_tardiness"]
            depot=b["basic_depot_overtime"]-a["basic_depot_overtime"]
            result.append({k:a[k] for k in ("scenario_id","instance","instance_family","duration")}| {
                "from":before,"to":after,"on_time_gain":delta,"on_time_outcome":classify(delta),
                "tardiness_reduction":late,"tardiness_outcome":classify(late),
                "depot_overtime_reduction":depot,"depot_outcome":classify(depot),
                "extra_distance":a["basic_distance"]-b["basic_distance"]})
    return result


def formal(args,bundle,part,manifest,rows):
    out=args.out
    diagnosis=read(args.diagnosis)
    if diagnosis["config_sha256"]!=sha(ROOT/"config.json") or not diagnosis["bounded"]:
        raise ValueError("Run the frozen counterfactual diagnostic before the formal comparison")
    out.mkdir(parents=True,exist_ok=False)
    cases={name:bundle.case(name) for name in bundle.names}
    for directory,name in ((PHASE1,"test_phase1.py"),(PHASE1/"phase2","test_phase2.py"),(ROOT,"test_phase3.py")):
        subprocess.run([sys.executable,"-X","utf8","-B",str(directory/name),"--report",
                        str(out/f"{name[:-3]}.json")],check=True)
    check=regression(bundle,manifest,cases)
    write_json(out/"phase1_regression.json",check)
    print("Phase 1 regression:",check["total"],flush=True)

    dev_ids={r["scenario_id"] for r in rows}
    plans={r["instance"] for r in rows}
    controls={r["instance"]:r["score"] for r in read_jsonl(P1_RESULTS/"normal_reference.jsonl") if r["instance"] in plans}
    baseline={r["scenario_id"]:r["score"] for r in read_jsonl(P1_RESULTS/"delayed_baseline.jsonl") if r["scenario_id"] in dev_ids}
    cohorts={r["scenario_id"]:r for r in read_jsonl(ARCHIVE/"frozen_risk_cohorts.jsonl")}
    basic_raw={r["scenario_id"]:r["score"] for r in read_jsonl(ARCHIVE/"development_traces.jsonl")}
    clocks=defaultdict(dict)
    clocks["Basic C"]=read(ARCHIVE/"decision_runtime_seconds.json")
    basic_hash=read(ARCHIVE/"repeatability.json")["sha256_by_scenario"]
    decisions_by_base={r["scenario_id"]:r for r in read_jsonl(ARCHIVE/"diagnostics_by_order.jsonl")}
    moves_by_base=defaultdict(list)
    for move in read_jsonl(ARCHIVE/"transfers.jsonl"):
        keys=("scenario_id","instance","duration")
        moves_by_base[move["scenario_id"]].append({k:v for k,v in move.items() if k not in keys})
    if any(set(data)!=dev_ids for data in (baseline,cohorts,basic_raw,basic_hash,decisions_by_base)):
        raise ValueError("Baseline or Phase 2 frozen cohort does not match development")
    cohort_sha=sha(ARCHIVE/"frozen_risk_cohorts.jsonl")
    if cohort_sha!=read(ARCHIVE/"provenance.json")["frozen_risk_cohorts_sha256"]:
        raise ValueError("Phase 2 risk cohort hash changed")

    metrics, records, trace_keys, false_positive = [], [], {}, []
    counters=defaultdict(Counter)
    with sink(out/"candidates.jsonl.gz") as candidate_output, sink(out/"dynamic_traces.jsonl.gz") as replay_output, \
         (out/"transfers.jsonl").open("x",encoding="utf-8",newline="\n") as transfer_output:
        for index,row in enumerate(rows,1):
            sid,name,event=row["scenario_id"],row["instance"],row["event"]
            case=cases[name]
            normal,basic,base=controls[name],basic_raw[sid],baseline[sid]
            base_rescued=label_rescued(base,basic)
            base_moves=moves_by_base[sid]
            repeated,logs,actions,_=run_online(case.instance,case.routes,event)
            reference=State(simulate(case.instance,case.routes,Block.from_event(event)))
            restored=raw_trace(repeated,score(repeated.replay),reference)
            if digest_json({"decisions":logs,"moves":actions,"trace":restored})!=basic_hash[sid]:
                raise ValueError(f"{sid}: Basic C frozen artifact regression failed")
            fp_ids=decisions_by_base[sid]["baseline_on_time_transferred"]
            if fp_ids and suppressed_basic(case,event,None)!=repeated:
                raise ValueError(f"{sid}: suppression harness fails to reproduce ordinary Basic C")
            for order in fp_ids:
                branch=suppressed_basic(case,event,order)
                m=score(branch.replay)
                branch_rescue=label_rescued(base,m)
                false_positive.append({"scenario_id":sid,"instance":name,"duration":row["duration"],"suppressed_order":order,
                                       "basic_saved":sorted(base_rescued),"suppression_saved":sorted(branch_rescue),
                                       "rescues_lost_by_suppression":sorted(base_rescued-branch_rescue),
                                       "rescues_gained_by_suppression":sorted(branch_rescue-base_rescued),
                                       "on_time_change":m["served_on_time"]-basic["served_on_time"],
                                       "tardiness_change":m["lateness_minutes"]-basic["lateness_minutes"],
                                       "depot_overtime_change":m["total_depot_overtime"]-basic["total_depot_overtime"],
                                       "distance_change":m["distance"]-basic["distance"],
                                       "suppression_reassignments":len(branch.transferred)})
            for variant in STRATEGIES:
                coords={k:row[k] for k in ("scenario_id","instance","duration")}
                meta={**coords,"strategy":variant}
                moves=[]
                trace=None
                if variant=="Delayed Baseline":
                    actual=base
                    clocks[variant][sid]=[]
                elif variant=="Basic C":
                    actual,moves=basic,base_moves
                else:
                    def emit(batch,line):
                        count_batch(counters[variant],batch)
                        candidate_output.write(jsonline({**meta,**batch}))
                    state,moves,runtime,digest=decision_fingerprint(case.instance,case.routes,event,variant,emit)
                    trace_keys[f"{variant}|{sid}"]=digest
                    clocks[variant][sid]=runtime
                    actual=score(state.replay)
                    if not actual["integrity_ok"] or actual["unserved"] or len(state.replay.vehicles)!=len(reference.replay.vehicles):
                        raise ValueError(f"{variant}/{sid}: integrity failed")
                    if tuple(v.blocks for v in state.replay.vehicles)!=tuple(v.blocks for v in reference.replay.vehicles):
                        raise ValueError(f"{variant}/{sid}: block diverged")
                    trace=raw_trace(state,actual,reference)
                cohort=cohorts[sid]
                pair,labels=compare(row,normal,base,actual,set(cohort["order_ids"]),
                                    {int(i):v for i,v in cohort["history"].items()},[],moves,clocks[variant][sid])
                current=set(labels["actual_rescued"])
                pair.update(strategy=variant,direct_rescue=len(labels["directly_rescued"]),
                            indirect_rescue=len(labels["rescued_without_transfer"]),
                            gained_vs_basic=len(current-base_rescued),lost_vs_basic=len(base_rescued-current),
                            shared_vs_basic=len(current&base_rescued),net_rescues_vs_basic=len(current)-len(base_rescued))
                records.append({**labels,"strategy":variant,"gained_vs_basic":sorted(current-base_rescued),
                                "lost_vs_basic":sorted(base_rescued-current),"shared_vs_basic":sorted(current&base_rescued)})
                metrics.append(pair)
                if trace is not None:
                    enrich_moves(moves,trace,labels)
                    for move in moves:
                        transfer_output.write(jsonline({**meta,**move}))
                        if move["V_i"]==1:
                            counters[variant]["transferred_unique_receiver"]+=1
                            counters[variant]["rescued_unique_receiver"]+=int(move["actual_target_rescued"])
                        if move.get("operation"):
                            counters[variant]["joint_selected_"+move["operation"]]+=1
                            counters[variant]["joint_rescued_"+move["operation"]]+=int(move["actual_target_rescued"])
                        if move["differs_from_shortest"]:
                            counters[variant]["slack_changed_choices"]+=1
                            counters[variant]["slack_distance_premium"]+=move["distance_premium"]
                            counters[variant]["slack_only_feasible_followups"]+=len(move["slack_only_feasible_followups"])
                            counters[variant]["slack_only_followups_executed"]+=len(move["slack_only_followups_executed"])
                    replay_output.write(jsonline({**row,**meta,**trace}))
            if index%14==0 or index==126:
                print(f"Completed scenarios {index}/126",flush=True)
    write_json(out/"basic_c_regression.json",{"status":"PASS","cases":len(rows),"fingerprints_exact":True})
    write_json(out/"strategy_fingerprints.json",trace_keys)
    group=aggregate(metrics,clocks)
    write_csv(out/"paired_metrics.csv",metrics)
    write_csv(out/"pairwise_contrasts.csv",contrasts(metrics))
    write_csv(out/"summary.csv",group)
    write_json(out/"summary.json",group)
    write_jsonl(out/"rescue_sets_by_scenario.jsonl",records)
    write_jsonl(out/"baseline_ontime_transfer_counterfactuals.jsonl",false_positive)
    write_json(out/"mechanisms.json",{k:dict(v) for k,v in counters.items()})
    write_json(out/"decision_runtime_seconds.json",dict(clocks))
    write_json(out/"provenance.json",{"config":CONFIG,"config_sha256":sha(ROOT/"config.json"),
        "counterfactual_summary_sha256":sha(args.diagnosis),"frozen_cohort_sha256":cohort_sha,
        "phase2_provenance_sha256":sha(ARCHIVE/"provenance.json"),"phase1_dependency_lock_sha256":sha(PHASE1/"dependency_lock.json"),
        "score":SCORING_VERSION,"plan_blob":manifest["plan_blob"],"d_commit":manifest["d_commit"],
        "scenario_manifest_sha256":digest_json(manifest),"split_sha256":digest_json(part),
        "development_cases":len(rows),"held_out_strategy_runs":0,"python":sys.version,"platform":platform.platform(),
        "phase3_code_sha256":{p.name:sha(p) for p in sorted(ROOT.glob("*.py"))}})
    print("Finished six-strategy report inputs",flush=True)


def repeat(args,bundle,rows):
    found=read(args.out/"strategy_fingerprints.json")
    provenance=read(args.out/"provenance.json")
    if provenance["config_sha256"]!=sha(ROOT/"config.json"):
        raise ValueError("Phase 3 configuration changed before verification")
    replayed={}
    for count,row in enumerate(rows,1):
        case=bundle.case(row["instance"])
        for variant in VARIANTS:
            _,_,_,digest=decision_fingerprint(case.instance,case.routes,row["event"],variant)
            key=f"{variant}|{row['scenario_id']}"
            if digest!=found[key]:
                raise ValueError(f"Independent replay mismatch: {key}")
            replayed[key]=digest
        if count%21==0:
            print(f"Independent repeat {count}/126 scenarios",flush=True)
    if replayed!=found:
        raise ValueError("Repeat coverage differs")
    write_json(args.out/"independent_repeat.json",{"status":"PASS","case_strategy_matches":len(replayed),
        "case_count":len(rows),"variant_count":len(VARIANTS),"comparison":"full candidate stream, chosen moves and final trajectories excluding runtime",
        "fingerprints_sha256":sha(args.out/"strategy_fingerprints.json")})
    print("Independent repeat:",len(replayed),"exact matches",flush=True)


def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("stage",choices=("run","repeat"))
    parser.add_argument("--upstream",type=Path,default=DEFAULT_UPSTREAM)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--diagnosis",type=Path,default=DEFAULT_DIAGNOSIS)
    args=parser.parse_args()
    bundle,part,manifest,rows=load_frozen(args.upstream)
    if args.stage=="run":
        formal(args,bundle,part,manifest,rows)
    else:
        repeat(args,bundle,rows)


if __name__=="__main__":
    main()
