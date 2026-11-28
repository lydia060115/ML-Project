"""Audit as-of courier states and potential same-region reassignment receivers."""

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd


def parse_time(series):
    text = series.astype('string')
    if text.dropna().iloc[0][2] == '-':
        return pd.to_datetime('2022-' + text, format='%Y-%m-%d %H:%M:%S', errors='coerce')
    return pd.to_datetime(text, format='ISO8601', errors='coerce')


def distance_km(lon, lat, target_lon, target_lat):
    lon, lat, target_lon, target_lat = map(np.radians, [lon, lat, target_lon, target_lat])
    a = np.sin((lat - target_lat) / 2) ** 2 + np.cos(lat) * np.cos(target_lat) * np.sin((lon - target_lon) / 2) ** 2
    return 6371.0088 * 2 * np.arcsin(np.sqrt(np.clip(a, 0, 1)))


def make_events(raw):
    activity = []
    positions = []
    for event, gps in [('accept_time', 'accept_gps'), ('pickup_time', 'pickup_gps')]:
        rows = raw[['order_id', 'courier_id', 'region_id', event]].rename(columns={event: 'event_time'})
        activity.append(rows.dropna())
        rows = raw[['order_id', 'courier_id', event, gps + '_time', gps + '_lng', gps + '_lat']].rename(
            columns={event: 'event_time', gps + '_time': 'gps_time', gps + '_lng': 'gps_lng', gps + '_lat': 'gps_lat'},
        ).dropna()
        rows = rows.loc[rows.gps_lng.between(-180, 180) & rows.gps_lat.between(-90, 90)].copy()
        # GPS nearest to a task event can be later than the event itself.
        # A position is usable only once both timestamps have occurred.
        rows['available_at'] = rows[['event_time', 'gps_time']].max(axis=1)
        positions.append(rows)
    return (pd.concat(activity, ignore_index=True).sort_values(['event_time', 'order_id']),
            pd.concat(positions, ignore_index=True).sort_values(['gps_time', 'available_at', 'order_id']))


def states_at(raw, activities, positions, now):
    known = activities.loc[activities.event_time.le(now)]
    last = known.drop_duplicates('courier_id', keep='last')[['courier_id', 'region_id', 'event_time']]
    pending = raw.loc[raw.accept_time.le(now) & (raw.pickup_time.gt(now) | raw.pickup_time.isna())]
    counts = pending.groupby('courier_id').size().rename('open_orders')
    due = pending.loc[pending.time_window_end.between(now, now + pd.Timedelta(minutes=60))]
    overdue = pending.loc[pending.time_window_end.lt(now)]
    recent = raw.loc[raw.pickup_time.gt(now - pd.Timedelta(minutes=60)) & raw.pickup_time.le(now)]
    state = last.join(counts, on='courier_id')
    state['open_orders'] = state.open_orders.fillna(0).astype('int64')
    state = state.loc[state.open_orders.gt(0) | state.event_time.ge(now - pd.Timedelta(minutes=60))].copy()
    for column, orders in [('due_within_60min', due), ('overdue_open_orders', overdue), ('pickups_past_60min', recent)]:
        state[column] = state.courier_id.map(orders.groupby('courier_id').size()).fillna(0).astype('int64')
    gps = positions.loc[positions.available_at.le(now)].drop_duplicates('courier_id', keep='last')
    state = state.merge(gps[['courier_id', 'gps_time', 'gps_lng', 'gps_lat', 'available_at']],
                        on='courier_id', how='left', validate='one_to_one')
    state['snapshot'] = now
    state['activity_age_minutes'] = (now - state.event_time).dt.total_seconds() / 60
    state['gps_age_minutes'] = (now - state.gps_time).dt.total_seconds() / 60
    for age in [15, 30, 60]:
        state[f'position_fresh_{age}min'] = state.gps_age_minutes.between(0, age)
    assert state.event_time.le(now).all()
    assert state.available_at.dropna().le(now).all()
    assert state.gps_time.dropna().le(now).all()
    assert state.courier_id.is_unique
    return state, pending


