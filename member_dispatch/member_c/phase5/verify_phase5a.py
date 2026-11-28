"""Verify Phase 5A input custody and frozen Development regressions."""
from argparse import ArgumentParser
from pathlib import Path
import csv
import json
import subprocess
import sys

from prepare_phase5 import HERE, MEMBER, PHASE4, WORKSPACE, inputs_lock, load_frozen, manifests, read, sha
from run_phase4 import ACTION_FIELDS, DEFAULT_UPSTREAM, observe_snapshot, stable
from run_phase2 import P1_RESULTS, raw_trace, read_jsonl, regression
from run_phase3 import ARCHIVE as PHASE2_RESULTS, label_rescued
from inputs import digest_json
from hybrid import execute
from online import State, run_online
from replay import Block, TIME_TOLERANCE, simulate
from run import write_json
from scoring import score

RESULTS4=PHASE4/"results"/"refinement_v1"


def require_close(got, expected, label):
    if abs(got-expected)>TIME_TOLERANCE:
        raise ValueError(f"{label}: {got} != {expected}")


def verify_input_files(bundle, part, old_manifest, folder):
    lock=read(folder/"frozen_sha256.json")
    for rel,expected in lock["files"].items():
        if sha(folder/rel)!=expected:
            raise ValueError(f"Frozen input file changed: {rel}")
    if inputs_lock(bundle)!=read(folder/"input_sha256.json"):
        raise ValueError("Frozen strategy code or upstream inputs changed")
    if sha(HERE/"prepare_phase5.py")!=lock["generation_script_sha256"]:
        raise ValueError("Frozen event preparation source changed")
    normal,a,b,events,summary=manifests(bundle,part,old_manifest)
    for rel,payload in (("normal_reference.json",normal),("experiment_A.json",a),("experiment_B.json",b),
                         ("physical_event_map.json",list(events.values())),("event_counts.json",summary)):
        if read(folder/rel)!=payload:
            raise ValueError(f"Rebuilt offline freeze differs: {rel}")


def verify_snapshots(decisions):
    count, charged, original_feasible = 0, 0, 0
    for item in read_jsonl(RESULTS4/"frozen_public_snapshot_proofs.jsonl"):
        if item["scenario_id"] not in decisions:
            raise ValueError("Phase 4 candidate proof was outside the approved Development partition")
        public = item["snapshot"]["public"]
        public["nodes"]={int(k):v for k,v in public["nodes"].items()}
        proof=observe_snapshot(item["snapshot"])
        item["snapshot"]["public"]["nodes"]={str(k):v for k,v in public["nodes"].items()}
        if {k:v for k,v in json.loads(json.dumps(proof)).items()} != {k:v for k,v in item.items() if k!="scenario_id"}:
            raise ValueError(f"Published candidate equality proof changed: {item['scenario_id']}")
        count += 1
        charged += proof["charged"]
        original_feasible += len(proof["feasible_actions"])
    if count!=18:
        raise ValueError("Expected 18 frozen Phase 4 public snapshots")
    return {"snapshots":count,"candidate_positions_rechecked":charged,"feasible_positions":original_feasible,
            "original_phase3_vs_legacy_vs_exact":True}


