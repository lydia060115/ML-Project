"""Train on completed orders and locate the K=10 decision boundary out of time."""

import argparse
import gc
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from importlib.metadata import version

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from eta_candidate import BLEND_PARTS, RECIPES, SCHEDULE, digest, fit_candidate, read_booster, save_booster, schedule_columns
from evaluation import load_a_replay
from models import FEATURES, INPUT_COLUMNS, KEYS, MUTABLE_FEATURES, RAW_DATA, fit_model
from run_experiments import CLEAN, CORRUPTED, MIX_SEED, load_training
from run_sensitivity import ValidationCorruptor, load_generator, scenario_grid


FOLDS = ("2022-06-18", "2022-07-02", "2022-07-16", "2022-08-06", "2022-08-20")
EARLY, RELEASE = "2022-07-16", "2022-08-20"
MODERATE = {case.scenario: case for case in scenario_grid() if case.severity == "moderate"}


def save_json(path, value):
    path = Path(path)
    with TemporaryDirectory(dir=path.parent) as tmp:
        staged = Path(tmp) / path.name
        staged.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
                          encoding="utf-8")
        staged.replace(path)


def second(date):
    return pd.Timestamp(date).value // 10**9


def live_period(start, end):
    """Reconstruct A's full live pool, including pending carry-in/out orders."""
    replay = load_a_replay(CLEAN / "pickup_benchmark.py")
    dates = ["accept_time", "time_window_start", "time_window_end", "pickup_time"]
    stop = pd.Timestamp(end)
    raw = pq.read_table(RAW_DATA, columns=["order_id", "region_id", "courier_id", *dates],
                        filters=[("accept_time", "<", stop.strftime("%m-%d %H:%M:%S"))]).to_pandas()
    for col in dates:
        raw[col] = pd.to_datetime("2022-" + raw[col].astype("string"),
                                  format="%Y-%m-%d %H:%M:%S", errors="coerce")
    raw["pickup_time"] = raw.pickup_time.where(raw.pickup_time.lt(stop))
    candidates, labels, _ = replay.build_candidates(raw, pd.Timestamp(start), stop)
    replay.attach_workload(candidates, raw, pd.Timestamp(start), stop)
    sim = ValidationCorruptor(candidates[INPUT_COLUMNS], candidates[KEYS + ["courier_id"]],
                              load_generator(CORRUPTED / "make_corrupted_pickup_dataset.py"))
    return sim, labels


def mixed_training(cutoff, *, clean_reference=None):
    matrix, target, categories, original, corrupt = load_training(False)
    del original
    times = pq.read_table(CLEAN / "train_snapshots.parquet", columns=["snapshot"])["snapshot"].to_numpy()
    keep = (times + np.rint(target * 60).astype(np.int64)) < second(cutoff)
    if not keep.all():
        matrix = np.asfortranarray(matrix[keep])
        target = target[keep]
        corrupt = {key: values[keep] for key, values in corrupt.items()}
        # No category learned after this cutoff enters a historical teacher.
        col = FEATURES.index("region_id")
        prior = categories[matrix[:, col].astype(np.intp)]
        categories = pd.unique(prior)
        matrix[:, col] = pd.Categorical(prior, categories=categories).codes
    if clean_reference is not None:
        save_booster(fit_model(matrix, target, categories), clean_reference)
    mask = np.zeros(len(target), dtype=bool)
    mask[np.random.default_rng(MIX_SEED).permutation(len(mask))[:round(.75*len(mask))]] = True
    for key in MUTABLE_FEATURES:
        np.copyto(matrix[:, FEATURES.index(key)], corrupt[key], where=mask)
    return matrix, target, categories, keep


def teacher_scores(model, frame):
    # Unseen regions in early calibration windows use the tree's missing branch.
    categories = pd.Index(model.pandas_categorical[0])
    region = pd.Categorical.from_codes(categories.get_indexer(frame.region_id), categories=categories)
    features = frame[FEATURES].assign(region_id=region)
    return model.predict(features, validate_features=True, num_threads=4) - frame.remaining.to_numpy()


