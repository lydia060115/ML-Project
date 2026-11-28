"""Pre-experiment, bounded counterfactuals from Basic C's public snapshots."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from hashlib import sha256
import gzip
import io
import json
from pathlib import Path

from enhanced import CONFIG, PHASE1, available_resources, cheapest, feasible_rows, hypothetical, pool
from eta import predict, risk
from inputs import Bundle, DEFAULT_UPSTREAM
from joint import local_options
from online import State, apply, public_state, ticks
from policy import Proposal
from replay import Block, simulate
from run import frozen_inputs, write_json
from run_phase2 import read_jsonl

ARCHIVE = PHASE1/"phase2"/"results"/"basic_v1"


def still_at_risk(public, source, order):
    giver = pool(public)[source]
    projection = predict(public,giver)
    return order in giver["pending_ids"] and risk(public,order,projection.starts[order])


def first_actions(entries):
    for entry in entries:
        good = [c for c in entry["candidates"] if c["feasible"]]
        if good:
            yield entry["order_id"],cheapest(good),good


def probe_order(public, source, entries):
    valid = list(first_actions(entries))
    if len(valid)<2:
        return None
    original, immediate, alternatives = valid[0]
    ids = [order for order,_,_ in valid]
    resource_before = available_resources(public,source,ids)
    branches = []
    for order, winner, _ in valid:
        for c in ([winner,*[a for a in alternatives if a!=winner]] if order==original else [winner]):
            branch = hypothetical(public,source,order,c)
            others = [i for i in ids if i!=order]
            followups = available_resources(branch,source,others)
            still_risky = [i for i in others if still_at_risk(branch,source,i)]
            unique_lost = [i for i in still_risky if resource_before[i]==[c["receiver_id"]] and not followups.get(i)]
            branches.append({"first_order":order,"first_candidate":c,"still_risky":still_risky,
                             "followup_feasible":followups,"lost_unique_receiver_orders":unique_lost,
                             "can_make_second_move":any(followups.values())})
    basic = branches[0]
    order_improves = not basic["can_make_second_move"] and any(
        b["first_order"]!=original and b["can_make_second_move"] for b in branches)
    receiver_improves = not basic["can_make_second_move"] and any(
        b["first_order"]==original and b["can_make_second_move"] for b in branches[1:])
    prevents_unique_loss = sorted({i for i in basic["lost_unique_receiver_orders"]
                                  if any(b["first_order"]==i or b["followup_feasible"].get(i) for b in branches[1:])})
    return {"initial_resources":resource_before,"basic_first":basic,"branches":branches,
            "order_switch_enables_second":order_improves,
            "insertion_switch_enables_second":receiver_improves,
            "protected_unique_orders_in_alternative":prevents_unique_loss}


def sink(path):
    """Deterministic compressed JSONL writer."""
    raw = path.open("xb")
    raw_stream = gzip.GzipFile(fileobj=raw,mode="wb",filename="",mtime=0,compresslevel=2)
    class Stream(io.TextIOWrapper):
        def close(self):
            try:
                super().close()
            finally:
                raw.close()
    return Stream(raw_stream,encoding="utf-8",newline="\n")


def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--upstream",type=Path,default=DEFAULT_UPSTREAM)
    args=parser.parse_args()
    out=args.out
    out.mkdir(parents=True,exist_ok=False)
    bundle=Bundle(args.upstream)
    _,manifest=frozen_inputs(bundle,PHASE1/"manifests")
    rows=[r for r in manifest["scenarios"] if r["split"]=="development" and r["event"]]
    if len(rows)!=126:
        raise ValueError("Frozen Development manifest changed")
    moves=defaultdict(list)
    for t in read_jsonl(ARCHIVE/"transfers.jsonl"):
        moves[t["scenario_id"],t["decided_at"]].append(t)
    counts=Counter()
    witness={}
    with sink(out/"branches.jsonl.gz") as stream:
        for row in rows:
            sid, event = row["scenario_id"],row["event"]
            case=bundle.case(row["instance"])
            state=State(simulate(case.instance,case.routes,Block.from_event(event)))
            source=event["affected_vehicle_id"]
            for at in ticks(event):
                public=public_state(state,at)
                if (counts["multi_snapshots"]<CONFIG["counterfactual_multi_tick_limit"]
                        or counts["local_probes"]<CONFIG["counterfactual_local_probe_limit"]):
                    options=feasible_rows(public,source)
                    meta={**{k:row[k] for k in ("scenario_id","instance","duration")},"at":at,"snapshot":public}
                    if counts["multi_snapshots"]<CONFIG["counterfactual_multi_tick_limit"]:
                        branch=probe_order(public,source,options)
                        if branch is not None:
                            counts["multi_snapshots"]+=1
                            for field in ("order_switch_enables_second","insertion_switch_enables_second","protected_unique_orders_in_alternative"):
                                if branch[field]:
                                    counts[field]+=1
                                    witness.setdefault(field,{"scenario_id":sid,"instance":row["instance"],"at":at,
                                                              "branch":branch})
                            stream.write(json.dumps({**meta,"kind":"order_and_recipient","results":branch},separators=(",",":"))+"\n")
                    if counts["local_probes"]<CONFIG["counterfactual_local_probe_limit"]:
                        for option in options:
                            if option["locked"] or option["F_i"]:
                                continue
                            candidate,scan=local_options(public,pool(public)[source],option["order_id"],
                                                         CONFIG["joint_candidates_per_order_vehicle"])
                            counts["local_probes"]+=1
                            counts["local_search_exhausted_receivers"]+=sum(s["exhausted"] for s in scan)
                            feasible=[c for c in candidate if c["feasible"]]
                            if feasible:
                                counts["local_probes_with_feasible_joint"]+=1
                                witness.setdefault("local_probe",{"scenario_id":sid,"instance":row["instance"],"at":at,
                                                                 "order_id":option["order_id"],"feasible":feasible})
                            stream.write(json.dumps({**meta,"kind":"local","order_id":option["order_id"],
                                                    "simple_feasible":0,"options":candidate,"scan":scan},
                                                   separators=(",",":"))+"\n")
                            if counts["local_probes"]>=CONFIG["counterfactual_local_probe_limit"]:
                                break
                for m in moves[sid,at]:
                    state=apply(state,at,Proposal(m["base_revision"],m["order_id"],m["source_id"],m["receiver_id"],m["insert_at"]))
    anchored = {"counts":dict(counts),"witnesses":witness,"bounded":True,
                "selection":"Frozen manifest order and first eligible opportunities; public forecasts only",
                "limitations":"Two actions at one timestamp; no inference of globally infeasible outcomes or actual final rescue",
                "config_sha256":sha256((Path(__file__).with_name("config.json")).read_bytes()).hexdigest()}
    write_json(out/"summary.json",anchored)
    print("Counterfactual diagnosis complete:",dict(counts),flush=True)


if __name__=="__main__":
    main()
