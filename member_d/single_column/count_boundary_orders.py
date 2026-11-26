# -*- coding: utf-8 -*-
"""
Count the orders that sit on the window boundary: they are in the candidate pool of a
validation window although their accept_time is earlier than the window start, which is
why they are absent from that window's training set (A's censoring rule keeps them out).

Validation of the method: applied to the shipped 2022-08-20 window it returns the same 566
orders that C's C_boundary_sensitivity.json drops, so the count is defined the same way.

Usage:
    python count_boundary_orders.py --raw <0000.parquet> \
        --window <validation_snapshots.parquet> --start 2022-07-16 \
        [--out <record.json>]
"""
import argparse
import json
from pathlib import Path

import duckdb

ap = argparse.ArgumentParser()
ap.add_argument("--raw", required=True)
ap.add_argument("--window", required=True, help="validation_snapshots.parquet of the window")
ap.add_argument("--start", required=True, help="window start, YYYY-MM-DD")
ap.add_argument("--out", help="optional record json to carry the block")
args = ap.parse_args()

con = duckdb.connect()
con.execute(f"""
CREATE OR REPLACE TABLE raw AS
SELECT order_id,
       strptime('2022-' || CAST(accept_time AS VARCHAR), '%Y-%m-%d %H:%M:%S') AS accept_ts
FROM read_parquet('{args.raw}');
CREATE OR REPLACE TABLE pool AS
SELECT DISTINCT order_id FROM read_parquet('{args.window}');
""")

pool_orders = con.execute("SELECT count(*) FROM pool").fetchone()[0]
n, lo, hi, days = con.execute(f"""
    SELECT count(*), min(accept_ts), max(accept_ts), count(DISTINCT date(accept_ts))
    FROM pool p JOIN raw r USING (order_id)
    WHERE r.accept_ts < TIMESTAMP '{args.start} 00:00:00'
""").fetchone()

block = {
    "count": n,
    "window_start": f"{args.start} 00:00:00",
    "accept_time_min": str(lo),
    "accept_time_max": str(hi),
    "calendar_days": days,
    "share_of_pool_orders": round(n / pool_orders, 6),
}
print(f"pool orders {pool_orders:,}; accepted before {args.start}: {n:,} over {days} days")
print(json.dumps(block, indent=2))

if args.out:
    p = Path(args.out)
    obj = json.loads(p.read_text(encoding="utf-8"))
    new = {}
    for k, v in obj.items():
        new[k] = v
        if k == "unknown_outcome_orders":
            new["boundary_orders_accepted_before_start"] = dict(
                block,
                definition=("orders that appear in this window's candidate pool while their "
                            "accept_time is earlier than the window start, i.e. they were "
                            "accepted before the cut and are absent from that window's training set"),
                source="raw 0000.parquet accept_time joined on order_id against this window's candidate keys",
            )
    p.write_text(json.dumps(new, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"written to {p}")