def boundary_ranks(frame, score, codes):
    """Ranks 1..12 among unalerted orders, with the same persistent K=10 queue as A."""
    times = frame.snapshot.to_numpy()
    regions = frame.region_id.to_numpy()
    ranks = np.zeros(len(frame), dtype=np.uint8)
    contested = np.zeros(len(frame), dtype=bool)
    order = np.lexsort((frame.order_id.to_numpy(), -score, regions, times))
    t, r = times[order], regions[order]
    ends = np.r_[np.flatnonzero((t[1:] != t[:-1]) | (r[1:] != r[:-1])) + 1, len(order)]
    ranked_codes = codes[order].tolist()
    seen = bytearray(int(codes.max()) + 1)
    start = 0
    for stop in ends:
        available = []
        for pos in range(start, stop):
            code = ranked_codes[pos]
            if seen[code]:
                continue
            available.append(pos)
            if len(available) <= 10:
                seen[code] = 1
            if len(available) == 12:
                break
        indices = order[available]
        ranks[indices] = np.arange(1, len(indices) + 1)
        if len(available) > 10:
            contested[indices] = True
        start = stop
    return ranks, contested


def rolling_edges(work):
    edges, diagnostics = [], []
    replay = load_a_replay(CLEAN / "pickup_benchmark.py")
    for index, (start, end) in enumerate(zip(FOLDS[:-1], FOLDS[1:], strict=True)):
        checkpoint = work / ("calibration_" + start)
        if checkpoint.is_dir():
            record = json.loads((checkpoint / "fold.json").read_text(encoding="utf-8"))
            if (record["start"] != start or record["end_exclusive"] != end or
                    digest(checkpoint / "edges.parquet") != record["edges_sha256"]):
                raise ValueError(f"Calibration checkpoint differs for {start}")
            edges.append(pd.read_parquet(checkpoint / "edges.parquet"))
            diagnostics.append(record)
            continue
        baseline = work / "early_B0.txt"
        matrix, target, regions, _ = mixed_training(
            start, clean_reference=baseline if start == EARLY and not baseline.exists() else None)
        teacher_path = work / "early_B2.txt"
        if start == EARLY and teacher_path.exists():
            teacher = read_booster(teacher_path)
        else:
            teacher = fit_model(matrix, target, regions)
            if start == EARLY:
                save_booster(teacher, teacher_path)
        train_n = len(target)
        del matrix, target
        gc.collect()
        sim, labels = live_period(start, end)
        seed = 20261201 + index
        noisy, _, _, _ = sim.generate(MODERATE["mixed_corruption"], seed)
        pool = sim.clean
        clean_score = teacher_scores(teacher, pool)
        mixed_score = teacher_scores(teacher, noisy)
        del sim, noisy, teacher
        codes, ids = pd.factorize(pool.order_id, sort=False)
        clean_rank, clean_contested = boundary_ranks(pool, clean_score, codes)
        mixed_rank, mixed_contested = boundary_ranks(pool, mixed_score, codes)
        mixed_top = (mixed_rank > 0) & (mixed_rank <= 10)
        clean_top = (clean_rank > 0) & (clean_rank <= 10)
        # Verify the cutoff and all selected keys with A's unmodified selector.
        for scores, top in ((clean_score, clean_top), (mixed_score, mixed_top)):
            picked, _ = replay.select_alerts(pool[KEYS], scores, 10)
            if not np.array_equal(np.sort(picked.index.to_numpy()), np.flatnonzero(top)):
                raise ValueError("Boundary ranks differ from A's full K=10 replay")
        t = pool.snapshot.to_numpy()
        never = np.iinfo(np.int64).max
        mixed_alert_time = np.full(len(ids), never, dtype=np.int64)
        mixed_alert_time[codes[mixed_top]] = t[mixed_top]
        near = ((clean_rank >= 8) & clean_contested) | ((mixed_rank >= 8) & mixed_contested)
        slipped = clean_top & (mixed_alert_time[codes] > t)
        late = labels.set_index("order_id").late.reindex(ids).fillna(False).to_numpy(dtype=bool)
        lost = slipped & late[codes]
        edge = pool.loc[near, KEYS].copy()
        edge["slipped"] = slipped[near]
        edges.append(edge)
        diagnostics.append(dict(start=start, end_exclusive=end, teacher_training_rows=train_n,
                                seed=seed, candidates=len(pool), boundary_rows=int(near.sum()),
                                unseen_region_rows=int((~pool.region_id.isin(regions)).sum()),
                                late_boundary_slips=int((near & lost).sum()),
                                late_clean_hits_deferred_or_lost=int(lost.sum()),
                                late_clean_hits_never_hit_mixed=int((lost & (mixed_alert_time[codes] == never)).sum()),
                                official_selection_exact=True))
        with TemporaryDirectory(dir=work) as tmp:
            stage = Path(tmp) / "fold"
            stage.mkdir()
            edge.to_parquet(stage / "edges.parquet", index=False)
            diagnostics[-1]["edges_sha256"] = digest(stage / "edges.parquet")
            save_json(stage / "fold.json", diagnostics[-1])
            stage.rename(checkpoint)
        print("Training replay", start, "to", end, diagnostics[-1], flush=True)
        del pool, labels, clean_score, mixed_score, clean_rank, mixed_rank, codes
        gc.collect()
    tags = pd.concat(edges, ignore_index=True)
    index = pd.MultiIndex.from_frame(tags[KEYS])
    assert index.is_unique
    slip = tags.slipped.to_numpy()
    all_weights = []
    train_file = pq.ParquetFile(CLEAN / "train_snapshots.parquet")
    for batch in train_file.iter_batches(columns=KEYS + ["late"], batch_size=200_000):
        rows = batch.to_pandas()
        pos = index.get_indexer(pd.MultiIndex.from_frame(rows[KEYS]))
        near = pos >= 0
        weights = np.ones(len(rows), dtype=np.uint8)
        weights[near] = np.where(slip[pos[near]] & rows.late.to_numpy(dtype=bool)[near], 8, 4)
        all_weights.append(weights)
    return np.concatenate(all_weights), diagnostics


