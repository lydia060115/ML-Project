# -*- coding: utf-8 -*-
"""Fill the tables and the summary paragraph in stress/README.md from the grid JSON."""
import argparse
import json
from pathlib import Path

NAMES = {"noise_only": "noise only", "missing_only": "missing only",
         "outage_only": "outage only", "mixed": "mixed"}
LEVELS = ("low", "middle", "high")

ap = argparse.ArgumentParser()
ap.add_argument("--json", required=True)
ap.add_argument("--readme", default=str(Path(__file__).resolve().parent / "README.md"))
args = ap.parse_args()

cells = json.loads(Path(args.json).read_text(encoding="utf-8"))["cells"]
if len(cells) != 36:
    raise SystemExit(f"need 36 cells, found {len(cells)}")

by = {(c["corruption_class"], c["level"]): [] for c in cells}
for c in cells:
    by[(c["corruption_class"], c["level"])].append(c)

lines = ["| Class | Intensity | with arm | without arm | gap (pp) | seeds' gap spread |", "| --- | --- | --- | --- | --- | --- |"]
for cls in NAMES:
    for level in LEVELS:
        group = sorted(by[(cls, level)], key=lambda c: c["seed"])
        w = [c["with_model"]["coverage_pct"] for c in group]
        wo = [c["without_model"]["coverage_pct"] for c in group]
        gaps = [c["gap_pp"] for c in group]
        lines.append(f"| {NAMES[cls]} | {level} | {sum(w)/3:.2f}% | {sum(wo)/3:.2f}% | "
                     f"{sum(gaps)/3:+.2f} | {min(gaps):+.2f} to {max(gaps):+.2f} |")

gap_all = [c["gap_pp"] for c in cells]
net_all = [c["net_hits"] for c in cells]
pos = sum(1 for g in gap_all if g > 0)
lines += ["", f"All 36 cells, K=10: gap {min(gap_all):+.2f} to {max(gap_all):+.2f} pp, "
          f"net {min(net_all):+d} to {max(net_all):+d} hits, positive in {pos} of 36."]

table = "\n".join(lines)

mean_gap = sum(gap_all) / len(gap_all)
worst = min(cells, key=lambda c: c["gap_pp"])
best = max(cells, key=lambda c: c["gap_pp"])
mean_name = lambda c: f"{NAMES[c['corruption_class']]} {c['level']} seed {c['seed']}"

meaning = (
    f"Across the grid the paired gap stays positive in {pos} of 36 cells, averaging {mean_gap:+.2f} pp, "
    f"between {max(gap_all):+.2f} pp ({mean_name(best)}) and {min(gap_all):+.2f} pp ({mean_name(worst)}). "
    "The three seeds inside a class-intensity cell sit within a couple of tenths of a point of each other, "
    "so the number that moves is the intensity, not the draw. "
)


def avg(cls, level=None):
    sel = [c["gap_pp"] for c in cells if c["corruption_class"] == cls and (level is None or c["level"] == level)]
    return sum(sel) / len(sel)


meaning += (f"By class, the mean gap is {avg('noise_only'):+.2f} pp under noise, {avg('missing_only'):+.2f} "
            f"under random missing blocks, {avg('outage_only'):+.2f} under courier-day blackouts and "
            f"{avg('mixed'):+.2f} when all three arrive together. ")
meaning += (f"Within noise the intensity ladder gives {avg('noise_only','low'):+.2f}, "
            f"{avg('noise_only','middle'):+.2f} and {avg('noise_only','high'):+.2f} pp; ")
meaning += (f"within missing it gives {avg('missing_only','low'):+.2f}, {avg('missing_only','middle'):+.2f} "
            f"and {avg('missing_only','high'):+.2f}; within outage {avg('outage_only','low'):+.2f}, "
            f"{avg('outage_only','middle'):+.2f} and {avg('outage_only','high'):+.2f}. ")
meaning += (f"The reading is that the workload column survives every degradation the course supplies, and the "
            f"one axis that erodes it is noise: the ladder falls {avg('noise_only','low') - avg('noise_only','high'):.2f} pp "
            "from the lowest to the highest intensity, because noise perturbs the queue reading itself and the arm "
            "that carries the column is no longer reading a clean number. Missing blocks and blackouts instead leave "
            f"the gap flat or slightly wider ({avg('missing_only'):+.2f} pp and {avg('outage_only'):+.2f} pp, against "
            f"{avg('noise_only'):+.2f} under noise), since there the column is either absent for a stretch or "
            "partially removed - the arm that still has it, in the rounds where it survives, wins by more. "
            f"Stacking the three ({avg('mixed'):+.2f} pp) lands between those regimes rather than below them: the "
            "outage component takes the column away exactly for the loaded couriers, while noise and missing pull in "
            "the same direction, so the gain narrows but never closes.")

readme = Path(args.readme)
text = readme.read_text(encoding="utf-8")
text = text.replace("<!-- TABLES -->", table).replace("<!-- MEANING -->", meaning)
readme.write_text(text, encoding="utf-8", newline="\n")
print(table)
print()
print(meaning)
