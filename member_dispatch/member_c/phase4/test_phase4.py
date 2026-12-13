import argparse
from dataclasses import dataclass
import json
from pathlib import Path
from collections import Counter
import unittest

from hybrid import execute, standard_risks
from search import PrefixScreen, TIME_TOLERANCE, budget_for, scan
from risk_trigger import Confirmation, forecasts
from eta import predict
from online import State, public_state, run_online
from replay import Block, simulate
from scoring import score
from test_phase2 import PLAN, event, fixture
from test_phase3 import JOINT_PLAN, world
from joint import local_options

EVIDENCE=[]
FIELDS=("base_revision","order_id","source_id","receiver_id","insert_at","decided_at")


@dataclass
class Case:
    instance:dict
    routes:tuple


def simple(**kwargs):
    return Case(fixture(**kwargs),PLAN)


def joint(**kwargs):
    return Case(world(**kwargs),JOINT_PLAN)


def initial(case, duration=60, at=4):
    return public_state(State(simulate(case.instance,case.routes,Block.from_event(event(duration)))),at)


def action_ids(moves):
    return [tuple(m[k] for k in FIELDS) for m in moves]


class Tests(unittest.TestCase):
    def check(self,inputs,expected,actual):
        EVIDENCE.append(dict(case=self._testMethodName,input=inputs,expected=expected,actual=actual,
                             status="PASS" if expected==actual else "FAIL"))
        self.assertEqual(actual,expected)

    def test_01_disabled_matches_basic(self):
        c=simple()
        old,_,moves,_=run_online(c.instance,c.routes,event())
        new=execute(c,event())
        self.check("Phase 2 fixture and fallback disabled",[True,True],
                   [old==new["state"],action_ids(moves)==action_ids(new["moves"])])

    def test_02_basic_first(self):
        c=simple(due4=1000)
        got=execute(c,event(),method="legacy")
        self.check("Basic feasible order 2",[["simple"],[2]],
                   [[m["phase"] for m in got["moves"]],[m["order_id"] for m in got["moves"]]])

    def test_03_refresh_before_reorder(self):
        c=simple(capacity=7)
        got=execute(c,event(),method="legacy")
        checks=[s for s in got["searches"] if s["at"]==4]
        self.check("One transfer exhausts capacity for other risk; searches only see committed version",
                   [1,True,True],[got["state"].revision,bool(checks),all(s["revision"]==1 for s in checks)])

    def test_04_exact_equals_full_candidate_order(self):
        pub=initial(joint())
        donor=pub["couriers"][0]
        slow=scan(pub,donor,2,"legacy",collect_full=True)
        fast=scan(pub,donor,2,"exact",collect_full=True)
        p3=[c for c in local_options(pub,donor,2,200)[0] if c["feasible"]]
        self.check("Joint-only fixture includes original Phase 3 traversal",[True]*3,
                   [slow[0]==fast[0]==p3,slow[1]==fast[1],slow[4]==fast[4]])

    def test_05_prefix_and_depot_pruning_safe(self):
        compared=[]
        for depot in (24,32,40,100):
            for due in (15,25,100):
                pub=initial(joint(depot=depot,due5=due))
                donor=pub["couriers"][0]
                slow=scan(pub,donor,2,"legacy",collect_full=True)
                fast=scan(pub,donor,2,"exact",collect_full=True)
                compared.append(slow[4]==fast[4] and slow[0]==fast[0])
        self.check("Twelve window/depot boundary combinations",[True]*12,compared)

    def test_06_cache_anchor_invalidation(self):
        c=joint()
        before=initial(c,at=4)
        after=initial(c,at=15)
        p,q=before["couriers"][1],after["couriers"][1]
        a=PrefixScreen(before,predict(before,p),2)
        b=PrefixScreen(after,predict(after,q),2)
        a.test((2,6,5),Counter())
        self.check("Later observation gets a new commitment anchor and empty cache",[True,True,0],
                   [a.origin!=b.origin,a.clock!=b.clock,len(b.prefix)])

    def test_07_adaptive_budget_boundaries(self):
        self.check("Short margin bins fixed before results",[50,50,100,100,200],
                   [budget_for(x) for x in (0,10,10.0001,30,30.0001)])

    def test_08_two_hypotheses(self):
        p=initial(simple(due2=18,due4=1000))
        c=Confirmation()
        donor=p["couriers"][0]
        c.observe_tick(p,donor)
        result=c.classify(p,donor,2,*forecasts(p,donor))
        self.check("Order 2 due 18, nominal starts 35/15",["WAIT_FOR_SECOND_TICK",35,15],
                   [result["decision"],result["standard_start"],result["short_start"]])

    def test_09_no_same_tick_confirmation(self):
        p=initial(simple(due2=30,due4=1000))
        donor=p["couriers"][0]
        c=Confirmation()
        c.observe_tick(p,donor)
        c.observe_tick({**p,"state_revision":1},donor)
        decision=c.classify(p,donor,2,*forecasts(p,donor))["decision"]
        p2=initial(simple(due2=30,due4=1000),at=14)
        d2=p2["couriers"][0]
        c.observe_tick(p2,d2)
        second=c.classify(p2,d2,2,*forecasts(p2,d2))["decision"]
        self.check("Second revision at t=4, then distinct t=14",
                   ["WAIT_FOR_SECOND_TICK","CONFIRMED_UNCERTAIN"],[decision,second])

    def test_10_release_uses_observed_anchor(self):
        p=initial(simple(due2=10,due4=1000),duration=10,at=14)
        c=Confirmation()
        d=p["couriers"][0]
        c.observe_tick(p,d)
        info=c.classify(p,d,2,*forecasts(p,d))
        self.check("Release coincides with polling and target is the locked travel commitment",
                   ["block_released","RELEASED_RISK",15,15],
                   [p["events"][0]["event_type"],info["decision"],info["standard_start"],info["short_start"]])

    def test_11_wait_then_locked(self):
        c=simple(due2=18,due4=1000)
        got=execute(c,event(10),confirm=True)
        pub=public_state(got["state"],14)
        self.check("Uncertain order withheld at onset and commitment locked on release",
                   ["WAIT_FOR_SECOND_TICK",0,[2]],
                   [got["decisions"][0]["confirmation"][0]["decision"],len(got["moves"]),pub["couriers"][0]["locked_ids"]])

    def test_12_joint_history_and_one_publish(self):
        c=joint()
        old=State(simulate(c.instance,c.routes,Block.from_event(event())))
        new=execute(c,event(),method="exact")
        a,b=old.replay.vehicles[0],new["state"].replay.vehicles[0]
        self.check("Unchanged completed source history, one joint action and one revision",
                   [True,True,True,1,["joint"]],
                   [a.legs[0]==b.legs[0],a.stops[0]==b.stops[0],a.blocks==b.blocks,new["state"].revision,
                    [m["phase"] for m in new["moves"]]])

    def test_13_public_no_future(self):
        a,b=initial(joint(),duration=20,at=14),initial(joint(),duration=60,at=14)
        self.check("Identical history and unknown release",[True,False,False],
                   [a==b,"released_at" in a["events"][0],"scenario_id" in a])

    def test_14_policy_decisions_equal_before_release(self):
        matches=[]
        for method,conf in (("legacy",False),("exact",False),("adaptive",False),(None,True),("adaptive",True)):
            short,long=(execute(joint(),event(d),method=method,confirm=conf) for d in (20,60))
            for name,key in (("moves","decided_at"),("decisions","at"),("searches","at")):
                matches.append([x for x in short[name] if x[key]<24]==[x for x in long[name] if x[key]<24])
        self.check("Five policies, only common pre-release history",[True]*15,matches)

    def test_15_terminal_constraints(self):
        got=execute(joint(),event(),method="adaptive")
        s=score(got["state"].replay)
        self.check("All six orders executed; no duplicate, missing, load, or depot violations",
                   [6,0,0,0,0,0],[s[k] for k in ("total_orders","unserved","duplicate_orders",
                        "missing_orders","capacity_violations","depot_overtime_vehicles")])

    def test_16_wait_does_not_double_count_revision(self):
        p=initial(simple(due2=30,due4=1000))
        d=p["couriers"][0]
        h=Confirmation()
        h.observe_tick(p,d)
        high=initial(simple(due2=12,due4=1000))
        high_donor=high["couriers"][0]
        self.check("Initial risk under both hypotheses permits immediate action",
                   "HIGH_CONFIDENCE",h.classify(high,high_donor,2,*forecasts(high,high_donor))["decision"])


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--report",type=Path)
    args=parser.parse_args()
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    if args.report:
        with args.report.open("x",encoding="utf-8",newline="\n") as f:
            json.dump(dict(tests_run=result.testsRun,success=result.wasSuccessful(),checks=EVIDENCE,
                           errors=[str(err) for _,err in (*result.errors,*result.failures)]),f,ensure_ascii=False,indent=2)
            f.write("\n")
    raise SystemExit(not result.wasSuccessful())