def prepare_fit(work, split, cutoff):
    """Write the same float64 inputs in column-major order, backed by disk."""
    weights = np.load(work / "weights.npy", mmap_mode="r", allow_pickle=False)
    matrix, target, categories, keep = mixed_training(cutoff)
    local = weights[keep].astype(np.float32)
    with TemporaryDirectory(dir=work, prefix=split + "_inputs_") as temporary:
        stage = Path(temporary) / "ready"
        stage.mkdir()
        full = np.lib.format.open_memmap(stage / "features.npy", dtype=np.float64, mode="w+",
                                         shape=(len(matrix), len(FEATURES) + len(SCHEDULE)), fortran_order=True)
        cols = [FEATURES.index(k) for k in ("remaining", "waiting", "window_minutes", "clock_sin", "clock_cos")]
        for start in range(0, len(matrix), 150_000):
            sl = slice(start, start + 150_000)
            full[sl, :len(FEATURES)] = matrix[sl]
            for j, values in enumerate(schedule_columns(*(matrix[sl, i] for i in cols)), len(FEATURES)):
                full[sl, j] = values
        full.flush()
        del full, matrix
        np.save(stage / "target.npy", target, allow_pickle=False)
        np.save(stage / "weights.npy", local, allow_pickle=False)
        save_json(stage / "info.json", {"orders_completed_before": cutoff, "training_rows": len(target),
                  "region_categories": categories.tolist(),
                  "weights_1_4_8": {str(k): int((local == k).sum()) for k in (1, 4, 8)}})
        stage.rename(work / (split + "_inputs"))


def fit_one(work, split, name):
    data = work / (split + "_inputs")
    matrix = np.load(data / "features.npy", mmap_mode="r", allow_pickle=False)
    target = np.load(data / "target.npy", mmap_mode="r", allow_pickle=False)
    local = np.load(data / "weights.npy", mmap_mode="r", allow_pickle=False)
    info = json.loads((data / "info.json").read_text(encoding="utf-8"))
    origin = np.maximum(0.0, matrix[:, FEATURES.index("remaining")] - matrix[:, FEATURES.index("window_minutes")])
    if not RECIPES[name][1]:
        matrix = matrix[:, :len(FEATURES)]
    model = fit_candidate(name, matrix, target, origin, np.array(info["region_categories"]), local)
    if model.current_iteration() != 120:
        raise ValueError(f"Incomplete LightGBM fit for {name}")
    destination = work / split / (name + ".txt")
    save_booster(model, destination)
    print("Fitted", split, name, len(target), flush=True)


