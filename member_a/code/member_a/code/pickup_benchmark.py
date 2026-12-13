"""Build and score chronological LaDe-P Shanghai validation and test replays."""

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from pickup_pilot import (
    KEYS, NUMERICAL, attach_workload, load_orders, logistic_scores, prepare_period,
    select_alerts, snapshots,
)


TRAIN_START = pd.Timestamp('2022-05-03')
VALIDATION_START = pd.Timestamp('2022-08-20')
VALIDATION_END = pd.Timestamp('2022-09-25')
TEST_END = pd.Timestamp('2022-11-01')
PROTOCOL = 'lade-p-sh-pickup-alert-v1'
SNAPSHOT_KEYS = ['region_id', 'snapshot', 'order_id']
FEATURES = NUMERICAL + ['window_minutes', 'courier_open_orders']
BUDGETS = (10, 5, 20)


def interval(start, end):
    return {'start_inclusive': start.date().isoformat(), 'end_exclusive': end.date().isoformat()}


def write_json(path, result):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def observed_orders(path, end=VALIDATION_END):
    orders = load_orders(path, anchor_year=2022)
    orders = orders.loc[orders.accept_time.lt(end)].copy()
    # Exclude completion events at or beyond this split's observation cutoff.
    orders['pickup_time'] = orders.pickup_time.where(orders.pickup_time.lt(end))
    return orders


def build_candidates(orders, start, end):
    crossing_in = orders.accept_time.lt(start)
    accepted_in = orders.accept_time.ge(start) & orders.accept_time.lt(end)
    open_at_start = orders.pickup_time.gt(start) | orders.pickup_time.isna()
    pool = orders.loc[accepted_in | (crossing_in & open_at_start)].copy()
    required = KEYS + ['accept_time', 'time_window_start', 'time_window_end']
    complete = pool[required].notna().all(axis=1)
    ordered = (pool.pickup_time.isna() | pool.pickup_time.ge(pool.accept_time)) & (
        pool.time_window_end.ge(pool.time_window_start)
    )
    duplicate = pool.order_id.duplicated(keep=False)
    pool = pool.loc[complete & ordered & ~duplicate].copy()
    pickup_observed = pool.pickup_time.notna()
    pool['late'] = pool.pickup_time.gt(pool.time_window_end) | (
        ~pickup_observed & pool.time_window_end.lt(end)
    )
    pool['label_known'] = pickup_observed | pool.time_window_end.lt(end)

    # An order still open at the observation cutoff remains in the live queue.
    # Filling its event time with the exclusive end only bounds snapshot generation.
    scratch = pool.assign(pickup_time=pool.pickup_time.fillna(end))
    candidates = snapshots(scratch, (start, end)).drop(columns=['late', 'pickup_eta_target'])
    first = candidates.groupby('order_id', sort=False).snapshot.min().rename('first_snapshot')
    eligible = pool.merge(first, on='order_id', how='inner', validate='one_to_one')
    labels = eligible[['order_id', 'region_id', 'first_snapshot', 'label_known', 'late']].copy()
    labels['late'] = labels.late.astype('boolean').where(labels.label_known)
    audit = {
        'missing_candidate_fields': int((~complete).sum()),
        'invalid_time_order': int((complete & ~ordered).sum()),
        'rows_with_duplicate_order_id': int(duplicate.sum()),
        'eligible_orders': len(labels),
        'eligible_late_orders': int(labels.late.sum()),
        'unknown_outcomes': int((~labels.label_known).sum()),
        'eligible_orders_accepted_before_start': int(eligible.accept_time.lt(start).sum()),
        'eligible_orders_without_pickup_observed_before_end': int(eligible.pickup_time.isna().sum()),
        'region_rounds_with_candidates': candidates.groupby(['snapshot', 'region_id'], sort=False).ngroups,
        'candidate_rows': len(candidates),
    }
    return candidates, labels, audit


def score_context(features, labels):
    ctx = features[SNAPSHOT_KEYS + ['remaining']].merge(
        labels[['order_id', 'label_known', 'late']], on='order_id', how='left',
        validate='many_to_one', sort=False,
    )
    if ctx.label_known.isna().any():
        raise ValueError('A candidate order has no outcome entry.')
    # Unknown outcomes remain selectable; they are never counted as known negatives.
    ctx['late'] = ctx.late.fillna(False).astype(bool)
    return ctx


