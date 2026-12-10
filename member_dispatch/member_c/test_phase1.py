"""Edge cases for fixed-route replay, scoring and the policy information boundary."""
from argparse import ArgumentParser
from dataclasses import asdict
from pathlib import Path
import io
import json
import unittest

from replay import Block, observe, simulate
from scoring import score

EVIDENCE = []
SINGLE = ((0, 1, 2, 3, 0),)
MULTI = ((0, 1, 0), (0, 2, 3, 0))


def fixture(*, ready_2=0.0, due_2=100.0, depot_due=100.0, capacity=9.0):
    nodes = [{"id": i, "x": float(i), "y": 0.0, "demand": float(demand),
              "ready": ready_2 if i == 2 else 0.0,
              "due": depot_due if i == 0 else due_2 if i == 2 else 100.0,
              "service": float(service)}
             for i, (demand, service) in enumerate(((0, 0), (2, 2), (3, 1), (4, 1)))]
    return {"name": "FIXTURE", "nodes": nodes, "distance": [[float(abs(i-j)) for j in range(4)] for i in range(4)],
            "capacity": capacity, "fleet": 2}


def hold(duration):
    return (Block("b:0", 0, 1, 3.0, 3.0 + duration),)


def schedule(trace):
    vehicle = trace.vehicles[0]
    return [[s.service_started_at for s in vehicle.stops], vehicle.depot_return_at]


