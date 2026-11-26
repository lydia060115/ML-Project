# -*- coding: utf-8 -*-
"""Generate the 36 validation views one subprocess at a time (no capture, so nothing blocks)."""
import json
import os
import subprocess
import sys
from pathlib import Path

test = Path(sys.argv[1])
clean = Path(sys.argv[2])
raw = Path(sys.argv[3])
out = Path(sys.argv[4])
log = out / "gen_views.log"
out.mkdir(parents=True, exist_ok=True)

SEEDS = (20261124, 20261125, 20261126)
LEVELS = {
    "noise_only": [dict(noise_rate=0.10), dict(noise_rate=0.20), dict(noise_rate=0.40)],
    "missing_only": [dict(missing_rate=0.05), dict(missing_rate=0.10), dict(missing_rate=0.20)],
    "outage_only": [dict(outage_rate=0.10, outage_minutes=30), dict(outage_rate=0.10, outage_minutes=60),
                    dict(outage_rate=0.10, outage_minutes=120)],
    "mixed": [dict(noise_rate=0.10, missing_rate=0.05, outage_rate=0.10, outage_minutes=30),
              dict(noise_rate=0.20, missing_rate=0.10, outage_rate=0.10, outage_minutes=60),
              dict(noise_rate=0.40, missing_rate=0.20, outage_rate=0.10, outage_minutes=120)],
}
NAMES = ("low", "middle", "high")

jobs = []
for cls, levels in LEVELS.items():
    for name, cfg in zip(NAMES, levels):
        for seed in SEEDS:
            full = dict(noise_rate=0.0, missing_rate=0.0, outage_rate=0.0, outage_minutes=60,
                        waiting_noise_minutes=5.0, workload_noise_fraction=0.2)
            full.update(cfg)
            jobs.append((f"{cls}_{name}_s{seed}", seed, full))

for tag, seed, cfg in jobs:
    view = out / "views" / tag
    if (view / "validation_snapshots.parquet").is_file():
        print(f"skip {tag}", flush=True)
        continue
    cmd = [sys.executable, "-X", "utf8", str(test / "code" / "make_corrupted_pickup_dataset.py"),
           "--bundle", str(clean), "--raw", str(raw), "--out", str(view), "--splits", "validation",
           "--seed", str(seed), "--noise-rate", str(cfg["noise_rate"]), "--missing-rate", str(cfg["missing_rate"]),
           "--outage-rate", str(cfg["outage_rate"]), "--outage-minutes", str(cfg["outage_minutes"]),
           "--waiting-noise-minutes", str(cfg["waiting_noise_minutes"]),
           "--workload-noise-fraction", str(cfg["workload_noise_fraction"])]
    with log.open("a", encoding="utf-8") as handle:
        handle.write(f"== {tag} noise={cfg['noise_rate']} missing={cfg['missing_rate']} "
                     f"outage={cfg['outage_rate']}@{cfg['outage_minutes']} min seed={seed}\n")
        handle.flush()
        run = subprocess.run(cmd, stdout=handle, stderr=handle)
    if run.returncode != 0:
        raise SystemExit(f"generator failed for {tag}, see {log}")
    print(f"generated {tag}", flush=True)
print("all views present", flush=True)
