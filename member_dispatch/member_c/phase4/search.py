"""Legacy-equivalent joint enumeration, exact prefix checks, and adaptive caps."""
from collections import Counter, defaultdict
from hashlib import sha256
from itertools import zip_longest
from math import fsum, hypot
from time import perf_counter

from enhanced import PHASE1, CONFIG as PHASE3_CONFIG
from eta import predict, risk
from joint import reorder
from policy import assess
from replay import TIME_TOLERANCE

CAP=PHASE3_CONFIG["joint_candidates_per_order_vehicle"]


def budget_for(slack):
    if slack <= 10:
        return 50
    if slack <= 30:
        return 100
    return CAP


def joint_sequences(pending, order):
    """Match Phase 3 traversal. Charge each distinct full suffix once."""
    n=len(pending)
    relocates=(("relocate",i,j) for i in range(n) for j in range(n) if i!=j)
    swaps=(("swap",i,j) for i in range(n) for j in range(i+1,n))
    seen=set()
    for pair in zip_longest(relocates,swaps):
        for movement in pair:
            if movement is None:
                continue
            operation,i,j=movement
            changed=reorder(pending,operation,i,j)
            for pos in range(n+1):
                tail=tuple((*changed[:pos],order,*changed[pos:]))
                if tail not in seen:
                    seen.add(tail)
                    yield operation,i,j,pos,changed,tail


class PrefixScreen:
    """A cache on a single observed receiver anchor and its immutable locked action."""
    def __init__(self, public, before, target):
        self.nodes=public["nodes"]
        self.origin=before.legs[0].from_node_id
        self.clock=before.legs[0].departed_at
        self.old_starts=before.starts
        self.target=target
        self.prefix={}
        self.edges={}
        self.due=self.nodes[0]["due"]

    def distance(self,a,b):
        key=(a,b)
        if key not in self.edges:
            first,second=self.nodes[a],self.nodes[b]
            self.edges[key]=hypot(first["x"]-second["x"],first["y"]-second["y"])
        return self.edges[key]

    def window_conflict(self,node,start):
        due=self.nodes[node]["due"]+TIME_TOLERANCE
        if start<=due:
            return None
        if node==self.target:
            return "TARGET_ORDER_LATE"
        if self.old_starts[node]<=due:
            return "OTHER_ORDER_TIME_WINDOW_CONFLICT"
        return None

    def test(self,tail,stats):
        here,clock=self.origin,self.clock
        # A conservative direct-return bound. Count it only well outside roundoff.
        guard=TIME_TOLERANCE/4
        prefix=()
        for node in tail:
            prefix=(*prefix,node)
            if prefix in self.prefix:
                stats["prefix_hits"]+=1
                clock,rejection=self.prefix[prefix]
            else:
                stats["prefix_misses"]+=1
                target=self.nodes[node]
                start=max(clock+self.distance(here,node),target["ready"])
                clock=start+target["service"]
                rejection=self.window_conflict(node,start)
                if not rejection and clock+self.distance(node,0)>self.due+TIME_TOLERANCE+guard:
                    rejection="DEPOT_DEADLINE_CONFLICT"
                self.prefix[prefix]=clock,rejection
            if rejection:
                return rejection
            here=node
        finish=max(clock+self.distance(here,0),self.nodes[0]["ready"])
        return "DEPOT_DEADLINE_CONFLICT" if finish>self.due+TIME_TOLERANCE else None

    def edge_delta(self,old,new):
        before=(self.origin,*old,0)
        after=(self.origin,*new,0)
        removed=Counter(zip(before,before[1:]))
        added=Counter(zip(after,after[1:]))
        return fsum(n*self.distance(a,b) for (a,b),n in (added-removed).items())-fsum(
            n*self.distance(a,b) for (a,b),n in (removed-added).items())


def scan(public,donor,order,method,*,collect_full=False):
    """Assess exactly the legacy charged sequence unless adaptive budgeting is selected."""
    stats=Counter()
    profile=defaultdict(float)
    feasible, scans, full = [], [], []
    before_donor=predict(public,donor)
    after_donor=predict(public,donor,[i for i in donor["pending_ids"] if i!=order])
    demand=public["nodes"][order]["demand"]
    for receiver in public["couriers"]:
        if not receiver["can_receive_more"] or receiver["vehicle_id"]==donor["vehicle_id"]:
            continue
        pending=receiver["pending_ids"]
        record={"vehicle":receiver["vehicle_id"],"charged":0,"cap":CAP,"exhausted":False,
                "pruned":None,"feasible_count":0}
        scans.append(record)
        before=predict(public,receiver)
        stats["anchor_projections"]+=1
        if before.load+demand>public["capacity"]:
            record["pruned"]="CAPACITY_LOWER_BOUND"
        else:
            target=predict(public,receiver,[order]).starts[order]
            if risk(public,order,target):
                record["pruned"]="TARGET_LOWER_BOUND_LATE"
            elif len(pending)<2:
                record["pruned"]="FEWER_THAN_TWO_UNLOCKED_STOPS"
        if record["pruned"]:
            stats["receiver_pruned_"+record["pruned"]]+=1
            continue
        margin=public["nodes"][order]["due"]-target
        record["cap"]=budget_for(margin) if method=="adaptive" else CAP
        stats[f"cap_{record['cap']}_receivers"]+=1
        screen=PrefixScreen(public,before,order) if method!="legacy" else None
        steps=joint_sequences(pending,order)
        visited=sha256()
        while True:
            start=perf_counter()
            step=next(steps,None)
            profile["generation_seconds"]+=perf_counter()-start
            if step is None:
                break
            if record["charged"]==record["cap"]:
                record["exhausted"]=True
                stats["receiver_caps_exhausted"]+=1
                break
            op,i,j,pos,changed,tail=step
            record["charged"]+=1
            action=(receiver["vehicle_id"],op,i,j,pos)
            visited.update(repr(action).encode("utf-8"))
            stats["joint_charged"]+=1
            stats[op+"_charged"]+=1
            reject=None
            if screen is not None:
                start=perf_counter()
                reject=screen.test(tail,stats)
                profile["screen_seconds"]+=perf_counter()-start
            if reject:
                stats["exact_rejected"]+=1
                stats["primary_failure_"+reject]+=1
                if collect_full:
                    full.append((action,False))
                continue
            start=perf_counter()
            verdict=assess(public,donor,{**receiver,"pending_ids":changed},order,pos,
                           before_donor,after_donor,before)
            profile["full_assessment_seconds"]+=perf_counter()-start
            stats["full_route_assessments"]+=1
            if collect_full:
                full.append((action,verdict["feasible"]))
            if not verdict["feasible"]:
                stats["primary_failure_"+verdict["reasons"][0]]+=1
                continue
            record["feasible_count"]+=1
            stats["joint_feasible"]+=1
            stats[op+"_feasible"]+=1
            if screen is not None:
                # Rank by the original assessor after validating the local distance calculation.
                geometric=screen.edge_delta(pending,tail)+(after_donor.distance-before_donor.distance)
                if abs(geometric-verdict["distance_delta"])>TIME_TOLERANCE:
                    raise ValueError("Incremental geometry does not match the Phase 2 scorer")
            feasible.append({**verdict,"operation":op,"from_index":i,"to_index":j})
        record["sequence_sha256"]=visited.hexdigest()
    return feasible,scans,stats,profile,full
