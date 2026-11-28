"""Reusable public decision adapter and separate historical replay export."""
from argparse import ArgumentParser
from dataclasses import asdict
from math import isfinite
from pathlib import Path

from frozen import POLICIES, phase5_inputs, read, upstream_default
from audit import audit_moves, check_public, rescore
from enhanced import cheapest, pool
from eta import predict, predicted_start, risk
from hybrid import execute, standard_risks
from inputs import Bundle
from joint import Joint, apply_joint
from online import State, apply, event_risks, public_state
from policy import Proposal, choose
from replay import Block, simulate
from run import write_json
from run_phase2 import raw_trace
from run_phase4 import stable
from scoring import score
from search import scan

VERSION = "member-c.dispatch.v1"
METHOD = dict(zip(POLICIES, (None, "exact"), strict=True))
PUBLIC_FIELDS = {"kind", "schema_version", "instance", "as_of", "events", "couriers",
                 "risk_orders", "eligible_order_ids", "known_orders", "state_revision",
                 "transferred_ids", "capacity", "nodes"}


def proposal_record(public, source, order, candidate, phase, remaining, strategy):
    revision = public["state_revision"]
    receiver = candidate["receiver_id"]
    position = candidate["insert_at"]
    if phase == "joint":
        action = Joint(revision, order, source, receiver, position, candidate["operation"],
                       candidate["from_index"], candidate["to_index"])
    else:
        action = Proposal(revision, order, source, receiver, position)
    return {"schema_version": VERSION, "as_of": public["as_of"], "proposal": asdict(action), "phase": phase,
            "cursor": {"as_of": public["as_of"], "expected_revision": revision + 1,
                       "basic_remaining": remaining, "strategy": strategy, "source_id": source}}


def next_proposal(observation, strategy="Basic C", cursor=None):
    """Return one atomic action from a Phase 2 public snapshot, without advancing time."""
    method = METHOD[strategy]
    check_public(observation)
    if set(observation) != PUBLIC_FIELDS or observation["schema_version"] != "0.2-phase2":
        raise ValueError("Expected the Phase 2 public snapshot fields")
    public = {**observation, "nodes": {int(i): node for i, node in observation["nodes"].items()}}
    at = public["as_of"]
    result = {"schema_version": VERSION, "as_of": at, "proposal": None, "phase": None, "cursor": None}
    if not public["events"]:
        if cursor is not None:
            raise ValueError("Cursor refers to a block that is absent from this snapshot")
        return result
    if len(public["events"]) != 1:
        raise ValueError("The frozen benchmark supports one courier block")
    source = public["events"][0]["affected_vehicle_id"]
    donor = pool(public)[source]
    transferred = set(public["transferred_ids"])
    if cursor is None:
        earlier = [order for order, _ in event_risks(public, donor)]
    else:
        if (cursor["as_of"], cursor["expected_revision"], cursor["strategy"], cursor["source_id"]) != (
            at, public["state_revision"], strategy, source
        ):
            raise ValueError("Cursor must follow a successful commit at the same tick")
        earlier = cursor["basic_remaining"]
    forecast = predict(public, donor)
    for index, order in enumerate(earlier):
        if not risk(public, order, predicted_start(public, donor, forecast, order)):
            continue
        if order not in donor["pending_ids"] or order in transferred:
            continue
        _, _, chosen = choose(public, donor, order)
        if chosen:
            return proposal_record(public, source, order, chosen, "simple", earlier[index + 1:], strategy)
    if method is None:
        return result
    remaining = [order for order in standard_risks(public, donor) if order not in transferred]
    for order in remaining:
        _, _, chosen = choose(public, donor, order)
        if chosen:
            return proposal_record(public, source, order, chosen, "simple_refresh", [], strategy)
    for order in remaining:
        choices, _, _, _, _ = scan(public, donor, order, method)
        if choices:
            return proposal_record(public, source, order, cheapest(choices), "joint", [], strategy)
    return result


def verify_public_loop(reference, result, strategy):
    state = reference
    replayed = []
    for tick in result["decisions"]:
        at = tick["at"]
        cursor = None
        while True:
            value = next_proposal(public_state(state, at), strategy, cursor)
            record = value["proposal"]
            if record is None:
                break
            if "operation" in record:
                state = apply_joint(state, at, Joint(**record))
            else:
                state = apply(state, at, Proposal(**record))
            replayed.append((record, value["phase"], at, state.revision))
            cursor = value["cursor"]
    expected = [({k: m[k] for k in ("base_revision", "order_id", "source_id", "receiver_id", "insert_at",
                 "operation", "i", "j") if k in m}, m["phase"], m["decided_at"], m["new_revision"])
                for m in result["moves"]]
    if expected != replayed or state != result["state"]:
        raise ValueError("Public adapter differs from canonical frozen policy")