def stats(alerts, late_count, full_rounds=None):
    hits = alerts.loc[alerts.late]
    unknown_alerts = int((~alerts.label_known).sum())
    known_alerts = len(alerts) - unknown_alerts
    return {
        'alerts': len(alerts),
        'alerts_with_unknown_outcome': unknown_alerts,
        'identified_late': len(hits),
        'known_late_coverage': len(hits) / late_count if late_count else None,
        'known_alert_precision': len(hits) / known_alerts if known_alerts else None,
        'median_lead_minutes': float(hits.remaining.median()) if len(hits) else None,
        **({'rounds_using_all_slots': full_rounds} if full_rounds is not None else {}),
    }


def evaluate(ctx, labels, score, start=VALIDATION_START, end=VALIDATION_END):
    eligible_late = labels.loc[labels.late.fillna(False), ['order_id', 'first_snapshot']]
    first_late = eligible_late.set_index('order_id').first_snapshot
    weekly = []
    for week_start in pd.date_range(start, end, freq='7D', inclusive='left'):
        week_end = min(week_start + pd.Timedelta(days=7), end)
        lo, hi = (ts.value // 1_000_000_000 for ts in (week_start, week_end))
        weekly.append((week_start, week_end, lo, hi, int((first_late.ge(lo) & first_late.lt(hi)).sum())))
    results = {}
    for budget in BUDGETS:
        alerts, full_rounds = select_alerts(ctx, score, budget)
        by_week = []
        hit_first = alerts.loc[alerts.late, 'order_id'].map(first_late)
        for week_start, week_end, lo, hi, late_count in weekly:
            issue_week = alerts.loc[alerts.snapshot.ge(lo) & alerts.snapshot.lt(hi)]
            cohort_hits = int((hit_first.ge(lo) & hit_first.lt(hi)).sum())
            group = stats(issue_week, 0)
            group.pop('known_late_coverage')
            by_week.append({**interval(week_start, week_end), **group,
                            'known_late_first_eligible_this_week': late_count,
                            'identified_late_from_these_orders': cohort_hits,
                            'known_late_coverage_by_first_eligible_week': cohort_hits / late_count if late_count else None})
        results[str(budget)] = {**stats(alerts, len(first_late), full_rounds), 'weekly': by_week}
    return results


def build(data, out):
    print('Loading Shanghai orders through the validation cutoff...', flush=True)
    orders = observed_orders(data)
    train_orders, train_audit = prepare_period(orders, TRAIN_START, VALIDATION_START)
    train = snapshots(train_orders, (TRAIN_START, VALIDATION_START))
    attach_workload(train, orders, TRAIN_START, VALIDATION_START)
    validation, labels, audit = build_candidates(orders, VALIDATION_START, VALIDATION_END)
    attach_workload(validation, orders, VALIDATION_START, VALIDATION_END)
    if train_orders.order_id.isin(labels.order_id).any():
        raise ValueError('A training order is also an eligible validation order.')

    print(f'Fitting logistic regression on {len(train):,} training snapshots...', flush=True)
    scores = validation[SNAPSHOT_KEYS].assign(
        earliest_deadline_score=-validation.remaining.to_numpy(),
        logistic_regression_score=logistic_scores(train, validation),
    )
    out.mkdir(parents=True, exist_ok=True)
    train[SNAPSHOT_KEYS + FEATURES + ['late', 'pickup_eta_target']].to_parquet(
        out / 'train_snapshots.parquet', index=False,
    )
    validation[SNAPSHOT_KEYS + FEATURES].to_parquet(out / 'validation_snapshots.parquet', index=False)
    labels.to_parquet(out / 'validation_outcomes.parquet', index=False)
    scores.to_parquet(out / 'A_scores.parquet', index=False)
    ctx = score_context(validation, labels)
    train_audit.update(snapshot_rows=len(train), late_snapshot_rows=int(train.late.sum()),
                       eligible_late_orders=int(train.loc[train.late, 'order_id'].nunique()))
    del train, validation, orders
    print(f'Replaying both A baselines over {len(ctx):,} validation snapshots...', flush=True)
    report = {
        'protocol': PROTOCOL,
        'training_period': interval(TRAIN_START, VALIDATION_START),
        'validation_period': interval(VALIDATION_START, VALIDATION_END),
        'reserved_test_period': interval(VALIDATION_END, TEST_END),
        'formal_test_scored': False,
        'primary_budget': 10,
        'train': train_audit,
        'validation': audit,
        'baselines': {
            name: evaluate(ctx, labels, scores[f'{name}_score'].to_numpy())
            for name in ('earliest_deadline', 'logistic_regression')
        },
    }
    write_json(out / 'A_metrics.json', report)
    print(out / 'A_metrics.json', flush=True)


def build_test(data, out):
    if out.exists() and any(out.iterdir()):
        raise ValueError('Choose an empty output folder for the test bundle.')
    orders = observed_orders(data, TEST_END)
    candidates, labels, audit = build_candidates(orders, VALIDATION_END, TEST_END)
    attach_workload(candidates, orders, VALIDATION_END, TEST_END)
    train_orders, _ = prepare_period(orders, TRAIN_START, VALIDATION_START)
    if train_orders.order_id.isin(labels.order_id).any():
        raise ValueError('An order used for training is present in the test queue.')
    out.mkdir(parents=True, exist_ok=True)
    candidates[SNAPSHOT_KEYS + FEATURES].to_parquet(out / 'test_snapshots.parquet', index=False)
    labels.to_parquet(out / 'test_outcomes.parquet', index=False)
    write_json(out / 'test_manifest.json', {
        'protocol': PROTOCOL,
        'test_period': interval(VALIDATION_END, TEST_END),
        'training_period': interval(TRAIN_START, VALIDATION_START),
        'validation_period': interval(VALIDATION_START, VALIDATION_END),
        'model_scores_computed': False,
        'test': audit,
        'replay_rule': 'Reset alert history at test start; include pending carry-in orders; one alert per order per strategy within test.',
        'outcome_rule': 'At cutoff, completed orders have known outcomes; uncompleted orders past deadline are late; other outcomes are unknown.',
    })
    print(f'Test bundle prepared: {len(candidates):,} candidate rows; no model scores computed.', flush=True)


def score_submission(bundle, submission, output, score_column, split='validation'):
    candidates = pd.read_parquet(bundle / f'{split}_snapshots.parquet', columns=SNAPSHOT_KEYS + ['remaining'])
    labels = pd.read_parquet(bundle / f'{split}_outcomes.parquet')
    submitted = pd.read_parquet(submission, columns=SNAPSHOT_KEYS + [score_column])
    if len(submitted) != len(candidates):
        raise ValueError(f'Expected {len(candidates):,} scored rows; got {len(submitted):,}.')
    matched = candidates[SNAPSHOT_KEYS].merge(submitted, on=SNAPSHOT_KEYS, how='left',
                                               validate='one_to_one', sort=False)
    score = matched[score_column].to_numpy(dtype=float, na_value=np.nan)
    if not np.isfinite(score).all():
        raise ValueError('Scores must cover every candidate key exactly once and be finite.')
    start, end = (VALIDATION_START, VALIDATION_END) if split == 'validation' else (VALIDATION_END, TEST_END)
    if not candidates.snapshot.between(start.value // 10**9, end.value // 10**9 - 1).all():
        raise ValueError('Candidate timestamps fall outside the selected split.')
    result = {'protocol': PROTOCOL, 'score_column': score_column, 'primary_budget': 10,
              'results': evaluate(score_context(candidates, labels), labels, score, start, end)}
    if split == 'test':
        result.update(evaluation_split='test', test_period=interval(start, end))
    write_json(output, result)
    print(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    builder = sub.add_parser('build', help='Build shared data and run the A baselines.')
    builder.add_argument('data', type=Path)
    builder.add_argument('out', type=Path)
    test_builder = sub.add_parser('build-test', help='Prepare clean test features and outcomes without scoring models.')
    test_builder.add_argument('data', type=Path)
    test_builder.add_argument('out', type=Path)
    grader = sub.add_parser('score', help='Score a model on the identical validation or test queue.')
    grader.add_argument('bundle', type=Path)
    grader.add_argument('submission', type=Path)
    grader.add_argument('output', type=Path)
    grader.add_argument('--score-column', default='score')
    grader.add_argument('--split', choices=['validation', 'test'], default='validation')
    args = parser.parse_args()
    if args.action == 'build':
        build(args.data, args.out)
    elif args.action == 'build-test':
        build_test(args.data, args.out)
    else:
        score_submission(args.bundle, args.submission, args.output, args.score_column, args.split)


if __name__ == '__main__':
    main()
