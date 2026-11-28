"""Run Basic C on the frozen development partition and verify Phase 1 identity."""
import argparse
from collections import Counter
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
import platform
import subprocess
import sys

HERE = Path(__file__).resolve().parent
PHASE1 = HERE.parent
sys.path.insert(0, str(PHASE1))

from evaluation import cohort, compare, summarize, summarize_diagnostics
from inputs import Bundle, DEFAULT_UPSTREAM, digest_json
from online import State, run_online
from replay import Block, TIME_TOLERANCE, simulate
from run import evaluate, frozen_inputs, stable_digest, write_csv, write_json
from scoring import SCORING_VERSION, score

P1_RESULTS = PHASE1 / "results" / "phase1_v1"


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def read_jsonl(path):
    with path.open(encoding="utf-8") as source:
        for line in source:
            yield json.loads(line)


def write_jsonl(path, rows):
    with path.open("x", encoding="utf-8", newline="\n") as out:
        for row in rows:
            out.write(json.dumps(row, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n")


def regression(bundle, manifest, cases):
    fingerprints = read_json(P1_RESULTS / "repeatability.json")["sha256_by_scenario"]
    archived = {}
    for filename in ("normal_reference.jsonl","delayed_baseline.jsonl"):
        for row in read_jsonl(P1_RESULTS / filename):
            row["score"]["late_order_tardiness"] = {int(k):v for k,v in row["score"]["late_order_tardiness"].items()}
            archived[row["scenario_id"]] = stable_digest(row)
    normal = {name:simulate(c.instance,c.routes) for name,c in cases.items()}
    checks = Counter()
    if set(archived) != set(fingerprints) or len(archived)!=224:
        raise ValueError("Frozen raw baseline coverage changed")
    for row in manifest["scenarios"]:
        case = cases[row["instance"]]
        phase2, decisions, moves, _ = run_online(case.instance, case.routes, row["event"], enabled=False)
        _, raw, phase1 = evaluate(row, case, normal[row["instance"]])
        fingerprint = fingerprints[row["scenario_id"]]
        if (archived[row["scenario_id"]] != fingerprint or stable_digest(raw) != fingerprint
                or phase2.replay != phase1 or decisions or moves or phase2.revision):
            raise ValueError(f"Phase 1 no-transfer regression failed for {row['scenario_id']}")
        checks["normal" if row["event"] is None else "delayed"] += 1
    return {"status":"PASS","counts":dict(checks),"total":sum(checks.values()),
            "phase1_archived_and_recreated_fingerprints_exact":True,
            "phase2_replay_equals_phase1_replay":True,"strategy_invoked_for_held_out":False,
            "criterion":"identical fixed route trajectory and score fingerprint, ignoring measured runtime"}


def raw_trace(state, metrics, original):
    vehicles = []
    for before, after in zip(original.replay.vehicles,state.replay.vehicles,strict=True):
        old = asdict(before)
        movements = asdict(after)
        vehicles.append({**movements,"original_customer_ids":old["initial_customer_ids"],
                         "actual_customer_ids":movements["initial_customer_ids"],
                         "actual_route":[0,*movements["initial_customer_ids"],0],
                         "cumulative_pickup_load":after.stops[-1].load_after,
                         "distance":sum(leg.distance for leg in after.legs)})
    return {"score":metrics,"vehicles":vehicles,"coordinates":{int(n["id"]):[n["x"],n["y"]] for n in state.replay.nodes}}


def development_only(bundle, manifest, cases, out):
    rows = manifest["scenarios"]
    development = {r["scenario_id"] for r in rows if r["split"]=="development"}
    normal = {r["instance"]:r for r in read_jsonl(P1_RESULTS/"normal_reference.jsonl") if r["scenario_id"] in development}
    baseline = {r["scenario_id"]:r for r in read_jsonl(P1_RESULTS/"delayed_baseline.jsonl") if r["scenario_id"] in development}
    delayed = [r for r in rows if r["scenario_id"] in development and r["event"] is not None]
    if (len(normal),len(delayed),len(baseline))!=(42,126,126):
        raise ValueError("The locked development partition must have 42 normal and 126 delayed cases")

    shared_cohorts = []
    for row in delayed:
        case = cases[row["instance"]]
        reference = State(simulate(case.instance,case.routes,Block.from_event(row["event"])))
        order_ids, history = cohort(reference,row["event"])
        shared_cohorts.append({"scenario_id":row["scenario_id"],"order_ids":sorted(order_ids),"history":history})
    write_jsonl(out/"frozen_risk_cohorts.jsonl",shared_cohorts)
    cohort_sha = sha256((out/"frozen_risk_cohorts.jsonl").read_bytes()).hexdigest()

    records, decisions, traces, labels, transfers = [], [], [], [], []
    clocks, repeatability = {}, {}
    for row, frozen in zip(delayed,shared_cohorts,strict=True):
        name, sid = row["instance"], row["scenario_id"]
        case, event = cases[name],row["event"]
        reference = State(simulate(case.instance,case.routes,Block.from_event(event)))
        if case.route_sha256 != row["initial_route_sha256"]:
            raise ValueError(f"Plan hash differs for {sid}")
        state, logs, moves, timings = run_online(case.instance,case.routes,event)
        if (state,logs,moves) != run_online(case.instance,case.routes,event)[:3]:
            raise ValueError(f"Nondeterministic Basic C outputs for {sid}")
        if tuple((v.vehicle_id,v.blocks) for v in state.replay.vehicles) != tuple(
                (v.vehicle_id,v.blocks) for v in reference.replay.vehicles):
            raise ValueError(f"Active vehicle pool or block changed for {sid}")
        b = baseline[sid]["score"]
        c = score(state.replay)
        if not c["integrity_ok"] or c["unserved"] or c["couriers"]!=b["couriers"]:
            raise ValueError(f"Final plan integrity check failed for {sid}: {c}")
        metrics, analysis = compare(row,normal[name]["score"],b,c,set(frozen["order_ids"]),frozen["history"],logs,moves,timings)
        trace = raw_trace(state,c,reference)
        repeatability[sid] = digest_json({"decisions":logs,"moves":moves,"trace":trace})
        records.append(metrics)
        labels.append(analysis)
        clocks[sid] = timings
        decisions.append({"scenario_id":sid,"instance":name,"duration":row["duration"],"decisions":logs})
        transfers.extend({"scenario_id":sid,"instance":name,"duration":row["duration"],**move} for move in moves)
        traces.append({**row,**trace})
    grouped = summarize(records,clocks)
    write_csv(out/"paired_metrics.csv",records)
    write_csv(out/"summary.csv",grouped)
    write_json(out/"summary.json",grouped)
    write_json(out/"diagnostics_summary.json",summarize_diagnostics(decisions,labels))
    write_jsonl(out/"diagnostics_by_order.jsonl",labels)
    write_jsonl(out/"decisions_and_candidates.jsonl",decisions)
    write_jsonl(out/"transfers.jsonl",transfers)
    write_jsonl(out/"development_traces.jsonl",traces)
    write_json(out/"decision_runtime_seconds.json",clocks)
    write_json(out/"repeatability.json",{"matches":len(repeatability),"sha256_by_scenario":repeatability})
    return cohort_sha


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream",type=Path,default=DEFAULT_UPSTREAM)
    parser.add_argument("--out",type=Path,required=True)
    args = parser.parse_args()
    args.out = args.out.resolve()
    args.out.mkdir(parents=True,exist_ok=False)
    bundle = Bundle(args.upstream)
    part,manifest = frozen_inputs(bundle,PHASE1/"manifests")
    cases = {name:bundle.case(name) for name in bundle.names}
    subprocess.run([sys.executable,"-X","utf8","-B",str(PHASE1/"test_phase1.py"),"--report",
                   str(args.out/"phase1_unit_tests.json")],check=True)
    subprocess.run([sys.executable,"-X","utf8","-B",str(HERE/"test_phase2.py"),"--report",
                   str(args.out/"phase2_unit_tests.json")],check=True)
    report = regression(bundle,manifest,cases)
    write_json(args.out/"phase1_regression.json",report)
    print(f"Phase 1 regression passed: {report['total']} scenarios",flush=True)
    cohort_sha = development_only(bundle,manifest,cases,args.out)
    from eta import HOLD_ESTIMATE, INTERVAL
    write_json(args.out/"provenance.json",{
        "version":"basic-c-v1","observation":"0.2-phase2","scoring":SCORING_VERSION,
        "time_tolerance":TIME_TOLERANCE,"development_instances":42,"delayed_pairs":126,
        "held_out_policy_runs":0,"decision_interval":INTERVAL,"fixed_remaining_hold_eta":HOLD_ESTIMATE,
        "shared_cohort":"Union of eligible predicted-late donor orders at start, 10-unit polls, and release on matched fixed baseline",
        "distance_ties":"Within 1e-7 of global minimum, then lexical vehicle ID and numeric insertion index",
        "manifests":{"scenarios_sha256":digest_json(manifest),"split_sha256":digest_json(part)},
        "phase1_dependencies_sha256":sha256((PHASE1/"dependency_lock.json").read_bytes()).hexdigest(),
        "p1_provenance_sha256":sha256((P1_RESULTS/"provenance.json").read_bytes()).hexdigest(),
        "phase2_code_sha256":{p.name:sha256(p.read_bytes()).hexdigest() for p in sorted(HERE.glob("*.py"))},
        "frozen_risk_cohorts_sha256":cohort_sha,"python":sys.version,"platform":platform.platform()})
    print(f"Basic C development evaluation complete: 126 pairs in {args.out}",flush=True)


if __name__ == "__main__":
    main()