def verify_development(rows, cases):
    if len(rows)!=126 or {r["split"] for r in rows}!={"development"}:
        raise ValueError("Policy execution is only allowed for the frozen Phase 4 Development cases")
    ids={r["scenario_id"] for r in rows}
    baselines={r["scenario_id"]:r["score"] for r in read_jsonl(P1_RESULTS/"delayed_baseline.jsonl") if r["scenario_id"] in ids}
    original_hashes=read(PHASE2_RESULTS/"repeatability.json")["sha256_by_scenario"]
    phase4_hashes=read(RESULTS4/"fingerprints.json")
    with (RESULTS4/"summary.csv").open(encoding="utf-8",newline="") as f:
        archived={r["strategy"]:r for r in csv.DictReader(f) if r["duration"]=="0" and r["instance_family"]=="all"}
    aggregates={name:{"actual_rescued":0,"tardiness":0.0,"extra_distance":0.0,"on_time":0}
                for name in ("Basic C","C-H2")}
    per_case=[]
    retained,new_h2,lost_h2=0,0,0
    for index,row in enumerate(rows,1):
        case=cases[row["instance"]]
        event=row["event"]
        sid=row["scenario_id"]
        reference=State(simulate(case.instance,case.routes,Block.from_event(event)))
        original,logs,actions,_=run_online(case.instance,case.routes,event)
        original_score=score(original.replay)
        trace=raw_trace(original,original_score,reference)
        if digest_json({"decisions":logs,"moves":actions,"trace":trace})!=original_hashes[sid]:
            raise ValueError(f"Phase 2 Basic C archive replay mismatch: {sid}")

        baseline=baselines[sid]
        saved_for={}
        proof={"scenario_id":sid,"instance":row["instance"],"duration":row["duration"]}
        for strategy,method in (("Basic C",None),("C-H2","exact")):
            result=execute(case,event,method=method,confirm=False)
            fingerprint=stable(result["state"],result["moves"],result["decisions"],result["searches"])
            if fingerprint!=phase4_hashes[f"{strategy}|{sid}"]:
                raise ValueError(f"{strategy} differs from its frozen Phase 4 state/action log: {sid}")
            if strategy=="Basic C":
                if (result["state"]!=original or
                     [tuple(m[k] for k in ACTION_FIELDS) for m in result["moves"]]!=
                     [tuple(m[k] for k in ACTION_FIELDS) for m in actions]):
                    raise ValueError(f"Phase 4 fallback-disabled Basic C is not identical to Phase 2: {sid}")
            else:
                legacy=execute(case,event,method="legacy",confirm=False)
                if (result["state"],result["moves"],result["searches"])!=(
                       legacy["state"],legacy["moves"],legacy["searches"]):
                    raise ValueError(f"Fixed-budget exact/legacy candidate order or feasibility differs: {sid}")
            final=score(result["state"].replay)
            if (not final["integrity_ok"] or final["unserved"] or final["couriers"]!=baseline["couriers"]
                    or tuple(v.blocks for v in result["state"].replay.vehicles)!=
                       tuple(v.blocks for v in reference.replay.vehicles)):
                raise ValueError(f"Frozen replay integrity failed: {strategy}/{sid}")
            rescued=label_rescued(baseline,final)
            saved_for[strategy]=rescued
            distance=final["distance"]-baseline["distance"]
            for key,value in (("actual_rescued",len(rescued)),("tardiness",final["lateness_minutes"]),
                              ("extra_distance",distance),("on_time",final["served_on_time"])):
                aggregates[strategy][key]+=value
            proof[strategy]={"action_and_trajectory_fingerprint":fingerprint,
                             "rescued_ids":sorted(rescued),"moves":len(result["moves"]),
                             "tardiness":final["lateness_minutes"],"extra_distance":distance}
        first,second=(saved_for[k] for k in ("Basic C","C-H2"))
        retained+=len(first & second)
        new_h2+=len(second-first)
        lost_h2+=len(first-second)
        per_case.append(proof)
        if index%21==0:
            print(f"Frozen Development regressions: {index}/126",flush=True)
    for strategy,expected_count in (("Basic C",118),("C-H2",127)):
        actual=aggregates[strategy]
        if actual["actual_rescued"]!=expected_count:
            raise ValueError(f"Development reserve count changed for {strategy}")
        for current,column in (("tardiness","basic_tardiness"),("extra_distance","extra_distance"),("on_time","basic_on_time")):
            require_close(actual[current],float(archived[strategy][column]),f"{strategy}/{current}")
    if (retained,new_h2,lost_h2)!=(118,9,0):
        raise ValueError("C-H2 no longer reproduces the frozen rescue set relationship")
    summary={"status":"PASS","basic_phase2_and_phase4_cases":126,"c_h2_exact_phase4_cases":126,
             "fixed_budget_exact_legacy_cases":126,"held_out_strategy_runs":0,
             "strategy_totals":aggregates,"c_h2_common_with_basic":retained,
             "c_h2_additional_vs_basic":new_h2,"c_h2_lost_vs_basic":lost_h2,"timing_used_in_fingerprints":False}
    return summary,per_case


