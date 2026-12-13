"""Finite recipient suffix reordering and immutable atomic joint updates."""
from collections import Counter
from dataclasses import dataclass, replace
from itertools import zip_longest

from eta import predict, risk
from online import State, UpdateRejected, public_state, splice
from policy import assess
from replay import TIME_TOLERANCE


@dataclass(frozen=True)
class Joint:
    base_revision: int
    order_id: int
    source_id: str
    receiver_id: str
    insert_at: int
    operation: str
    i: int
    j: int


def reorder(pending, operation, i, j):
    if not (0 <= i < len(pending) and 0 <= j < len(pending)) or i == j:
        raise UpdateRejected("HISTORY_LOCK_CONFLICT")
    result = list(pending)
    if operation == "relocate":
        result.insert(j, result.pop(i))
    elif operation == "swap":
        result[i],result[j] = result[j],result[i]
    else:
        raise UpdateRejected("HISTORY_LOCK_CONFLICT")
    return result


def local_options(public, donor, order, cap):
    """Return assessed options and per-receiver bounds, including pruned receivers."""
    candidates, diagnostics = [], []
    before_donor = predict(public, donor)
    after_donor = predict(public, donor, [i for i in donor["pending_ids"] if i != order])
    target = public["nodes"][order]
    for receiver in public["couriers"]:
        if not receiver["can_receive_more"] or receiver["vehicle_id"] == donor["vehicle_id"]:
            continue
        pending = receiver["pending_ids"]
        item = dict(vehicle_id=receiver["vehicle_id"],assessed=0, exhausted=False, pruned=None)
        diagnostics.append(item)
        before = predict(public, receiver)
        if before.load + target["demand"] > public["capacity"]:
            item["pruned"] = "CAPACITY_LOWER_BOUND"
            continue
        direct = predict(public, receiver, [order])
        if risk(public, order, direct.starts[order]):
            item["pruned"] = "TARGET_LOWER_BOUND_LATE"
            continue
        if len(pending) < 2:
            item["pruned"] = "FEWER_THAN_TWO_UNLOCKED_STOPS"
            continue

        n = len(pending)
        relocations = (("relocate",i,j) for i in range(n) for j in range(n) if i != j)
        swaps = (("swap",i,j) for i in range(n) for j in range(i+1,n))
        seen = set()
        for pair in zip_longest(relocations, swaps):
            for move in pair:
                if move is None:
                    continue
                operation, i, j = move
                changed = reorder(pending, operation, i, j)
                shadow = {**receiver, "pending_ids":changed}
                for pos in range(n+1):
                    seq = tuple([*changed[:pos],order,*changed[pos:]])
                    if seq in seen:
                        continue
                    if item["assessed"] == cap:
                        item["exhausted"] = True
                        break
                    seen.add(seq)
                    item["assessed"] += 1
                    candidate = assess(public, donor, shadow, order, pos, before_donor, after_donor, before)
                    candidates.append({**candidate, "operation":operation, "from_index":i, "to_index":j})
                if item["exhausted"]:
                    break
            if item["exhausted"]:
                break
    return candidates, diagnostics


def apply_joint(state, at, action):
    """Validate a single legal local move and transfer; no intermediate route is published."""
    if action.base_revision != state.revision:
        raise UpdateRejected("STATE_REVISION_CONFLICT")
    if action.order_id in state.transferred:
        raise UpdateRejected("ALREADY_TRANSFERRED")
    public = public_state(state, at)
    pool = {courier["vehicle_id"]:courier for courier in public["couriers"]}
    sources = {event["affected_vehicle_id"] for event in public["events"]}
    if (action.source_id not in sources or action.source_id == action.receiver_id or action.receiver_id not in pool):
        raise UpdateRejected("HISTORY_LOCK_CONFLICT")
    donor, receiver = pool[action.source_id], pool[action.receiver_id]
    order, pos = action.order_id, action.insert_at
    if order not in donor["pending_ids"]:
        raise UpdateRejected("HISTORY_LOCK_CONFLICT")
    if not receiver["can_receive_more"]:
        raise UpdateRejected("NO_AVAILABLE_COURIER")
    changed = reorder(receiver["pending_ids"], action.operation, action.i, action.j)
    if not 0 <= pos <= len(changed):
        raise UpdateRejected("HISTORY_LOCK_CONFLICT")
    before_donor = predict(public, donor)
    if not risk(public, order, before_donor.starts[order]):
        raise UpdateRejected("NO_PREDICTED_RISK")
    donor_tail = [i for i in donor["pending_ids"] if i != order]
    receiver_tail = [*changed[:pos],order,*changed[pos:]]
    verdict = assess(public, donor, {**receiver,"pending_ids":changed}, order, pos,
                     before_donor, predict(public, donor, donor_tail), predict(public, receiver))
    if verdict["reasons"]:
        raise UpdateRejected(verdict["reasons"][0])

    old = {v.vehicle_id:v for v in state.replay.vehicles}
    first = splice(old[action.source_id], donor, public["nodes"], donor_tail, at)
    second = splice(old[action.receiver_id], receiver, public["nodes"], receiver_tail, at)
    proposed = {**old, action.source_id:first, action.receiver_id:second}
    before = Counter(order for v in old.values() for order in v.initial_customer_ids)
    after = Counter(order for v in proposed.values() for order in v.initial_customer_ids)
    if before != after or set(after) != set(public["nodes"])-{0} or any(n != 1 for n in after.values()):
        raise UpdateRejected("HISTORY_LOCK_CONFLICT")
    return State(replace(state.replay, vehicles=tuple(proposed.values())),
                 state.revision+1,state.transferred | {order})
