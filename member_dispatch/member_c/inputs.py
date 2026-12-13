"""Load and verify the frozen A, B and D inputs for Member C."""
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from types import ModuleType
import json
import random
import sys

from replay import TIME_TOLERANCE, simulate

ROOT = Path(__file__).resolve().parent
DEFAULT_UPSTREAM = ROOT.parents[1] / "_phase0_dispatch_audit.git" / "phase0_snapshot" / "d-solomon" / "member_dispatch"
LOCK = ROOT / "dependency_lock.json"
LEVELS = (30.0, 60.0, 120.0)
SEED = 1
SMOKE_INSTANCES = ("C101", "R101", "RC101")
PROTOCOL = "solomon-c-phase1-v1"


@dataclass(frozen=True)
class Case:
    instance: dict
    saved: dict
    routes: tuple
    route_sha256: str
    input_sha256: str


def digest_json(value):
    raw = json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return sha256(raw.encode("utf-8")).hexdigest()


def load_module(name, path):
    module = ModuleType(name)
    module.__file__ = str(path)
    exec(compile(path.read_bytes(), str(path), "exec"), module.__dict__)
    return module


class Bundle:
    def __init__(self, upstream=DEFAULT_UPSTREAM):
        self.root = Path(upstream).resolve()
        self.lock = json.loads(LOCK.read_text(encoding="utf-8"))
        for rel, metadata in self.lock["files"].items():
            content = (self.root / rel).read_bytes()
            content_hashes = {sha256(content).hexdigest()}
            if b"\r\n" in content:
                content_hashes.add(sha256(content.replace(b"\r\n", b"\n")).hexdigest())
            if not content_hashes.intersection((metadata["snapshot_sha256"], metadata["git_content_sha256"])):
                raise ValueError(f"Frozen dependency differs: {rel}")
        a_name = "solomon_dispatch_baselines"
        self.a = load_module(a_name, self.root / f"code/{a_name}.py")
        previous_a = sys.modules.get(a_name)
        sys.modules[a_name] = self.a
        try:
            self.d = load_module("member_d_robustness", self.root / "code/member_d_robustness.py")
        finally:
            if previous_a is None:
                del sys.modules[a_name]
            else:
                sys.modules[a_name] = previous_a

        self.plan = self._read("b_100.json")
        names = {Path(rel).stem.upper() for rel in self.lock["files"] if rel.endswith(".txt") and rel.startswith("data/")}
        actual = {p.stem.upper() for p in (self.root / "data").glob("*.txt")}
        if self.plan["customer_limit"] != 0 or names != actual or names != set(self.plan["instances"]) or len(names) != 56:
            raise ValueError("Expected all 56 frozen Solomon instances and B plans")
        self.names = tuple(sorted(names))

    def _read(self, name):
        return json.loads((self.root / "results" / name).read_text(encoding="utf-8"))

    def d_archive(self):
        return self._read("d_100.json")

    def case(self, name):
        rel = f"data/{name.lower()}.txt"
        instance = self.a.load_instance(self.root / rel, 0)
        saved = self.plan["instances"][name]["member_b"]
        lookup = {int(n["id"]): index for index, n in enumerate(instance["nodes"])}
        routes = tuple(tuple(lookup[i] for i in route) for route in saved["routes"])
        return Case(instance, saved, routes, digest_json(saved["routes"]),
                    self.lock["files"][rel]["git_content_sha256"])

    def d_block(self, case, level, seed=SEED):
        """Use D's exact seed string and call order. This is simulator-side data."""
        level = float(level)
        rng = random.Random(f"{case.instance['name']}|courier_block|{level}|{seed}")
        table = self.d.travel_table(case.instance, "courier_block", level, rng)
        block = self.d.block_plan(case.routes, level, rng)
        if block is None or table != case.instance["distance"]:
            raise ValueError("Expected one valid D block and unchanged arc times")
        return block


def family(name):
    return name[:-2]


def partitions(names):
    """Assign Phase 0 smoke instances to development and rank the rest by hash."""
    entries = []
    for group in sorted({family(name) for name in names}):
        members = sorted(name for name in names if family(name) == group)
        forced = set(members).intersection(SMOKE_INSTANCES)
        ranked = sorted(set(members) - forced,
                        key=lambda name: sha256(f"{PROTOCOL}|split|{name}".encode()).digest())
        held_out = set(ranked[:round(len(members) / 4)])
        entries.extend({"instance": name, "instance_family": group,
                        "split": "held_out" if name in held_out else "development"}
                       for name in members)
    payload = {"protocol": PROTOCOL, "method": "instance-stratified SHA-256 rank, round(group_size/4); prior smoke instances forced to development",
               "forced_development": list(SMOKE_INSTANCES), "instances": sorted(entries, key=lambda item: item["instance"])}
    return payload


def scenario_manifest(bundle, split):
    rows = []
    for entry in split["instances"]:
        name = entry["instance"]
        case = bundle.case(name)
        if not case.routes or any(len(route) < 3 for route in case.routes):
            raise ValueError(f"{name}: D requires deployed routes with customer stops")
        normal = simulate(case.instance, case.routes)
        common = {**entry, "initial_route_sha256": case.route_sha256,
                  "instance_sha256": case.input_sha256, "deployed_vehicles": len(case.routes)}
        for level in (0.0, *LEVELS):
            scenario_id = "sc-" + digest_json([PROTOCOL, name, level, SEED, case.route_sha256])[:20]
            event = None
            if level:
                block = bundle.d_block(case, level)
                i, j = block["route"], block["after_stops"]
                visit = case.saved["route_details"][i]["visits"][j]
                node = case.instance["nodes"][case.routes[i][j+1]]
                if visit["node_id"] != int(node["id"]):
                    raise ValueError(f"{name}: D anchor does not agree with B's visit")
                occurred_at = normal.vehicles[i].stops[j].service_finished_at
                if abs(occurred_at - (visit["service_start"] + node["service"])) > TIME_TOLERANCE:
                    raise ValueError(f"{name}: replay anchor differs from B\'s planned completion")
                event = {"family": "courier_block", "seed": SEED, "affected_vehicle_id": f"b:{i}",
                         "after_stops": j, "station_id": visit["node_id"], "occurred_at": occurred_at,
                         "duration": level, "released_at": occurred_at + level}
            rows.append({**common, "scenario_id": scenario_id, "duration": level,
                         "policy": "baseline" if level else "normal_reference", "event": event})
    if len({r["scenario_id"] for r in rows}) != len(rows):
        raise ValueError("Scenario ID collision")
    return {"protocol": PROTOCOL, "plan_blob": bundle.lock["files"]["results/b_100.json"]["git_blob"],
            "d_commit": bundle.lock["commits"]["d-solomon"], "split_sha256": digest_json(split),
            "units": {"time": "Solomon time units", "distance": "Solomon distance units"},
            "scenarios": rows}
