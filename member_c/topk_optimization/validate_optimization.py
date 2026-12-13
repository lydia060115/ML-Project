"""Score all predeclared selection views and call the unchanged A replay."""

import logging
from types import FunctionType

import lightgbm as lgb
import numpy as np
import pandas as pd

from audit_support import KEYS, ordered_key_hash, read_json, sha256, write_json
from fit_optimization import features, group_sizes, query_statistics
from optimization_support import METRICS, cases, case_name, checkpoint, check_views, code_hashes
from reproduce_baselines import compare_scores


class AuxiliaryRanking:
    def __init__(self, ctx, cutoff):
        known = ctx.loc[ctx.label_known]
        self.known_positions = known.index.to_numpy()
        self.region = known.region_id.to_numpy()
        self.time = known.snapshot.to_numpy()
        self.order = known.order_id.to_numpy()
        self.labels = known.late.to_numpy(dtype="int64")
        order = np.lexsort((self.order, self.time, self.region))
        groups, starts = group_sizes(known.iloc[order])
        stats = query_statistics(groups, starts, self.labels[order])
        rounds = ctx.groupby(["region_id", "snapshot"], sort=False).ngroups
        self.metadata = {
            **stats, "total_full_candidate_groups": rounds, "groups_without_known_candidates": rounds-len(groups),
            "unknown_candidate_rows_excluded": len(ctx)-len(known),
            "groups_containing_unknown_candidates": ctx.loc[~ctx.label_known].groupby(["region_id", "snapshot"]).ngroups,
            "without_ranking_signal": stats["all_negative"] + stats["all_positive"],
            "definition": "NDCG@10 on known 0/1 labels, score descending with order ID ascending ties. "
                          "Exclude all-unknown queries, count known all-negative queries as 1 "
                          "(LightGBM convention) and report mixed-relevance queries separately.",
        }
        self.cutoff = cutoff
        self.discount = 1 / np.log2(np.arange(2, cutoff + 2))

    def evaluate(self, score):
        by_rank = np.lexsort((self.order, -score[self.known_positions], self.time, self.region))
        reg, time = self.region[by_rank], self.time[by_rank]
        labels = self.labels[by_rank]
        starts = np.r_[0, np.flatnonzero((reg[1:] != reg[:-1]) | (time[1:] != time[:-1])) + 1]
        sizes = np.diff(np.r_[starts, len(labels)])
        positives = np.add.reduceat(labels, starts)
        row_rank = np.arange(len(labels)) - np.repeat(starts, sizes)
        dcg = np.add.reduceat(labels * self.discount[np.minimum(row_rank, self.cutoff - 1)]
                             * (row_rank < self.cutoff), starts)
        ideal = np.r_[0., np.cumsum(self.discount)][np.minimum(positives, self.cutoff)]
        values = np.divide(dcg, ideal, out=np.ones_like(dcg), where=ideal > 0)
        mixed = (positives > 0) & (positives < sizes)
        return {"ndcg_at_10": float(values.mean()),
                "ndcg_at_10_mixed_groups": float(values[mixed].mean()) if mixed.any() else None}


def replay(a, ctx, labels, scores, start, end, early_minutes, outage):
    selected = {}
    def keep_alerts(candidate, score, budget):
        alerts, full = a.select_alerts(candidate, score, budget)
        selected[str(budget)] = alerts
        return alerts, full

    # Retain the exact A evaluation function and selector, recording the
    # original selector's returned alerts for auxiliary counts.
    record = FunctionType(a.evaluate.__code__, {**a.evaluate.__globals__, "select_alerts": keep_alerts},
                          argdefs=a.evaluate.__defaults__)
    results = record(ctx, labels, scores, start, end)
    known_late = int(labels.late.fillna(False).sum())
    for budget, alerts in selected.items():
        early = int((alerts.late & alerts.remaining.ge(early_minutes)).sum())
        results[budget].update(early_hit_count=early, early_coverage_60min=early / known_late,
                               outage_window_hits=int((alerts.late & outage[alerts.index.to_numpy()]).sum()))
    return results, selected


