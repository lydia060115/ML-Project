"""Replay Member A's fixed validation queue and score pre-cutoff ETA errors."""

from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys
from types import FunctionType

import numpy as np
import pandas as pd
import pyarrow.parquet as pq


KEYS = ["region_id", "snapshot", "order_id"]
BUDGETS = (5, 10, 20)
PROTOCOL = "lade-p-sh-pickup-alert-v1"
VALIDATION_START = "2022-08-20"
VALIDATION_END = "2022-09-25"


def load_a_replay(path):
    """Load the actual team evaluator and its adjacent pickup_pilot dependency."""
    path = Path(path).resolve(strict=True)
    spec = spec_from_file_location("member_a_pickup_benchmark", path)
    replay = module_from_spec(spec)
    sys.path.insert(0, str(path.parent))
    try:
        spec.loader.exec_module(replay)
    finally:
        sys.path.pop(0)
    if replay.PROTOCOL != PROTOCOL or set(replay.BUDGETS) != set(BUDGETS):
        raise ValueError("Unexpected Member A replay protocol or budget")
    return replay


def read_eligible_exact_eta(candidates, raw_data, cutoff):
    """Restrict raw outcome lookup to pre-cutoff Shanghai order events."""
    cutoff = pd.Timestamp(cutoff)
    # The supplied Shanghai file uses yearless MM-DD HH:MM:SS strings.
    bound = cutoff.strftime("%m-%d %H:%M:%S")
    raw = pq.read_table(
        raw_data,
        columns=["order_id", "pickup_time"],
        filters=[("accept_time", "<", bound), ("pickup_time", "<", bound)],
    ).to_pandas()
    raw = raw.loc[raw.order_id.isin(candidates.order_id.unique())]
    if not raw.order_id.is_unique:
        raise ValueError("Duplicate order IDs in pre-cutoff exact ETA lookup")
    pickup = pd.to_datetime(
        f"{cutoff.year}-" + raw.pickup_time, format="%Y-%m-%d %H:%M:%S"
    )
    if not pickup.lt(cutoff).all():
        raise ValueError("Exact ETA lookup contains an out-of-scope pickup")
    pickup_seconds = pd.Series(
        pickup.to_numpy(dtype="datetime64[s]").astype(np.int64), index=raw.order_id
    )
    seconds = candidates.order_id.map(pickup_seconds).to_numpy(dtype=float)
    exact_eta = (seconds - candidates.snapshot.to_numpy()) / 60
    known = np.isfinite(exact_eta)
    if (exact_eta[known] <= 0).any():
        raise ValueError("A candidate is at or after its observed pickup")
    return exact_eta, known


