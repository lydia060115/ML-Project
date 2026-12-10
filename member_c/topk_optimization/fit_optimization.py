"""Common LightGBM fitting, order weights, and same-round query groups."""

import gc
import logging
from time import perf_counter

import lightgbm as lgb
import numpy as np
import pandas as pd

from audit_support import KEYS, ordered_key_hash, read_json, sha256, write_json
from optimization_support import MUTABLE, check_views, checkpoint, code_hashes


def distribution(values):
    return {str(q): float(np.quantile(values, q)) for q in (0, .01, .1, .5, .9, .99, 1)}


def order_weights(order_ids):
    codes, unique_orders = pd.factorize(order_ids, sort=False)
    if not len(unique_orders) or (codes < 0).any():
        raise ValueError("Missing training order identity")
    counts = np.bincount(codes, minlength=len(unique_orders))
    order_target = len(codes) / len(counts)
    weights = order_target / counts[codes]
    per_order = np.bincount(codes, weights=weights, minlength=len(counts))
    max_error = float(np.max(np.abs(per_order - order_target)))
    if (not (np.isfinite(weights) & (weights > 0)).all()
            or not np.isclose(weights.mean(), 1, rtol=0, atol=1e-12)
            or not np.allclose(per_order, order_target, rtol=1e-12, atol=1e-12)):
        raise ValueError("Order weights are not normalized or not equal by order")
    return weights, {
        "orders": len(counts), "rows_before": len(codes), "rows_after": len(weights),
        "all_positive_and_finite": True, "mean_weight": float(weights.mean()),
        "total_weight": float(weights.sum()), "target_per_order_total": order_target,
        "max_absolute_per_order_weight_error": max_error,
        "snapshot_counts_per_order_quantiles": distribution(counts),
        "sample_weight_quantiles": distribution(weights),
    }


def group_sizes(frame):
    region = frame.region_id.to_numpy()
    snapshot = frame.snapshot.to_numpy()
    change = (region[1:] != region[:-1]) | (snapshot[1:] != snapshot[:-1])
    starts = np.r_[0, np.flatnonzero(change) + 1]
    groups = np.diff(np.r_[starts, len(frame)])
    if (groups <= 0).any() or groups.sum() != len(frame):
        raise ValueError("Query sizes do not cover the entire row population")
    if frame.iloc[starts][["region_id", "snapshot"]].duplicated().any():
        raise ValueError("A round is split into non-contiguous training queries")
    return groups, starts


def query_statistics(groups, starts, labels):
    positives = np.add.reduceat(labels.astype("int64"), starts)
    mixed = (positives > 0) & (positives < groups)
    competitive = mixed & (groups > 10)
    return {"groups": len(groups), "rows": int(groups.sum()), "size_sum_equals_rows": bool(groups.sum() == len(labels)),
            "single_candidate": int((groups == 1).sum()), "all_negative": int((positives == 0).sum()),
            "all_positive": int((positives == groups).sum()), "mixed_relevance": int(mixed.sum()),
            "over_10_mixed_relevance": int(competitive.sum()), "over_10_share": float(competitive.mean()),
            "size_quantiles": distribution(groups)}


def features(frame, names, categories):
    x = frame[names].copy()
    x["region_id"] = x.region_id.astype(pd.CategoricalDtype(categories=categories))
    if np.isinf(x.to_numpy(dtype=float)).any() or x[[name for name in names if name not in MUTABLE]].isna().any().any():
        raise ValueError("Unexpected null, unknown region, or infinite feature")
    return x


def fitting(plan, recipe, x, y, weights, groups, max_trees=None):
    params = dict(plan["training"]["common_params"])
    if max_trees is not None:  # Used only by the isolated synthetic Smoke Test.
        params["n_estimators"] = max_trees
    if recipe["id"] == "lambdarank":
        params.update({name: recipe[name] for name in
                       ("objective", "metric", "label_gain", "lambdarank_truncation_level")})
        model = lgb.LGBMRanker(**params)
        model.fit(x, y, group=groups, eval_at=tuple(recipe["eval_at"]))
        params["eval_at"] = recipe["eval_at"]
    else:
        params["objective"] = recipe["objective"]
        model = lgb.LGBMClassifier(**params)
        if weights is None:
            model.fit(x, y)
        else:
            model.fit(x, y, sample_weight=weights)
    return model, params


