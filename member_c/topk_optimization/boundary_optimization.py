"""Rerun the 12 selection views on equal carry-in-removed candidate pools."""

import logging

import numpy as np
import pandas as pd

from audit_support import KEYS, ordered_key_hash, read_json, sha256, write_json
from optimization_support import cases, checkpoint, code_hashes
from stress_support import check_windows_audit, csv_out, rooted_view, scored_folder, valid_score, verified_checkpoint
from validate_optimization import replay


def boundary_analysis(run, plan, h, paths, env, graders, models, a):
    code = code_hashes("boundary_optimization.py", "validate_optimization.py", "stress_support.py", "audit_support.py")
    raw = a.load_orders(paths["raw_shanghai"], anchor_year=plan["data_year"])
    raw = raw.set_index("order_id", verify_integrity=True)
    all_rows = []
    for w in plan["windows"]:
        name = w["id"]
        data, audit, keys = check_windows_audit(name)
        val = pd.read_parquet(data / "validation_snapshots.parquet")
        labels = pd.read_parquet(data / "validation_outcomes.parquet")
        if not val[KEYS].equals(keys):
            raise ValueError("Boundary candidate order changed")
        start = pd.Timestamp(w["validation_start_inclusive"])
        end = pd.Timestamp(w["validation_end_exclusive"])
        lookup = raw.loc[labels.order_id]
        carry = lookup.index[lookup.accept_time.lt(start)]
        if (len(carry) != audit["carry_in"]
                or not (lookup.loc[carry].pickup_time.gt(start) | lookup.loc[carry].pickup_time.isna()).all()):
            raise ValueError("Reconstructed A carry-in cohort differs from window audit")
        mask = ~val.order_id.isin(carry)
        reduced = val.loc[mask].reset_index(drop=True)
        reduced_labels = labels.loc[~labels.order_id.isin(carry)].reset_index(drop=True)
        if not pd.Index(reduced.order_id.unique()).sort_values().equals(pd.Index(reduced_labels.order_id).sort_values()):
            raise ValueError("Reduced candidate and outcome populations differ")
        ctx = a.score_context(reduced, reduced_labels)
        if not ctx[KEYS].equals(reduced[KEYS]):
            raise ValueError("A context changed the reduced key alignment")
        pool = {
            "full_rows": len(val), "full_orders": len(labels), "full_known_late": int(labels.late.sum()),
            "reduced_rows": len(reduced), "reduced_orders": len(reduced_labels),
            "reduced_known_late": int(reduced_labels.late.sum()), "removed_orders": len(carry),
            "removed_rows": len(val)-len(reduced), "removed_known_late": int(labels.late.sum()-reduced_labels.late.sum()),
            "full_unknown_outcomes": int((~labels.label_known).sum()),
            "reduced_unknown_outcomes": int((~reduced_labels.label_known).sum()),
            "reduced_key_sha256": ordered_key_hash(reduced),
        }
        common = {"plan": h, "env": env, "grader": graders, "code": code, "window": name,
                  "outcomes": sha256(data / "validation_outcomes.parquet"), "pool": pool,
                  "raw": sha256(paths["raw_shanghai"])}
        checkpoint(run / "boundary" / name / "cohort", common, lambda stage: (
            write_json(stage / "pool.json", pool), csv_out(stage / "removed_orders.csv", pd.DataFrame({"order_id": carry}))))
        for scenario, seed in cases(plan, name):
            case = (scenario, plan["selection"]["severity"] if seed is not None else "clean", seed)
            label = scenario if seed is None else f"{scenario}_{seed}"
            source = rooted_view(run, name, case, plan)
            view_ck = verified_checkpoint(source)
            if seed is None:
                outage = np.zeros(len(ctx), dtype=bool)
                flag_hash = None
            else:
                flags = pd.read_parquet(source / "validation_corruption_flags.parquet", columns=KEYS+["continuous_outage"])
                if not flags[KEYS].equals(keys):
                    raise ValueError("Boundary outage flags do not align")
                outage = flags.loc[mask, "continuous_outage"].to_numpy()
                flag_hash = view_ck["files"]["validation_corruption_flags.parquet"]
            for m in models[name]:
                pred = scored_folder(run, name, case, m, plan, "predictions")
                eva = scored_folder(run, name, case, m, plan, "evaluations")
                checked = verified_checkpoint(pred)
                original = verified_checkpoint(eva)
                digest = checked["files"]["scores.parquet"]
                if (checked["signature"]["model"] != models[name][m]
                        or checked["signature"]["view"] != view_ck["files"]["validation_snapshots.parquet"]
                        or original["signature"]["score_sha256"] != digest):
                    raise ValueError("Full-pool baseline cannot be paired with reduced pool")
                output = run / "boundary" / name / label / m
                sig = {**common, "score": digest, "full_evaluation": original["files"]["evaluation.json"],
                       "outage": flag_hash, "model": models[name][m]}
                def build(stage):
                    scores = valid_score(pred / "scores.parquet", keys)[mask.to_numpy()]
                    early = plan["selection"]["constraints"]["early_lead_minutes_inclusive"]
                    result, _ = replay(a, ctx, reduced_labels, scores, start, end, early, outage)
                    full = read_json(eva / "evaluation.json")["budgets"]
                    rows = []
                    for scope, budgets in (("full", full), ("without_carry_in", result)):
                        for k, metric in budgets.items():
                            rows.append({"window": name, "scenario": scenario, "seed": seed, "model": m,
                                         "K": int(k), "pool": scope, **pool,
                                         "known_late": pool["full_known_late" if scope == "full" else "reduced_known_late"],
                                         "known_alerts": metric["alerts"]-metric["alerts_with_unknown_outcome"],
                                         **{key: value for key, value in metric.items() if key != "weekly"}})
                    write_json(stage / "boundary.json", rows)
                checkpoint(output, sig, build)
                all_rows.extend(read_json(output / "boundary.json"))
        logging.info("Carry-in analysis %s accepted %s removed orders", name, len(carry))
    if len(all_rows) != 288:
        raise ValueError("Boundary grid is incomplete")
    return all_rows
