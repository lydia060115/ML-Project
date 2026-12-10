"""Compare the already frozen candidate with the sealed B0/B2 scores on A's Test."""

import argparse
import gc
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
from zipfile import ZipFile

import numpy as np
import pandas as pd

from eta_candidate import ROOT, digest, frozen_eta, load_frozen
from evaluation import load_a_replay, read_eligible_exact_eta
from models import INPUT_COLUMNS, KEYS, RAW_DATA, check_snapshots, predict_eta, write_scores
from select_model import eta_metrics
from train import save_json

sys.path.insert(0, str(ROOT / "test"))
import evaluate_test as official
from score_test import read_models


def timing(frame, baselines, candidate):
    index = np.linspace(0, len(frame) - 1, min(100_000, len(frame)), dtype=int)
    sample = frame.iloc[index]
    predictors = {
        "B0": lambda x: predict_eta(baselines["B0"], x, validate=False),
        "B2": lambda x: predict_eta(baselines["B2"], x, validate=False),
        "B4": lambda x: frozen_eta(candidate, x, validate=False),
    }
    for predict in predictors.values():
        predict(sample.iloc[:2048])
    elapsed = {k: [] for k in predictors}
    keys = list(predictors)
    for i in range(3):
        for key in keys[i:] + keys[:i]:
            start = perf_counter()
            predictors[key](sample)
            elapsed[key].append(perf_counter() - start)
    return {k: {"rows": len(sample), "median_seconds": float(np.median(times)),
                "rows_per_second": float(len(sample) / np.median(times))} for k, times in elapsed.items()}


def freeze_scores(archive, scratch, config, audit):
    components = load_frozen(config)
    baselines, _ = read_models()
    sealed, timings = {}, {}
    official.verify_archive_source(archive, audit)
    for scenario in official.SCENARIOS:
        frame = official.archive_parquet(archive, f"{scenario}/test_snapshots.parquet", INPUT_COLUMNS)
        check_snapshots(frame, allow_missing=scenario != "clean")
        if scenario in ("clean", "mixed"):
            timings[scenario] = timing(frame, baselines, components)
        eta = frozen_eta(components, frame, validate=False)
        path = scratch / (scenario + ".parquet")
        write_scores(frame, eta, path)
        sample_idx = np.linspace(0, len(frame) - 1, min(512, len(frame)), dtype=int)
        sample_score = (eta[sample_idx] - frame.remaining.to_numpy()[sample_idx]).astype("<f8")
        frame.iloc[sample_idx].to_parquet(scratch / ("sample_" + scenario + ".parquet"), index=False)
        sealed[scenario] = {"rows": len(frame), "score_sha256": digest(path),
                            "minimum_eta_minutes": float(eta.min()),
                            "sample_512_score_sha256": hashlib.sha256(sample_score.tobytes()).hexdigest()}
        print("Sealed", scenario, len(frame), flush=True)
        del frame, eta
    for scenario in official.SCENARIOS:
        sample_input = scratch / ("sample_" + scenario + ".parquet")
        sample_output = scratch / ("cli_" + scenario + ".parquet")
        subprocess.run([sys.executable, "-X", "utf8", "-B", str(ROOT / "predict.py"), str(sample_input),
                        str(sample_output), "--config", str(config)], check=True, stdout=subprocess.DEVNULL)
        keys = pd.read_parquet(sample_input, columns=KEYS)
        values = official.read_scores(sample_output, keys).astype("<f8")
        if hashlib.sha256(values.tobytes()).hexdigest() != sealed[scenario]["sample_512_score_sha256"]:
            raise ValueError(f"Normal prediction CLI differs from full scoring in {scenario}")
        sealed[scenario]["cli_verified_rows"] = len(keys)
    sample_input = scratch / "sample_mixed.parquet"
    default_output = scratch / "default_B2.parquet"
    subprocess.run([sys.executable, "-X", "utf8", "-B", str(ROOT / "predict.py"), str(sample_input),
                    str(default_output)], check=True, stdout=subprocess.DEVNULL)
    keys = pd.read_parquet(sample_input, columns=KEYS)
    entry = next(r for r in audit["runs"] if r["model"] == "B2" and r["scenario"] == "mixed")
    original_scores = pd.read_parquet(ROOT / "test" / entry["score_file"], columns=["score"]).score.to_numpy()
    idx = np.linspace(0, len(original_scores) - 1, len(keys), dtype=int)
    if not np.array_equal(official.read_scores(default_output, keys), original_scores[idx]):
        raise ValueError("Default prediction CLI differs from the original frozen B2 scores")
    sealed["mixed"]["default_B2_cli_verified_rows"] = len(keys)
    return sealed, timings


