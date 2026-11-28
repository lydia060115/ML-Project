"""Offline paired scoring and order-level diagnostics. Keep out of the online loop."""
from collections import Counter, defaultdict
from statistics import mean, median, quantiles

from online import event_risks, public_state, ticks
from eta import risk
from replay import TIME_TOLERANCE


def cohort(reference, event):
    """Freeze the union of eligible predicted risks along the matched no-transfer history."""
    predictions = defaultdict(list)
    for at in ticks(event):
        public = public_state(reference, at)
        donor = next(v for v in public["couriers"] if v["vehicle_id"] == event["affected_vehicle_id"])
        for order, start in event_risks(public, donor):
            if risk(public, order, start):
                predictions[order].append({"at": at, "predicted_service_start": start,
                                           "eligible": order in donor["pending_ids"],
                                           "locked": order in donor["locked_ids"]})
    ids = {order for order, points in predictions.items() if any(p["eligible"] for p in points)}
    return ids, dict(predictions)


def classify(delta):
    return "improved" if delta > TIME_TOLERANCE else "worsened" if delta < -TIME_TOLERANCE else "tied"


def performance(timings):
    if not timings:
        return dict(decisions=0, decision_p50_seconds=None, decision_p95_seconds=None, decision_max_seconds=None)
    return dict(decisions=len(timings), decision_p50_seconds=median(timings),
                decision_p95_seconds=quantiles(timings,n=100,method="inclusive")[94] if len(timings)>1 else timings[0],
                decision_max_seconds=max(timings))


def ratio(n, d):
    return n/d if d else None


def compare(row, normal, baseline, basic, risk_ids, predictions, decisions, transfers, timings):
    def late(m):
        return set(map(int, m["late_order_tardiness"]))
    def unserved(m):
        return set(m["unserved_node_ids"])
    b_late, a_late = late(baseline), late(basic)
    b_left, a_left = unserved(baseline), unserved(basic)
    failing, failing_after = b_late | b_left, a_late | a_left
    rescued = failing - failing_after
    cohort_fail = risk_ids & failing
    cohort_rescued = risk_ids & rescued
    new_late = a_late - failing
    new_unserved = a_left - b_left
    previously_over = baseline["depot_overtime_by_vehicle"]
    now_over = basic["depot_overtime_by_vehicle"]
    new_over = set(now_over) - set(previously_over)
    worse_over = {v for v in now_over.keys() & previously_over.keys()
                  if now_over[v] > previously_over[v] + TIME_TOLERANCE}
    moved = {t["order_id"] for t in transfers}
    actual_positive_moves = moved & rescued
    remaining_risks = {o["order_id"] for d in decisions for o in d["orders"]
                       if o["predicted_risk"] and o["outcome"] in ("NO_FEASIBLE_INSERTION","NO_AVAILABLE_COURIER")} - moved
    locked_risk = {i for i, points in predictions.items() if any(p["locked"] for p in points)}
    delta_distance = basic["distance"] - baseline["distance"]
    delta_late = baseline["lateness_minutes"] - basic["lateness_minutes"]
    if abs(delta_distance - sum(t["extra_remaining_distance"] for t in transfers)) > TIME_TOLERANCE:
        raise ValueError("Decision path deltas do not reconcile with actual distance")
    counts = {"orders": baseline["total_orders"], "normal_on_time": normal["served_on_time"],
              "baseline_on_time": baseline["served_on_time"], "basic_on_time": basic["served_on_time"],
              "baseline_late": len(b_late), "basic_late": len(a_late),
              "baseline_unserved": len(b_left), "basic_unserved": len(a_left),
              "baseline_on_time_rate": baseline["on_time_rate"], "basic_on_time_rate": basic["on_time_rate"],
              "actual_rescued": len(rescued), "baseline_failure_count": len(failing),
              "overall_rescue_rate": ratio(len(rescued),len(failing)),
              "risk_cohort_size":len(risk_ids),"risk_cohort_failures":len(cohort_fail),
              "risk_cohort_rescued":len(cohort_rescued),
              "risk_cohort_rescue_rate":ratio(len(cohort_rescued),len(cohort_fail)),
              "newly_late": len(new_late), "newly_unserved": len(new_unserved),
              "net_on_time_gain": basic["served_on_time"]-baseline["served_on_time"],
              "baseline_tardiness":baseline["lateness_minutes"],"basic_tardiness":basic["lateness_minutes"],
              "tardiness_reduction":delta_late,"baseline_distance":baseline["distance"],
              "basic_distance":basic["distance"],"extra_distance":delta_distance,
              "distance_cost_per_rescued":ratio(delta_distance,len(rescued)), "reassignments":len(moved),
              "baseline_depot_overtime":baseline["total_depot_overtime"],"basic_depot_overtime":basic["total_depot_overtime"],
              "depot_overtime_change":basic["total_depot_overtime"] - baseline["total_depot_overtime"],
              "baseline_depot_overtime_vehicles":len(previously_over),"basic_depot_overtime_vehicles":len(now_over),
              "newly_overtime_vehicles":len(new_over),"worsened_inherited_overtime_vehicles":len(worse_over),
              "integrity_violations":basic["logic_violation_count"],
              "on_time_outcome":classify(basic["served_on_time"]-baseline["served_on_time"]),
              "tardiness_outcome":classify(delta_late),
              "depot_outcome":classify(baseline["total_depot_overtime"]-basic["total_depot_overtime"])}
    metrics = {k:row[k] for k in ("scenario_id","instance","instance_family","duration","split")}
    metrics.update(counts, **performance(timings))
    labels = {"actual_rescued":rescued,"directly_rescued":actual_positive_moves,
              "rescued_without_transfer":rescued-moved,"newly_late":new_late,"newly_unserved":new_unserved,
              "newly_overtime_vehicles":new_over,"worsened_inherited_overtime_vehicles":worse_over,
              "late_after_transfer":moved & a_late,"baseline_failed_not_timely_predicted":failing-risk_ids,
              "baseline_failed_never_predicted":failing-predictions.keys(),
              "baseline_failed_predicted_only_when_locked":(failing & locked_risk)-risk_ids,
              "baseline_on_time_predicted_risk":risk_ids-failing,
              "predicted_locked":locked_risk,"no_feasible_recipient_risk":remaining_risks,
              "baseline_on_time_transferred":moved-failing,"transfer_without_direct_rescue":moved-rescued}
    analysis = {name:sorted(ids) for name,ids in labels.items()}
    analysis.update(scenario_id=row["scenario_id"],instance=row["instance"],duration=row["duration"],
                    baseline_eligible_risk_ids=sorted(risk_ids),baseline_prediction_history=predictions,
                    baseline_late_ids=sorted(b_late),basic_late_ids=sorted(a_late),
                    baseline_on_time_transfer_distance=sum(t["extra_remaining_distance"] for t in transfers
                                                           if t["order_id"] in moved-failing))
    if counts["net_on_time_gain"] != len(rescued)-len(new_late)-len(new_unserved):
        raise ValueError("Net on-time gain fails class conservation")
    return metrics, analysis