PLAN = {
    "training_folds": FOLDS, "historical_validation": [EARLY, RELEASE],
    "original_validation": [RELEASE, "2022-09-25"],
    "calibration": "Rank 8..12 among still-unalerted orders in competitive rounds in either clean or mixed OOF replay; weight 4. A known-late training row in this band selected on clean and still pending on mixed gets weight 8. Other rows have weight 1.",
    "base_parameters": {"trees": 120, "learning_rate": 0.08, "leaves": 31, "seed": 42,
                        "corrupted_training_view_fraction": 0.75},
    "recipes": RECIPES, "equal_weight_eta_blend": BLEND_PARTS,
    "validation_seeds": {"early": [20261127, 20261128], "original": [20261124, 20261125, 20261126]},
    "scenarios_for_selection": ["noise_only", "mixed_corruption"],
    "selection": "Use the existing clean K10 tolerance of 1 percentage point versus B0 in both validation periods. Maximize the smallest margin versus the better of B0 and B2 for four period-by-scenario mean K10 coverages. Then maximize the average margin, minimize mean alerts, and minimize mean ETA MAE. Keep all model and policy choices fixed for the replay of the previously reported Test.",
    "test_uncertainty": "For each scenario, resample paired daily first-eligibility cohorts with circular contiguous 7-day blocks, 5000 replicates, fixed seed 42. Compute percentile intervals on differences in coverage. This describes within-period variation.",
}


def run_training(work, resume):
    plan_path = work / "experiment_plan.json"
    if work.exists():
        if not resume or not plan_path.is_file():
            raise FileExistsError(f"Choose a new directory, or resume a recorded run: {work}")
        if json.loads(plan_path.read_text(encoding="utf-8")) != json.loads(json.dumps(PLAN)):
            raise ValueError("Cannot resume with a different training plan")
    else:
        work.mkdir(parents=True)
        save_json(plan_path, PLAN)
    command = [sys.executable, "-X", "utf8", "-B", "-u", str(Path(__file__).resolve()), str(work)]
    env = dict(os.environ, OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1", NUMEXPR_NUM_THREADS="1")
    def worker(*args):
        subprocess.run([*command, "--stage", *args], env=env, check=True)

    if not (work / "calibration.json").exists():
        worker("calibrate")
    audit = json.loads((work / "calibration.json").read_text(encoding="utf-8"))
    if digest(work / "weights.npy") != audit["weight_sha256"]:
        raise ValueError("Calibration weights have changed")
    seals_file = work / "fitted_models.json"
    seals = json.loads(seals_file.read_text(encoding="utf-8")) if seals_file.exists() else {}
    fits = {}
    for split, cutoff in (("early", EARLY), ("original", RELEASE)):
        folder = work / split
        folder.mkdir(exist_ok=True)
        info = work / (split + "_inputs") / "info.json"
        if not info.is_file():
            worker("prepare", split)
        fits[split] = json.loads(info.read_text(encoding="utf-8"))
        for name in RECIPES:
            dest = folder / (name + ".txt")
            key = dest.relative_to(work).as_posix()
            if key in seals:
                if digest(dest) != seals[key]:
                    raise ValueError(f"Cached model changed: {key}")
                continue
            worker("fit", split, name)
            seals[key] = digest(dest)
            save_json(seals_file, seals)
    for baseline in ("early_B0.txt", "early_B2.txt"):
        fingerprint = digest(work / baseline)
        if baseline in seals and seals[baseline] != fingerprint:
            raise ValueError(f"Cached historical baseline changed: {baseline}")
        seals[baseline] = fingerprint
    save_json(seals_file, seals)
    save_json(work / "training.json", {"calibration_replays": audit["calibration_replays"],
              "weight_sha256": audit["weight_sha256"], "fits": fits, "model_hashes": seals,
              "versions": {p: version(p) for p in ("lightgbm", "numpy", "pandas", "pyarrow")}})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path, help="New working directory for the trained variants")
    parser.add_argument("--resume", action="store_true", help="Reuse verified completed steps")
    parser.add_argument("--stage", nargs="+", help=argparse.SUPPRESS)
    args = parser.parse_args()
    work = args.work.resolve()
    if not args.stage:
        run_training(work, args.resume)
    elif args.stage == ["calibrate"]:
        weights, audits = rolling_edges(work)
        np.save(work / "weights.npy", weights, allow_pickle=False)
        save_json(work / "calibration.json", {"weight_sha256": digest(work / "weights.npy"),
                  "calibration_replays": audits})
    elif args.stage[0] == "prepare":
        split = args.stage[1]
        prepare_fit(work, split, {"early": EARLY, "original": RELEASE}[split])
    elif args.stage[0] == "fit":
        fit_one(work, *args.stage[1:])
    else:
        parser.error("Unknown training stage")


if __name__ == "__main__":
    main()
