"""Gates for the frozen B plans and D's published smoke cases."""
from collections import Counter
from math import isclose

from inputs import SMOKE_INSTANCES
from replay import Block, TIME_TOLERANCE, observe, simulate
from scoring import score


def close(actual, expected, context):
    if not isclose(actual, expected, abs_tol=TIME_TOLERANCE, rel_tol=0.0):
        raise ValueError(f"{context}: expected {expected!r}, got {actual!r}")


def verify_b(bundle, case, replay, metrics):
    instance, saved = case.instance, case.saved
    name = instance["name"]
    checked = bundle.a.grade(instance, case.routes, saved["runtime_seconds"])
    if checked != saved:
        raise ValueError(f"{name}: A static grade differs from the frozen B plan")
    if not (metrics["integrity_ok"] and metrics["time_constraints_met"] and metrics["served_on_time"] == 100
            and metrics["couriers"] == saved["vehicles_used"]):
        raise ValueError(f"{name}: zero-delay replay failed integrity, time checks or B vehicle count")
    close(metrics["distance"], saved["total_distance"], f"{name} total distance")
    max_time_gap = 0.0
    for trace, expected in zip(replay.vehicles, saved["route_details"], strict=True):
        observed = (*((stop.order_id, stop.service_started_at) for stop in trace.stops), (0, trace.depot_return_at))
        for (node, at), visit in zip(observed, expected["visits"], strict=True):
            if node != visit["node_id"]:
                raise ValueError(f"{name}/{trace.vehicle_id}: unexpected stop {node}")
            close(at, visit["service_start"], f"{name}/{trace.vehicle_id}/node {node}")
            max_time_gap = max(max_time_gap, abs(at - visit["service_start"]))
        close(sum(leg.distance for leg in trace.legs), expected["distance"], f"{name}/{trace.vehicle_id} distance")
        close(trace.stops[-1].load_after, expected["load"], f"{name}/{trace.vehicle_id} load")
    return {"instance": name, "orders": metrics["served_on_time"], "deployed": metrics["couriers"],
            "distance": metrics["distance"], "max_visit_time_difference": max_time_gap,
            "max_distance_difference": abs(metrics["distance"] - saved["total_distance"]), "status": "PASS"}


def compare_d_metrics(actual, expected, context):
    for key, value in expected.items():
        if isinstance(value, float):
            close(actual[key], value, f"{context}/{key}")
        elif actual[key] != value:
            raise ValueError(f"{context}/{key}: expected {value!r}, got {actual[key]!r}")


def reference_visits(instance, route, block):
    """Reconstruct D's intermediate times, which do not appear in its result JSON."""
    nodes, table = instance["nodes"], instance["distance"]
    clock = nodes[0]["ready"]
    load = 0.0
    for j, (a, b) in enumerate(zip(route, route[1:])):
        arrival = clock + table[a][b]
        start = max(arrival, nodes[b]["ready"])
        load += nodes[b]["demand"]
        clock = start + nodes[b]["service"]
        yield int(nodes[b]["id"]), arrival, start, clock, load
        if block is not None and j == block["after_stops"]:
            clock += block["minutes"]