def summarize(rows, clocks):
    groups = defaultdict(list)
    for r in rows:
        for duration in (0,r["duration"]):
            for family in ("all",r["instance_family"]):
                groups[duration,family].append(r)
    summations = ("orders","normal_on_time","baseline_on_time","basic_on_time","baseline_late","basic_late",
                  "baseline_unserved","basic_unserved","actual_rescued","baseline_failure_count","risk_cohort_size",
                  "risk_cohort_failures","risk_cohort_rescued","newly_late","newly_unserved","net_on_time_gain",
                  "baseline_tardiness","basic_tardiness","tardiness_reduction","baseline_distance","basic_distance",
                  "extra_distance","reassignments","baseline_depot_overtime","basic_depot_overtime",
                  "depot_overtime_change","baseline_depot_overtime_vehicles","basic_depot_overtime_vehicles",
                  "newly_overtime_vehicles","worsened_inherited_overtime_vehicles","integrity_violations")
    result = []
    for (duration,family), members in sorted(groups.items()):
        sums = {k:sum(r[k] for r in members) for k in summations}
        tallies = {f"{objective}_{outcome}":sum(r[f"{objective}_outcome"]==outcome for r in members)
                   for objective in ("on_time","tardiness","depot") for outcome in ("improved","tied","worsened")}
        def macro(key):
            values = [r[key] for r in members if r[key] is not None]
            return mean(values) if values else None
        result.append({"duration":duration,"instance_family":family,"paired_scenarios":len(members),**sums,**tallies,
                       "baseline_on_time_rate":ratio(sums["baseline_on_time"],sums["orders"]),
                       "basic_on_time_rate":ratio(sums["basic_on_time"],sums["orders"]),
                       "overall_rescue_micro":ratio(sums["actual_rescued"],sums["baseline_failure_count"]),
                       "overall_rescue_macro":macro("overall_rescue_rate"),
                       "risk_cohort_rescue_micro":ratio(sums["risk_cohort_rescued"],sums["risk_cohort_failures"]),
                       "risk_cohort_rescue_macro":macro("risk_cohort_rescue_rate"),
                       "distance_cost_per_rescued":ratio(sums["extra_distance"],sums["actual_rescued"]),
                       **performance([t for r in members for t in clocks[r["scenario_id"]]])})
    return result


def summarize_diagnostics(decisions, labels):
    outcome, candidate, attempts, slices, final = Counter(), Counter(), Counter(), Counter(), Counter()
    for entry in decisions:
        tracked = defaultdict(list)
        for d in entry["decisions"]:
            for order in d["orders"]:
                outcome[order["outcome"]] += 1
                if order["predicted_risk"]:
                    tracked[order["order_id"]].append(order["outcome"])
                for c in order["candidates"]:
                    attempts["evaluated_positions"] += 1
                    attempts["feasible_positions" if c["feasible"] else "rejected_positions"] += 1
                    candidate.update(c["reasons"])
        for statuses in tracked.values():
            if "SUCCESSFUL_TRANSFER" in statuses:
                final["transferred"] += 1
            elif "NO_FEASIBLE_INSERTION" in statuses:
                final["no_feasible_insertion"] += 1
            elif "NO_AVAILABLE_COURIER" in statuses:
                final["no_available_courier"] += 1
            else:
                final["locked_only"] += 1
    fields = ("actual_rescued","directly_rescued","rescued_without_transfer","newly_late","late_after_transfer",
              "baseline_failed_not_timely_predicted","baseline_failed_never_predicted",
              "baseline_failed_predicted_only_when_locked","baseline_on_time_predicted_risk","predicted_locked",
              "no_feasible_recipient_risk","baseline_on_time_transferred","transfer_without_direct_rescue")
    for entry in labels:
        slices.update({k:len(entry[k]) for k in fields})
    return {"candidate_rejection_flags":dict(candidate),"candidate_counts":dict(attempts),
            "order_decision_outcomes":dict(outcome),"distinct_predicted_risk_order_outcomes":dict(final),
            "offline_order_categories":dict(slices),
            "baseline_on_time_transfer_distance":sum(r["baseline_on_time_transfer_distance"] for r in labels)}
