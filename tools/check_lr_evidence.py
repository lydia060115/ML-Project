"""Verify a trusted external LR v2 handoff without fitting or publishing its data.

Requires the original A Test ZIP and a trusted joblib with the pinned digest.
Writes only an aggregate receipt to a new output file. Input artifacts stay external.
"""
import argparse
import hashlib
import importlib.metadata
import io
import json
from pathlib import Path
import sys
import zipfile

import joblib
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

ROOT = Path(__file__).resolve().parents[1]
MODEL_SHA = "64217fffc04a288afb5cccb3e23f41dcb8497b9a72a61fca9fed9d79553a78b9"
TEST_SHA = "c359f3dbfbce090bab431c05a0ff54f907bc2651d776e9ffcbbb87db0f1b3cbc"
KEYS = ["region_id", "snapshot", "order_id"]


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-root", type=Path, required=True)
    parser.add_argument("--test-zip", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists():
        raise FileExistsError("Choose a new receipt file")
    evidence = args.evidence_root.resolve()
    entries = []
    for line in (evidence / "SHA256SUMS.txt").read_text("utf-8-sig").splitlines():
        digest, name = line.split(maxsplit=1)
        path = (evidence / name.strip()).resolve()
        if not path.is_relative_to(evidence) or sha(path) != digest:
            raise ValueError("Evidence manifest mismatch: " + name)
        entries.append({"path": name.strip(), "sha256": digest, "bytes": path.stat().st_size})
    data = evidence / "speaker3_baseline_robustness/source_data"
    if sha(data / "lr.joblib") != MODEL_SHA or sha(args.test_zip) != TEST_SHA:
        raise ValueError("Frozen model or original Test ZIP digest differs")
    audit = json.loads((data / "audit.json").read_text("utf-8-sig"))
    score_tables = []
    for path in sorted(data.glob("*.parquet")):
        if path.name.endswith("_alerts.parquet"):
            continue
        split, view = path.stem.split("_", 1)
        frame = pd.read_parquet(path)
        record = audit["views"][split + view]
        if (len(frame) != record["rows"] or frame[KEYS].isna().any().any()
                or frame.duplicated(KEYS).any() or not frame.LR.between(0, 1).all()
                or not np.isfinite(frame.EDF).all()):
            raise ValueError("Invalid saved score table: " + path.name)
        score_tables.append({"file": path.name, "rows": len(frame), "unique_keys": True})
    if len(score_tables) != 7:
        raise ValueError("Expected five historical and two validation score tables")
    del frame
    sys.path.insert(0, str(ROOT / "member_a/code/member_a/code"))
    import pickup_benchmark as a
    import pickup_pilot as p
    with zipfile.ZipFile(args.test_zip) as archive:
        frames = []
        for kind, digest_key in (("snapshots", "snapshot_sha"), ("outcomes", "outcome_sha")):
            content = archive.read("mixed/test_" + kind + ".parquet")
            if hashlib.sha256(content).hexdigest() != audit["views"]["testmixed"][digest_key]:
                raise ValueError("Mixed input differs: " + kind)
            frames.append(pd.read_parquet(io.BytesIO(content)))
    x, labels = frames
    scores = pd.read_parquet(data / "test_mixed.parquet")
    pd.testing.assert_frame_equal(x[KEYS], scores[KEYS], check_exact=True)
    # This is an explicitly supplied trusted artifact, digest-checked above.
    medians, model = joblib.load(data / "lr.joblib")
    x[p.NUMERICAL] = x[p.NUMERICAL].fillna(medians)
    with threadpool_limits(limits=4):
        probability = model.predict_proba(x)[:, 1]
    np.testing.assert_allclose(probability, scores.LR, rtol=0, atol=1e-12)
    max_error = float(np.abs(probability - scores.LR.to_numpy()).max())
    chosen, _ = a.select_alerts(a.score_context(x, labels), probability, 10)
    alerts = pd.read_parquet(data / "LR_alerts.parquet")
    pd.testing.assert_frame_equal(chosen.reset_index(drop=True), alerts.reset_index(drop=True),
                                  check_exact=False, rtol=0, atol=1e-12)
    key_digest = hashlib.sha256(pd.util.hash_pandas_object(alerts[KEYS], index=False).values.tobytes()).hexdigest()
    if key_digest != audit["views"]["testmixed"]["LR10"] or not alerts.order_id.is_unique:
        raise ValueError("LR alert order or deduplication differs")
    late = labels.loc[labels.late.fillna(False)].set_index("order_id")
    if len(x) != 2600831 or len(late) != 8170 or (len(alerts), int(alerts.late.sum())) != (185841, 7547):
        raise ValueError("Unexpected canonical counts")
    all_alerts = {"LR": alerts}
    for model_name, filename in (("EDF", "EDF_alerts.parquet"), ("B4", "B4_alerts.parquet"),
                                 ("Order-weighted C", "order_weighted_alerts.parquet")):
        frame = pd.read_parquet(data / filename)
        if not frame.order_id.is_unique or frame[KEYS].isna().any().any():
            raise ValueError("Invalid alert table: " + model_name)
        joined = frame.merge(labels[["order_id", "late"]], on="order_id", how="left", validate="one_to_one", suffixes=("", "_truth"))
        if joined.late_truth.isna().any():
            raise ValueError("Alert labels differ: " + model_name)
        np.testing.assert_array_equal(joined.late.to_numpy(dtype=bool), joined.late_truth.to_numpy(dtype=bool))
        all_alerts[model_name] = frame
    hits = {name: late.index.isin(frame.loc[frame.late, "order_id"]) for name, frame in all_alerts.items()}
    days = ((late.first_snapshot - pd.Timestamp("2022-09-25").value // 10**9) // 86400).to_numpy()
    if days.min() < 0 or days.max() >= 37:
        raise ValueError("Out-of-window order cohort")
    totals = np.bincount(days, minlength=37)
    daily = pd.read_csv(evidence / "verify/daily_hits.csv")
    np.testing.assert_array_equal(totals, daily.known_late)
    for name in hits:
        np.testing.assert_array_equal(np.bincount(days, weights=hits[name].astype(int), minlength=37), daily[name])
    starts = np.random.default_rng(42).integers(0, 37, size=(5000, 6))
    indexes = ((starts[:, :, None] + np.arange(7)) % 37).reshape(5000, -1)[:, :37]
    pairs = []
    reference = pd.read_csv(evidence / "work3/02_New_Baselines/paired_comparison.csv")
    for row in reference.to_dict("records"):
        left, right = hits[row["model"]], hits[row["comparator"]]
        changes = np.bincount(days, weights=left.astype(int) - right.astype(int), minlength=37)
        values = 100 * changes[indexes].sum(axis=1) / totals[indexes].sum(axis=1)
        lo, hi = np.quantile(values, [.025, .975])
        actual = {"model": row["model"], "comparator": row["comparator"],
                  "new_hits": int((left & ~right).sum()), "lost_hits": int((~left & right).sum()),
                  "net_hits": int(left.sum() - right.sum()), "gain_pp": 100 * (left.sum() - right.sum()) / len(late),
                  "lower95_pp": float(lo), "upper95_pp": float(hi)}
        for key in ("new_hits", "lost_hits", "net_hits", "gain_pp", "lower95_pp", "upper95_pp"):
            np.testing.assert_allclose(actual[key], row[key], rtol=0, atol=1e-10)
        pairs.append(actual)
    payload = {"status": "PASS", "evidence_version": "LR-v2", "file_count": len(entries),
               "model_sha256": MODEL_SHA, "test_zip_sha256": TEST_SHA,
               "lr_frozen_checkpoint_supplied": True, "row_level_lr_predictions_replayed": True,
               "inference_scope": "Historical Mixed only; the other six saved tables checked structurally and by hashes",
               "rows": len(x), "max_probability_error": max_error,
               "ordered_alert_rows_matched": len(alerts), "identified_late": 7547,
               "known_late": 8170, "coverage_pct": 100 * 7547 / 8170,
               "known_precision_pct": 100 * 7547 / 185841,
               "daily_counts_reconstructed_from_order_alerts": True, "paired_comparisons": pairs,
               "other_three_alert_tables": "saved evidence checked against outcomes; their models were not refitted",
               "model_retrained": False, "data_published": False,
               "runtime": {name: importlib.metadata.version(name) for name in ("numpy", "pandas", "pyarrow", "scikit-learn", "joblib", "threadpoolctl")}}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(payload))


if __name__ == "__main__":
    main()
