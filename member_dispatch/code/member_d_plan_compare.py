"""Same delays, two plans: A's cheapest insertion versus B's member_b plan.

B reports 448 couriers and 63,623.28 distance against A's 497 and 85,846.41 at zero
delay. This script puts both plans through the identical scenarios of
member_d_robustness.py (same seed -> same arc times and same blocked courier index) and
records how each degrades (`as_is`) and what each needs to keep every window
(`resplit`). The point is not to re-rank the plans on a quiet day but to see whether
B's advantage survives a slow one.
"""

import argparse
import csv
import json
from pathlib import Path

from member_d_robustness import FAMILIES, replay_instance
from solomon_dispatch_baselines import load_instance

PLANS = ("cheapest_insertion", "member_b")
RESPONSES = ("as_is", "resplit")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--csv", type=Path, required=True)
    parser.add_argument("--seeds", type=int, default=5)
    args = parser.parse_args()

    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    names = sorted(plan["instances"])
    report, rows = {"seeds": list(range(1, args.seeds + 1)), "plans": list(PLANS),
                    "instances": {}}, []

    for name in names:
        instance = load_instance(args.data / (name.lower() + ".txt"), 0)
        lookup = {int(node["id"]): i for i, node in enumerate(instance["nodes"])}
        routes = {key: [[lookup[int(node)] for node in route]
                        for route in plan["instances"][name][key]["routes"]]
                  for key in PLANS}
        block = {"fleet": instance["fleet"],
                 "baseline": {key: {"couriers": plan["instances"][name][key]["vehicles_used"],
                                    "distance": round(plan["instances"][name][key]["total_distance"], 3)}
                              for key in PLANS},
                 "cells": []}
        for family, levels in FAMILIES.items():
            for level in levels:
                cell = {"family": family, "level": level}
                for key in PLANS:
                    acc = {response: [] for response in RESPONSES}
                    for seed in range(1, args.seeds + 1):
                        for response in RESPONSES:
                            out = replay_instance(instance, routes[key], response, family, level, seed)
                            acc[response].append(out)
                            rows.append({"instance": name, "plan": key, "family": family,
                                         "level": level, "seed": seed, "response": response,
                                         "couriers": out["couriers"],
                                         "served_on_time": out["served_on_time"],
                                         "late_stops": out["late_stops"],
                                         "lateness_minutes": round(out["lateness_minutes"], 3),
                                         "unserved": out["unserved"],
                                         "depot_overrun_vehicles": out["depot_overrun_vehicles"],
                                         "depot_overrun_minutes": round(out["depot_overrun_minutes"], 3),
                                         "distance": round(out["distance"], 3)})
                    cell[key] = {
                        response: {"mean_late_stops": round(sum(r["late_stops"] for r in acc[response]) / args.seeds, 2),
                                   "mean_couriers": round(sum(r["couriers"] for r in acc[response]) / args.seeds, 2),
                                   "mean_depot_vehicles": round(sum(r["depot_overrun_vehicles"] for r in acc[response]) / args.seeds, 2),
                                   "mean_depot_minutes": round(sum(r["depot_overrun_minutes"] for r in acc[response]) / args.seeds, 2),
                                   "mean_distance": round(sum(r["distance"] for r in acc[response]) / args.seeds, 2)}
                        for response in RESPONSES}
                block["cells"].append(cell)
        report["instances"][name] = block
        first = next(cell for cell in block["cells"]
                     if cell.get("family") == "travel_multiplier"
                     and abs(float(cell.get("level", 0)) - 1.25) < 1e-9)
        print(f"{name}: x1.25 late A {first['cheapest_insertion']['as_is']['mean_late_stops']:5.1f} "
              f"B {first['member_b']['as_is']['mean_late_stops']:5.1f} | couriers A "
              f"{first['cheapest_insertion']['resplit']['mean_couriers']:5.1f} B "
              f"{first['member_b']['resplit']['mean_couriers']:5.1f}", flush=True)

    args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    with args.csv.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"wrote {args.out} and {args.csv} ({len(rows)} rows)")


if __name__ == "__main__":
    main()