def audit(args):
    args.out.mkdir(parents=True, exist_ok=False)
    columns = ['order_id', 'courier_id', 'region_id', 'accept_time', 'pickup_time',
               'time_window_end', 'lng', 'lat', 'accept_gps_time', 'accept_gps_lng',
               'accept_gps_lat', 'pickup_gps_time', 'pickup_gps_lng', 'pickup_gps_lat']
    raw = pd.read_parquet(args.raw, columns=columns)
    for column in ['accept_time', 'pickup_time', 'time_window_end', 'accept_gps_time', 'pickup_gps_time']:
        raw[column] = parse_time(raw[column])
    start = pd.Timestamp(args.start)
    end = start + pd.Timedelta(days=args.days)
    raw = raw.loc[raw.accept_time.lt(end)].copy()
    if raw.order_id.duplicated().any():
        raise ValueError('Duplicate raw order IDs require investigation.')
    activities, positions = make_events(raw)
    source_gps_audit = {
        'orders_accepted_before_development_end': len(raw),
        'accept_gps_missing_fraction': float(raw.accept_gps_time.isna().mean()),
        'pickup_gps_missing_fraction': float(raw.pickup_gps_time.isna().mean()),
        'gps_records_later_than_parent_event': int(positions.gps_time.gt(positions.event_time).sum()),
    }
    all_states, rounds, probes, pairs = [], [], [], []
    for day in pd.date_range(start, end, freq='D', inclusive='left'):
        for now in pd.date_range(day + pd.Timedelta(hours=8), day + pd.Timedelta(hours=19), freq='30min', inclusive='left'):
            state, pending = states_at(raw, activities, positions, now)
            all_states.append(state)
            eligible = pending.loc[pending.time_window_end.ge(now + pd.Timedelta(minutes=15))]
            for region, orders in eligible.groupby('region_id', sort=True):
                local = state.loc[state.region_id.eq(region)]
                round_row = {'snapshot': now, 'region_id': region, 'eligible_orders': len(orders),
                             'observed_active_couriers': len(local)}
                for age in [15, 30, 60]:
                    round_row[f'couriers_fresh_{age}min'] = int(local[f'position_fresh_{age}min'].sum())
                rounds.append(round_row)
                # Probe order selection depends only on deadline, never on eventual lateness.
                chosen = orders.sort_values(['time_window_end', 'order_id']).head(args.probes_per_round)
                receivers = local.loc[local.position_fresh_30min & local.activity_age_minutes.le(60)]
                for order in chosen.itertuples():
                    candidates = receivers.loc[receivers.courier_id.ne(order.courier_id)].copy()
                    donor_load = int(pending.courier_id.eq(order.courier_id).sum())
                    candidates['distance_km'] = distance_km(
                        candidates.gps_lng.to_numpy(), candidates.gps_lat.to_numpy(), order.lng, order.lat,
                    )
                    lighter = candidates.open_orders.lt(donor_load)
                    probe = {'snapshot': now, 'region_id': region, 'order_id': order.order_id,
                             'current_courier_id': order.courier_id, 'current_courier_open_orders': donor_load,
                             'remaining_minutes': (order.time_window_end - now).total_seconds() / 60,
                             'other_couriers_with_recent_position': len(candidates),
                             'lighter_receivers_within_2km': int((lighter & candidates.distance_km.le(2)).sum()),
                             'lighter_receivers_within_5km': int((lighter & candidates.distance_km.le(5)).sum()),
                             'nearest_receiver_km': float(candidates.distance_km.min()) if len(candidates) else None}
                    probes.append(probe)
                    for candidate in candidates.loc[lighter & candidates.distance_km.le(5)].sort_values(
                        ['distance_km', 'open_orders', 'courier_id'],
                    ).head(3).itertuples():
                        pairs.append({'snapshot': now, 'region_id': region, 'order_id': order.order_id,
                                      'current_courier_id': order.courier_id,
                                      'candidate_courier_id': candidate.courier_id,
                                      'distance_km': candidate.distance_km,
                                      'candidate_open_orders': candidate.open_orders,
                                      'candidate_due_within_60min': candidate.due_within_60min,
                                      'candidate_pickups_past_60min': candidate.pickups_past_60min,
                                      'gps_time': candidate.gps_time, 'gps_available_at': candidate.available_at,
                                      'gps_age_minutes': candidate.gps_age_minutes})
        print(f'Completed {day.date()}', flush=True)
    states = pd.concat(all_states, ignore_index=True)
    round_table, probe_table, pair_table = map(pd.DataFrame, [rounds, probes, pairs])
    states.to_parquet(args.out / 'courier_states.parquet', index=False)
    round_table.to_parquet(args.out / 'region_rounds.parquet', index=False)
    probe_table.to_parquet(args.out / 'order_probes.parquet', index=False)
    pair_table.to_parquet(args.out / 'candidate_pairs.parquet', index=False)
    pair_table.head(50).to_csv(args.out / 'candidate_examples.csv', encoding='utf-8-sig', index=False)
    summary = {
        'development_start': str(start.date()), 'development_end_exclusive': str(end.date()),
        'hours': '08:00 inclusive to 19:00 exclusive, every 30 minutes',
        'assumptions': {'fresh_position_minutes': 30, 'activity_within_minutes': 60,
                        'straight_line_radius_km': [2, 5], 'probe_orders_per_region_round': args.probes_per_round},
        'source_gps': source_gps_audit,
        'courier_state_rows': len(states), 'distinct_couriers': int(states.courier_id.nunique()),
        'region_rounds': len(round_table),
        'courier_position_fresh_fraction': {str(age): float(states[f'position_fresh_{age}min'].mean()) for age in [15,30,60]},
        'region_round_fraction_with_2_recent_couriers': float(round_table.couriers_fresh_30min.ge(2).mean()),
        'order_round_probes': len(probe_table),
        'probe_fraction_with_another_recent_courier': float(probe_table.other_couriers_with_recent_position.gt(0).mean()),
        'probe_fraction_with_lighter_receiver_within_2km': float(probe_table.lighter_receivers_within_2km.gt(0).mean()),
        'probe_fraction_with_lighter_receiver_within_5km': float(probe_table.lighter_receivers_within_5km.gt(0).mean()),
        'candidate_pair_rows': len(pair_table),
        'interpretation': 'Observed sampled couriers, event-based locations and geometric feasibility only. No shift roster, reassignment labels or verified reassignment travel times. Probes use deadline order, not a learned risk model.',
    }
    (args.out / 'readiness_summary.json').write_text(json.dumps(summary, indent=2) + '\n', encoding='utf-8')
    by_region = probe_table.groupby('region_id').agg(
        probe_count=('order_id', 'size'),
        fraction_with_receiver_2km=('lighter_receivers_within_2km', lambda s: s.gt(0).mean()),
        fraction_with_receiver_5km=('lighter_receivers_within_5km', lambda s: s.gt(0).mean()),
    )
    by_region.to_csv(args.out / 'region_readiness.csv', encoding='utf-8-sig')
    print(json.dumps(summary, indent=2), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--raw', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--start', default='2022-06-03')
    parser.add_argument('--days', type=int, default=14)
    parser.add_argument('--probes-per-round', type=int, default=5)
    args = parser.parse_args()
    if args.days < 1 or args.probes_per_round < 1:
        parser.error('days and probes-per-round must be positive')
    audit(args)
