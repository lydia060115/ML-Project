"""Check supplied aggregate tables against their model-specific source artifacts.

This verifies aggregate provenance, not unseen LR candidate predictions.
"""
import argparse
import csv
import json
from math import isclose
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
SUP = ROOT / "member_a/baseline_robustness"


def read(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--lr-receipt", type=Path, help="Optional aggregate receipt from check_lr_evidence.py")
    args = parser.parse_args()
    if args.out.exists():
        raise FileExistsError("Choose a new receipt path")
    tables = SUP / "work3/02_New_Baselines"
    all_rows = read(tables / "baseline_robustness_results.csv")
    assert len(all_rows) == 168
    keys = [(r["split"], r["scenario"], r["K"], r["model"]) for r in all_rows]
    assert len(set(keys)) == 168
    cells = {}
    for row in all_rows:
        cell = tuple(row[k] for k in ("split", "scenario", "K"))
        cells[cell] = cells.get(cell, 0) + 1
        late = 8170 if row["split"] == "test" else 7218
        assert isclose(float(row["coverage_pct"]), 100*int(row["identified_late"])/late, abs_tol=1e-10)
        if row["split"] == "test":
            assert isclose(float(row["precision_pct"]), 100*int(row["identified_late"])/int(row["alerts"]), abs_tol=1e-10)
    assert len(cells) == 21 and set(cells.values()) == {8}
    mixed = {r["model"]: r for r in read(tables / "mixed_comparison.csv")}
    expected = {"EDF": (7541, 186352), "LR": (7547, 185841), "B0": (7753, 185629),
                "B2": (7734, 185673), "B4": (7758, 185053), "Original C": (7539, 176614),
                "Enhanced C": (7605, 176611), "Order-weighted C": (7651, 175946)}
    for model, counts in expected.items():
        assert tuple(int(mixed[model][k]) for k in ("identified_late", "alerts")) == counts
    c_rows = {r["model"]: r for r in read(ROOT / "member_c/topk_optimization/delivery/04_historical/historical_test_K10.csv") if r["scenario"] == "mixed"}
    for model, source in (("Original C", "original"), ("Enhanced C", "enhanced"), ("Order-weighted C", "order_weighted")):
        assert tuple(int(c_rows[source][k]) for k in ("identified_late", "alerts")) == expected[model]
    for row in read(ROOT / "member_b/B_robustness/top10/test/comparison.csv"):
        if row["scenario"] == "mixed" and row["K"] == "10":
            assert tuple(int(row[k]) for k in ("identified_late", "alerts")) == expected[row["model"]]
    result = subprocess.run([sys.executable, "-B", str(SUP / "verify/check_intervals.py")],
                            check=True, capture_output=True, text=True)
    payload = {"status": "PASS", "aggregate_rows": 168, "complete_cells": 21,
               "matched_C_model_rows": 3, "paired_intervals": result.stdout.splitlines(),
               "lr_row_level_evidence_checked_in_this_run": False}
    if args.lr_receipt is not None:
        receipt = json.loads(args.lr_receipt.read_text(encoding="utf-8"))
        if (receipt.get("status") != "PASS" or receipt.get("evidence_version") != "LR-v2"
                or receipt.get("model_sha256") != "64217fffc04a288afb5cccb3e23f41dcb8497b9a72a61fca9fed9d79553a78b9"
                or receipt.get("rows") != 2600831 or receipt.get("ordered_alert_rows_matched") != 185841
                or receipt.get("identified_late") != 7547 or receipt.get("model_retrained") is not False):
            raise ValueError("Invalid LR v2 receipt")
        payload.update(lr_row_level_evidence_checked_in_this_run=True,
                       lr_frozen_checkpoint_supplied=receipt["lr_frozen_checkpoint_supplied"],
                       row_level_lr_predictions_replayed=receipt["row_level_lr_predictions_replayed"],
                       lr_max_probability_error=receipt["max_probability_error"],
                       lr_receipt_scope=receipt["inference_scope"])
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, indent=2)+"\n", encoding="utf-8")
    print(json.dumps(payload))


if __name__ == "__main__":
    main()