def verify_d(bundle, scenario_rows, cases):
    archive = bundle.d_archive()
    cells, observations = [], {}
    compare_keys = ("served_on_time", "late_stops", "lateness_minutes", "worst_lateness_minutes",
                    "unserved", "distance", "couriers", "unserved_node_ids")
    for row in scenario_rows:
        name, level = row["instance"], row["duration"]
        if name not in SMOKE_INSTANCES or not level:
            continue
        case, event = cases[name], row["event"]
        seed = event["seed"]
        ref = next(s for s in archive["instances"][name]["scenarios"]
                   if s["family"] == "courier_block" and s["level"] == level and s["seed"] == seed)
        block = bundle.d_block(case, level, seed)
        replay = simulate(case.instance, case.routes, Block.from_event(event))
        d_score = score(replay, tolerance=1e-9)
        a_score = score(replay)
        if d_score["late_order_tardiness"].keys() != a_score["late_order_tardiness"].keys():
            raise ValueError(f"{name}/{level}: A and D classification differ; inspect affected IDs")
        affected = replay.vehicles[block["route"]]
        for i, (trace, route) in enumerate(zip(replay.vehicles, case.routes, strict=True)):
            route_block = block if i == block["route"] else None
            d_legs = list(reference_visits(case.instance, route, route_block))
            d_route = bundle.d.replay_route(case.instance, case.instance["distance"], route, "as_is", route_block)
            if [stop.order_id for stop in trace.stops] != d_route["order"]:
                raise ValueError(f"{name}/{trace.vehicle_id}: D service order differs")
            for stop, expected in zip(trace.stops, d_legs[:-1], strict=True):
                for actual, target in zip((stop.order_id, stop.arrived_at, stop.service_started_at,
                                           stop.service_finished_at, stop.load_after), expected):
                    close(actual, target, f"{name}/{level}/{trace.vehicle_id}/order {stop.order_id}")
            close(trace.depot_return_at, d_route["finish_time"], f"{name}/{level}/{trace.vehicle_id} return")

        onset = observe(replay, event["occurred_at"])
        release = observe(replay, event["released_at"])
        subject = onset["couriers"][block["route"]]
        completed = list(affected.initial_customer_ids[:block["after_stops"]+1])
        if (subject["phase"] != "blocked" or subject["position"]["node_id"] != event["station_id"]
                or subject["completed_ids"] != completed or subject["locked_ids"]
                or release["events"][0]["event_type"] != "block_released"):
            raise ValueError(f"{name}/{level}: blocked courier observation disagrees with the anchor")
        close(subject["onboard_load"], sum(case.instance["nodes"][n]["demand"]
                                           for n in case.routes[block["route"]][1:block["after_stops"]+2]),
              f"{name}/{level} completed load")
        phases = dict(sorted(Counter(c["phase"] for c in onset["couriers"]).items()))
        if (name, level) == ("R101", 60.0):
            if phases != {"blocked": 1, "serving": 10, "traveling": 6, "waiting": 3}:
                raise ValueError(f"R101/60 onset phase mismatch: {phases}")
            close(subject["onboard_load"], 43.0, "R101/60 blocked load")
            close(subject["remaining_capacity"], 157.0, "R101/60 remaining capacity")
        if (name, level) == ("RC101", 60.0):
            close(affected.depot_return_at, 263.809059306185, "RC101/60 affected depot return")
            close(a_score["depot_overtime_by_vehicle"][affected.vehicle_id], 23.809059306185,
                  "RC101/60 affected depot overtime")
        if level == 60.0:
            observations[name] = {"block_started": onset, "block_released": release}
        for response in ("as_is", "shed", "resplit"):
            context = f"{name}/{level}/{response}"
            d_actual = bundle.d.replay_instance(case.instance, case.routes, response, "courier_block", level, seed)
            compare_d_metrics(d_actual, ref["responses"][response], context)
            cell = {"instance": name, "duration": level, "seed": seed, "response": response,
                    "source": "C replay + D reference" if response == "as_is" else "D unchanged pressure reference",
                    "status": "PASS", "actual": d_actual}
            if response == "as_is":
                compare_d_metrics(d_score, {key: d_actual[key] for key in compare_keys}, context + "/C")
                cell.update(affected_vehicle_id=affected.vehicle_id, station_id=event["station_id"],
                            occurred_at=event["occurred_at"], phases_at_onset=phases,
                            depot_return_at=affected.depot_return_at, depot_due=replay.depot_due,
                            depot_overtime_vehicles=a_score["depot_overtime_vehicles"],
                            total_depot_overtime=a_score["total_depot_overtime"])
            cells.append(cell)
    if len(cells) != 27:
        raise ValueError(f"Expected 27 D smoke response cells, got {len(cells)}")
    return cells, observations