def verify_protection():
    existing=read(HERE/"protected_before.json")
    for rel,expected in existing["files"].items():
        if sha(WORKSPACE/rel)!=expected:
            raise ValueError(f"Pre-existing protected artifact changed: {rel}")
    repo=WORKSPACE/"ML-Project-c-upload"
    def git(*args):
        return subprocess.check_output(["git","-C",str(repo),*args]).decode().strip()
    if git("rev-parse","HEAD")!=existing["git_head"] or git("status","--porcelain=v1","--untracked-files=all"):
        raise ValueError("Original Git checkout is different")
    git("diff","--exit-code","HEAD","--")
    git("diff","--check")
    return {"status":"PASS","matched_sha256_files":len(existing["files"]),"git_head":existing["git_head"],
            "git_status":git("status","--short","--branch"),"historical_bundle_counts":existing["historic_bundle_hashes_verified"]}


def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("--freeze",required=True,type=Path)
    parser.add_argument("--out",required=True,type=Path)
    parser.add_argument("--upstream",type=Path,default=DEFAULT_UPSTREAM)
    args=parser.parse_args()
    args.out.mkdir(parents=True,exist_ok=False)
    bundle,part,old_manifest,rows=load_frozen(args.upstream)
    verify_input_files(bundle,part,old_manifest,args.freeze)
    cases={name:bundle.case(name) for name in bundle.names}
    test_counts={}
    for parent,level,count in ((MEMBER,1,18),(MEMBER/"phase2",2,23),(MEMBER/"phase3",3,18),(PHASE4,4,16)):
        source=parent/f"test_phase{level}.py"
        sink=(args.out/f"unit_phase{level}.json").resolve()
        subprocess.run([sys.executable,"-X","utf8","-B",str(source),"--report",str(sink)],check=True)
        result=read(sink)
        if not result["success"] or result["tests_run"]!=count:
            raise ValueError(f"Phase {level} test suite no longer matches the frozen count")
        test_counts[f"phase{level}"]=count
    non_policy=regression(bundle,old_manifest,cases)
    if non_policy["total"]!=224 or non_policy["strategy_invoked_for_held_out"]:
        raise ValueError("Unexpected scope of the no-policy regression")
    write_json(args.out/"zero_transfer_regression.json",non_policy)
    exact=verify_snapshots({r["scenario_id"] for r in rows})
    write_json(args.out/"candidate_equivalence.json",exact)
    summary,cases_proof=verify_development(rows,cases)
    write_json(args.out/"development_regression.json",summary)
    write_json(args.out/"development_fingerprints.json",cases_proof)
    protection=verify_protection()
    write_json(args.out/"protection_verification.json",protection)
    write_json(args.out/"acceptance_status.json",{"status":"PASS_TECHNICAL_PHASE5A",
        "unit_tests":test_counts,"unit_total":sum(test_counts.values()),
        "no_policy_regression_cases":non_policy["total"],
        "development_cases_per_strategy":len(rows),"held_out_policy_runs":0,
        "formal_authorization":"awaiting_user_confirmation",
        "verified_manifest_hash_index_sha256":sha(args.freeze/"frozen_sha256.json")})
    print("Phase 5A verified. Original files:",protection["matched_sha256_files"],
          "| Held-out policy runs: 0",flush=True)


if __name__=="__main__":
    main()
