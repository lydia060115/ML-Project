"""Enhanced C policy variants on the shared Phase 2 observable state."""
from dataclasses import asdict
import json
from pathlib import Path
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parent
PHASE1 = ROOT.parent
sys.path.insert(0,str(PHASE1))
sys.path.insert(0,str(PHASE1/"phase2"))

from eta import predict, predicted_start, risk
from joint import Joint, apply_joint, local_options, reorder
from online import State, apply, event_risks, public_state, ticks
from policy import Proposal, choose
from replay import Block, TIME_TOLERANCE, simulate

CONFIG = json.loads((ROOT/"config.json").read_text(encoding="utf-8"))
VARIANTS = tuple(CONFIG["variants"])


def pool(public):
    return {courier["vehicle_id"]:courier for courier in public["couriers"]}


def active_risks(public, source):
    donor = pool(public)[source]
    return [{"order_id":order,"predicted_service_start":start,"due":public["nodes"][order]["due"],
             "tardiness":start-public["nodes"][order]["due"],"original_position":idx,
             "locked":order in donor["locked_ids"]}
            for idx,(order,start) in enumerate(event_risks(public,donor))
            if risk(public,order,start)]


def order_rank(entry, variant):
    order = (-entry["tardiness"],entry["due"],entry["original_position"],entry["order_id"])
    return order if variant=="C-Risk" else (entry["V_i"],entry["F_i"],*order)


def feasible_rows(public, source, *, local=False):
    donor = pool(public)[source]
    results = []
    for entry in active_risks(public,source):
        order = entry["order_id"]
        candidates, scans, simple_count, n = [], [], 0, 0
        if not entry["locked"] and order in donor["pending_ids"] and order not in public["transferred_ids"]:
            n, candidates, _ = choose(public,donor,order)
            simple_count = sum(item["feasible"] for item in candidates)
            if local and not simple_count:
                additions, scans = local_options(public,donor,order,CONFIG["joint_candidates_per_order_vehicle"])
                candidates.extend(additions)
        good = [item for item in candidates if item["feasible"]]
        results.append({**entry,"candidate_couriers":n,"candidates":candidates,"simple_feasible":simple_count,
                        "joint_scans":scans,"V_i":len({c["receiver_id"] for c in good}),"F_i":len(good)})
    return results


def cheapest(candidates):
    floor = min(c["distance_delta"] for c in candidates)
    return min((c for c in candidates if c["distance_delta"]<=floor+TIME_TOLERANCE),
               key=lambda c:(c["receiver_id"],c["insert_at"]))


def in_budget(candidates):
    floor = min(c["distance_delta"] for c in candidates)
    boundary = floor + CONFIG["slack_relative_distance_budget"]*abs(floor)
    return [c for c in candidates if c["distance_delta"]<=boundary+TIME_TOLERANCE]


def new_tail(receiver, order, candidate):
    pending = receiver["pending_ids"]
    if candidate.get("operation"):
        pending = reorder(pending,candidate["operation"],candidate["from_index"],candidate["to_index"])
    pos = candidate["insert_at"]
    return [*pending[:pos],order,*pending[pos:]]


def slack_value(public, vehicle, forecast):
    depot_margin = public["nodes"][0]["due"]-forecast.return_at
    orders = {s.order_id:s.deadline-s.service_started_at for s in forecast.stops}
    for order in vehicle["locked_ids"]:
        start = predicted_start(public,vehicle,forecast,order)
        orders[order] = public["nodes"][order]["due"]-start
    return {"min_slack":min(depot_margin,*orders.values()) if orders else depot_margin,
            "depot_slack":depot_margin,"order_slack":orders}


def details(public, donor, receiver, order, candidate):
    before_donor, before_receiver = predict(public,donor),predict(public,receiver)
    after_donor = predict(public,donor,[i for i in donor["pending_ids"] if i!=order])
    tail = new_tail(receiver,order,candidate)
    after_receiver = predict(public,receiver,tail)
    def indicators(a,b):
        late = [s.service_started_at-s.deadline for s in (*a.stops,*b.stops)
                if s.service_started_at>s.deadline+TIME_TOLERANCE]
        return dict(on_time=len(a.stops)+len(b.stops)-len(late),tardiness=sum(late))
    return {"receiver_before":slack_value(public,receiver,before_receiver),
            "receiver_after":slack_value(public,receiver,after_receiver),"receiver_suffix_after":tail,
            "donor_service_before":before_donor.starts,"donor_service_after":after_donor.starts,
            "donor_depot_before":before_donor.return_at,"donor_depot_after":after_donor.return_at,
            "receiver_depot_before":before_receiver.return_at,"receiver_depot_after":after_receiver.return_at,
            "target_slack":public["nodes"][order]["due"]-after_receiver.starts[order],
            "prediction_before":indicators(before_donor,before_receiver),
            "prediction_after":indicators(after_donor,after_receiver)}


