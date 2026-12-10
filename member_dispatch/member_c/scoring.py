"""Score executed customer visits and depot returns without discarding late work."""
from collections import Counter
from replay import TIME_TOLERANCE

SCORING_VERSION = "c-dynamic-v1"


def score(replay, runtime_seconds=0.0, *, tolerance=TIME_TOLERANCE):
    expected = {int(node["id"]) for node in replay.nodes if node["id"] != 0}
    assigned = Counter(order for vehicle in replay.vehicles for order in vehicle.initial_customer_ids)
    visits = sorted((stop for vehicle in replay.vehicles for stop in vehicle.stops),
                    key=lambda stop: (stop.service_finished_at, stop.vehicle_id))
    observed = Counter(stop.order_id for stop in visits)
    completed = {}
    for stop in visits:
        if stop.order_id in expected:
            completed.setdefault(stop.order_id, stop)
    late = {order: stop.service_started_at - stop.deadline for order, stop in completed.items()
            if stop.service_started_at > stop.deadline + tolerance}
    overtime = {v.vehicle_id: v.depot_return_at - replay.depot_due for v in replay.vehicles
                if v.depot_return_at > replay.depot_due + tolerance}
    capacity = {v.vehicle_id: excess for v in replay.vehicles
                if (excess := max((s.load_after - replay.capacity for s in v.stops), default=0.0)) > 0}
    missing = sorted(expected - assigned.keys())
    unserved = sorted(expected - completed.keys())
    lost = sorted((expected & assigned.keys()) - completed.keys())
    duplicate = sorted(order for order in assigned.keys() | observed.keys()
                       if max(assigned[order], observed[order]) > 1)
    unexpected = sorted((assigned.keys() | observed.keys()) - expected)
    fleet_excess = max(len(replay.vehicles) - replay.fleet, 0)
    logic = len(capacity) + len(duplicate) + len(missing) + len(lost) + len(unexpected) + int(bool(fleet_excess))
    on_time = len(completed) - len(late)
    return {"scoring_version": SCORING_VERSION, "total_orders": len(expected), "served_on_time": on_time,
            "late_stops": len(late), "unserved": len(unserved), "on_time_rate": on_time / len(expected) if expected else None,
            "lateness_minutes": sum(late.values()), "mean_tardiness_late_orders": sum(late.values()) / len(late) if late else None,
            "worst_lateness_minutes": max(late.values(), default=0.0),
            "distance": sum(sum(leg.distance for leg in v.legs) for v in replay.vehicles),
            "couriers": len(replay.vehicles), "depot_overtime_vehicles": len(overtime),
            "total_depot_overtime": sum(overtime.values()), "maximum_depot_overtime": max(overtime.values(), default=0.0),
            "capacity_violations": len(capacity), "duplicate_orders": len(duplicate), "missing_orders": len(missing),
            "runtime_seconds": runtime_seconds, "logic_violation_count": logic,
            "customer_window_violations": len(late),
            "time_constraints_met": not (late or overtime), "integrity_ok": not logic,
            "late_order_tardiness": late, "unserved_node_ids": unserved, "missing_order_ids": missing,
            "lost_order_ids": lost, "duplicate_order_ids": duplicate, "unexpected_order_ids": unexpected,
            "capacity_excess_by_vehicle": capacity, "depot_overtime_by_vehicle": overtime,
            "depot_return_due": replay.depot_due, "fleet_excess": fleet_excess}
