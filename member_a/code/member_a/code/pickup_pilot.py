"""Replay three consecutive weeks of LaDe-P without opening the formal test period."""

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from threadpoolctl import threadpool_limits


STEP = 30 * 60
LEAD = 15 * 60
CAPACITY = 10
TIMES = ('accept_time', 'time_window_start', 'time_window_end', 'pickup_time')
KEYS = ['order_id', 'region_id', 'courier_id']
NUMERICAL = ['remaining', 'waiting', 'clock_sin', 'clock_cos']


def load_orders(path, anchor_year=2000):
    orders = pd.read_parquet(path, columns=KEYS + list(TIMES))
    for name in TIMES:
        column = orders[name].astype('string')
        example = column.dropna().iloc[0]
        if example[2] == '-':
            # The public file omits the year. A common anchor preserves the observed months.
            orders[name] = pd.to_datetime(f'{anchor_year}-' + column, format='%Y-%m-%d %H:%M:%S', errors='coerce')
        else:
            orders[name] = pd.to_datetime(column, format='ISO8601', errors='coerce')
    return orders


def prepare_period(orders, start, end, include_boundary_orders=False):
    accepted_in_period = orders.accept_time.ge(start) & orders.accept_time.lt(end)
    if include_boundary_orders:
        pending_at_start = orders.accept_time.lt(start) & orders.pickup_time.gt(start)
        period = orders.loc[accepted_in_period | pending_at_start]
    else:
        period = orders.loc[accepted_in_period]
    complete = period[KEYS + list(TIMES)].notna().all(axis=1)
    ordered = period.pickup_time.ge(period.accept_time) & period.time_window_end.ge(period.time_window_start)
    duplicate = period.order_id.duplicated(keep=False)
    closed = period.pickup_time.lt(end)
    usable = complete & ordered & ~duplicate
    if not include_boundary_orders:
        usable &= closed
    good = period.loc[usable].copy()
    good['late'] = good.pickup_time.gt(good.time_window_end)
    good['early'] = good.pickup_time.lt(good.time_window_start)
    audit = {
        'orders_in_period': len(period),
        'missing_required_fields': int((~complete).sum()),
        'invalid_time_order': int((complete & ~ordered).sum()),
        'rows_with_duplicate_order_id': int(duplicate.sum()),
        'completed_at_or_after_period_end': int((complete & ordered & ~closed).sum()),
        'clean_orders': len(good),
        'late_orders': int(good.late.sum()),
        'early_pickups': int(good.early.sum()),
        'within_window': int((~good.late & ~good.early).sum()),
    }
    return good, audit


