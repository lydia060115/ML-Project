import argparse
import json
import unittest
from dataclasses import asdict, replace
from math import hypot
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from eta import predict
from online import State, UpdateRejected, apply, public_state, run_online
from policy import Proposal, assess, choose
from replay import Block, TIME_TOLERANCE, simulate
from scoring import score

EVIDENCE = []
PLAN = ((0, 1, 2, 4, 0), (0, 3, 5, 0))


def fixture(*, capacity=20, depot=100, due2=12, due4=12, due5=100, with_third=False):
    points = [(0,0,0,0,depot), (2,0,1,2,100), (3,0,2,1,due2), (0,3,2,2,100),
              (4,0,2,1,due4), (0,4,2,1,due5)]
    if with_third:
        points.append((3,1,1,3,100))
    nodes = [dict(id=i,x=x,y=y,demand=d,service=s,due=due,ready=0)
             for i,(x,y,d,s,due) in enumerate(points)]
    return dict(name="SYNTHETIC", nodes=nodes, fleet=3, capacity=capacity,
                distance=[[hypot(a["x"]-b["x"],a["y"]-b["y"]) for b in nodes] for a in nodes])


def event(duration=60):
    return dict(affected_vehicle_id="b:0", after_stops=0, station_id=1,
                occurred_at=4, released_at=4+duration)


def starting(world=None, routes=PLAN, duration=60):
    return State(simulate(world or fixture(), routes, Block.from_event(event(duration))))


def inspect(world=None, routes=PLAN, at=4, order=2):
    view = public_state(starting(world, routes), at)
    return view, choose(view, view["couriers"][0], order)


