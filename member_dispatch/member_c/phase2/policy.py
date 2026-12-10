"""Greedy feasible insertion. This module has no access to simulator truth."""
from dataclasses import asdict, dataclass

from eta import predict, risk
from replay import TIME_TOLERANCE


@dataclass(frozen=True)
class Proposal:
    base_revision: int
    order_id: int
    source_id: str
    receiver_id: str
    insert_at: int


def assess(public, donor, receiver, order, position, before_donor, after_donor, before_receiver):
    old_route = receiver["pending_ids"]
    proposed = [*old_route[:position], order, *old_route[position:]]
    after_receiver = predict(public, receiver, proposed)
    reasons = []
    if max(after_donor.load, after_receiver.load) > public["capacity"]:
        reasons.append("CAPACITY_INFEASIBLE")
    if risk(public, order, after_receiver.starts[order]):
        reasons.append("TARGET_ORDER_LATE")
    conflicts = []
    for before, after in ((before_donor, after_donor), (before_receiver, after_receiver)):
        before_starts = before.starts
        conflicts.extend(i for i, start in after.starts.items() if i != order
                         and risk(public, i, start) and not risk(public, i, before_starts[i]))
    if conflicts:
        reasons.append("OTHER_ORDER_TIME_WINDOW_CONFLICT")
    due = public["nodes"][0]["due"]
    donor_limit = before_donor.return_at if before_donor.return_at > due + TIME_TOLERANCE else due
    if (after_receiver.return_at > due + TIME_TOLERANCE
            or after_donor.return_at > donor_limit + TIME_TOLERANCE):
        reasons.append("DEPOT_DEADLINE_CONFLICT")
    delta = (after_donor.distance + after_receiver.distance
             - before_donor.distance - before_receiver.distance)
    return {"receiver_id": receiver["vehicle_id"], "insert_at": position, "reasons": reasons,
            "feasible": not reasons, "distance_delta": delta, "other_order_conflicts": conflicts,
            "projected_target_start": after_receiver.starts[order],
            "receiver_load_after": after_receiver.load, "donor_load_after": after_donor.load,
            "receiver_return_after": after_receiver.return_at, "donor_return_after": after_donor.return_at}


def choose(public, donor, order):
    candidates = []
    eligible = [v for v in public["couriers"] if v["vehicle_id"] != donor["vehicle_id"] and v["can_receive_more"]]
    before_donor = predict(public, donor)
    after_donor = predict(public, donor, [i for i in donor["pending_ids"] if i != order])
    for receiver in eligible:
        before_receiver = predict(public, receiver)
        for position in range(len(receiver["pending_ids"]) + 1):
            candidates.append(assess(public, donor, receiver, order, position, before_donor, after_donor, before_receiver))
    feasible = [c for c in candidates if c["feasible"]]
    selected = None
    if feasible:
        floor = min(c["distance_delta"] for c in feasible)
        selected = min((c for c in feasible if c["distance_delta"] <= floor + TIME_TOLERANCE),
                       key=lambda c: (c["receiver_id"], c["insert_at"]))
    return len(eligible), candidates, selected


def proposal(public, donor, order, selected):
    return Proposal(public["state_revision"], order, donor["vehicle_id"], selected["receiver_id"], selected["insert_at"])


def forecast_details(before, after):
    return {"service_starts_before": before.starts, "service_starts_after": after.starts,
            "predicted_depot_before": before.return_at, "predicted_depot_after": after.return_at,
            "planned_load_before": before.load, "planned_load_after": after.load,
            "remaining_distance_before": before.distance, "remaining_distance_after": after.distance}