class TestPhase1(unittest.TestCase):
    def check(self, inputs, expected, actual):
        EVIDENCE.append({"test": self._testMethodName, "input": inputs, "expected": expected,
                         "actual": actual, "status": "PASS" if actual == expected else "FAIL"})
        self.assertEqual(actual, expected)

    def test_01_zero_delay_identity(self):
        replay = simulate(fixture(), SINGLE)
        starts, finish = schedule(replay)
        self.check("Line depot 0 → 1 → 2 → 3 → 0; service 2 / 1 / 1",
                   {"start": [1, 4, 6], "return": 10, "orders": 3, "distance": 6},
                   {"start": starts, "return": finish, "orders": score(replay)["served_on_time"],
                    "distance": score(replay)["distance"]})

    def test_02_full_wait_absorption(self):
        normal = simulate(fixture(ready_2=10), SINGLE)
        delayed = simulate(fixture(ready_2=10), SINGLE, hold(4))
        self.check("Order 2 opens at 10; 4-unit hold after order 1",
                   {"normal": [[1, 10, 12], 16], "delayed": [[1, 10, 12], 16],
                    "earliest_arrival": [4, 8]},
                   {"normal": schedule(normal), "delayed": schedule(delayed),
                    "earliest_arrival": [r.vehicles[0].stops[1].arrived_at for r in (normal, delayed)]})

    def test_03_partial_wait_absorption(self):
        normal = simulate(fixture(ready_2=10), SINGLE)
        delayed = simulate(fixture(ready_2=10), SINGLE, hold(8))
        self.check("Order 2 opens at 10; 8-unit hold; normal waiting 6",
                   [[[1, 10, 12], 16], [[1, 12, 14], 18]], [schedule(normal), schedule(delayed)])

    def test_04_delay_propagation(self):
        actual = schedule(simulate(fixture(), SINGLE, hold(5)))
        self.check("No waiting; 5-unit hold after order 1", [[1, 9, 11], 15], actual)

    def test_05_exact_due_at_service_start(self):
        replay = simulate(fixture(due_2=4), SINGLE)
        stop = replay.vehicles[0].stops[1]
        self.check("Order 2 starts at its deadline 4, completes at 5",
                   [4, 5, 0, 3], [stop.service_started_at, stop.service_finished_at,
                                  score(replay)["late_stops"], score(replay)["served_on_time"]])

    def test_06_single_and_multi_vehicle_state(self):
        trace = simulate(fixture(ready_2=10), MULTI)
        states = observe(trace, 2.5)["couriers"]
        one = observe(simulate(fixture(), SINGLE), 0.5)["couriers"][0]
        actual = {"single": [one["phase"], one["position"]["xy"], one["distance_so_far"]],
                  "multi": [[v["phase"], v["active_order_id"], v["position"]["node_id"]] for v in states]}
        self.check("Single t=0.5; two routes at t=2.5 while order 2 waits for 10",
                   {"single": ["traveling", [0.5, 0], 0.5],
                    "multi": [["serving", 1, 1], ["waiting", 2, 2]]}, actual)

    def test_07_exact_and_exceeded_capacity(self):
        exact = simulate(fixture(capacity=9), SINGLE)
        over = simulate(fixture(capacity=8), SINGLE)
        state = observe(exact, 7)["couriers"][0]
        self.check("Demands total 9; capacities 9 and 8", [9, 0, 0, {"b:0": 1}],
                   [state["onboard_load"], state["remaining_capacity"], score(exact)["capacity_violations"],
                    score(over)["capacity_excess_by_vehicle"]])

    def test_08_exact_depot_deadline(self):
        replay = simulate(fixture(depot_due=10), SINGLE)
        self.check("Actual depot arrival equals due=10", [10, 0, True],
                   [replay.vehicles[0].depot_return_at, score(replay)["depot_overtime_vehicles"],
                    score(replay)["time_constraints_met"]])

    def test_09_depot_overtime_and_late_completed(self):
        replay = simulate(fixture(depot_due=10, due_2=4), SINGLE, hold(5))
        result = score(replay)
        self.check("5-unit block, order 2 due=4, depot due=10", [15, 1, 5, 5, 1, 5, 0, False, True],
                   [replay.vehicles[0].depot_return_at, result["depot_overtime_vehicles"],
                    result["total_depot_overtime"], result["maximum_depot_overtime"], result["late_stops"],
                    result["lateness_minutes"], result["unserved"], result["time_constraints_met"],
                    result["integrity_ok"]])

    def test_10_completed_history_is_immutable(self):
        replay = simulate(fixture(), SINGLE, hold(4))
        at_start = observe(replay, 3)["couriers"][0]
        at_later = observe(replay, 9.5)["couriers"][0]
        at_start["completed_ids"].append(999)
        self.check("Modify detached snapshot; replay at onset and after completing order 2",
                   [[1], [1, 2], 2, 5],
                   [observe(replay, 3)["couriers"][0]["completed_ids"], at_later["completed_ids"],
                    replay.vehicles[0].stops[0].load_after, at_later["picked_up_load"]])

    def test_11_in_transit_and_service_locks(self):
        replay = simulate(fixture(ready_2=10), SINGLE)
        snapshots = [observe(replay, time) for time in (0.5, 1.0, 4.0, 7.0, 10.0, 16.0)]
        actual = [[s["couriers"][0]["phase"], s["couriers"][0]["locked_ids"],
                   s["eligible_order_ids"], s["couriers"][0]["can_receive_more"]] for s in snapshots]
        self.check("t=0.5,1,4,7,10,16; customer 2 waits until 10",
                   [["traveling",[1],[2,3],True],["serving",[1],[2,3],True],
                    ["waiting",[2],[3],True],["waiting",[2],[3],True],["serving",[2],[3],True],
                    ["returned",[],[],False]], actual)

    def test_12_uniqueness_and_completeness(self):
        good = score(simulate(fixture(), MULTI))
        bad = score(simulate(fixture(), ((0, 1, 2, 0), (0, 2, 0))))
        self.check("Multi-car valid plan; then duplicate order 2 and omit order 3",
                   {"valid":[3,0,0,0], "invalid":[2,1,1,1,[2],[3]]},
                   {"valid":[good[k] for k in ("served_on_time","unserved","missing_orders","duplicate_orders")],
                    "invalid":[bad[k] for k in ("served_on_time","unserved","missing_orders","duplicate_orders",
                                                "duplicate_order_ids","missing_order_ids")]})

    def test_13_distance_unchanged_and_return_leg_committed(self):
        normal = simulate(fixture(), SINGLE)
        delayed = simulate(fixture(), SINGLE, (Block("b:0", 2, 3, 7, 12),))
        state = observe(delayed, 13)["couriers"][0]
        self.check("Block after last stop; assess t=13 on return leg", [6, 6, 15, 0, False, 15, None],
                   [score(normal)["distance"], score(delayed)["distance"], delayed.vehicles[0].depot_return_at,
                    state["position"]["to_node_id"], state["can_receive_more"],
                    state["estimated_depot_return_at"], state["depot_return_at"]])

    def test_14_future_information_isolation(self):
        short = simulate(fixture(), SINGLE, hold(4))
        long = simulate(fixture(), SINGLE, hold(8))
        before_short, before_long = observe(short, 2.5), observe(long, 2.5)
        at_short, at_long = observe(short, 3), observe(long, 3)
        during_short, during_long = observe(short, 5), observe(long, 5)
        state = during_long["couriers"][0]
        keys = sorted(during_long["events"][0])
        self.check("Same event onset=3, release=7 vs 11; query before/during hold and at first release",
                   [True, True, True, [], None, None, False, 2,
                    ["affected_vehicle_id","elapsed_duration","event_type","observed_at","occurred_at","station_id"]],
                   [before_short == before_long, at_short == at_long, during_short == during_long,
                    before_short["events"], state["depot_return_at"], state["estimated_depot_return_at"],
                    observe(short, 7) == observe(long, 7), during_long["events"][0]["elapsed_duration"], keys])

    def test_15_replay_is_repeatable(self):
        runs = [simulate(fixture(), MULTI, hold(4)) for _ in range(2)]
        self.check("Two identical simulations and scoring calls",
                   [True, True, True], [asdict(runs[0]) == asdict(runs[1]), score(runs[0]) == score(runs[1]),
                                        observe(runs[0], 5) == observe(runs[1], 5)])

    def test_16_simultaneous_blocks_and_service_completion(self):
        blocks = (Block("b:1", 0, 2, 3, 4), Block("b:0", 0, 1, 3, 4))
        replay = simulate(fixture(), MULTI, blocks)
        onset = observe(replay, 3)
        release = observe(replay, 4)
        self.check("Two vehicle services and their block onsets at t=3, both releases at t=4",
                   [["b:0","b:1"], ["blocked","blocked"], [[1],[2]], ["traveling","traveling"],
                    ["block_released","block_released"]],
                   [[e["affected_vehicle_id"] for e in onset["events"]], [v["phase"] for v in onset["couriers"]],
                    [v["completed_ids"] for v in onset["couriers"]], [v["phase"] for v in release["couriers"]],
                    [e["event_type"] for e in release["events"]]])

    def test_17_a_time_tolerance(self):
        inside = score(simulate(fixture(due_2=4-5e-8, depot_due=10-5e-8), SINGLE))
        outside = score(simulate(fixture(due_2=4-2e-7, depot_due=10-2e-7), SINGLE))
        self.check("Deadline misses of 5e-8 and 2e-7 around A's 1e-7 tolerance",
                   [[0, 0], [1, 1]], [[r["late_stops"], r["depot_overtime_vehicles"]] for r in (inside, outside)])

    def test_18_observation_schema_keeps_truth_out(self):
        from jsonschema import Draft202012Validator

        path = Path(__file__).resolve().parent / "schemas" / "dispatch_v0_1.json"
        schema = json.loads(path.read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        validator = Draft202012Validator(schema)
        replay = simulate(fixture(), SINGLE, hold(4))
        snapshots = [observe(replay, point) for point in (0.5, 3, 5, 7, 16)]
        valid = all(validator.is_valid(snapshot) for snapshot in snapshots)
        snapshots[2]["events"][0]["released_at"] = 7
        self.check("Validate before, at, during and after block; inject hidden release",
                   [True, False], [valid, validator.is_valid(snapshots[2])])


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    if args.report is not None and args.report.exists():
        parser.error("--report must be a new file")
    stream = io.StringIO()
    result = unittest.TextTestRunner(stream=stream, verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(TestPhase1))
    print(stream.getvalue())
    if args.report is not None:
        with args.report.open("x", encoding="utf-8", newline="\n") as out:
            json.dump({"tests_run": result.testsRun, "success": result.wasSuccessful(), "checks": EVIDENCE,
                       "errors": [f"{test}: {error}" for test, error in (*result.failures, *result.errors)]},
                      out, indent=2, ensure_ascii=False)
            out.write("\n")
    raise SystemExit(0 if result.wasSuccessful() else 1)


if __name__ == "__main__":
    main()