class Phase2Tests(unittest.TestCase):
    def check(self, inputs, expected, actual):
        EVIDENCE.append(dict(test=self._testMethodName, input=inputs, expected=expected, actual=actual,
                             status="PASS" if expected == actual else "FAIL"))
        self.assertEqual(expected, actual)

    def rejected(self, state, proposal, at=4):
        try:
            apply(state, at, proposal)
        except UpdateRejected as failure:
            return str(failure)
        return "accepted"

    def test_01_zero_delay(self):
        result, d, moves, _ = run_online(fixture(), PLAN, None)
        self.check("Two vehicles, no event", [0,0,0], [result.revision,len(d),len(moves)])

    def test_02_no_risk(self):
        result, d, moves, _ = run_online(fixture(due2=1000,due4=1000), PLAN, event())
        self.check("Deadlines beyond all observable forecasts", [0,0,True],
                   [result.revision,len(moves),all(t["outcome"]=="NO_PREDICTED_RISK" for t in d)])

    def test_03_rescue(self):
        world=fixture(due4=1000)
        before=score(starting(world).replay)
        state, _, moves, _=run_online(world,PLAN,event())
        after=score(state.replay)
        self.check("Only order 2 is at risk", [1,0,[2]],
                   [before["late_stops"],after["late_stops"],[m["order_id"] for m in moves]])

    def test_04_capacity(self):
        _, (_, positions, _) = inspect(fixture(capacity=5))
        self.check("Vehicle load 4 + order demand 2, cap 5", ["CAPACITY_INFEASIBLE"]*2,
                   [c["reasons"][0] for c in positions])

    def test_05_other_window(self):
        _, (_, positions, _) = inspect(fixture(due5=8))
        self.check("Insert order 2 before order 5, which was due at 8", [False,[5]],
                   [positions[0]["feasible"],positions[0]["other_order_conflicts"]])

    def test_06_depot_window(self):
        _, (_, positions, selected) = inspect(fixture(depot=13))
        self.check("Receiver original return 11, all insertions after cutoff 13", [True,None],
                   [all("DEPOT_DEADLINE_CONFLICT" in c["reasons"] for c in positions),selected])

    def test_07_inherited_overtime(self):
        p, (_, _, best)=inspect(fixture(depot=30))
        old=predict(p,p["couriers"][0]).return_at
        self.check("Donor projected over depot due 30; shortened suffix", [True,True,True],
                   [old>30,best["donor_return_after"]<=old,best["receiver_return_after"]<=30])

    def test_08_completed_locked(self):
        self.check("Order 1 complete at event onset", "HISTORY_LOCK_CONFLICT",
                   self.rejected(starting(), Proposal(0,1,"b:0","b:1",0)))

    def test_09_unfinished_locks(self):
        world=fixture()
        world["nodes"][2]["ready"]=73
        state=starting(world)
        times=(64.5,70,73.5)
        observed=[public_state(state,t)["couriers"][0] for t in times]
        failures=[self.rejected(state,Proposal(0,2,"b:0","b:1",0),t) for t in times]
        self.check("Same active order 2 in travel, wait, service", [["traveling","waiting","serving"],
                    [[2],[2],[2]],["HISTORY_LOCK_CONFLICT"]*3],
                   [[v["phase"] for v in observed],[v["locked_ids"] for v in observed],failures])

    def test_10_returned_ineligible(self):
        state=starting()
        times=(8,11)
        c=[public_state(state,t)["couriers"][1] for t in times]
        self.check("Receiver returning at 8 and already back at 11", [["traveling","returned"],[False,False],
                    ["NO_AVAILABLE_COURIER"]*2],
                   [[v["phase"] for v in c],[v["can_receive_more"] for v in c],
                    [self.rejected(state,Proposal(0,2,"b:0","b:1",0),t) for t in times]])

    def test_11_once_only(self):
        state=apply(starting(),4,Proposal(0,2,"b:0","b:1",0))
        self.check("Already sent order cannot move a second time", "ALREADY_TRANSFERRED",
                   self.rejected(state,Proposal(1,2,"b:0","b:1",0)))

    def test_12_atomic(self):
        original=starting()
        frozen=asdict(original)
        rejected=self.rejected(original,Proposal(0,2,"b:0","b:1",90))
        result=apply(original,4,Proposal(0,2,"b:0","b:1",0))
        ids=[v.initial_customer_ids for v in result.replay.vehicles]
        self.check("Invalid then valid proposal; preserve both source snapshots",
                   ["HISTORY_LOCK_CONFLICT",True,1,False,True],
                   [rejected,frozen==asdict(original),result.revision,2 in ids[0],2 in ids[1]])

    def test_13_stale(self):
        state=apply(starting(),4,Proposal(0,2,"b:0","b:1",0))
        self.check("Submit revision 0 after revision 1", "STATE_REVISION_CONFLICT",
                   self.rejected(state,Proposal(0,4,"b:0","b:1",0)))

    def test_14_recalculate(self):
        world=fixture(capacity=7)
        state, trace, moves, _=run_online(world,PLAN,event())
        order=next(o for o in trace[0]["orders"] if o["order_id"]==4)
        self.check("Receiver can accept demand 2 once, not twice, and forecasts use current revision",
                   [[2],1,1,0,True],
                   [[m["order_id"] for m in moves],state.revision,order["revision"],order["feasible_positions"],
                    all("CAPACITY_INFEASIBLE" in c["reasons"] for c in order["candidates"])])

    def test_15_minimum_distance(self):
        plan=(*PLAN,(0,6,0))
        _, (_, candidates, best)=inspect(fixture(with_third=True),plan)
        feasible=[c for c in candidates if c["feasible"]]
        self.check("Two potential receiver vehicles and multiple positions", [True,True,"b:2"],
                   [len(feasible)>=2,best["distance_delta"]==min(c["distance_delta"] for c in feasible),best["receiver_id"]])

    def test_16_no_recipient(self):
        world=fixture()
        plan=((0,1,2,4,3,5,0),)
        state, trace, moves, _=run_online(world,plan,event())
        self.check("Only donor deployed", [0,0,True,(1,2,4,3,5)],
                   [state.revision,len(moves),any(o["outcome"]=="NO_AVAILABLE_COURIER" for o in trace[0]["orders"]),
                    state.replay.vehicles[0].initial_customer_ids])

    def test_17_release_before_decision(self):
        state, trace, _, _=run_online(fixture(due2=1000,due4=1000),PLAN,event(20))
        self.check("Release coincides with 20-unit polling", [[4,14,24],["block_started","block_ongoing","block_released"]],
                   [[d["at"] for d in trace],[d["notice"]["event_type"] for d in trace]])

    def test_18_immutable_block(self):
        original=starting()
        final=apply(original,4,Proposal(0,2,"b:0","b:1",0))
        before, after=original.replay.vehicles[0],final.replay.vehicles[0]
        self.check("Apply during block; inspect anchored interval and served/leg prefix", [True,True,True,64],
                   [after.blocks==before.blocks,after.stops[0]==before.stops[0],after.legs[0]==before.legs[0],
                    after.legs[1].departed_at])

    def test_19_full_unique_orders(self):
        state, _, _, _=run_online(fixture(),PLAN,event())
        metrics=score(state.replay)
        self.check("Replay to return after reassignment", [5,0,0,0,0],
                   [metrics[k] for k in ("total_orders","unserved","duplicate_orders","capacity_violations","logic_violation_count")])

    def test_20_eta_observable_only(self):
        short,long=starting(duration=20),starting(duration=60)
        p,q=public_state(short,14),public_state(long,14)
        self.check("Different future durations; nominal ETA uses t+30=44 then travel 1",
                   [True,45,45,False,False],
                   [p==q,predict(p,p["couriers"][0]).starts[2],predict(q,q["couriers"][0]).starts[2],
                    "released_at" in p["events"][0],"scenario_id" in p])

    def test_21_same_history_same_decisions(self):
        _, d1, m1, _=run_online(fixture(),PLAN,event(20))
        _, d2, m2, _=run_online(fixture(),PLAN,event(60))
        self.check("Compare everything visible before first release at 24", [True,True],
                   [[d for d in d1 if d["at"]<24]==[d for d in d2 if d["at"]<24],
                    [m for m in m1 if m["decided_at"]<24]==[m for m in m2 if m["decided_at"]<24]])

    def test_22_deterministic(self):
        a=run_online(fixture(),PLAN,event())
        b=run_online(fixture(),PLAN,event())
        self.check("Complete repeated run; omit measurements", True, a[:3]==b[:3])


    def test_23_depot_tolerance_no_new_violation(self):
        public = public_state(starting(),4)
        donor, receiver = public["couriers"]
        before = replace(predict(public,donor), return_at=100+0.5*TIME_TOLERANCE)
        after = replace(predict(public,donor,[4]), return_at=100+1.4*TIME_TOLERANCE)
        report = assess(public,donor,receiver,2,0,before,after,predict(public,receiver))
        self.check("Original return within depot tolerance; proposed return outside tolerance",
                   ["DEPOT_DEADLINE_CONFLICT"], report["reasons"])


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--report",type=Path)
    args=parser.parse_args()
    tests=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Phase2Tests))
    if args.report:
        with args.report.open("x",encoding="utf-8") as stream:
            json.dump(dict(success=tests.wasSuccessful(),tests_run=tests.testsRun,checks=EVIDENCE,
                           errors=[f"{test}: {error}" for test,error in (*tests.failures,*tests.errors)]),
                      stream,indent=2,ensure_ascii=False)
            stream.write("\n")
    raise SystemExit(not tests.wasSuccessful())