def select(public, donor, entry, variant):
    feasible = [c for c in entry["candidates"] if c["feasible"]]
    base = cheapest(feasible)
    if variant not in ("C-S2","C-S3"):
        return base, base
    receivers = pool(public)
    for candidate in feasible:
        receiver = receivers[candidate["receiver_id"]]
        candidate["slack_info"] = details(public,donor,receiver,entry["order_id"],candidate)
    budget = in_budget(feasible)
    peak = max(c["slack_info"]["receiver_after"]["min_slack"] for c in budget)
    selected = min((c for c in budget if c["slack_info"]["receiver_after"]["min_slack"]>=peak-TIME_TOLERANCE),
                   key=lambda c:(c["distance_delta"],c["receiver_id"],c["insert_at"]))
    return selected,base


def available_resources(public, source, orders):
    couriers = pool(public)
    donor = couriers[source]
    resources = {}
    forecast = predict(public,donor)
    for order in orders:
        if order not in donor["pending_ids"] or not risk(public,order,forecast.starts[order]):
            continue
        _,cases,_ = choose(public,donor,order)
        resources[order] = sorted({c["receiver_id"] for c in cases if c["feasible"]})
    return resources


def hypothetical(public, source, order, candidate):
    """Apply the route assignments to public state only; no truth enters lookahead."""
    target = candidate["receiver_id"]
    snapshot = dict(public)
    snapshot["couriers"] = []
    for old in public["couriers"]:
        vehicle = old["vehicle_id"]
        courier = dict(old)
        if vehicle==source:
            tail = [i for i in old["pending_ids"] if i!=order]
        elif vehicle==target:
            tail = new_tail(old,order,candidate)
        else:
            tail = old["pending_ids"]
        courier["pending_ids"] = tail
        if vehicle in (source,target):
            courier["remaining_route"] = [*courier["locked_ids"],*tail,0]
        snapshot["couriers"].append(courier)
    return snapshot


def simulate_variant(instance,routes,event,variant,emit=None):
    if variant not in VARIANTS:
        raise ValueError(f"Unknown Enhanced variant {variant}")
    state = State(simulate(instance,routes,Block.from_event(event)))
    transfers, timings = [], []
    for at in ticks(event):
        started = perf_counter()
        batches = []
        public = public_state(state,at)
        notice = public["events"][-1]
        source = notice["affected_vehicle_id"]
        while True:
            donor = pool(public)[source]
            entries = feasible_rows(public,source,local=variant=="C-S3")
            feasible = sorted((e for e in entries if e["V_i"]),key=lambda e:order_rank(e,variant))
            batch = {"at":at,"notice":notice,"revision":state.revision,"risks":entries,
                     "rank":[e["order_id"] for e in feasible],
                     "risk_rank":[e["order_id"] for e in sorted(feasible,key=lambda e:order_rank(e,"C-Risk"))]}
            batches.append(batch)
            if not feasible:
                break
            entry = feasible[0]
            order = entry["order_id"]
            selected, shortest = select(public,donor,entry,variant)
            receiver=pool(public)[selected["receiver_id"]]
            if selected.get("operation"):
                action=Joint(state.revision,order,source,selected["receiver_id"],selected["insert_at"],
                             selected["operation"],selected["from_index"],selected["to_index"])
                successor = apply_joint(state,at,action)
            else:
                action=Proposal(state.revision,order,source,selected["receiver_id"],selected["insert_at"])
                successor = apply(state,at,action)
            batch["selected"] = {"order_id":order,"candidate":selected}
            selected_details = details(public,donor,receiver,order,selected)
            move={**asdict(action),"decided_at":at,"revision_after":successor.revision,
                  "extra_remaining_distance":selected["distance_delta"],"distance_premium":selected["distance_delta"]-shortest["distance_delta"],
                  "V_i":entry["V_i"],"F_i":entry["F_i"],"risk_rank":batch["risk_rank"],
                  "shortest_choice":{k:shortest.get(k) for k in ("receiver_id","insert_at","distance_delta","operation","from_index","to_index")},
                  "source_suffix_before":donor["pending_ids"],"receiver_suffix_before":receiver["pending_ids"],
                  "locked_receiver_orders":receiver["locked_ids"],"forecast":selected_details}
            shifted = selected != shortest
            move["differs_from_shortest"] = shifted
            move["shortest_min_slack"] = (shortest.get("slack_info") or {}).get("receiver_after",{}).get("min_slack")
            if shifted and variant in ("C-S2","C-S3"):
                others = [e["order_id"] for e in entries if e["order_id"]!=order]
                actual = available_resources(hypothetical(public,source,order,selected),source,others)
                alternative = available_resources(hypothetical(public,source,order,shortest),source,others)
                move["post_choice_resources"]={"slack_choice":actual,"shortest_choice":alternative}
            transfers.append(move)
            state = successor
            public = public_state(state,at)
        timings.append(perf_counter()-started)
        if emit:
            for batch in batches:
                emit(batch)
    return state,transfers,timings
