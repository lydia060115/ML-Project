"""Phase 4 factorial ablation on the frozen Development partition."""
from argparse import ArgumentParser
from collections import Counter,defaultdict
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from time import perf_counter
import json
import platform
import subprocess
import sys

from paths import HERE, PHASE3, PHASE3_RESULTS
from enhanced import PHASE1, pool
from run_phase3 import ARCHIVE as PHASE2_RESULTS, decision_fingerprint, load_frozen, sha
from counterfactual import sink
from evaluation import compare
from hybrid import execute
from inputs import DEFAULT_UPSTREAM, digest_json
from joint import local_options
from online import State, run_online
from replay import Block, TIME_TOLERANCE, simulate
from review import aggregate, bootstrap, compare_pairs, select_h2, summarize_pairs, trigger_diagnostic
from run import write_csv, write_json
from run_phase2 import P1_RESULTS, raw_trace, read_jsonl, regression, write_jsonl
from scoring import SCORING_VERSION, score
from search import scan

CONFIG=json.loads((HERE/"config.json").read_text(encoding="utf-8"))
BASELINE="Delayed Baseline"
STRATEGIES=(BASELINE,"Basic C","C-S3","C-H1","C-H1-exact","C-H2-adaptive","C-H2","C-E","C-H3")
PAIRS=(("Basic C","C-H1"),("C-S3","C-H1"),("C-H1","C-H1-exact"),
       ("C-H1-exact","C-H2-adaptive"),("C-H1","C-H2"),("Basic C","C-E"),("C-H2","C-H3"),
       ("C-E","C-H3"),("Basic C","C-H2"),("Basic C","C-H3"),("C-S3","C-H2"))
ACTION_FIELDS=("base_revision","order_id","source_id","receiver_id","insert_at","decided_at")
SEARCH_FIELDS=("joint_charged","full_route_assessments","exact_rejected","joint_feasible","receiver_caps_exhausted",
               "joint_search_calls","joint_calls_feasible","prefix_hits","prefix_misses")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def stable(state,moves,decisions,searches):
    return digest_json({"state":asdict(state.replay),"moves":moves,"decisions":decisions,"searches":searches})


def option_id(c):
    return (c["receiver_id"],c["operation"],c["from_index"],c["to_index"],c["insert_at"])


def observe_snapshot(snapshot):
    public,source,order=(snapshot[k] for k in ("public","source","order"))
    giver=pool(public)[source]
    legacy=scan(public,giver,order,"legacy",collect_full=True)
    exact=scan(public,giver,order,"exact",collect_full=True)
    p3,legacy_scans=local_options(public,giver,order,200)
    prior=[c for c in p3 if c["feasible"]]
    if (legacy[0]!=prior or legacy[0]!=exact[0] or legacy[1]!=exact[1]
            or legacy[4]!=exact[4] or len(p3)!=len(exact[4])):
        raise ValueError("Exact pruning failed frozen public-snapshot equality")
    return {"snapshot":snapshot,"charged":len(legacy[4]),"assessed":exact[2]["full_route_assessments"],
            "feasible_actions":[option_id(c) for c in exact[0]],"visitation_sha256":digest_json(legacy[4])}


def audit_budgets(result):
    omitted,missed,examples=0,0,[]
    for public,source,order,observed in result["requests"]:
        donor=pool(public)[source]
        exact,receivers,_,_,_=scan(public,donor,order,"exact")
        legacy={r["vehicle"]:r for r in receivers}
        omitted+=sum(legacy[r["vehicle"]]["charged"]-r["charged"] for r in observed["receivers"])
        adaptive={option_id(c) for c in observed["feasible"]}
        lost=[option_id(c) for c in exact if option_id(c) not in adaptive]
        if lost:
            missed+=len(lost)
            examples.append({"at":public["as_of"],"revision":public["state_revision"],
                             "order":order,"source":source,"lost_options":lost,
                             "short_budget_feasible":len(adaptive),"full_budget_feasible":len(exact)})
    return {"audited_requests":len(result["requests"]),"omitted_within_200":omitted,
            "missed_feasible_slots":missed,"missed_events":examples}


