"""Fixed-route dispatch timeline and as-of observations for Solomon pickups."""
from collections import defaultdict
from dataclasses import asdict, dataclass
from math import hypot, isfinite

TIME_TOLERANCE = 1e-7


@dataclass(frozen=True)
class Block:
    affected_vehicle_id: str
    after_stops: int
    station_id: int
    occurred_at: float
    released_at: float

    @classmethod
    def from_event(cls, event):
        if event is None:
            return ()
        return (cls(event["affected_vehicle_id"], event["after_stops"], event["station_id"],
                    event["occurred_at"], event["released_at"]),)


@dataclass(frozen=True)
class Leg:
    from_node_id: int
    to_node_id: int
    departed_at: float
    arrived_at: float
    distance: float


@dataclass(frozen=True)
class Stop:
    order_id: int
    vehicle_id: str
    arrived_at: float
    service_started_at: float
    service_finished_at: float
    deadline: float
    load_after: float


@dataclass(frozen=True)
class VehicleTrace:
    vehicle_id: str
    initial_customer_ids: tuple
    stops: tuple[Stop, ...]
    legs: tuple[Leg, ...]
    blocks: tuple[Block, ...]
    depot_return_at: float


@dataclass(frozen=True)
class Replay:
    name: str
    depot_ready: float
    depot_due: float
    capacity: float
    fleet: int
    nodes: tuple
    vehicles: tuple[VehicleTrace, ...]


def simulate(instance, routes, blocks=()):
    """Replay immutable depot-to-depot routes. Blocks anchor after customer service."""
    nodes = instance["nodes"]
    distance = instance["distance"]
    if nodes[0]["service"] or nodes[0]["demand"]:
        raise ValueError("Solomon depot must have zero service and demand")
    events = defaultdict(dict)
    for event in blocks:
        if (event.after_stops < 0 or not isfinite(event.occurred_at)
                or not isfinite(event.released_at) or event.released_at <= event.occurred_at):
            raise ValueError("Invalid stop block")
        anchors = events[event.affected_vehicle_id]
        if event.after_stops in anchors:
            raise ValueError("More than one block at a single vehicle-stop anchor")
        anchors[event.after_stops] = event

    vehicles = []
    for route_index, route in enumerate(routes):
        if len(route) < 3 or route[0] != 0 or route[-1] != 0:
            raise ValueError("Each deployed route must start and end at the depot and have a customer")
        if any(index <= 0 or index >= len(nodes) for index in route[1:-1]):
            raise ValueError("Invalid customer index")
        vehicle_id = f"b:{route_index}"
        anchors = events.pop(vehicle_id, {})
        ids = tuple(int(nodes[i]["id"]) for i in route[1:-1])
        clock, load = nodes[0]["ready"], 0.0
        stops, legs, applied = [], [], []
        for j, (origin, dest) in enumerate(zip(route, route[1:])):
            node = nodes[dest]
            length = distance[origin][dest]
            arrival = clock + length
            legs.append(Leg(int(nodes[origin]["id"]), int(node["id"]), clock, arrival, length))
            start = max(arrival, node["ready"])
            if dest == 0:
                clock = start
                break
            clock = start + node["service"]
            load += node["demand"]
            stops.append(Stop(int(node["id"]), vehicle_id, arrival, start, clock, node["due"], load))
            block = anchors.pop(j, None)
            if block is not None:
                if block.station_id != int(node["id"]) or abs(block.occurred_at - clock) > TIME_TOLERANCE:
                    raise ValueError(f"{vehicle_id}: stop block does not match actual service completion")
                # Service completion precedes the block; the simulator owns the release time.
                end = block.released_at
                if end <= clock:
                    raise ValueError(f"{vehicle_id}: release precedes actual service completion")
                applied.append(Block(vehicle_id, j, block.station_id, clock, end))
                clock = end
        if anchors:
            raise ValueError(f"{vehicle_id}: block has no matching route stop")
        vehicles.append(VehicleTrace(vehicle_id, ids, tuple(stops), tuple(legs), tuple(applied), clock))
    if events:
        raise ValueError(f"Block references undeployed vehicles: {sorted(events)}")
    return Replay(instance["name"], nodes[0]["ready"], nodes[0]["due"],
                  instance["capacity"], instance["fleet"], tuple(dict(n) for n in nodes), tuple(vehicles))


def estimate_return(nodes, remaining, location_id, available_at):
    """Nominal suffix prediction using only current commitments and instance data."""
    if available_at is None:
        return None
    clock = available_at
    here = nodes[location_id]
    for order_id in (*remaining, 0):
        target = nodes[order_id]
        clock = max(clock + hypot(here["x"] - target["x"], here["y"] - target["y"]), target["ready"])
        clock += target["service"]
        here = target
    return clock


