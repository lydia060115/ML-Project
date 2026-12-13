"""Small, isolated correctness checks before producing any formal model."""

import lightgbm as lgb
import numpy as np
import pandas as pd

from audit_support import write_json
from fit_optimization import features, fitting, group_sizes, order_weights, query_statistics
from prepare_windows import check_temporal_orders


def run_smoke(out, plan, a):
    x = pd.DataFrame({
        "region_id": np.repeat([3, 5], 192),
        "snapshot": np.repeat(np.arange(24) * 1800, 16),
        "order_id": np.tile(np.arange(16), 24),
    })
    for i, name in enumerate(plan["layout"]["features"]):
        if name != "region_id":
            x[name] = (x.order_id * (i + 2) + x.snapshot / 1800) % 23 + i
    x.loc[::13, "waiting"] = np.nan
    labels = ((x.order_id % 4 == 0) | (x.waiting > 19)).to_numpy(dtype=np.int32)
    groups, starts = group_sizes(x)
    summary = query_statistics(groups, starts, labels)
    if not (np.all(groups == 16) and summary["groups"] == 24 and summary["mixed_relevance"] == 24):
        raise AssertionError("Unexpected synthetic query structure")
    weights, weight_stats = order_weights(pd.Series([12, 12, 20, 30, 30, 30]))
    if not np.allclose(weights, [1, 1, 2, 2/3, 2/3, 2/3], atol=1e-12, rtol=0):
        raise AssertionError("Unequal synthetic orders do not receive equal total weights")
    model_checks = {}
    frame = features(x, plan["layout"]["features"], [3, 5])
    for recipe in plan["training"]["models"]:
        model_id = recipe["id"]
        sample_weights = order_weights(x.order_id)[0] if model_id == "order_weighted" else None
        model, params = fitting(plan, recipe, frame, labels, sample_weights, groups, max_trees=8)
        model_path = out / f"{model_id}.txt"
        model.booster_.save_model(model_path)
        booster = lgb.Booster(model_file=str(model_path))
        scores = booster.predict(frame, num_threads=params["n_jobs"], validate_features=True)
        if not np.isfinite(scores).all() or not np.array_equal(
                scores, model.booster_.predict(frame, num_threads=params["n_jobs"])):
            raise AssertionError("Synthetic model was not reloaded exactly")
        model_checks[model_id] = {"trees": booster.num_trees(), "reload_scores_exact": True,
                                  "min_score": float(scores.min()), "max_score": float(scores.max())}

    start = pd.Timestamp("2022-07-16")
    epoch = start.value // 10**9
    candidates = pd.DataFrame({"region_id": [3]*6, "snapshot": [epoch]*3+[epoch+1800]*3,
                               "order_id": [2, 1, 3, 1, 4, 5], "remaining": [59, 60, 80, 30, 70, 15]})
    outcomes = pd.DataFrame({"order_id": [1, 2, 3, 4, 5], "first_snapshot": [epoch]*3+[epoch+1800]*2,
                             "label_known": [True, True, False, True, True],
                             "late": pd.array([True, True, pd.NA, True, False], dtype="boolean")})
    ctx = a.score_context(candidates, outcomes)
    synthetic_scores = np.array([-1., -1., -2., 1., -3., -4.])
    alerts, full = a.select_alerts(ctx, synthetic_scores, 2)
    assert alerts.order_id.tolist() == [1, 2, 4, 5] and full == 2
    official = a.evaluate(ctx, outcomes, synthetic_scores, start, start + pd.Timedelta(days=1))
    for budget in (5, 10, 20):
        record = official[str(budget)]
        assert record["alerts"] == 5 and record["alerts_with_unknown_outcome"] == 1
        assert record["identified_late"] == 3 and record["known_alert_precision"] == .75
        assert record["rounds_using_all_slots"] == 0
    picks, _ = a.select_alerts(ctx, synthetic_scores, 5)
    early_count = int((picks.late & picks.remaining.ge(60)).sum())
    assert early_count == 2

    train_ids = pd.Index([8, 9])
    safe_times = pd.Series([start - pd.Timedelta(seconds=1)] * 2)
    assert check_temporal_orders(train_ids, pd.Index([10]), safe_times, start) == 0
    for other_ids, times in (([9], safe_times), ([10], pd.Series([start, start]))):
        try:
            check_temporal_orders(train_ids, pd.Index(other_ids), times, start)
        except ValueError:
            continue
        raise AssertionError("Accepted a train/validation overlap or a label known too late")
    write_json(out / "smoke.json", {
        "passed": True, "synthetic_only": True, "models": model_checks, "weights": weight_stats,
        "queries": summary, "negative_and_tie_ordering": True, "cross_round_dedup_and_backfill": True,
        "underfilled_rounds": True, "unknown_pick_is_retained": True, "synthetic_early_hits": early_count,
        "synthetic_early_coverage": early_count / 3, "cutoff_and_overlap_rejections": True,
    })