def evaluate_view(destination, a, ctx, labels, score, start, end, early_minutes, outage, ranking, common):
    budgets, _ = replay(a, ctx, labels, score, start, end, early_minutes, outage)
    aux = ranking.evaluate(score)
    write_json(destination / "evaluation.json", {**common, "auxiliary_ranking": aux, "budgets": budgets})


def archive_comparison(stage, a, ctx, labels, new_score_file, archived, archive_metrics, selected_record,
                       start, end, early_minutes, outage):
    new, old, differences = compare_scores(new_score_file, archived, ctx[KEYS])
    old_stats, old_selected = replay(a, ctx, labels, old, start, end, early_minutes, outage)
    # The official results for the refit are cached independently of this comparison.
    archive = read_json(archive_metrics)["results"]
    if any(archive[k][m] != old_stats[k][m] for k in archive for m in METRICS[:-2]):
        raise ValueError("Archive re-evaluation disagrees with stage 1")
    summary = {}
    for k in old_stats:
        refit, _ = a.select_alerts(ctx, new, int(k))
        prior = old_selected[k]
        event_new = pd.MultiIndex.from_frame(refit[KEYS])
        event_old = pd.MultiIndex.from_frame(prior[KEYS])
        old_hits = pd.Index(prior.loc[prior.late, "order_id"])
        new_hits = pd.Index(refit.loc[refit.late, "order_id"])
        observed = selected_record["budgets"][k]
        if len(refit) != observed["alerts"] or len(new_hits) != observed["identified_late"]:
            raise ValueError("Historical comparison did not reproduce the formal refit replay")
        summary[k] = {
            "new_alert_events": len(event_new.difference(event_old)),
            "lost_alert_events": len(event_old.difference(event_new)),
            "newly_hit_orders": len(new_hits.difference(old_hits)),
            "lost_hit_orders": len(old_hits.difference(new_hits)),
            "refit_minus_archive": {m: observed[m] - old_stats[k][m] for m in METRICS},
            "archive": {m: old_stats[k][m] for m in METRICS},
            "refit": {m: observed[m] for m in METRICS},
        }
    write_json(stage / "comparison.json", {
        "score_comparison": differences, "budgets": summary,
        "scope": "Same window 2 moderate Mixed seed 20261124 input. Old fit used archive source row order. "
                 "The refit uses identical eligible rows, labels, features and configuration with the common "
                 "stable region/snapshot/order row order. Positional sampling and training reduction can "
                 "change in LightGBM; the separate effects were not experimentally isolated.",
    })


def predict(stage, feature_frame, booster, keys, threads):
    score = np.asarray(booster.predict(feature_frame, num_threads=threads, validate_features=True), dtype=np.float64)
    if score.shape != (len(keys),) or not np.isfinite(score).all():
        raise ValueError("Model produced invalid scores")
    # No probability filter. This also retains negative LambdaRank scores.
    keys.assign(score=score).to_parquet(stage / "scores.parquet", index=False)


