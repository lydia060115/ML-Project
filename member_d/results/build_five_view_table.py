# -*- coding: utf-8 -*-
"""Assemble the five-view, three-budget paired table from the graded Test submissions."""
import json
from pathlib import Path

PKG = Path(__file__).resolve().parents[1]
VIEWS = ("clean", "noise_only", "missing_only", "outage_only", "mixed")
BUDGETS = ("5", "10", "20")
LABEL = {"clean": "clean", "noise_only": "noise only", "missing_only": "missing only",
         "outage_only": "outage only", "mixed": "mixed"}

rows = []
for view in VIEWS:
    for budget in BUDGETS:
        entry = {}
        for arm in ("with", "without"):
            path = PKG / "test_results" / f"D_{arm}_test_{view}_metrics.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            r = data["results"][budget]
            entry[arm] = dict(coverage_pct=round(r["known_late_coverage"] * 100, 4),
                              hits=int(r["identified_late"]),
                              alerts=int(r["alerts"]),
                              precision_pct=round(r["known_alert_precision"] * 100, 4),
                              median_lead=round(float(r["median_lead_minutes"]), 2))
        gap = round(entry["with"]["coverage_pct"] - entry["without"]["coverage_pct"], 4)
        rows.append(dict(view=view, budget=int(budget), with_arm=entry["with"], without_arm=entry["without"],
                         net_hits=entry["with"]["hits"] - entry["without"]["hits"], gap_pp=gap))

(PKG / "results" / "D_five_view_three_budget.json").write_text(
    json.dumps(dict(protocol="K = 5, 10, 20 on the five supplied Test views, paired by candidate key",
                    cells=rows), indent=2) + "\n", encoding="utf-8")

lines = ["# Five Test views at three budget levels", "",
         "Paired by candidate key: the same rows, the same replay rule, the only difference being whether "
         "`courier_open_orders` is an input. Coverage is over known-late orders, precision over alerts with a "
         "known outcome.", "",
         "| View | K | with coverage | without coverage | gap | net hits | with alerts | without alerts |",
         "| --- | --- | --- | --- | --- | --- | --- | --- |"]
for r in rows:
    lines.append(f"| {LABEL[r['view']]} | {r['budget']} | {r['with_arm']['coverage_pct']:.2f}% "
                 f"({r['with_arm']['hits']:,}) | {r['without_arm']['coverage_pct']:.2f}% "
                 f"({r['without_arm']['hits']:,}) | {r['gap_pp']:+.2f} pp | {r['net_hits']:+d} | "
                 f"{r['with_arm']['alerts']:,} | {r['without_arm']['alerts']:,} |")

lines += ["", "The gap narrows as the budget widens. At K=5 the with-load arm finds 329-394 more late orders "
          "(+4.03 to +4.82 pp); at K=10 it is 95-167 (+1.16 to +2.04 pp); at K=20 both arms sit at 99.2-99.6 % "
          "and only 11-31 orders separate them, because twenty slots per round nearly cover every late order "
          "regardless of ranking. The mixed view gives the smallest gain at every budget - +4.03, +1.16 and "
          "+0.13 pp - which is what a feed that is noisy, incomplete and interrupted at once should do.", ""]
(PKG / "results" / "D_five_view_three_budget.md").write_text("\n".join(lines), encoding="utf-8")
print("\n".join(lines))