def paired(late, hits, control_hits, scenario, control):
    present = late.order_id.isin(hits).to_numpy()
    baseline = late.order_id.isin(control_hits).to_numpy()
    day = ((late.first_snapshot.to_numpy() - official.TEST_START.value // 10**9) // 86400).astype(int)
    days = (official.TEST_END - official.TEST_START).days
    if day.min() < 0 or day.max() >= days:
        raise ValueError("First eligibility date is outside the Test")
    total = np.bincount(day, minlength=days)
    gained = np.bincount(day[present & ~baseline], minlength=days)
    lost = np.bincount(day[~present & baseline], minlength=days)
    # Resample paired first-eligibility cohorts, retaining local temporal dependence.
    rng = np.random.default_rng(42)
    starts = rng.integers(days, size=(5000, (days + 6) // 7))
    blocks = ((starts[:, :, None] + np.arange(7)) % days).reshape(len(starts), -1)[:, :days]
    draws = (gained - lost)[blocks].sum(axis=1) * 100 / total[blocks].sum(axis=1)
    lo, hi = np.quantile(draws, [.025, .975])
    result = dict(scenario=scenario, control=control, known_late_orders=len(late),
                  additional_hits=int(gained.sum()), lost_hits=int(lost.sum()),
                  net_hits=int(gained.sum() - lost.sum()),
                  coverage_change_pp=float((gained.sum() - lost.sum()) * 100 / len(late)),
                  block95_low_pp=float(lo), block95_high_pp=float(hi))
    weeks = []
    for i in range(0, days, 7):
        sl = slice(i, i + 7)
        weeks.append(dict(scenario=scenario, control=control,
                          week_start=str((official.TEST_START + pd.Timedelta(days=i)).date()),
                          known_late_orders=int(total[sl].sum()), additional_hits=int(gained[sl].sum()),
                          lost_hits=int(lost[sl].sum()), net_hits=int(gained[sl].sum() - lost[sl].sum())))
    return result, weeks


def run(archive_path, release, stage, scratch):
    original = ROOT / "test"
    config = release / "model_config.json"
    config_hash = digest(config)
    frozen = json.loads(config.read_text(encoding="utf-8"))
    if (digest(release / "experiment_plan.json") != frozen["plan_sha256"] or
            digest(release / "selection.csv") != frozen["selection_sha256"] or
            pd.read_csv(release / "selection.csv").iloc[0]["model"] != frozen["selected"]):
        raise ValueError("Frozen model does not match the recorded validation selection")
    refs = json.loads((original / "B_test_metrics.json").read_text(encoding="utf-8"))
    audit, audit_hash = official.verify_score_seal(original)
    archive_hash = digest(archive_path)
    if archive_hash != refs["a_archive_sha256"] or audit_hash != refs["score_audit_sha256"]:
        raise ValueError("The Test archive or the B0/B2 score seal differs from the published replay")
    reference_table = pd.read_csv(original / "B_test_comparison.csv")
    columns = ["model", "scenario", "K", "alerts", "alerts_with_unknown_outcome", "identified_late",
               "known_late_coverage", "known_alert_precision", "median_lead_minutes",
               "mae_minutes", "rmse_minutes", "eta_snapshot_count"]
    rows = reference_table[columns].to_dict("records")
    pairs, weeks, outages = [], [], []
    sealed_inputs = {(r["model"], r["scenario"]): r for r in audit["runs"]}
    with ZipFile(archive_path) as archive:
        sealed, timings = freeze_scores(archive, scratch, config, audit)
        # Persist the predictions' fingerprints before loading any outcomes.
        save_json(stage / "score_seal.json", {"config_sha256": config_hash, "archive_sha256": archive_hash,
                  "reference_seal_sha256": audit_hash, "scores": sealed})
        if digest(config) != config_hash:
            raise ValueError("Candidate configuration changed while scoring")
        candidates, labels, manifest, outcome_hashes = official.load_test_pool(archive)
        if outcome_hashes["clean"] != refs["test_outcomes_sha256"]:
            raise ValueError("Test outcome file differs from the published report")
        for file in ("pickup_benchmark.py", "pickup_pilot.py"):
            (scratch / file).write_bytes(archive.read(f"code/{file}"))
        if digest(scratch / "pickup_benchmark.py") != refs["a_replay_sha256"]:
            raise ValueError("A's evaluator differs from the published version")
        benchmark = load_a_replay(scratch / "pickup_benchmark.py")
        ctx = benchmark.score_context(candidates, labels)
        actual, known = read_eligible_exact_eta(ctx, RAW_DATA, official.TEST_END)
        remaining = ctx.remaining.to_numpy()
        late = labels.loc[labels.late.fillna(False)]
        for scenario in official.SCENARIOS:
            path = scratch / (scenario + ".parquet")
            if digest(path) != sealed[scenario]["score_sha256"]:
                raise ValueError(f"Score file changed before replay: {scenario}")
            score = official.read_scores(path, candidates)
            results = benchmark.evaluate(ctx, labels, score, official.TEST_START, official.TEST_END)
            eta = score + remaining
            err = eta_metrics(eta, actual, known)
            for k, ranking in results.items():
                rows.append({key: value for key, value in {"model": "B4", "scenario": scenario, "K": int(k),
                    **ranking, **err, "eta_snapshot_count": err["eta_scored_rows"]}.items() if key in columns})
            selected, _ = benchmark.select_alerts(ctx, score, 10)
            hit_ids = selected.loc[selected.late, "order_id"]
            if len(hit_ids) != results["10"]["identified_late"]:
                raise ValueError("Paired hit count differs from A's result")
            mask = official.outage_mask(archive, scenario, candidates) if scenario in ("outage_only", "mixed") else None

            def record_outage(name, alerts, prediction):
                if mask is None:
                    return
                exposed = pd.Index(ctx.loc[mask & ctx.late.to_numpy(), "order_id"].unique())
                during = alerts.loc[mask[alerts.index.to_numpy()]]
                outages.append({"scenario": scenario, "model": name, "exposed_late_orders": len(exposed),
                    "exposed_late_ever_hit": int(alerts.order_id.isin(exposed).sum()),
                    "exposed_late_hit_during_outage": int(during.late.sum()), "alerts_during_outage": len(during),
                    **eta_metrics(prediction, actual, known & mask)})

            record_outage("B4", selected, eta)
            if scenario == "mixed":
                changed_orders = late[["order_id", "region_id", "first_snapshot"]].set_index("order_id").copy()
                changed_orders["B4_lead_minutes"] = selected.loc[selected.late].set_index("order_id").remaining
            for name in ("B0", "B2"):
                entry = sealed_inputs[name, scenario]
                values = official.read_scores(original / entry["score_file"], candidates)
                ref_alerts, _ = benchmark.select_alerts(ctx, values, 10)
                ref_hits = ref_alerts.loc[ref_alerts.late, "order_id"]
                ref = reference_table.loc[(reference_table.model == name) & (reference_table.scenario == scenario) &
                                          (reference_table.K == 10)].iloc[0]
                if (len(ref_hits), len(ref_alerts)) != (ref.identified_late, ref.alerts):
                    raise ValueError(f"Recomputed control differs from the official report: {name} {scenario}")
                pair, by_week = paired(late, hit_ids, ref_hits, scenario, name)
                pairs.append(pair)
                weeks.extend(by_week)
                record_outage(name, ref_alerts, values + remaining)
                if scenario == "mixed":
                    changed_orders[name + "_lead_minutes"] = ref_alerts.loc[ref_alerts.late].set_index("order_id").remaining
            if scenario == "mixed":
                flags = changed_orders[["B0_lead_minutes", "B2_lead_minutes", "B4_lead_minutes"]].notna()
                changed_orders = changed_orders.loc[flags.any(axis=1) & ~flags.all(axis=1)].copy()
                changed_orders["first_eligible_local"] = pd.to_datetime(changed_orders.pop("first_snapshot"), unit="s")
                changed_orders.sort_index().to_csv(stage / "mixed_changed_late_orders.csv")
                dest = stage / "B4_test_mixed_scores.parquet"
                shutil.copyfile(path, dest)
                if digest(dest) != sealed[scenario]["score_sha256"]:
                    raise ValueError("Delivered mixed scores differ from the pre-outcome seal")
            print("Replayed", scenario, "candidate K10", len(hit_ids), len(selected), flush=True)
            gc.collect()
    pd.DataFrame(rows, columns=columns).to_csv(stage / "comparison.csv", index=False)
    pd.DataFrame(pairs).to_csv(stage / "paired_hits.csv", index=False)
    pd.DataFrame(weeks).to_csv(stage / "paired_weeks.csv", index=False)
    pd.DataFrame(outages).to_csv(stage / "outage.csv", index=False)
    save_json(stage / "audit.json", {"test_period": manifest["test_period"], "test_pool": manifest["test"],
              "outcomes_sha256": outcome_hashes["clean"], "config_sha256": config_hash,
              "official_benchmark_sha256": refs["a_replay_sha256"],
              "candidate_keys_in_all_scenarios_exact": True, "all_B0_B2_K10_replays_exact": True,
              "scoring_timing": timings, "timing_protocol": "Three rotating warmed runs on 100,000 evenly spaced rows, four CPU threads; feature preparation plus inference, excluding I/O and validation."})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("release", type=Path)
    parser.add_argument("output", type=Path, help="New directory for the retrospective Test comparison")
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists():
        raise FileExistsError(f"Choose a new Test comparison directory: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="top10_test_scores_") as scratch:
        with TemporaryDirectory(dir=output.parent, prefix="top10_test_") as temporary:
            stage = Path(temporary) / "result"
            stage.mkdir()
            run(args.archive, args.release, stage, Path(scratch))
            stage.rename(output)


if __name__ == "__main__":
    main()