def snapshots(orders, period=None):
    accepted = orders.accept_time.to_numpy(dtype='datetime64[s]').astype('int64')
    pickup = orders.pickup_time.to_numpy(dtype='datetime64[s]').astype('int64')
    deadline = orders.time_window_end.to_numpy(dtype='datetime64[s]').astype('int64')
    first = -(-accepted // STEP) * STEP
    last = np.minimum(pickup - 1, deadline - LEAD)
    if period is not None:
        start, end = (int(ts.to_datetime64().astype('datetime64[s]').astype('int64')) for ts in period)
        first = np.maximum(first, -(-start // STEP) * STEP)
        last = np.minimum(last, end - 1)
    counts = np.maximum(0, (last - first) // STEP + 1)
    indices = np.repeat(np.arange(len(orders)), counts)
    starts = np.repeat(np.cumsum(counts) - counts, counts)
    query = first[indices] + (np.arange(len(indices)) - starts) * STEP
    candidates = orders.iloc[indices][['order_id', 'region_id', 'courier_id', 'late']].reset_index(drop=True)
    candidates['snapshot'] = query
    candidates['remaining'] = (deadline[indices] - query) / 60
    candidates['waiting'] = (query - accepted[indices]) / 60
    candidates['pickup_eta_target'] = (pickup[indices] - query) / 60
    window_start = orders.time_window_start.to_numpy(dtype='datetime64[s]').astype('int64')
    candidates['window_minutes'] = (deadline[indices] - window_start[indices]) / 60
    phase = (query % 86_400) * (2 * np.pi / 86_400)
    candidates['clock_sin'] = np.sin(phase)
    candidates['clock_cos'] = np.cos(phase)
    # In a continuous replay, group carried-in orders on their first eligible replay day.
    cohort = first if period is not None else accepted
    candidates['cohort_date'] = cohort[indices] // 86_400
    return candidates


def describe_boundaries(orders, candidates, start, end):
    first_round = candidates.groupby('order_id').snapshot.min()
    eligible = orders.loc[orders.order_id.isin(first_round.index)]
    carry_in = eligible.accept_time.lt(start)
    carry_out = eligible.pickup_time.ge(end)
    results = {}
    for name, mask in (
        ('accepted_before_validation', carry_in),
        ('picked_up_after_validation', ~carry_in & carry_out),
    ):
        matching = eligible.loc[mask]
        late = matching.loc[matching.late]
        example = None
        if not late.empty:
            order = late.sort_values('order_id').iloc[0]
            example = {
                'order_id': int(order.order_id),
                'region_id': int(order.region_id),
                'accept_time': order.accept_time.strftime('%m-%d %H:%M:%S'),
                'first_eligible_snapshot': pd.Timestamp(first_round[order.order_id], unit='s').strftime('%m-%d %H:%M:%S'),
                'deadline': order.time_window_end.strftime('%m-%d %H:%M:%S'),
                'pickup_time': order.pickup_time.strftime('%m-%d %H:%M:%S'),
            }
        results[name] = {'eligible_orders': len(matching), 'eligible_late_orders': len(late), 'example': example}
    return results


def attach_workload(candidates, orders, start, end):
    events = orders.loc[
        orders.courier_id.notna() & orders.accept_time.lt(end)
        & (orders.pickup_time.ge(start) | orders.pickup_time.isna()),
        ['order_id', 'courier_id', 'accept_time', 'pickup_time'],
    ].drop_duplicates('order_id')
    query = candidates.snapshot.to_numpy()
    waiting = np.zeros(len(candidates), dtype=np.int32)
    accept = events.accept_time.to_numpy(dtype='datetime64[s]').astype('int64')
    pickup = events.pickup_time.to_numpy(dtype='datetime64[s]').astype('int64')
    event_groups = events.groupby('courier_id', sort=False).indices
    for courier, rows in candidates.groupby('courier_id', sort=False).indices.items():
        event_rows = event_groups[courier]
        starts = accept[event_rows]
        finishes = pickup[event_rows]
        waiting[rows] = np.searchsorted(np.sort(starts), query[rows], side='right') - np.searchsorted(
            np.sort(finishes[finishes >= starts]), query[rows], side='right'
        )
    if (waiting < 1).any():
        raise ValueError('A candidate is missing from its courier workload.')
    candidates['courier_open_orders'] = waiting


def tree_scores(train, validation):
    from lightgbm import LGBMClassifier, LGBMRegressor

    features = NUMERICAL + ['window_minutes', 'region_id', 'courier_open_orders']
    x_train = train[features].copy()
    x_valid = validation[features].copy()
    regions = pd.CategoricalDtype(categories=train.region_id.unique())
    x_train['region_id'] = x_train.region_id.astype(regions)
    x_valid['region_id'] = x_valid.region_id.astype(regions)
    parameters = dict(n_estimators=120, learning_rate=0.08, num_leaves=31, n_jobs=4,
                      random_state=42, verbosity=-1)
    classifier = LGBMClassifier(**parameters).fit(x_train, train.late)
    regressor = LGBMRegressor(**parameters).fit(x_train, train.pickup_eta_target)
    reduced_train = x_train.drop(columns='courier_open_orders')
    reduced_valid = x_valid.drop(columns='courier_open_orders')
    reduced_classifier = LGBMClassifier(**parameters).fit(reduced_train, train.late)
    return {
        'lightgbm_late_classifier': classifier.predict_proba(x_valid)[:, 1],
        'lightgbm_eta_regressor': regressor.predict(x_valid) - validation.remaining.to_numpy(),
        'lightgbm_late_classifier_without_workload': reduced_classifier.predict_proba(reduced_valid)[:, 1],
    }


def describe(candidates, audit):
    groups = candidates.groupby(['snapshot', 'region_id'], sort=False).late.agg(['size', 'any'])
    late = candidates.loc[candidates.late].drop_duplicates('order_id')
    return {
        **audit,
        'eligible_orders': int(candidates.order_id.nunique()),
        'eligible_late_orders': len(late),
        'eligible_share_of_all_late': len(late) / audit['late_orders'] if audit['late_orders'] else None,
        'dates_with_eligible_late_orders': int(late.cohort_date.nunique()),
        'region_rounds_with_candidates': len(groups),
        'region_rounds_with_more_than_10_candidates': int(groups['size'].gt(CAPACITY).sum()),
        'region_rounds_with_a_late_candidate': int(groups['any'].sum()),
        'region_rounds_with_a_late_candidate_and_more_than_10_candidates': int(
            (groups['any'] & groups['size'].gt(CAPACITY)).sum()
        ),
        'candidate_rows': len(candidates),
    }


def select_alerts(candidates, score, budget):
    ordered = candidates.assign(score=score).sort_values(
        ['snapshot', 'region_id', 'score', 'order_id'], ascending=[True, True, False, True]
    )
    selected = []
    alerted = set()
    full_rounds = 0
    group_counts = ordered.groupby(['snapshot', 'region_id'], sort=False).size().to_numpy()
    ids = ordered.order_id.to_numpy()
    begin = 0
    for size in group_counts:
        end = begin + size
        remaining = budget
        for row in range(begin, end):
            order_id = ids[row]
            if order_id in alerted:
                continue
            alerted.add(order_id)
            selected.append(row)
            remaining -= 1
            if remaining == 0:
                full_rounds += 1
                break
        begin = end

    return ordered.iloc[selected], full_rounds


def replay(candidates, score, budget, analyze_time_of_day=False):
    alerts, full_rounds = select_alerts(candidates, score, budget)
    hits = alerts.loc[alerts.late]
    eligible_late = candidates.loc[candidates.late].drop_duplicates('order_id')
    counts_by_day = eligible_late.groupby('cohort_date').size()
    hits_by_day = hits.groupby('cohort_date').size()
    daily = [
        {
            'date': pd.Timestamp(day, unit='D').strftime('%m-%d'),
            'eligible_late': int(total),
            'identified_late': int(hits_by_day.get(day, 0)),
        }
        for day, total in counts_by_day.items()
    ]
    result = {
        'alerts': len(alerts),
        'rounds_using_all_slots': full_rounds,
        'identified_late': len(hits),
        'coverage': len(hits) / len(eligible_late) if len(eligible_late) else None,
        'precision': len(hits) / len(alerts) if len(alerts) else None,
        'median_lead_minutes': float(hits.remaining.median()) if len(hits) else None,
        'daily': daily,
    }
    if analyze_time_of_day:
        first_round = candidates.loc[candidates.late].groupby('order_id').snapshot.min()
        hour = first_round.mod(86_400).floordiv(3_600)
        time_block = pd.cut(hour, [0, 8, 12, 16, 24], right=False,
                            labels=['00:00–08:00', '08:00–12:00', '12:00–16:00', '16:00–24:00'])
        outcomes = pd.DataFrame({'block': time_block, 'identified': first_round.index.isin(hits.order_id)})
        by_block = outcomes.groupby('block', observed=False).identified.agg(['size', 'sum'])
        result['by_first_eligible_time'] = [
            {
                'time_block': block,
                'eligible_late': int(total),
                'identified_late': int(identified),
                'coverage': int(identified) / int(total) if total else None,
            }
            for block, total, identified in by_block.itertuples()
        ]
    return result


def logistic_scores(train, validation):
    features = ColumnTransformer([
        ('numeric', StandardScaler(), NUMERICAL),
        ('region', OneHotEncoder(handle_unknown='ignore'), ['region_id']),
    ])
    classifier = make_pipeline(features, LogisticRegression(max_iter=300))
    with threadpool_limits(limits=4):
        classifier.fit(train, train.late)
        return classifier.predict_proba(validation)[:, 1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('data', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--start-date', default='06-03', help='Start of the pilot, as MM-DD')
    parser.add_argument('--lightgbm', action='store_true', help='Also run the two tree models and ablation')
    parser.add_argument('--include-boundary-orders', action='store_true',
                        help='Replay all eligible validation rounds, including orders spanning its boundaries')
    parser.add_argument('--baseline-scores', type=Path,
                        help='Export validation scores for the deadline rule and logistic regression to Parquet')
    args = parser.parse_args()

    orders = load_orders(args.data)
    raw_first = orders.accept_time.min().normalize()
    raw_last = orders.accept_time.max().normalize()
    start = pd.Timestamp(f'{raw_first.year}-{args.start_date}')
    split = start + pd.Timedelta(days=14)
    end = split + pd.Timedelta(days=7)
    total_days = (raw_last - raw_first).days + 1
    if start < raw_first or end > raw_first + pd.Timedelta(days=int(total_days * 0.6)):
        raise ValueError('The three-week pilot must fit within the first 60% of recorded dates.')

    train_orders, train_audit = prepare_period(orders, start, split)
    valid_orders, valid_audit = prepare_period(orders, split, end, args.include_boundary_orders)
    overlap = train_orders.order_id.isin(valid_orders.order_id)
    if overlap.any():
        raise ValueError(f'{int(overlap.sum())} order IDs appear on both sides of the pilot split.')
    train = snapshots(train_orders)
    validation_period = (split, end) if args.include_boundary_orders else None
    validation = snapshots(valid_orders, validation_period)
    report = {
        'raw_orders': len(orders),
        'raw_date_range': [raw_first.strftime('%m-%d'), raw_last.strftime('%m-%d')],
        'missing_accept_time_in_source': int(orders.accept_time.isna().sum()),
        'training_dates': [start.strftime('%m-%d'), (split - pd.Timedelta(days=1)).strftime('%m-%d')],
        'validation_dates': [split.strftime('%m-%d'), (end - pd.Timedelta(days=1)).strftime('%m-%d')],
        'training': describe(train, train_audit),
        'validation': describe(validation, valid_audit),
        'benchmarks': {},
    }
    if args.include_boundary_orders:
        report['validation_boundary_orders'] = describe_boundaries(valid_orders, validation, split, end)
    scores = {}
    if len(train) and len(validation):
        scores['earliest_deadline'] = -validation.remaining.to_numpy()
        if train.late.nunique() == 2:
            scores['logistic_regression'] = logistic_scores(train, validation)
            if args.lightgbm:
                attach_workload(train, orders, start, split)
                attach_workload(validation, orders, split, end)
                scores.update(tree_scores(train, validation))
        for budget in (5, 10, 20):
            report['benchmarks'][str(budget)] = {
                name: replay(validation, score, budget, args.baseline_scores is not None)
                for name, score in scores.items()
            }

    if args.baseline_scores is not None:
        baselines = ('earliest_deadline', 'logistic_regression')
        if not all(name in scores for name in baselines):
            raise ValueError('Both baselines are required for the per-order score export.')
        scored = validation[['region_id', 'snapshot', 'order_id']].assign(
            **{f'{name}_score': scores[name] for name in baselines}
        )
        args.baseline_scores.parent.mkdir(parents=True, exist_ok=True)
        scored.to_parquet(args.baseline_scores, index=False)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
