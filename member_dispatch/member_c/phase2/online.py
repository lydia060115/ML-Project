"""Versioned suffix updates over the original Phase 1 timeline, with private event truth."""
from collections import Counter
from dataclasses import asdict, dataclass, replace
from time import perf_counter

from eta import INTERVAL, predict, predicted_start, project, risk
from policy import assess, choose, forecast_details, proposal
from replay import Block, TIME_TOLERANCE, observe, simulate


class UpdateRejected(ValueError):
    pass


@dataclass(frozen=True)
class State:
    replay: object
    revision: int = 0
    transferred: frozenset = frozenset()


def public_state(state, at):
    public = observe(state.replay, at)
    public.update(schema_version="0.2-phase2", state_revision=state.revision,
                  transferred_ids=sorted(state.transferred), capacity=state.replay.capacity,
                  nodes={int(n["id"]): dict(n) for n in state.replay.nodes})
    return public


def ticks(event):
    if event is None:
        return
    start, end = event["occurred_at"], event["released_at"]
    yield start
    k = 1
    while start + k * INTERVAL < end - TIME_TOLERANCE:
        yield start + k * INTERVAL
        k += 1
    yield end


def splice(trace, courier, nodes, pending, as_of):
    n = len(courier["completed_ids"]) + len(courier["locked_ids"])
    prefix = trace.stops[:n]
    if any(b.after_stops >= n for b in trace.blocks):
        raise UpdateRejected("HISTORY_LOCK_CONFLICT")
    if prefix:
        last = prefix[-1]
        origin, clock, load = last.order_id, last.service_finished_at, last.load_after
    else:
        origin, clock, load = 0, nodes[0]["ready"], 0.0
    if trace.blocks and trace.blocks[-1].after_stops == n-1:
        clock = max(clock, trace.blocks[-1].released_at)
    if clock < as_of - TIME_TOLERANCE:
        raise UpdateRejected("HISTORY_LOCK_CONFLICT")
    suffix = project(nodes, trace.vehicle_id, origin, clock, load, pending)
    return replace(trace, initial_customer_ids=tuple(s.order_id for s in prefix) + tuple(pending),
                   stops=prefix + suffix.stops, legs=trace.legs[:n] + suffix.legs,
                   depot_return_at=suffix.return_at)


def apply(state, at, change):
    """Build both replacements, revalidate all invariants, then publish one new state."""
    if change.base_revision != state.revision:
        raise UpdateRejected("STATE_REVISION_CONFLICT")
    if change.order_id in state.transferred:
        raise UpdateRejected("ALREADY_TRANSFERRED")
    public = public_state(state, at)
    couriers = {v["vehicle_id"]: v for v in public["couriers"]}
    active_sources = {event["affected_vehicle_id"] for event in public["events"]}
    if (change.source_id not in active_sources or change.source_id == change.receiver_id
            or change.receiver_id not in couriers):
        raise UpdateRejected("HISTORY_LOCK_CONFLICT")
    donor, receiver = couriers[change.source_id], couriers[change.receiver_id]
    order, pos = change.order_id, change.insert_at
    if order not in donor["pending_ids"] or order in donor["locked_ids"]:
        raise UpdateRejected("HISTORY_LOCK_CONFLICT")
    target = receiver["pending_ids"]
    if not receiver["can_receive_more"]:
        raise UpdateRejected("NO_AVAILABLE_COURIER")
    if not 0 <= pos <= len(target):
        raise UpdateRejected("HISTORY_LOCK_CONFLICT")

    donor_pending = [i for i in donor["pending_ids"] if i != order]
    receiver_pending = [*target[:pos], order, *target[pos:]]
    donor_before = predict(public, donor)
    if not risk(public, order, donor_before.starts[order]):
        raise UpdateRejected("NO_PREDICTED_RISK")
    result = assess(public, donor, receiver, order, pos, donor_before,
                    predict(public, donor, donor_pending), predict(public, receiver))
    if result["reasons"]:
        raise UpdateRejected(result["reasons"][0])
    previous = {trace.vehicle_id: trace for trace in state.replay.vehicles}
    updated = {
        change.source_id: splice(previous[change.source_id], donor, public["nodes"], donor_pending, at),
        change.receiver_id: splice(previous[change.receiver_id], receiver, public["nodes"], receiver_pending, at),
    }
    new_vehicles = tuple(updated.get(v.vehicle_id, v) for v in state.replay.vehicles)
    def assignments(vehicles):
        return Counter(order for v in vehicles for order in v.initial_customer_ids)
    previous_assignments = assignments(state.replay.vehicles)
    new_assignments = assignments(new_vehicles)
    if (previous_assignments != new_assignments or any(n != 1 for n in new_assignments.values())
            or set(new_assignments) != set(public["nodes"]) - {0}):
        raise UpdateRejected("HISTORY_LOCK_CONFLICT")
    return State(replace(state.replay, vehicles=new_vehicles), state.revision+1, state.transferred | {order})