class ValidationEvaluator:
    def __init__(
        self,
        replay_path,
        candidates,
        labels,
        raw_data_path,
        *,
        start=VALIDATION_START,
        end=VALIDATION_END,
        outcome_cutoff=VALIDATION_END,
    ):
        self.replay = load_a_replay(replay_path)
        self.start, self.end = pd.Timestamp(start), pd.Timestamp(end)
        cutoff = pd.Timestamp(outcome_cutoff)
        if not (pd.Timestamp(VALIDATION_START) <= self.start < self.end <= cutoff <= pd.Timestamp(VALIDATION_END)):
            raise ValueError("Replay and exact ETA cutoff must fall within the allowed Validation interval")
        self.labels = labels
        candidate_orders = pd.Index(candidates.order_id.unique())
        if not labels.order_id.is_unique or not candidate_orders.difference(labels.order_id).empty:
            raise ValueError("Each candidate order must have exactly one shared outcome row")
        if not pd.Index(labels.order_id).difference(candidate_orders).empty:
            raise ValueError("Replay outcomes must describe only orders in the candidate pool")
        if not candidates.snapshot.between(
            self.start.value // 10**9, self.end.value // 10**9 - 1
        ).all():
            raise ValueError("Candidates are outside the requested Validation interval")
        self.context = self.replay.score_context(candidates, labels)
        if not self.context[KEYS].equals(candidates[KEYS].reset_index(drop=True)):
            raise ValueError("Member A replay context did not retain candidate order")
        self.remaining = self.context.remaining.to_numpy()
        self.order_ids = self.context.order_id.to_numpy()
        self.exact_eta, self.exact_known = read_eligible_exact_eta(
            self.context, raw_data_path, cutoff
        )
        exact_orders = pd.unique(self.order_ids[self.exact_known])
        missing = labels.loc[~labels.order_id.isin(exact_orders)]
        self.eta_population = {
            "all_candidate_snapshots": len(self.context),
            "all_candidate_orders": len(candidate_orders),
            "exact_eta_snapshots": int(self.exact_known.sum()),
            "exact_eta_orders": len(exact_orders),
            "excluded_snapshots": int((~self.exact_known).sum()),
            "excluded_orders": len(missing),
            "excluded_but_known_late_orders": int(missing.late.fillna(False).sum()),
            "cutoff_exclusive": str(cutoff),
            "time_units": "minutes, source local wall clock, anchor year 2022",
        }
        self.round_codes = None
        self.order_codes = None

    def _eta_metrics(self, predicted, mask=None):
        known = self.exact_known if mask is None else self.exact_known & mask
        errors = predicted[known] - self.exact_eta[known]
        return {
            "eta_snapshot_count": len(errors),
            "eta_order_count": (
                self.eta_population["exact_eta_orders"] if mask is None
                else len(pd.unique(self.order_ids[known]))
            ),
            "mae_minutes": float(np.abs(errors).mean()) if len(errors) else None,
            "rmse_minutes": float(np.sqrt(np.square(errors).mean())) if len(errors) else None,
        }

    def _prepare_ranked_selector(self, score):
        """Rank once for a sensitivity prediction and reuse the ranking for all K."""
        if self.round_codes is None:
            rounds = pd.MultiIndex.from_frame(self.context[["snapshot", "region_id"]])
            self.round_codes = rounds.factorize(sort=True)[0]
            self.order_codes = self.context.order_id.factorize(sort=False)[0]
        ranked = np.lexsort((self.order_ids, -score, self.round_codes))
        ranked_rounds = self.round_codes[ranked]
        stops = np.r_[
            np.flatnonzero(ranked_rounds[1:] != ranked_rounds[:-1]) + 1, len(ranked)
        ].tolist()
        ranked_orders = self.order_codes[ranked].tolist()
        order_count = self.eta_population["all_candidate_orders"]

        def select(candidates, supplied_score, budget):
            if candidates is not self.context or supplied_score is not score:
                raise ValueError("Sensitivity ranking used with misaligned candidate scores")
            seen = bytearray(order_count)
            chosen = []
            full_rounds = 0
            start = 0
            for stop in stops:
                slots = budget
                for position in range(start, stop):
                    order = ranked_orders[position]
                    if seen[order]:
                        continue
                    seen[order] = 1
                    chosen.append(position)
                    slots -= 1
                    if slots == 0:
                        full_rounds += 1
                        break
                start = stop
            return candidates.iloc[ranked[chosen]], full_rounds

        return select

    def _outage_metrics(self, mask, predictions, selected):
        touched_orders = pd.unique(self.order_ids[mask])
        late_orders = pd.unique(self.order_ids[mask & self.context.late.to_numpy()])
        outage_eta = {f"outage_{key}": value for key, value in self._eta_metrics(predictions, mask).items()}
        results = {}
        for budget, alerts in selected.items():
            during = alerts.loc[mask[alerts.index.to_numpy()]]
            cohort_hits = int(alerts.order_id.isin(late_orders).sum())
            during_stats = self.replay.stats(during, len(late_orders))
            results[str(budget)] = {
                "outage_snapshot_count": int(mask.sum()),
                "outage_order_count": len(touched_orders),
                "outage_known_late_orders": len(late_orders),
                "outage_cohort_identified_late": cohort_hits,
                "outage_cohort_coverage": cohort_hits / len(late_orders) if len(late_orders) else None,
                **{f"outage_{key}_during_outage": value for key, value in during_stats.items()},
                **outage_eta,
            }
        return results

    def evaluate(self, predicted_eta, *, fast=False, outage_mask=None):
        """Return A's alert metrics and ETA errors for aligned Validation predictions."""
        predictions = np.asarray(predicted_eta, dtype=float)
        if predictions.shape != self.remaining.shape or not np.isfinite(predictions).all():
            raise ValueError("Expected one finite ETA prediction per Validation candidate")
        score = predictions - self.remaining
        if not np.isfinite(score).all():
            raise ValueError("Expected one finite risk score per Validation candidate")
        selected = {}
        if outage_mask is not None:
            outage_mask = np.asarray(outage_mask)
            if outage_mask.shape != score.shape or outage_mask.dtype != np.bool_:
                raise ValueError("Outage audit mask must align to the full Validation candidate pool")

        evaluate = self.replay.evaluate
        if fast or outage_mask is not None:
            select = self._prepare_ranked_selector(score) if fast else self.replay.select_alerts

            def select_and_record(candidates, values, budget):
                alerts, full = select(candidates, values, budget)
                if outage_mask is not None:
                    selected[budget] = alerts
                return alerts, full

            # Use A's evaluation code with a call-local selector. The official path
            # calls the original A selector, including when alerts are recorded.
            evaluate = FunctionType(
                evaluate.__code__, {**evaluate.__globals__, "select_alerts": select_and_record}
            )
        ranking = evaluate(self.context, self.labels, score, self.start, self.end)
        result = {"ranking": ranking, "eta": self._eta_metrics(predictions)}
        if outage_mask is not None:
            result["outage"] = self._outage_metrics(outage_mask, predictions, selected)
        return result