def event_from_notices(case, notices):
    """Translate two already-observed block notices into the simulator's historical event."""
    if len(notices) != 2:
        raise ValueError("Historical replay requires start and release observations")
    start, end = notices
    if (start["event_type"], end["event_type"]) != ("block_started", "block_released"):
        raise ValueError("Supply block_started followed by block_released")
    vehicle, station = start["affected_vehicle_id"], start["station_id"]
    if (vehicle, station) != (end["affected_vehicle_id"], end["station_id"]):
        raise ValueError("Historical notifications must identify the same block")
    normal = simulate(case.instance, case.routes)
    prior, released = (float(notice["observed_at"]) for notice in notices)
    if not isfinite(prior) or not isfinite(released) or prior < 0 or released <= prior:
        raise ValueError("Notification clocks must be finite and increasing")
    route = {r.vehicle_id: r for r in normal.vehicles}.get(vehicle)
    if route is None:
        raise ValueError("The affected vehicle is absent from B's plan")
    matching = [i for i, stop in enumerate(route.stops) if stop.order_id == station and abs(stop.service_finished_at-prior) <= 1e-7]
    if len(matching) != 1:
        raise ValueError("The block start must match completion of an actual B-plan customer service")
    after = matching[0]
    return {"affected_vehicle_id": vehicle, "station_id": station, "after_stops": after,
            "occurred_at": prior, "released_at": released, "duration": released-prior}


def export_case(case, event, strategy="Basic C", *, verify_online=False):
    reference = State(simulate(case.instance, case.routes, Block.from_event(event)))
    result = execute(case, event, method=METHOD[strategy], confirm=False)
    state = result["state"]
    baseline_score, actual_score = score(reference.replay), score(state.replay)
    rescore(case, state.replay, actual_score, event)
    if verify_online:
        verify_public_loop(reference, result, strategy)
    observations = audit_moves(case, event, result, include_snapshots=True)
    baseline, actual = (raw_trace(r, s, reference) for r, s in
                        ((reference, baseline_score), (state, actual_score)))
    initial = [{"vehicle_id": vehicle["vehicle_id"], "customer_ids": ids}
               for vehicle, ids in zip(baseline["vehicles"], case.saved["routes"], strict=True)]
    return {"schema_version": VERSION, "mode": "historical_offline", "instance": case.instance["name"],
            "strategy": strategy, "initial_route_sha256": case.route_sha256,
            "initial_routes": initial, "coordinates": actual["coordinates"], "frozen_event": event,
            "baseline": baseline, "actual": actual, "observations": observations,
            "transfers": result["moves"], "constraint_checks": {
                "independent_rescore": "PASS", "committed_route_history_and_revisions": "PASS",
                "baseline_integrity_ok": baseline_score["integrity_ok"], "strategy_integrity_ok": actual_score["integrity_ok"],
                "baseline_time_constraints_met": baseline_score["time_constraints_met"],
                "strategy_time_constraints_met": actual_score["time_constraints_met"]},
            "strategy_fingerprint": stable(state, result["moves"], result["decisions"], result["searches"])}


def main():
    parser = ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    offline = modes.add_parser("offline")
    offline.add_argument("--upstream", type=Path, default=upstream_default())
    offline.add_argument("--strategy", choices=POLICIES, default=POLICIES[0])
    offline.add_argument("--out", type=Path, required=True)
    select = offline.add_mutually_exclusive_group(required=True)
    select.add_argument("--physical-id")
    select.add_argument("--notices", type=Path)
    offline.add_argument("--instance", choices=None)
    live = modes.add_parser("propose")
    live.add_argument("--input", type=Path, required=True)
    live.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.mode == "propose":
        request = read(args.input)
        value = next_proposal(request["observation"], request.get("strategy", POLICIES[0]), request.get("cursor"))
    else:
        if args.physical_id:
            design = phase5_inputs(args.upstream)
            frozen = design["index"][args.physical_id]
            case, event = design["bundle"].case(frozen["instance"]), frozen["event"]
        else:
            if not args.instance:
                parser.error("--notices requires --instance")
            case = Bundle(args.upstream).case(args.instance.upper())
            event = event_from_notices(case, read(args.notices))
        value = export_case(case, event, args.strategy, verify_online=True)
    write_json(args.out, value)


if __name__ == "__main__":
    main()