def main_run(args):
    bundle,part,manifest,rows=load_frozen(args.upstream)
    if CONFIG["hold_short"]!=10 or CONFIG["hold_standard"]!=30 or CONFIG["joint_legacy_cap"]!=200:
        raise ValueError("Unexpected Phase 4 protocol")
    out=args.out
    out.mkdir(parents=True,exist_ok=False)
    cases={name:bundle.case(name) for name in bundle.names}
    for directory,name in ((PHASE1,"test_phase1.py"),(PHASE1/"phase2","test_phase2.py"),
                           (PHASE3,"test_phase3.py"),(HERE,"test_phase4.py")):
        subprocess.run([sys.executable,"-X","utf8","-B",str(directory/name),"--report",
                        str((out/f"{name[:-3]}.json").resolve())],check=True)
    legacy=regression(bundle,manifest,cases)
    write_json(out/"phase1_regression.json",legacy)
    print("Backwards fixed-route regression:",legacy["total"],flush=True)

    ids={r["scenario_id"] for r in rows}
    names={r["instance"] for r in rows}
    base={r["scenario_id"]:r["score"] for r in read_jsonl(P1_RESULTS/"delayed_baseline.jsonl") if r["scenario_id"] in ids}
    normal={r["instance"]:r["score"] for r in read_jsonl(P1_RESULTS/"normal_reference.jsonl") if r["instance"] in names}
    cohorts={r["scenario_id"]:r for r in read_jsonl(PHASE2_RESULTS/"frozen_risk_cohorts.jsonl")}
    p2_expected=read(PHASE2_RESULTS/"repeatability.json")["sha256_by_scenario"]
    p3_expected=read(PHASE3_RESULTS/"strategy_fingerprints.json")
    shifts={r["scenario_id"]:r for r in read_jsonl(PHASE3_RESULTS/"rescue_sets_by_scenario.jsonl") if r["strategy"]=="C-S3"}
    focus13={r["scenario_id"]:r["baseline_on_time_transferred"] for r in read_jsonl(PHASE2_RESULTS/"diagnostics_by_order.jsonl")}
    if any(set(x)!=ids for x in (base,cohorts,p2_expected,shifts,focus13)):
        raise ValueError("Frozen cohorts or reference artifacts differ from the development partition")
    wanted_sha=read(PHASE2_RESULTS/"provenance.json")["frozen_risk_cohorts_sha256"]
    if sha(PHASE2_RESULTS/"frozen_risk_cohorts.jsonl")!=wanted_sha:
        raise ValueError("Frozen evaluation risk cohort changed")

    metrics,labels,clocks=[],[],defaultdict(dict)
    profiles=defaultdict(Counter)
    gathered=defaultdict(Counter)
    proofs, audits, digests=[],[],{}
    simple_regression,old_regression,exact_regression=0,0,0
    basics={}
    with sink(out/"development_traces.jsonl.gz") as raw, sink(out/"decisions_and_searches.jsonl.gz") as decisions, \
         (out/"transfers.jsonl").open("x",encoding="utf-8",newline="\n") as transfers:
        def save(row,variant,result,reference,basic_score,extra_counts=None):
            sid=row["scenario_id"]
            case=cases[row["instance"]]
            actual=base[sid] if variant==BASELINE else score(result["state"].replay)
            if not actual["integrity_ok"] or actual["unserved"] or actual["couriers"]!=len(reference.replay.vehicles):
                raise ValueError(f"Orders or fleet invalid: {variant}/{sid}")
            if variant!=BASELINE and tuple(v.blocks for v in reference.replay.vehicles)!=tuple(
                    v.blocks for v in result["state"].replay.vehicles):
                raise ValueError("Frozen event was changed")
            raw_moves=result["moves"]
            complete=raw_trace(result["state"],actual,reference)
            cohort=cohorts[sid]
            timings=result["timings"]
            row_metrics,data=compare(row,normal[row["instance"]],base[sid],actual,set(cohort["order_ids"]),
                {int(k):v for k,v in cohort["history"].items()},[],raw_moves,timings)
            from run_phase3 import label_rescued
            rescued=set(data["actual_rescued"])
            basic_rescued=label_rescued(base[sid],basic_score)
            failed=set(data["baseline_late_ids"]) | set(base[sid]["unserved_node_ids"])
            contingent=trigger_diagnostic(result["decisions"],raw_moves,failed,basic_rescued,rescued)
            movements={m["order_id"]:m for m in raw_moves}
            local_saved={order for order in rescued & movements.keys() if movements[order].get("operation")}
            simple_saved=(rescued & movements.keys())-local_saved
            counts=Counter(result["counts"])
            new_counts=extra_counts or {}
            if variant not in (BASELINE,"C-S3"):
                digests[f"{variant}|{sid}"]=stable(result["state"],raw_moves,result["decisions"],result["searches"])
            row_metrics.update(strategy=variant,simple_direct_rescue=len(simple_saved),local_direct_rescue=len(local_saved),
                indirect_rescue=len(rescued-movements.keys()),direct_rescue=len(rescued&movements.keys()),
                gained_vs_basic=len(rescued-basic_rescued),lost_vs_basic=len(basic_rescued-rescued),
                shared_vs_basic=len(rescued&basic_rescued),net_rescues_vs_basic=len(rescued)-len(basic_rescued),
                baseline_ontime_transfers=len(movements.keys()-failed),
                **{k:counts[k] for k in SEARCH_FIELDS},
                heuristic_omissions=new_counts.get("omitted_within_200",0),waited=len(contingent["waited_ids"]),
                withheld_with_slot=len(contingent["withheld_despite_simple_slot_ids"]),
                locked_after_wait=len(contingent["locked_after_wait_ids"]),missed_simple_slot=len(contingent["missed_simple_slot_ids"]),
                basic_rescues_lost_after_wait=len(contingent["basic_rescues_lost_after_wait_ids"]))
            metrics.append(row_metrics)
            labels.append({**data,"strategy":variant,"simple_direct_rescue":sorted(simple_saved),"joint_direct_rescue":sorted(local_saved),
                "gained_vs_basic":sorted(rescued-basic_rescued),"lost_vs_basic":sorted(basic_rescued-rescued),
                "shared_vs_basic":sorted(rescued&basic_rescued),
                "phase3_lost_basic_recovered_ids":sorted(rescued&set(shifts[sid]["lost_vs_basic"])),
                "phase3_new_rescues_retained_ids":sorted(rescued&set(shifts[sid]["gained_vs_basic"])),
                "phase2_ontime_moves_repeated_ids":sorted(set(movements)&set(focus13[sid])),
                "trigger_diagnostics":contingent})
            clocks[variant][sid]=timings
            gathered[variant].update(counts)
            profiles[variant].update(result["profile"])
            profiles[variant]["algorithm_seconds"]+=sum(timings)
            before_log=perf_counter()
            if variant not in (BASELINE,"C-S3"):
                metadata={k:row[k] for k in ("scenario_id","instance","duration")}
                raw.write(json.dumps({**row,"strategy":variant,**complete},separators=(",",":"),allow_nan=False)+"\n")
                decisions.write(json.dumps({**metadata,"strategy":variant,"ticks":result["decisions"],"searches":result["searches"]},
                                           separators=(",",":"),allow_nan=False)+"\n")
                for move in raw_moves:
                    transfers.write(json.dumps({**metadata,"strategy":variant,**move},
                                                separators=(",",":"),allow_nan=False)+"\n")
            profiles[variant]["serialized_artifact_write_seconds"]+=perf_counter()-before_log

        for num,row in enumerate(rows,1):
            sid=row["scenario_id"]
            case=cases[row["instance"]]
            event=row["event"]
            reference=State(simulate(case.instance,case.routes,Block.from_event(event)))
            standard,logs,transfers_old,_=run_online(case.instance,case.routes,event)
            old=raw_trace(standard,score(standard.replay),reference)
            if digest_json({"decisions":logs,"moves":transfers_old,"trace":old})!=p2_expected[sid]:
                raise ValueError("Phase 2 frozen Basic C replay diverged")
            basic=execute(case,event)
            if (basic["state"]!=standard or
                [tuple(m[k] for k in ACTION_FIELDS) for m in basic["moves"]]!=
                [tuple(m[k] for k in ACTION_FIELDS) for m in transfers_old]):
                raise ValueError("Disabled Phase 4 replay diverged from every Basic C action")
            simple_regression+=1
            basic_score=score(basic["state"].replay)
            basics[sid]=basic_score
            zero=dict(state=reference,moves=[],timings=[],decisions=[],searches=[],counts={},profile={})
            save(row,BASELINE,zero,reference,basic_score)
            save(row,"Basic C",basic,reference,basic_score)

            s3,moves,times,digest=decision_fingerprint(case.instance,case.routes,event,"C-S3")
            if digest!=p3_expected[f"C-S3|{sid}"]:
                raise ValueError("Phase 3 C-S3 frozen replay diverged")
            old_regression+=1
            save(row,"C-S3",{**zero,"state":s3,"moves":moves,"timings":times},reference,basic_score,
                 {"omitted_within_200":None})
            old_h=execute(case,event,method="legacy",collect_snapshots=int(num<=16 or row["instance"] in ("RC208","RC201")))
            new_h=execute(case,event,method="exact")
            if (old_h["state"],old_h["moves"],old_h["searches"])!=(new_h["state"],new_h["moves"],new_h["searches"]):
                raise ValueError(f"Fixed-budget exact search diverged {sid}")
            exact_regression+=1
            for sample in old_h["snapshots"]:
                proofs.append({"scenario_id":sid,**observe_snapshot(sample)})
            adaptive=execute(case,event,method="adaptive")
            audit=audit_budgets(adaptive)
            audits.append({"strategy":"C-H2-adaptive","scenario_id":sid,**audit})
            for variant,result,notes in (("C-H1",old_h,None),("C-H1-exact",new_h,None),("C-H2-adaptive",adaptive,audit),
                                         ("C-E",execute(case,event,confirm=True),None)):
                save(row,variant,result,reference,basic_score,notes)
            if num%14==0:
                print(f"Primary ablations complete: {num}/126",flush=True)

        selection=select_h2(metrics,clocks)
        write_json(out/"h2_selection.json",selection)
        preferred="C-H2-adaptive" if selection["chosen"]=="adaptive" else "C-H1-exact"
        clocks["C-H2"]=clocks[preferred]
        profiles["C-H2"]=profiles[preferred]
        gathered["C-H2"]=gathered[preferred]
        metrics.extend([{**r,"strategy":"C-H2"} for r in metrics if r["strategy"]==preferred])
        labels.extend([{**r,"strategy":"C-H2"} for r in labels if r["strategy"]==preferred])
        digests.update({"C-H2|"+k.split("|",1)[1]:v for k,v in list(digests.items()) if k.startswith(preferred+"|")})
        for row in rows:
            event=row["event"]
            case=cases[row["instance"]]
            sid=row["scenario_id"]
            reference=State(simulate(case.instance,case.routes,Block.from_event(event)))
            h3=execute(case,event,method=selection["chosen"],confirm=True)
            audit=audit_budgets(h3) if selection["chosen"]=="adaptive" else None
            if audit:
                audits.append({"strategy":"C-H3","scenario_id":sid,**audit})
            save(row,"C-H3",h3,reference,basics[sid],audit)

    if len(metrics)!=len(STRATEGIES)*126:
        raise ValueError("Expected all scenarios for every strategy")
    old_p3=read(PHASE3_RESULTS/"mechanisms.json")["C-S3"]
    scanned=old_p3["relocate_examined"]+old_p3["swap_examined"]
    for r in metrics:
        if r["strategy"]=="C-S3":
            # Phase 3 counters are pooled, never spread across rows as invented data.
            for key in SEARCH_FIELDS:
                r[key]=None
    counters=dict(gathered)
    counters["C-S3"]={"joint_charged":scanned,"full_route_assessments":scanned,
                     "joint_feasible":old_p3["relocate_feasible"]+old_p3["swap_feasible"],
                     "receiver_caps_exhausted":old_p3["budget_exhausted"],"joint_search_calls":old_p3["local_probes"],
                     "joint_calls_feasible":old_p3["local_probe_feasible"],"scope":"Phase 3 pooled deterministic counts"}
    groups=aggregate(metrics,clocks,STRATEGIES)
    paired=compare_pairs(metrics,PAIRS)
    write_csv(out/"paired_metrics.csv",metrics)
    write_csv(out/"summary.csv",groups)
    write_json(out/"summary.json",groups)
    write_csv(out/"pairwise_contrasts.csv",paired)
    write_json(out/"pairwise_summary.json",summarize_pairs(paired))
    write_json(out/"bootstrap.json",bootstrap(paired,CONFIG["bootstrap"]["iterations"],CONFIG["bootstrap"]["seed"]))
    write_jsonl(out/"order_diagnostics.jsonl",labels)
    write_jsonl(out/"adaptive_budget_audit.jsonl",audits)
    write_jsonl(out/"frozen_public_snapshot_proofs.jsonl",proofs)
    write_json(out/"search_profile.json",{"counters":counters,"seconds":dict(profiles),
               "C-H2_trace_alias":preferred,"profile_note":"Whole basic/fallback spans overlap substeps; serialization and budget audit excluded from tick latencies"})
    write_json(out/"decision_runtime_seconds.json",dict(clocks))
    write_json(out/"fingerprints.json",digests)
    write_json(out/"backward_compatibility.json",{"basic_disabled_scene_and_action_matches":simple_regression,
                "confirmed_exact_fixed_state_and_candidate_sequence_matches":exact_regression,
                "c_s3_archived_fingerprint_matches":old_regression,"public_candidate_proofs":len(proofs)})
    write_json(out/"provenance.json",{"config_sha256":sha(HERE/"config.json"),"phase2_cohort_sha256":wanted_sha,
                "phase3_provenance_sha256":sha(PHASE3_RESULTS/"provenance.json"),
                "phase1_dependency_sha256":sha(PHASE1/"dependency_lock.json"),"score":SCORING_VERSION,
                "scenario_manifest_sha256":digest_json(manifest),"split_sha256":digest_json(part),
                "held_out_strategy_runs":0,"development_scenarios":126,"python":sys.version,"platform":platform.platform(),
                "phase4_code_sha256":{p.name:sha(p) for p in sorted(HERE.glob("*.py"))}})
    print("Phase 4 paired ablations finished",flush=True)