def evaluate_windows(run, plan, plan_hash, paths, a, env):
    rows, historical = [], {}
    grader_hashes = {k: sha256(paths[k]) for k in ("a_grader", "a_helper")}
    code = code_hashes("validate_optimization.py", "fit_optimization.py", "audit_support.py",
                       "optimization_support.py", "reproduce_baselines.py")
    early = plan["selection"]["constraints"]["early_lead_minutes_inclusive"]
    rank_k = next(r["eval_at"][0] for r in plan["training"]["models"] if r["id"] == "lambdarank")
    threads = plan["training"]["common_params"]["n_jobs"]
    for w in plan["windows"]:
        root = run / w["id"]
        source = root / "data" / "clean"
        audit = read_json(source / "audit.json")
        start = pd.Timestamp(w["validation_start_inclusive"])
        end = pd.Timestamp(w["validation_end_exclusive"])
        clean = pd.read_parquet(source / "validation_snapshots.parquet")
        labels = pd.read_parquet(source / "validation_outcomes.parquet")
        ctx = a.score_context(clean, labels)
        if not ctx[KEYS].equals(clean[KEYS]) or ordered_key_hash(ctx) != audit["validation_key_sha256"]:
            raise ValueError("A context changed the frozen candidate order")
        keys = ctx[KEYS]
        ranking = AuxiliaryRanking(ctx, rank_k)
        shared = {"plan": plan_hash, "env": env, "code": code, "grader": grader_hashes,
                  "ordered_keys": audit["validation_key_sha256"]}
        checkpoint(root / "validation_audit",
                   {**shared, "outcomes": sha256(source / "validation_outcomes.parquet")},
                   lambda stage: write_json(stage / "auxiliary_queries.json", ranking.metadata))
        ids = [r["id"] for r in plan["training"]["models"]]
        models = {name: lgb.Booster(model_file=str(root / "models" / name / "model.txt")) for name in ids}
        model_digests = {name: sha256(root / "models" / name / "model.txt") for name in ids}
        for scenario, seed in cases(plan, w["id"]):
            tag = case_name(scenario, seed)
            folder = source if seed is None else root / "views" / tag
            frame_path = folder / "validation_snapshots.parquet"
            flags_path = folder / "validation_corruption_flags.parquet"
            view = clean if seed is None else pd.read_parquet(frame_path)
            check_views(clean, view)
            if seed is None:
                outage = np.zeros(len(view), dtype=bool)
            else:
                flags = pd.read_parquet(flags_path, columns=KEYS+["continuous_outage"])
                if not flags[KEYS].equals(keys):
                    raise ValueError("Outage mask is not keyed to the validation view")
                outage = flags.continuous_outage.to_numpy(dtype=bool)
                del flags
            x = features(view, plan["layout"]["features"], audit["region_categories"])
            input_hash = sha256(frame_path)
            for name in ids:
                logging.info("Scoring or verifying %s %s %s", w["id"], tag, name)
                pred_root = root / "predictions" / tag / name
                sig = {**shared, "view": input_hash, "model": model_digests[name]}
                pred = checkpoint(pred_root, sig, lambda stage: predict(stage, x, models[name], keys, threads))
                scored = pd.read_parquet(pred_root / "scores.parquet")
                if not scored[KEYS].equals(keys) or not np.isfinite(scored.score).all():
                    raise ValueError("Validation score file is not finite and key-aligned")
                score = scored.score.to_numpy()
                output = root / "evaluations" / tag / name
                eval_sig = {**sig, "score_sha256": pred["files"]["scores.parquet"],
                            "outcomes": sha256(source / "validation_outcomes.parquet"),
                            "outage_flags": sha256(flags_path) if seed is not None else None}
                common = {"window": w["id"], "scenario": scenario, "seed": seed, "model": name,
                          "input_sha256": input_hash, "score_sha256": eval_sig["score_sha256"],
                          "ordered_key_sha256": shared["ordered_keys"], "known_late": audit["known_late"],
                          "candidate_rows": len(scored)}
                checkpoint(output, eval_sig, lambda stage: evaluate_view(
                    stage, a, ctx, labels, score, start, end, early, outage, ranking, common))
                record = read_json(output / "evaluation.json")
                for k, ms in record["budgets"].items():
                    rows.append({**common, **record["auxiliary_ranking"], "K": int(k),
                                 **{m: v for m, v in ms.items() if m != "weekly"}})
                if (w["id"] == "window_2" and scenario == plan["phase_1"]["reference_view"]["scenario"]
                        and seed == plan["phase_1"]["reference_view"]["seed"] and name in ("original", "enhanced")):
                    compare_out = root / "historical_baseline_comparison" / name
                    archived, metrics = paths[f"{name}_scores"], paths[f"{name}_metrics"]
                    checkpoint(compare_out, {**eval_sig, "archived_score": sha256(archived),
                                             "archived_metrics": sha256(metrics)},
                               lambda stage: archive_comparison(
                                   stage, a, ctx, labels, pred_root / "scores.parquet", archived, metrics,
                                   record, start, end, early, outage))
                    historical[name] = read_json(compare_out / "comparison.json")
                del scored, score
            del view, x
        del clean, ctx, labels, ranking, keys, models
    return rows, historical