def event_risks(public, donor):
    forecast = predict(public, donor)
    return [(order, predicted_start(public, donor, forecast, order)) for order in donor["remaining_route"] if order]


def run_online(instance, routes, event, *, enabled=True):
    """Advance the event queue; only detached public snapshots enter ETA and policy."""
    state = State(simulate(instance, routes, Block.from_event(event)))
    decisions, transfers, timings = [], [], []
    if not enabled:
        return state, decisions, transfers, timings

    for at in ticks(event):
        started = perf_counter()
        public = public_state(state, at)
        notice = public["events"][-1]
        source = notice["affected_vehicle_id"]
        couriers = {v["vehicle_id"]: v for v in public["couriers"]}
        initial = event_risks(public, couriers[source])
        entries = []
        tick = {"at": at, "notice": notice, "revision_before": state.revision, "orders": entries}
        for order, _ in initial:
            public = public_state(state, at)
            couriers = {v["vehicle_id"]: v for v in public["couriers"]}
            donor = couriers[source]
            start = predicted_start(public, donor, predict(public, donor), order)
            deadline = public["nodes"][order]["due"]
            record = {"order_id": order, "source_id": source, "revision": state.revision,
                      "predicted_service_start": start, "due": deadline, "slack": deadline-start if start is not None else None,
                      "predicted_risk": risk(public, order, start), "candidates": [],
                      "candidate_couriers": 0, "candidate_positions": 0, "feasible_positions": 0}
            entries.append(record)
            if order in state.transferred:
                record["outcome"] = "ALREADY_TRANSFERRED"
            elif not record["predicted_risk"]:
                record["outcome"] = "NO_PREDICTED_RISK"
            elif order in donor["locked_ids"] or order not in donor["pending_ids"]:
                record["outcome"] = "ORDER_LOCKED"
            else:
                n, candidates, selected = choose(public, donor, order)
                record.update(candidates=candidates, candidate_couriers=n, candidate_positions=len(candidates),
                              feasible_positions=sum(c["feasible"] for c in candidates))
                if not n:
                    record["outcome"] = "NO_AVAILABLE_COURIER"
                elif selected is None:
                    record["outcome"] = "NO_FEASIBLE_INSERTION"
                else:
                    change = proposal(public, donor, order, selected)
                    target = couriers[change.receiver_id]
                    position = change.insert_at
                    donor_pending = [i for i in donor["pending_ids"] if i != order]
                    target_pending = [*target["pending_ids"][:position], order, *target["pending_ids"][position:]]
                    before_routes = {v.vehicle_id: v.initial_customer_ids for v in state.replay.vehicles}
                    try:
                        next_state = apply(state, at, change)
                    except UpdateRejected as error:
                        record["outcome"] = str(error)
                        raise
                    record["outcome"] = "SUCCESSFUL_TRANSFER"
                    updated_routes = {v.vehicle_id: v.initial_customer_ids for v in next_state.replay.vehicles}
                    transfer = {**asdict(change), "decided_at": at, "new_revision": next_state.revision,
                                "predicted_service_before": start, "predicted_service_after": selected["projected_target_start"],
                                "extra_remaining_distance": selected["distance_delta"],
                                "source": {"route_before": before_routes[source], "route_after": updated_routes[source],
                                           "picked_up_load": donor["onboard_load"], "locked_ids": donor["locked_ids"],
                                           **forecast_details(predict(public, donor), predict(public, donor, donor_pending))},
                                "receiver": {"route_before": before_routes[change.receiver_id],
                                             "route_after": updated_routes[change.receiver_id],
                                             "picked_up_load": target["onboard_load"], "locked_ids": target["locked_ids"],
                                             **forecast_details(predict(public, target), predict(public, target, target_pending))}}
                    transfers.append(transfer)
                    state = next_state
        tick.update(revision_after=state.revision, outcome="NO_PREDICTED_RISK" if not any(o["predicted_risk"] for o in entries)
                    else "SUCCESSFUL_TRANSFER" if state.revision > tick["revision_before"] else "NO_TRANSFER")
        decisions.append(tick)
        timings.append(perf_counter() - started)
    return state, decisions, transfers, timings
