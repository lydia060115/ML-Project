import argparse
from dataclasses import asdict, replace
import json
from math import hypot
from pathlib import Path
import unittest

from enhanced import (VARIANTS, active_risks, feasible_rows, in_budget, order_rank,
                      simulate_variant)
from joint import Joint, apply_joint, local_options
from online import State, UpdateRejected, public_state
from replay import Block, simulate
from scoring import score
from test_phase2 import PLAN, event, fixture

EVIDENCE = []
JOINT_PLAN=((0,1,2,4,0),(0,3,5,6,0))


def world(*, due5=100, capacity=20, depot=100):
    result=fixture(due4=1000,due5=due5,capacity=capacity,depot=depot,with_third=True)
    nodes=result["nodes"]
    for i,x,y,due in ((2,0,4.5,12),(5,9,3,due5),(6,0,5,25)):
        nodes[i].update(x=x,y=y,due=due)
    nodes[6]["service"]=1
    result["distance"]=[[hypot(a["x"]-b["x"],a["y"]-b["y"]) for b in nodes] for a in nodes]
    return result


def prepare(case=None,duration=60):
    return State(simulate(case or world(),JOINT_PLAN,Block.from_event(event(duration))))


def action(rev=0,i=0,j=1):
    return Joint(rev,2,"b:0","b:1",0,"swap",i,j)


