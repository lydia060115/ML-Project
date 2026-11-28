"""Freeze, verify and run the Phase 1 Solomon no-reassignment experiment."""
from argparse import ArgumentParser
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from time import perf_counter
import csv
import json
import platform
import sys
from importlib.metadata import version

from analysis import plot_all, summarize
from inputs import DEFAULT_UPSTREAM, PROTOCOL, ROOT, Bundle, digest_json, partitions, scenario_manifest
from replay import Block, TIME_TOLERANCE, simulate
from scoring import SCORING_VERSION, score
from validation import close, verify_b, verify_d

DEFAULT_MANIFESTS = ROOT / "manifests"


def write_json(path, payload):
    with path.open("x", encoding="utf-8", newline="\n") as out:
        json.dump(payload, out, ensure_ascii=False, indent=2, allow_nan=False)
        out.write("\n")


def write_csv(path, rows):
    with path.open("x", encoding="utf-8", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def frozen_inputs(bundle, folder, create=False):
    split = partitions(bundle.names)
    manifest = scenario_manifest(bundle, split)
    if create:
        folder.mkdir(parents=True, exist_ok=False)
        write_json(folder / "instance_split.json", split)
        write_json(folder / "scenarios.json", manifest)
    elif (read_json(folder / "instance_split.json") != split or read_json(folder / "scenarios.json") != manifest):
        raise ValueError("Frozen manifests differ from the locked inputs and protocol")
    return split, manifest


def gate(bundle, cases, scenarios):
    normal = {}
    validation = []
    for name, case in cases.items():
        trace = simulate(case.instance, case.routes)
        metrics = score(trace)
        validation.append(verify_b(bundle, case, trace, metrics))
        normal[name] = trace
    close(sum(r["distance"] for r in validation), 63623.28065076759, "B aggregate distance")
    if (sum(r["orders"] for r in validation), sum(r["deployed"] for r in validation)) != (5600, 448):
        raise ValueError("B aggregate order or vehicle count differs")
    d_cells, observations = verify_d(bundle, scenarios, cases)
    return normal, validation, d_cells, observations


def evaluate(row, case, normal):
    start = perf_counter()
    replay = simulate(case.instance, case.routes, Block.from_event(row["event"]))
    metrics = score(replay)
    metrics["runtime_seconds"] = perf_counter() - start
    if not metrics["integrity_ok"] or metrics["unserved"]:
        raise ValueError(f"{row['scenario_id']}: unexpected logic failure {metrics}")
    close(metrics["distance"], case.saved["total_distance"], f"{row['scenario_id']} fixed-route distance")
    changed = fully_absorbed = return_absorbed = None
    if row["event"] is not None:
        index = int(row["event"]["affected_vehicle_id"].split(":")[1])
        affected, control = replay.vehicles[index], normal.vehicles[index]
        shifts = [a.service_started_at - b.service_started_at
                  for a, b in zip(affected.stops, control.stops, strict=True)]
        return_shift = affected.depot_return_at - control.depot_return_at
        if any(shift < -TIME_TOLERANCE for shift in (*shifts, return_shift)):
            raise ValueError(f"{row['scenario_id']}: a nonnegative block advanced service or return")
        return_absorbed = abs(return_shift) <= TIME_TOLERANCE
        fully_absorbed = return_absorbed and all(abs(shift) <= TIME_TOLERANCE for shift in shifts)
        changed = not fully_absorbed
        for vehicle_index, trace in enumerate(replay.vehicles):
            if vehicle_index != index and trace != normal.vehicles[vehicle_index]:
                raise ValueError(f"{row['scenario_id']}: single-courier event changed another route")
    elif not metrics["time_constraints_met"]:
        raise ValueError(f"{row['scenario_id']}: unexpected normal-reference time violation")

    flat = {k: v for k, v in metrics.items() if not isinstance(v, (list, dict))}
    event = row["event"] or {}
    summary = {k: v for k, v in row.items() if k != "event"}
    summary.update({k: event.get(k) for k in ("affected_vehicle_id", "station_id", "occurred_at", "released_at")})
    summary.update(flat, fully_absorbed=fully_absorbed, return_delay_absorbed=return_absorbed,
                   schedule_affected=changed, loss_affected=not metrics["time_constraints_met"],
                   time_violation_source="external_delay" if not metrics["time_constraints_met"] else None)
    late = metrics["late_order_tardiness"]
    stops = [{**asdict(stop), "status": "late" if stop.order_id in late else "on_time"}
             for vehicle in replay.vehicles for stop in vehicle.stops]
    vehicles = [{"vehicle_id": vehicle.vehicle_id, "initial_customer_ids": vehicle.initial_customer_ids,
                 "actual_customer_ids": [s.order_id for s in vehicle.stops],
                 "depot_return_at": vehicle.depot_return_at,
                 "legs": [asdict(leg) for leg in vehicle.legs],
                 "blocks": [asdict(block) for block in vehicle.blocks]} for vehicle in replay.vehicles]
    raw = {"kind": "evaluation", "schema_version": "0.1-phase1", **row, "score": metrics,
           "scoring_version": SCORING_VERSION, "time_violation_source": summary["time_violation_source"],
           "stops": stops, "vehicles": vehicles, "transfers": [],
           "coordinates": [{"node_id": int(n["id"]), "xy": [n["x"], n["y"]]} for n in replay.nodes]}
    return summary, raw, replay


def stable_digest(payload):
    return digest_json({**payload, "score": {k: v for k, v in payload["score"].items() if k != "runtime_seconds"}})


def run_formal(cases, manifest, normal, out):
    rows, hashes, representative = [], {}, None
    out.mkdir(parents=True, exist_ok=False)
    with (out / "normal_reference.jsonl").open("x", encoding="utf-8", newline="\n") as references, \
         (out / "delayed_baseline.jsonl").open("x", encoding="utf-8", newline="\n") as delayed:
        for row in manifest["scenarios"]:
            name, duration = row["instance"], row["duration"]
            scalar, raw, replay = evaluate(row, cases[name], normal[name])
            repeat = evaluate(row, cases[name], normal[name])[1]
            digest = stable_digest(raw)
            if digest != stable_digest(repeat):
                raise ValueError(f"Nondeterministic replay: {row['scenario_id']}")
            hashes[row["scenario_id"]] = digest
            rows.append(scalar)
            stream = delayed if duration else references
            stream.write(json.dumps(raw, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n")
            if (name, duration) == ("RC101", 60.0):
                index = int(row["event"]["affected_vehicle_id"].split(":")[1])
                representative = normal[name].vehicles[index], replay.vehicles[index], replay.depot_due
    if (len(rows), sum(r["duration"] > 0 for r in rows)) != (224, 168) or representative is None:
        raise ValueError("Unexpected formal run coverage")
    summary = summarize(rows)
    write_json(out / "summary.json", {"protocol": PROTOCOL, "units": manifest["units"], "groups": summary})
    write_csv(out / "summary.csv", summary)
    write_csv(out / "scenario_metrics.csv", rows)
    write_csv(out / "held_out_metrics.csv", [r for r in rows if r["split"] == "held_out"])
    write_json(out / "repeatability.json", {"comparison": "canonical replay artifact excluding runtime_seconds",
                                           "matched_cases": len(hashes), "sha256_by_scenario": hashes})
    write_json(out / "provenance.json", {
        "protocol": PROTOCOL, "scoring_version": SCORING_VERSION, "time_tolerance": TIME_TOLERANCE,
        "dependencies_sha256": sha256((ROOT / "dependency_lock.json").read_bytes()).hexdigest(),
        "scenarios_sha256": digest_json(manifest), "split_sha256": manifest["split_sha256"],
        "code_sha256": {p.name: sha256(p.read_bytes()).hexdigest() for p in sorted(ROOT.glob("*.py"))},
        "python": sys.version, "platform": platform.platform(), "matplotlib": version("matplotlib")})
    figures = out / "figures"
    figures.mkdir()
    plot_all(summary, representative, figures)
    print(f"Phase 1 formal: {len(rows)} scenarios, {len(hashes)} repeat matches, written to {out}")


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("freeze", "verify", "run"))
    parser.add_argument("--upstream", type=Path, default=DEFAULT_UPSTREAM)
    parser.add_argument("--manifests", type=Path, default=DEFAULT_MANIFESTS)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.stage != "freeze" and args.out is None:
        parser.error("verify and run require a new --out directory")
    if args.out is not None and args.out.exists():
        parser.error("--out must be a new directory")
    bundle = Bundle(args.upstream)
    split, manifest = frozen_inputs(bundle, args.manifests, create=args.stage == "freeze")
    if args.stage == "freeze":
        held = sum(row["split"] == "held_out" for row in split["instances"])
        print(f"Frozen {len(manifest['scenarios'])} scenarios: {len(split['instances'])-held} development and {held} held-out instances")
        print(f"Manifest digest: {digest_json(manifest)}")
        return
    cases = {name: bundle.case(name) for name in bundle.names}
    normal, validation, d_cells, observations = gate(bundle, cases, manifest["scenarios"])
    print(f"Verification: B {len(validation)} instances / 5,600 orders; D {len(d_cells)} smoke cells")
    if args.stage == "verify":
        args.out.mkdir(parents=True, exist_ok=False)
        write_json(args.out / "b_zero_validation.json", validation)
        write_json(args.out / "d_small_sample.json", d_cells)
        write_json(args.out / "representative_observations.json", observations)
    else:
        run_formal(cases, manifest, normal, args.out)


if __name__ == "__main__":
    main()
