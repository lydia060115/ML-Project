"""Supplement frozen A results with exposed-cohort and ever-hit counts."""

import argparse
from concurrent.futures import ProcessPoolExecutor
import logging
from pathlib import Path

import pandas as pd

from audit_support import HERE, KEYS, read_json, sha256, write_json
from optimization_support import checkpoint, code_hashes
from stress_support import FIT, PHASE1, check_windows_audit, csv_out, load_grader, sealed_experiment, valid_score, verified_checkpoint


STATE = {}


def initialize(run, w, grader, h, env, model_hashes):
    folder, _, keys = check_windows_audit(w)
    labels_path = folder / "validation_outcomes.parquet"
    labels = pd.read_parquet(labels_path)
    clean = pd.read_parquet(folder / "validation_snapshots.parquet", columns=KEYS+["remaining"])
    a = load_grader(grader)
    ctx = a.score_context(clean, labels)
    if not ctx[KEYS].equals(keys):
        raise ValueError("Outage analysis keys differ from A's context")
    STATE.update(run=run, h=h, env=env, a=a, ctx=ctx, keys=keys, sha=sha256(labels_path), models=model_hashes,
                 code=code_hashes("run_outage_cohorts.py", "stress_support.py", "audit_support.py"))


def count_outage(view):
    d = STATE
    flags = Path(view["source_path"]).with_name("validation_corruption_flags.parquet")
    if sha256(flags) != view["flags_sha256"]:
        raise ValueError("Outage flags changed")
    ck = {"plan": d["h"], "environment": d["env"], "models": d["models"],
          "scores": {m: model["score_sha256"] for m, model in view["models"].items()},
          "flags": view["flags_sha256"], "outcomes": d["sha"], "code": d["code"]}
    root = d["run"] / "outage_cohorts" / view["view"]

    def build(stage):
        loaded = pd.read_parquet(flags, columns=KEYS+["continuous_outage"])
        if not loaded[KEYS].equals(d["keys"]):
            raise ValueError("Outage flags do not match replay keys")
        mask = loaded.continuous_outage.to_numpy()
        known_late_exposed = pd.Index(d["ctx"].loc[mask & d["ctx"].late, "order_id"].unique())
        cohort_size = len(known_late_exposed)
        rows = []
        for model, spec in view["models"].items():
            metric_file = Path(spec["evaluation_path"])
            score_file = Path(spec["score_path"])
            if (sha256(metric_file) != spec["evaluation_sha256"] or sha256(score_file) != spec["score_sha256"]
                    or spec["model_sha256"] != d["models"][model]):
                raise ValueError("Outage cohort inputs differ from formal replay")
            ref = read_json(metric_file)["budgets"]
            scores = valid_score(score_file, d["keys"])
            for k in d["a"].BUDGETS:
                selected, _ = d["a"].select_alerts(d["ctx"], scores, k)
                during = int((selected.late & mask[selected.index.to_numpy()]).sum())
                if during != ref[str(k)]["outage_window_hits"] or len(selected) != ref[str(k)]["alerts"]:
                    raise ValueError("Original A replay did not reproduce the sealed outage counts")
                ever = int(selected.order_id.isin(known_late_exposed).sum())
                rows.append({"view": view["view"], "model": model, "K": k,
                             "exposed_known_late_orders": cohort_size, "exposed_ever_hit_orders": ever,
                             "outage_window_hits": during,
                             "exposed_ever_hit_coverage": ever/cohort_size if cohort_size else None})
        write_json(stage / "outage.json", rows)

    checkpoint(root, ck, build)
    return read_json(root / "outage.json")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("run", type=Path)
    p.add_argument("--workers", type=int, default=3)
    args = p.parse_args()
    run = args.run.resolve()
    if run.parent != HERE / "runs" or run in (FIT, PHASE1):
        raise ValueError("Use a dedicated stages 6–9 run directory")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.StreamHandler(), logging.FileHandler(run / "outage.log", encoding="utf-8")])
    try:
        plan, h, paths, env, _, graders, models, selection = sealed_experiment()
        verified_checkpoint(run / "stress")
        stress = read_json(run / "stress" / "stress.json")
        if stress["plan_sha256"] != h or stress["selection_sha256"] != selection:
            raise ValueError("Mismatch in stress provenance")
        views = [v for v in stress["views"] if v["outage_rows"] > 0]
        w = plan["stress_test"]["window"]
        with ProcessPoolExecutor(max_workers=args.workers, initializer=initialize,
                                 initargs=(run, w, paths["a_grader"], h, env, models[w])) as pool:
            rows = []
            for i, chunk in enumerate(pool.map(count_outage, views), 1):
                rows.extend(chunk)
                logging.info("Exposure cohort %d/%d checked for %s", i, len(views), chunk[0]["view"])
        sig = {"plan": h, "grader": graders, "selection": selection, "environment": env,
               "code": code_hashes("run_outage_cohorts.py"), "records": {
                   v["view"]: sha256(run / "outage_cohorts" / v["view"] / "outage.json") for v in views}}
        checkpoint(run / "outage_summary", sig, lambda out: csv_out(out / "outage_cohorts.csv", rows))
    except Exception:
        logging.exception("Outage cohort audit interrupted; checkpoints preserved")
        raise


if __name__ == "__main__":
    main()
