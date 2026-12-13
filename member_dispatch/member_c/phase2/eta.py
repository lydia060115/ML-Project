"""Shared nominal ETA for strategies. All inputs come from public observations."""
from dataclasses import dataclass
from math import hypot

from replay import Leg, Stop, TIME_TOLERANCE

INTERVAL = 10
HOLD_ESTIMATE = 30


@dataclass(frozen=True)
class Projection:
    stops: tuple
    legs: tuple
    return_at: float
    load: float

    @property
    def distance(self):
        return sum(leg.distance for leg in self.legs)

    @property
    def starts(self):
        return {stop.order_id: stop.service_started_at for stop in self.stops}


def project(nodes, vehicle, origin, clock, load, orders):
    stops, legs = [], []
    here = nodes[origin]
    for order in (*orders, 0):
        node = nodes[order]
        distance = hypot(here["x"] - node["x"], here["y"] - node["y"])
        arrival = clock + distance
        legs.append(Leg(origin, order, clock, arrival, distance))
        start = max(arrival, node["ready"])
        clock = start + node["service"]
        if order:
            load += node["demand"]
            stops.append(Stop(order, vehicle, arrival, start, clock, node["due"], load))
        origin, here = order, node
    return Projection(tuple(stops), tuple(legs), clock, load)


def predict(public, courier, pending=None):
    nodes = public["nodes"]
    locked = courier["locked_ids"]
    load = courier["onboard_load"] + courier["committed_load"]
    if courier["phase"] == "blocked":
        origin = courier["position"]["node_id"]
        clock = public["as_of"] + HOLD_ESTIMATE
    elif locked:
        origin, clock = locked[0], courier["available_at_estimate"]
    elif courier["phase"] == "at_depot":
        origin, clock = 0, courier["available_at_estimate"]
    else:
        return None
    orders = courier["pending_ids"] if pending is None else pending
    return project(nodes, courier["vehicle_id"], origin, clock, load, orders)


def predicted_start(public, courier, forecast, order):
    if order in courier["locked_ids"]:
        return courier["available_at_estimate"] - public["nodes"][order]["service"]
    return forecast.starts.get(order) if forecast is not None else None


def risk(public, order, start):
    return start is not None and start > public["nodes"][order]["due"] + TIME_TOLERANCE
