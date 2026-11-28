"""Phase 5A only: freeze existing algorithms and offline event manifests."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from hashlib import file_digest
from importlib.metadata import version
from pathlib import Path
import json
import platform
import sys

HERE = Path(__file__).resolve().parent
MEMBER = HERE.parent
WORKSPACE = MEMBER.parents[1]
PHASE4 = MEMBER / "phase4"
sys.path.insert(0, str(PHASE4))

from run_phase4 import load_frozen, DEFAULT_UPSTREAM
from eta import HOLD_ESTIMATE, INTERVAL
from inputs import digest_json
from replay import TIME_TOLERANCE, simulate
from run import write_json
from scoring import SCORING_VERSION

HELD_OUT = ("C104", "C108", "C204", "C207", "R106", "R108", "R112",
            "R201", "R206", "R208", "RC104", "RC106", "RC202", "RC204")
SEEDS = (2, 3, 4, 5)
DURATIONS = (30.0, 60.0, 120.0)
VERSION = "solomon-member-c-phase5a-v1"
BOOTSTRAP = {"seed": 4204, "iterations": 2000, "confidence": 0.95, "unit": "instance",
             "strata": "Solomon instance family", "analyses": "A and B kept separate"}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def sha(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def make_anchor(bundle, case, normal, level, seed):
    # This uses D's travel_table + block_plan, in the original random call order.
    block = bundle.d_block(case, float(level), seed)
    vehicle_index, stop_index = block["route"], block["after_stops"]
    trace = normal.vehicles[vehicle_index]
    visit = trace.stops[stop_index]
    b_visit = case.saved["route_details"][vehicle_index]["visits"][stop_index]
    b_service = case.instance["nodes"][case.routes[vehicle_index][stop_index+1]]["service"]
    if (block["minutes"] != float(level) or visit.order_id != b_visit["node_id"]
            or abs(visit.service_finished_at - (b_visit["service_start"] + b_service)) > TIME_TOLERANCE):
        raise ValueError("D's event anchor does not align with the frozen B prefix")
    return {"affected_vehicle_id": trace.vehicle_id, "route_index": vehicle_index,
            "after_stops": stop_index, "station_id": visit.order_id,
            "occurred_at": visit.service_finished_at,
            "after_final_customer": stop_index == len(trace.stops)-1}


def scenario(common, study, seed, level, anchor=None):
    event = None
    identity = None
    fingerprint = None
    if anchor is not None:
        event = {"family": "courier_block", "seed": seed, **anchor,
                 "duration": level, "released_at": anchor["occurred_at"]+level}
        identity = {k: common[k] for k in ("instance", "initial_route_sha256", "instance_sha256")}
        identity.update({k: event[k] for k in ("family", "affected_vehicle_id", "route_index",
                                               "after_stops", "station_id", "occurred_at",
                                               "duration", "released_at")})
        fingerprint = digest_json(identity)
    scenario_id = "p5-" + digest_json([VERSION, study, common["instance"], seed, level,
                                      common["initial_route_sha256"]])[:24]
    return {**common, "scenario_id": scenario_id, "experiment": study, "seed": seed, "duration": level,
            "policy_reference": "normal_reference" if event is None else "delayed_baseline",
            "d_anchor_level": (60.0 if study=="B" else level) if event is not None else None,
            "physical_event_sha256": fingerprint, "event": event}, identity


def manifests(bundle, partition, previous_manifest):
    held_out = {r["instance"]: r for r in partition["instances"] if r["split"] == "held_out"}
    if tuple(sorted(held_out)) != tuple(sorted(HELD_OUT)):
        raise ValueError("Held-out assignments differ from the frozen Phase 1 instances")
    normal_rows, a_rows, b_rows = [], [], []
    events = {}
    for name in HELD_OUT:
        case = bundle.case(name)
        normal = simulate(case.instance, case.routes)
        common = {**held_out[name], "initial_route_sha256": case.route_sha256,
                  "instance_sha256": case.input_sha256, "deployed_vehicles": len(case.routes),
                  "initial_plan_blob": previous_manifest["plan_blob"],
                  "d_commit": previous_manifest["d_commit"]}
        normal_rows.append(scenario(common, "normal", None, 0.0)[0])
        for seed in SEEDS:
            anchors = {level: make_anchor(bundle, case, normal, level, seed) for level in DURATIONS}
            for level in DURATIONS:
                for study, anchor, rows in (("A", anchors[level], a_rows), ("B", anchors[60.0], b_rows)):
                    row, identity = scenario(common, study, seed, level, anchor)
                    rows.append(row)
                    key = row["physical_event_sha256"]
                    physical = events.setdefault(key, {"physical_event_sha256": key, "identity": identity, "scenarios": []})
                    if physical["identity"] != identity:
                        raise ValueError("Physical event fingerprint collision")
                    physical["scenarios"].append({k: row[k] for k in ("scenario_id", "experiment", "seed", "duration")})
    summary = validate(normal_rows, a_rows, b_rows, events)
    return normal_rows, a_rows, b_rows, events, summary


def validate(normal, a, b, events):
    if [len(rows) for rows in (normal,a,b)] != [14,168,168]:
        raise ValueError("Expected 14 normal and 168 events in each delayed experiment")
    if len({r["scenario_id"] for r in (*normal,*a,*b)}) != 350:
        raise ValueError("Expected 350 distinct scenario IDs")
    left = {(r["instance"],r["seed"],r["duration"]):r for r in a}
    right = {(r["instance"],r["seed"],r["duration"]):r for r in b}
    if (set(left)!=set(right) or set(left)!={(name,seed,d) for name in HELD_OUT for seed in SEEDS for d in DURATIONS}
            or set(r["instance"] for r in normal)!=set(HELD_OUT)):
        raise ValueError("Experiment cells differ from the locked rectangular design")
    cohort = ("affected_vehicle_id","route_index","after_stops","station_id","occurred_at","after_final_customer")
    for name in HELD_OUT:
        for seed in SEEDS:
            a60, b60 = left[name,seed,60.0], right[name,seed,60.0]
            if a60["physical_event_sha256"] != b60["physical_event_sha256"] or a60["event"] != b60["event"]:
                raise ValueError("A60 and B60 must be the same physical event for the same instance and seed")
            for level in DURATIONS:
                here = right[name,seed,level]["event"]
                if any(here[k]!=b60["event"][k] for k in cohort):
                    raise ValueError("B must hold vehicle, station and occurrence time fixed")
    for row in (*a,*b):
        event = row["event"]
        if not (event["after_stops"]>=0 and event["duration"]==row["duration"]
                and event["released_at"]==event["occurred_at"]+row["duration"]):
            raise ValueError("Malformed event timing")
        entry = events[row["physical_event_sha256"]]
        if digest_json(entry["identity"])!=entry["physical_event_sha256"]:
            raise ValueError("Invalid physical event hash")
    a_keys, b_keys = ({r["physical_event_sha256"] for r in rows} for rows in (a,b))
    common = a_keys & b_keys
    by_duration = {}
    for level in DURATIONS:
        ka = {r["physical_event_sha256"] for r in a if r["duration"]==level}
        kb = {r["physical_event_sha256"] for r in b if r["duration"]==level}
        by_duration[str(int(level))] = {"A_unique": len(ka), "B_unique": len(kb),
                                       "shared_unique": len(ka & kb), "union_unique": len(ka | kb)}
    pairs, same_seed, by_pair_duration = 0, 0, Counter()
    for key in common:
        members = events[key]["scenarios"]
        for first in (x for x in members if x["experiment"]=="A"):
            for second in (x for x in members if x["experiment"]=="B"):
                pairs += 1
                same_seed += first["seed"] == second["seed"]
                by_pair_duration[str(int(first["duration"]))] += 1
    return {"normal_reference_scenarios": len(normal), "A_delayed_scenarios": len(a), "B_delayed_scenarios": len(b),
            "A_unique_physical_events":len(a_keys), "B_unique_physical_events":len(b_keys),
            "cross_experiment_shared_unique_physical_events":len(common),
            "union_unique_physical_events":len(a_keys | b_keys),
            "within_A_duplicate_records":len(a)-len(a_keys), "within_B_duplicate_records":len(b)-len(b_keys),
            "cross_experiment_scenario_pairs":pairs, "cross_experiment_same_seed_pairs":same_seed,
            "cross_experiment_cross_seed_pairs":pairs-same_seed,
            "expected_A60_B60_same_seed_pairs":56, "cross_experiment_pairs_by_duration":dict(by_pair_duration),
            "A_final_customer_events":sum(r["event"]["after_final_customer"] for r in a),
            "B_final_customer_events":sum(r["event"]["after_final_customer"] for r in b),
            "physical_events_by_duration":by_duration,
            "status":"PASS", "held_out_reassignment_strategy_runs":0}


def freeze_record(bundle, part, old_manifest):
    source = PHASE4 / "results" / "refinement_v1"
    chosen = read(source/"h2_selection.json")["chosen"]
    phase4 = read(PHASE4/"config.json")
    if (chosen, INTERVAL, HOLD_ESTIMATE, phase4["joint_legacy_cap"], SCORING_VERSION, TIME_TOLERANCE) != (
            "exact", 10, 30, 200, "c-dynamic-v1", 1e-7):
        raise ValueError("Phase 5 must use the exact frozen Phase 4 strategy and shared protocol")
    return {"version": VERSION, "phase": "5A", "evaluation_state":"pending_explicit_user_confirmation",
            "strategy_implementations": {
               "Basic C":{"entry_point":"phase4/hybrid.py:execute","method":None,"confirm":False,
                          "action_space":"fixed recipient order, ordinary feasible insertion"},
               "C-H2":{"entry_point":"phase4/hybrid.py:execute","method":"exact","confirm":False,
                        "action_space":"Basic-first, then one Relocate/Swap only in unlocked recipient suffix",
                        "phase4_alias":"C-H1-exact","joint_limit_per_order_vehicle":200,
                        "exact_pruned_candidates_charge_limit":True,"requires_group_reorder_approval":True}},
            "normal_and_delayed_baseline":"existing phase1 replay.simulate with no policy",
            "tie_break":{"objective":"two vehicles minimum distance increment",
                         "distance_tolerance":TIME_TOLERANCE,"then":["vehicle ID","insertion index"]},
            "protocol":{"globally_fixed_vehicle_pool":True,"only_original_blocked_donor":True,"max_transfers_per_order":1,
                        "locked_actions":["executed history","current service","waiting","next stop in transit","depot return"],
                        "reactivate_returned":False,"picked_load_until_depot":True,
                        "decision_tick_interval":INTERVAL,"nominal_remaining_hold":HOLD_ESTIMATE,
                        "release_order":"actual update before one decision; coalesce matching poll",
                        "scoring_version":SCORING_VERSION,"time_tolerance":TIME_TOLERANCE,
                        "late_basis":"service_start","depot_excess":"counted separately",
                        "fixed_policy_observable_schema":"0.2-phase2"},
            "seeds":list(SEEDS),"durations":list(DURATIONS),"held_out":list(HELD_OUT),
            "bootstrap":BOOTSTRAP,"commits":bundle.lock["commits"],"plan_blob":old_manifest["plan_blob"],
            "phase1_split_digest":digest_json(part),"phase1_development_manifest_digest":digest_json(old_manifest),
            "environment":{"python":sys.version,"platform":platform.platform(),"jsonschema":version("jsonschema"),
                           "matplotlib":version("matplotlib")}}


def inputs_lock(bundle):
    paths = [WORKSPACE/"PHASE0_DISPATCH_AUDIT.md", MEMBER/"dependency_lock.json",
             MEMBER/"PHASE1_DISPATCH_REPORT.md", MEMBER/"manifests"/"scenarios.json",
             MEMBER/"manifests"/"instance_split.json", MEMBER/"schemas"/"dispatch_v0_1.json",
             MEMBER/"phase2"/"PHASE2_BASIC_C_REPORT.md", MEMBER/"phase3"/"PHASE3_ENHANCED_C_REPORT.md",
             MEMBER/"phase3"/"COUNTERFACTUAL_DIAGNOSIS.md", MEMBER/"phase4"/"PHASE4_REFINEMENT_REPORT.md",
             PHASE4/"PHASE5_PREREGISTRATION_DRAFT.md", PHASE4/"output_sha256.json"]
    for directory in (MEMBER,MEMBER/"phase2",MEMBER/"phase3",PHASE4):
        paths.extend(directory.glob("*.py"))
        if (directory/"config.json").is_file():
            paths.append(directory/"config.json")
    for rel in ("phase1_v1/normal_reference.jsonl","phase1_v1/delayed_baseline.jsonl","phase1_v1/repeatability.json"):
        paths.append(MEMBER/"results"/rel)
    for rel in ("frozen_risk_cohorts.jsonl","repeatability.json","provenance.json"):
        paths.append(MEMBER/"phase2"/"results"/"basic_v1"/rel)
    for rel in ("fingerprints.json","frozen_public_snapshot_proofs.jsonl","backward_compatibility.json",
                "h2_selection.json","summary.csv","order_diagnostics.jsonl","provenance.json"):
        paths.append(PHASE4/"results"/"refinement_v1"/rel)
    workspace_files = {path.relative_to(WORKSPACE).as_posix(): sha(path) for path in sorted(set(paths))}
    upstream = {}
    for rel, meta in bundle.lock["files"].items():
        current = sha(bundle.root/rel)
        if current not in (meta["snapshot_sha256"], meta["git_content_sha256"]):
            raise ValueError(f"Phase 5 requires frozen upstream bytes for {rel}")
        upstream[rel] = {"snapshot_sha256":current,"git_content_sha256":meta["git_content_sha256"],
                         "git_blob":meta["git_blob"],"source_ref":meta["source_ref"]}
    return {"workspace_sha256":workspace_files,"upstream_snapshot_root":str(bundle.root),
            "upstream_sha256":upstream,"sha256_algorithm":"SHA-256 over file bytes"}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--upstream", type=Path, default=DEFAULT_UPSTREAM)
    args=parser.parse_args()
    bundle,part,old_manifest,_=load_frozen(args.upstream)
    normal,a,b,events,summary=manifests(bundle,part,old_manifest)
    if (normal,a,b,events,summary)!=manifests(bundle,part,old_manifest):
        raise ValueError("Offline manifest generation is not deterministic")
    record=freeze_record(bundle,part,old_manifest)
    lock=inputs_lock(bundle)
    args.out.mkdir(parents=True,exist_ok=False)
    for name,payload in (("normal_reference.json",normal),("experiment_A.json",a),
                         ("experiment_B.json",b),("physical_event_map.json",list(events.values())),
                         ("event_counts.json",summary),("strategy_freeze.json",record),
                         ("input_sha256.json",lock)):
        write_json(args.out/name,payload)
    manifest_sha={p.name:sha(p) for p in sorted(args.out.glob("*.json"))}
    write_json(args.out/"frozen_sha256.json",{"files":manifest_sha, "frozen_offline":True,
        "generation_script_sha256":sha(Path(__file__)), "held_out_policy_runs":0,
        "repeated_event_manifest_generation_equal":True})
    print(json.dumps(summary,ensure_ascii=False,indent=2),flush=True)


if __name__=="__main__":
    main()