def persist_fit(out, plan, recipe, x, y, extras, stable_keys, row_label_hash):
    weights, weight_stats, groups, group_stats = extras
    start = perf_counter()
    fit, params = fitting(plan, recipe, x, y, weights, groups)
    seconds = perf_counter() - start
    booster = fit.booster_
    path = out / "model.txt"
    booster.save_model(path)
    reloaded = lgb.Booster(model_file=str(path))
    sample = x.iloc[np.linspace(0, len(x)-1, 1024, dtype=int)]
    threads = params["n_jobs"]
    if (reloaded.feature_name() != list(x.columns)
            or reloaded.pandas_categorical != [x.region_id.cat.categories.tolist()]
            or not np.array_equal(booster.predict(sample, num_threads=threads),
                                  reloaded.predict(sample, num_threads=threads))):
        raise ValueError("Model changed after serialization")
    trees = reloaded.num_trees()
    tree_note = None
    if trees < params["n_estimators"]:
        tree_note = ("LightGBM emitted fewer effective trees under its split constraints; "
                     "validation early stopping was disabled and parameters were unchanged.")
        logging.warning("%s trained %d effective trees out of %d: %s",
                        recipe["id"], trees, params["n_estimators"], tree_note)
    write_json(out / "training.json", {
        "model": recipe["id"], "configuration": params, "training_view": recipe["view"],
        "features": list(x.columns), "region_categories": x.region_id.cat.categories.tolist(),
        "rows": len(x), "positive_rows": int(y.sum()), "ordered_key_sha256": stable_keys,
        "keyed_label_sha256": row_label_hash, "missing_by_feature": x.isna().sum().to_dict(),
        "train_seconds": seconds, "trees": trees, "tree_shortfall_note": tree_note,
        "model_bytes": path.stat().st_size, "model_sha256": sha256(path),
        "reload_score_sample_exact": True, "weights": weight_stats, "queries": group_stats,
    })


def train_window(run, window, plan, plan_hash, paths, model_env):
    import hashlib

    root = run / window["id"]
    data = root / "data" / "clean"
    audit = read_json(data / "audit.json")
    clean_file = data / "train_snapshots.parquet"
    mixed_file = (root / "data" / "mixed_train" / "train_snapshots.parquet"
                  if window["id"] == "window_1" else paths["mixed_train"])
    clean = pd.read_parquet(clean_file)
    mixed = pd.read_parquet(mixed_file)
    check_views(clean, mixed)
    order = clean[KEYS].sort_values(plan["training"]["row_order"]["columns"], kind="stable").index
    sorted_keys = clean.loc[order, KEYS]
    stable_keys = ordered_key_hash(sorted_keys)
    y = clean.loc[order, "late"].to_numpy(dtype=np.int32)
    if not np.array_equal(y, mixed.loc[order, "late"].to_numpy()):
        raise ValueError("Mixed labels changed under the shared stable order")
    label_digest = hashlib.sha256(bytes.fromhex(stable_keys) + y.astype("<i4", copy=False).tobytes()).hexdigest()
    env_code = {"plan": plan_hash, "environment": model_env, "window": window["id"],
                "code": code_hashes("fit_optimization.py", "audit_support.py", "optimization_support.py"),
                "ordered_key_sha256": stable_keys, "keyed_label_sha256": label_digest,
                "region_categories": audit["region_categories"]}
    feature_names = plan["layout"]["features"]
    recipes = plan["training"]["models"]
    for view, data, path in (("clean", clean, clean_file), ("mixed", mixed, mixed_file)):
        x = features(data.loc[order], feature_names, audit["region_categories"])
        view_sig = {**env_code, "training_input": sha256(path)}
        for recipe in recipes:
            if recipe["view"] != view:
                continue
            def build(out):
                weights, weight_stats, groups, group_stats = None, None, None, None
                if recipe["id"] == "order_weighted":
                    weights, weight_stats = order_weights(sorted_keys.order_id)
                if recipe["id"] == "lambdarank":
                    groups, starts = group_sizes(sorted_keys)
                    group_stats = query_statistics(groups, starts, y)
                persist_fit(out, plan, recipe, x, y, (weights, weight_stats, groups, group_stats),
                            stable_keys, label_digest)
            logging.info("Fitting or verifying %s %s on %s rows", window["id"], recipe["id"], f"{len(x):,}")
            checkpoint(root / "models" / recipe["id"], {**view_sig, "recipe": recipe}, build)
        del x
        gc.collect()