def repeat(args):
    bundle,_,_,rows=load_frozen(args.upstream)
    output=args.out
    refs=read(output/"fingerprints.json")
    choice=read(output/"h2_selection.json")["chosen"]
    settings={"Basic C":(None,False),"C-H1":("legacy",False),"C-H2":(choice,False),
              "C-E":(None,True),"C-H3":(choice,True)}
    checked=Counter()
    for row in rows:
        case=bundle.case(row["instance"])
        sid=row["scenario_id"]
        for variant in args.variants:
            method,gate=settings[variant]
            result=execute(case,row["event"],method=method,confirm=gate)
            fingerprint=stable(result["state"],result["moves"],result["decisions"],result["searches"])
            if fingerprint!=refs[f"{variant}|{sid}"]:
                raise ValueError(f"Independent verification diverged: {variant}/{sid}")
            checked[variant]+=1
    write_json(output/"independent_repeat.json",{"status":"PASS","matches":dict(checked),
                "fingerprints_sha256":sha(output/"fingerprints.json"),"excluded":"latency measurements"})
    print("Independent repeats:",dict(checked))


if __name__=="__main__":
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("stage",choices=("run","repeat"))
    parser.add_argument("--out",required=True,type=Path)
    parser.add_argument("--upstream",type=Path,default=DEFAULT_UPSTREAM)
    parser.add_argument("--variants",nargs="+",default=["Basic C","C-H1","C-H2","C-E","C-H3"])
    args=parser.parse_args()
    if args.stage=="run":
        main_run(args)
    else:
        repeat(args)
