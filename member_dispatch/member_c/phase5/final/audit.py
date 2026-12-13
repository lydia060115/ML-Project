"""Final chronological and action-level audit, kept outside the strategy interface."""
from collections import Counter
from dataclasses import asdict
from math import isclose

from frozen import BASE
from online import State, apply, public_state
from joint import Joint, apply_joint
from policy import Proposal
from replay import Block, TIME_TOLERANCE, simulate

FORBIDDEN={"released_at","seed","duration","scenario_id","physical_event_sha256","future_service_time",
           "baseline_failure","experiment"}


def check_public(obj):
    if isinstance(obj,dict):
        if FORBIDDEN & obj.keys():
            raise ValueError(f"Private fields at policy boundary: {FORBIDDEN & obj.keys()}")
        for val in obj.values():
            check_public(val)
    elif isinstance(obj,(list,tuple)):
        for val in obj:
            check_public(val)


def audit_moves(case,event,result,include_snapshots=False):
    """Reapply exactly the logged actions and preserve each execution/commitment prefix."""
    replay=simulate(case.instance,case.routes,Block.from_event(event))
    state=State(replay)
    snapshots=[]
    by_time={}
    for action in result["moves"]:
        by_time.setdefault(action["decided_at"],[]).append(action)
    for tick in result["decisions"]:
        at=tick["at"]
        public=public_state(state,at)
        check_public(public)
        if include_snapshots:
            snapshots.append({"at":at,"when":"before","observable":public})
        for m in by_time.pop(at,[]):
            src,dst,order=m["source_id"],m["receiver_id"],m["order_id"]
            view={c["vehicle_id"]:c for c in public["couriers"]}
            if (src!=event["affected_vehicle_id"] or order not in view[src]["pending_ids"]
                    or not view[dst]["can_receive_more"] or order in state.transferred):
                raise ValueError("An action violated locks or vehicle eligibility")
            if m.get("operation"):
                new=apply_joint(state,at,Joint(m["base_revision"],order,src,dst,m["insert_at"],m["operation"],m["i"],m["j"]))
            else:
                new=apply(state,at,Proposal(m["base_revision"],order,src,dst,m["insert_at"]))
            before,after=({v.vehicle_id:v for v in s.replay.vehicles} for s in (state,new))
            if new.revision!=state.revision+1 or set(before)!=set(after):
                raise ValueError("Atomic revision or fixed fleet did not hold")
            for v in before:
                if v not in (src,dst) and before[v]!=after[v]:
                    raise ValueError("Unrelated vehicle was changed")
                n=len(view[v]["completed_ids"])+len(view[v]["locked_ids"])
                if (before[v].legs[:n]!=after[v].legs[:n] or before[v].stops[:n]!=after[v].stops[:n]
                        or before[v].blocks!=after[v].blocks):
                    raise ValueError("Committed route prefix or external block changed")
            state=new
            public=public_state(state,at)
            check_public(public)
        if include_snapshots:
            snapshots.append({"at":at,"when":"after","observable":public})
    if by_time or state!=result["state"]:
        raise ValueError("Action audit did not reconstruct final trajectory")
    return snapshots


def rescore(case,trace,metrics,event):
    """Recompute service, distance, fleet and load from generated route legs and frozen nodes."""
    instance=case.instance
    nodes={int(n["id"]):n for n in instance["nodes"]}
    slots={int(n["id"]):i for i,n in enumerate(instance["nodes"])}
    legs_matrix=instance["distance"]
    observed, late_ids, over_ids = [], {}, {}
    distance=0.0
    errors=[]
    def check(a,b,what):
        if not isclose(a,b,abs_tol=TIME_TOLERANCE,rel_tol=0.0):
            errors.append(what)
    for idx,vehicle in enumerate(trace.vehicles):
        if vehicle.vehicle_id!=f"b:{idx}" or len(vehicle.legs)!=len(vehicle.stops)+1:
            errors.append("fixed vehicle or leg count")
        blocked={b.after_stops:b for b in vehicle.blocks}
        expected_block=event is not None and vehicle.vehicle_id==event["affected_vehicle_id"]
        if len(blocked)!=int(expected_block):
            errors.append("block multiplicity")
        here=0
        clock=nodes[0]["ready"]
        load=0
        for j,leg in enumerate(vehicle.legs):
            dest=leg.to_node_id
            if leg.from_node_id!=here:
                errors.append("leg continuity")
            geometry=legs_matrix[slots[here]][slots[dest]]
            distance+=geometry
            check(leg.distance,geometry,"geometry")
            check(leg.departed_at,clock,"departure")
            arrival=clock+geometry
            check(leg.arrived_at,arrival,"arrival")
            node=nodes[dest]
            clock=max(arrival,node["ready"])
            if j==len(vehicle.legs)-1:
                if dest!=0:
                    errors.append("route ended outside depot")
                break
            stop=vehicle.stops[j]
            if stop.order_id!=dest or stop.vehicle_id!=vehicle.vehicle_id or dest==0:
                errors.append("customer identity")
            observed.append(stop.order_id)
            check(stop.arrived_at,arrival,"stop arrival")
            check(stop.service_started_at,clock,"service start")
            check(stop.deadline,node["due"],"deadline")
            load+=node["demand"]
            if load>instance["capacity"]:
                errors.append("capacity")
            check(stop.load_after,load,"load ledger")
            if clock>node["due"]+TIME_TOLERANCE:
                late_ids[dest]=clock-node["due"]
            clock+=node["service"]
            check(stop.service_finished_at,clock,"service end")
            if j in blocked:
                block=blocked[j]
                if not expected_block or event["after_stops"]!=j or block.station_id!=event["station_id"] or dest!=event["station_id"]:
                    errors.append("event anchor")
                check(block.occurred_at,clock,"event onset")
                check(block.occurred_at,event["occurred_at"],"frozen event onset")
                check(block.released_at,event["released_at"],"frozen event release")
                clock=block.released_at
            here=dest
        check(vehicle.depot_return_at,clock,"return timestamp")
        if clock>nodes[0]["due"]+TIME_TOLERANCE:
            over_ids[vehicle.vehicle_id]=clock-nodes[0]["due"]
    required=set(nodes)-{0}
    if Counter(observed)!=Counter({i:1 for i in required}) or len(trace.vehicles)!=len(case.routes):
        errors.append("order assignment/fleet")
    rebuilt={"served_on_time":len(required-late_ids.keys()),"late_stops":len(late_ids),"unserved":0,
             "couriers":len(trace.vehicles),"lateness_minutes":sum(late_ids.values()),
             "worst_lateness_minutes":max(late_ids.values(),default=0.0),"distance":distance,
             "depot_overtime_vehicles":len(over_ids),"total_depot_overtime":sum(over_ids.values())}
    for k,v in rebuilt.items():
        check(metrics[k],v,k)
    if set(metrics["late_order_tardiness"])!=set(late_ids) or set(metrics["depot_overtime_by_vehicle"])!=set(over_ids):
        errors.append("individual adverse outcome sets")
    for k,v in late_ids.items():
        check(metrics["late_order_tardiness"][k],v,"order-level tardiness")
    for k,v in over_ids.items():
        check(metrics["depot_overtime_by_vehicle"][k],v,"vehicle-level overtime")
    if errors:
        raise ValueError("Independent route audit failed: "+", ".join(sorted(set(errors))))
    return rebuilt