class Tests(unittest.TestCase):
    def check(self,case,expected,actual):
        EVIDENCE.append(dict(test=self._testMethodName,input=case,expected=expected,actual=actual,
                             result="PASS" if expected==actual else "FAIL"))
        self.assertEqual(expected,actual)

    def failure(self,state,change):
        try:
            apply_joint(state,4,change)
        except UpdateRejected as error:
            return str(error)
        return "accepted"

    def test_01_scarcity_and_stable_ties(self):
        a=dict(V_i=1,F_i=2,tardiness=3,due=20,original_position=0,order_id=4)
        b={**a,"order_id":3}
        c={**a,"V_i":2,"F_i":2,"tardiness":999,"order_id":2}
        d={**a,"F_i":1,"order_id":8}
        ordered=sorted((a,b,c,d),key=lambda e:order_rank(e,"C-S1"))
        self.check("V then F then stable ties",[8,3,4,2],[e["order_id"] for e in ordered])

    def test_02_no_options_revisited(self):
        logs=[]
        state,moves,_=simulate_variant(world(),JOINT_PLAN,event(),"C-S1",logs.append)
        repeated=[x["at"] for x in logs if any(e["order_id"]==2 and e["V_i"]==0 for e in x["risks"])]
        self.check("Simple insertion infeasible initially; same order checked next poll",[0,[4,14]],
                   [len(moves),repeated[:2]])

    def test_03_recalculate_after_commit(self):
        logs=[]
        _,moves,_=simulate_variant(fixture(capacity=7),PLAN,event(),"C-S1",logs.append)
        after=next(e for e in logs if e["at"]==4 and e["revision"]==1)
        self.check("Second risk loses capacity after one success",[1,0],
                   [len(moves),next(e["F_i"] for e in after["risks"] if e["order_id"]!=moves[0]["order_id"])])

    def test_04_risk_order(self):
        rows=[dict(tardiness=t,due=d,original_position=p,order_id=i) for t,d,p,i in
              [(5,2,0,9),(6,4,3,8),(6,4,1,7),(6,3,9,6)]]
        self.check("Predicted tardiness descending then due and original position",[6,7,8,9],
                   [x["order_id"] for x in sorted(rows,key=lambda e:order_rank(e,"C-Risk"))])

    def test_05_distance_budget(self):
        options=lambda vals:[{"distance_delta":v} for v in vals]
        self.check("Maximum boundaries for negative, zero and positive minima",[[-10,-9],[0,5e-8],[10,11]],
                   [[r["distance_delta"] for r in in_budget(options(vals))] for vals in
                    ([-10,-9,-8.99],[0,5e-8,1e-5],[10,11,11.01])])

    def test_06_locked_orders_not_movable(self):
        state=prepare()
        old=state.replay.vehicles[1]
        new=apply_joint(state,4,action()).replay.vehicles[1]
        self.check("Locked order 3 and inbound leg; negative index rejected",[3,3,True,"HISTORY_LOCK_CONFLICT"],
                   [old.initial_customer_ids[0],new.initial_customer_ids[0],old.legs[0]==new.legs[0],
                    self.failure(state,action(i=-1))])

    def test_07_joint_atomic(self):
        state=prepare()
        frozen=asdict(state)
        rejected=self.failure(state,replace(action(),insert_at=99))
        changed=apply_joint(state,4,action())
        self.check("No simple solution; commit swap and insertion together",
                   ["HISTORY_LOCK_CONFLICT",True,(1,4),(3,2,6,5),1],
                   [rejected,frozen==asdict(state),changed.replay.vehicles[0].initial_customer_ids,
                    changed.replay.vehicles[1].initial_customer_ids,changed.revision])

    def test_08_late_other_rejected(self):
        self.check("Swap pushes order 5 past its due time 15","OTHER_ORDER_TIME_WINDOW_CONFLICT",
                   self.failure(prepare(world(due5=15)),action()))

    def test_09_capacity_and_depot_rejected(self):
        self.check("Receiver exceeds load 5 or depot due 24",["CAPACITY_INFEASIBLE","DEPOT_DEADLINE_CONFLICT"],
                   [self.failure(prepare(world(capacity=5)),action()),self.failure(prepare(world(depot=24)),action())])

    def test_10_search_budget_reproduces(self):
        public=public_state(prepare(),4)
        donor=public["couriers"][0]
        a,s=local_options(public,donor,2,2)
        b,t=local_options(public,donor,2,2)
        self.check("Search level 2 forces cutoff; same options and scan twice",[2,True,True,True],
                   [len(a),s[0]["exhausted"],a==b,s==t])

    def test_11_revision_rollback(self):
        state=apply_joint(prepare(),4,action())
        before=asdict(state)
        self.check("Stale joint change is rejected; no state changed",["STATE_REVISION_CONFLICT",True],
                   [self.failure(state,action()),asdict(state)==before])

    def test_12_future_truth_boundary(self):
        public=public_state(prepare(duration=40),14)
        duplicate=public_state(prepare(duration=80),14)
        self.check("Different true release with same observation",[True,False,False,True],
                   [public==duplicate,"released_at" in public["events"][0],"scenario_id" in public,
                    active_risks(public,"b:0")==active_risks(duplicate,"b:0")])

    def test_13_same_history_same_policies(self):
        identical=[]
        for variant in VARIANTS:
            logs1,logs2=[],[]
            a=simulate_variant(world(),JOINT_PLAN,event(20),variant,logs1.append)[1]
            b=simulate_variant(world(),JOINT_PLAN,event(60),variant,logs2.append)[1]
            identical.extend([[x for x in logs1 if x["at"]<24]==[x for x in logs2 if x["at"]<24],
                              [x for x in a if x["decided_at"]<24]==[x for x in b if x["decided_at"]<24]])
        self.check("All four policies, compare strictly before earliest release",[True]*8,identical)

    def test_14_no_delay(self):
        result=[simulate_variant(world(),JOINT_PLAN,None,v) for v in VARIANTS]
        self.check("No decision ticks without event",[(0,0,0)]*4,[(s.revision,len(m),len(t)) for s,m,t in result])

    def test_15_history_and_frozen_event(self):
        a=prepare().replay
        b=apply_joint(prepare(),4,action()).replay
        self.check("Source executed leg and block remain exactly anchored",[True,True,True,64],
                   [a.vehicles[0].legs[0]==b.vehicles[0].legs[0],a.vehicles[0].stops[0]==b.vehicles[0].stops[0],
                    a.vehicles[0].blocks==b.vehicles[0].blocks,b.vehicles[0].legs[1].departed_at])

    def test_16_conservation(self):
        state,moves,_=simulate_variant(world(),JOINT_PLAN,event(),"C-S3")
        result=score(state.replay)
        self.check("C-S3 executes one joint move, serves each order once",[1,6,0,0,0],
                   [len(moves),result["total_orders"],result["unserved"],result["duplicate_orders"],result["logic_violation_count"]])

    def test_17_repeat_determinism(self):
        runs=[simulate_variant(world(),JOINT_PLAN,event(),"C-S3")[:2] for _ in range(2)]
        self.check("Repeat complete trajectory and decisions, discard runtime",True,runs[0]==runs[1])

    def test_18_simple_then_joint(self):
        public=public_state(prepare(),4)
        simple=feasible_rows(public,"b:0")[0]
        joint=feasible_rows(public,"b:0",local=True)[0]
        self.check("No simple slot but joint slot exists",[0,True],
                   [simple["F_i"],any(c.get("operation") and c["feasible"] for c in joint["candidates"])])


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--report",type=Path)
    args=parser.parse_args()
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    if args.report:
        with args.report.open("x",encoding="utf-8") as stream:
            json.dump(dict(tests_run=result.testsRun,success=result.wasSuccessful(),checks=EVIDENCE,
                           errors=[f"{test}: {err}" for test,err in (*result.failures,*result.errors)]),
                      stream,ensure_ascii=False,indent=2)
    raise SystemExit(not result.wasSuccessful())