def vehicle_state(replay, trace, as_of, nodes):
    completed = [stop for stop in trace.stops if stop.service_finished_at <= as_of]
    completed_ids = [stop.order_id for stop in completed]
    executed = [leg for leg in trace.legs if leg.arrived_at <= as_of]
    distance = sum(leg.distance for leg in executed)
    pending = list(trace.initial_customer_ids[len(completed):])
    picked_load = completed[-1].load_after if completed else 0.0
    travel = next((leg for leg in trace.legs if leg.departed_at <= as_of < leg.arrived_at), None)
    block = next((b for b in trace.blocks if b.occurred_at <= as_of < b.released_at), None)
    node_id = 0
    locked = []
    available = None
    estimate = None
    if as_of >= trace.depot_return_at:
        phase = "returned"
    elif block is not None:
        phase, node_id = "blocked", block.station_id
    elif travel is not None:
        phase, node_id = "traveling", travel.to_node_id
        if node_id:
            locked = [node_id]
            target = nodes[node_id]
            available = max(travel.arrived_at, target["ready"]) + target["service"]
        else:
            estimate = max(travel.arrived_at, replay.depot_ready)
    elif as_of < replay.depot_ready or not pending:
        phase, available = "at_depot", replay.depot_ready
    else:
        current = trace.stops[len(completed)]
        node_id = current.order_id
        phase = "waiting" if as_of < current.service_started_at else "serving"
        locked, available = [node_id], current.service_finished_at

    if travel is None:
        position = {"node_id": node_id, "xy": [nodes[node_id]["x"], nodes[node_id]["y"]]}
    else:
        progress = (as_of - travel.departed_at) / (travel.arrived_at - travel.departed_at)
        origin, destination = nodes[travel.from_node_id], nodes[travel.to_node_id]
        position = {"from_node_id": travel.from_node_id, "to_node_id": travel.to_node_id,
                    "progress": progress, "xy": [origin[k] + progress*(destination[k]-origin[k]) for k in ("x", "y")]}
        distance += travel.distance * progress

    unlocked = pending[len(locked):]
    if available is not None:
        estimate = estimate_return(nodes, unlocked, node_id, available)
    onboard = 0.0 if phase == "returned" else picked_load
    return {"vehicle_id": trace.vehicle_id, "as_of": as_of, "phase": phase, "position": position,
            "active_order_id": locked[0] if locked else None, "completed_ids": completed_ids,
            "executed_legs": [asdict(leg) for leg in executed], "locked_ids": locked, "pending_ids": unlocked,
            "remaining_route": [*pending, 0] if phase != "returned" else [],
            "picked_up_load": picked_load, "onboard_load": onboard,
            "remaining_capacity": replay.capacity - onboard,
            "committed_load": sum(nodes[i]["demand"] for i in locked), "distance_so_far": distance,
            "available_at_estimate": available, "estimated_depot_return_at": estimate,
            "depot_return_at": trace.depot_return_at if phase == "returned" else None,
            "can_receive_more": phase not in ("returned", "blocked") and not (travel is not None and node_id == 0)}


def observe(replay, as_of):
    """Return a detached policy observation. Only elapsed history and nominal ETAs are exposed."""
    if not isfinite(as_of) or as_of < 0:
        raise ValueError("Observation time must be finite and nonnegative")
    nodes = {int(n["id"]): n for n in replay.nodes}
    couriers = [vehicle_state(replay, trace, as_of, nodes) for trace in replay.vehicles]
    events = []
    for vehicle in replay.vehicles:
        for block in vehicle.blocks:
            if as_of < block.occurred_at:
                continue
            released = as_of >= block.released_at
            event_type = ("block_released" if released else
                          "block_started" if as_of == block.occurred_at else "block_ongoing")
            events.append({"event_type": event_type, "affected_vehicle_id": vehicle.vehicle_id,
                           "station_id": block.station_id, "occurred_at": block.occurred_at, "observed_at": as_of,
                           "elapsed_duration": min(as_of, block.released_at) - block.occurred_at})
    events.sort(key=lambda event: (event["occurred_at"], event["affected_vehicle_id"], event["station_id"]))
    return {"kind": "observation", "schema_version": "0.1-phase1", "instance": replay.name, "as_of": as_of,
            "events": events, "couriers": couriers, "risk_orders": [],
            "eligible_order_ids": sorted({order for c in couriers for order in c["pending_ids"]}),
            "known_orders": [dict(node) for node_id, node in nodes.items() if node_id]}
