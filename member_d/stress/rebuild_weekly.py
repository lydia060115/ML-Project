"""Add the per-week view the stress JSON was missing.

The task book asks the stress grid to keep both the per-level and the per-week results. The 36
cells already exist; each arm's metrics file carries the grader's own `weekly` block. This
script re-reads those files (nothing is rescored) and attaches, per cell, the week-by-week
coverage of both arms and the paired gap on the same denominator.
"""
import argparse
import glob
import json
import os
import re


def weekly_rows(with_metrics, without_metrics, budget="10"):
    with_block = with_metrics["results"][budget]
    without_block = without_metrics["results"][budget]
    rows = []
    for w_row, w_out in zip(with_block["weekly"], without_block["weekly"]):
        start, end = w_row["start_inclusive"], w_row["end_exclusive"]
        if w_row["start_inclusive"] != w_out["start_inclusive"]:
            raise ValueError("the two arms disagree on the week grid")
        n = int(w_row["known_late_first_eligible_this_week"])
        with_hits = int(w_row["identified_late_from_these_orders"])
        without_hits = int(w_out["identified_late_from_these_orders"])
        rows.append({
            "start_inclusive": start,
            "end_exclusive": end,
            "known_late_first_eligible": n,
            "with_hits": with_hits,
            "without_hits": without_hits,
            "with_coverage_pct": round(100.0 * with_hits / n, 4) if n else None,
            "without_coverage_pct": round(100.0 * without_hits / n, 4) if n else None,
            "gap_pp": round(100.0 * (with_hits - without_hits) / n, 4) if n else None,
            "net": with_hits - without_hits,
        })
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scores-dir", required=True)
    parser.add_argument("--grid", required=True, help="D_stress_36_validation.json")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    metrics = {}
    pattern = re.compile(r"D_stress_(?P<tag>.+)_(?P<arm>with|without)_metrics\.json$")
    for path in glob.glob(os.path.join(args.scores_dir, "*_metrics.json")):
        match = pattern.search(os.path.basename(path))
        if not match:
            continue
        with open(path, encoding="utf-8") as handle:
            metrics[(match.group("tag"), match.group("arm"))] = json.load(handle)

    with open(args.grid, encoding="utf-8") as handle:
        grid = json.load(handle)

    total_week_cells = 0
    negative_week_cells = 0
    worst = None
    for cell in grid["cells"]:
        tag = cell["tag"]
        with_metrics = metrics[(tag, "with")]
        without_metrics = metrics[(tag, "without")]
        cell["weekly"] = weekly_rows(with_metrics, without_metrics)
        gaps = [row["gap_pp"] for row in cell["weekly"] if row["gap_pp"] is not None]
        cell["weekly_min_gap_pp"] = min(gaps) if gaps else None
        cell["weekly_negative_weeks"] = sum(1 for gap in gaps if gap < 0)
        total_week_cells += len(gaps)
        negative_week_cells += cell["weekly_negative_weeks"]
        for row in cell["weekly"]:
            if row["gap_pp"] is None:
                continue
            if worst is None or row["gap_pp"] < worst["gap_pp"]:
                worst = {
                    "tag": tag,
                    "start_inclusive": row["start_inclusive"],
                    "gap_pp": row["gap_pp"],
                    "known_late_first_eligible": row["known_late_first_eligible"],
                }

    grid["weekly_summary"] = {
        "cells": len(grid["cells"]),
        "weeks_per_cell": len(grid["cells"][0]["weekly"]) if grid["cells"] else 0,
        "week_cells": total_week_cells,
        "negative_week_cells": negative_week_cells,
        "worst_week": worst,
        "note": "each week is the grader's own seven-day block; the gap uses the orders whose first eligible snapshot is in that block, so both arms share the denominator",
    }

    with open(args.out, "w", encoding="utf-8") as handle:
        json.dump(grid, handle, ensure_ascii=False, indent=2)

    print(f"cells {grid['weekly_summary']['cells']}, week cells {total_week_cells}, "
          f"negative week cells {negative_week_cells}, worst {worst}")


if __name__ == "__main__":
    main()
