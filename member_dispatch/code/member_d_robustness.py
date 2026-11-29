"""Delay stress on B's dispatch plan: three responses to the same disruption.

B's time-zero plan (results/b_100.json, 56 Solomon instances, 100 customers each) is
frozen. One scenario = one delay family, one level, one seed, and every response sees
exactly the same arc times:

  as_is    keep B's order, let the delay propagate; counts how many windows break
  shed     keep B's order but hand back any stop that can no longer be served inside
           its window, so the courier is never late - the cost is unserved orders
  resplit  keep every stop and every window by starting extra couriers: each courier
           runs B's order until a stop no longer fits, returns to the depot, and a new
           courier continues; reports how many couriers that takes

Delay families:
  travel_multiplier  arc time = distance * level * (1 + U(-0.15, 0.15))
  arc_extra_minutes  arc time = distance + U(0, level)
  courier_block      one courier stops for `level` minutes after a random stop

Distance is Solomon's unit distance and also the unit travel time; service times and
time windows are the instance's own. The depot deadline is the depot's own time window
and is checked on every return, because B's plan rides within 0.42 minutes of it.
Nothing is re-assigned between couriers - that is member C's layer - so this module
measures fragility and the two levers a dispatcher holds without a transfer: shed work,
or add capacity.
"""

import argparse
import csv
import json
import random
import time
from pathlib import Path

from solomon_dispatch_baselines import grade, load_instance

FAMILIES = {
    'travel_multiplier': [1.10, 1.25, 1.50],
    'arc_extra_minutes': [10.0, 20.0, 30.0],
    'courier_block': [30.0, 60.0, 120.0],
}
RESPONSES = ('as_is', 'shed', 'resplit')


def travel_table(instance, family, level, rng):
    """Arc travel times for one scenario, shared by every response."""
    nodes, distance = instance['nodes'], instance['distance']
    size = len(nodes)
    table = [[0.0] * size for _ in range(size)]
    for i in range(size):
        for j in range(size):
            if i == j:
                continue
            base = distance[i][j]
            if family == 'travel_multiplier':
                table[i][j] = base * level * (1.0 + rng.uniform(-0.15, 0.15))
            elif family == 'arc_extra_minutes':
                table[i][j] = base + rng.uniform(0.0, level)
            else:
                table[i][j] = base
    return table


def block_plan(routes, level, rng):
    """Which courier stops, and for how long, in the courier_block family."""
    if not routes:
        return None
    index = rng.randrange(len(routes))
    stops = len(routes[index]) - 2
    if stops <= 0:
        return None
    return {'route': index, 'after_stops': rng.randrange(stops), 'minutes': level}


def replay_route(instance, table, route, response, block):
    """Run one courier through the scenario; `shed` drops stops it cannot serve on time."""
    nodes = instance['nodes']
    clock, current = nodes[0]['ready'], 0
    served, late, lateness, worst, distance = 0, 0, 0.0, 0.0, 0.0
    dropped, order = [], []
    done = 0
    for node in route[1:-1]:
        start = max(clock + table[current][node], nodes[node]['ready'])
        if response == 'shed' and start > nodes[node]['due'] + 1e-9:
            dropped.append(node)
            continue
        distance += instance['distance'][current][node]
        clock = start
        if clock > nodes[node]['due'] + 1e-9:
            late += 1
            lateness += clock - nodes[node]['due']
            worst = max(worst, clock - nodes[node]['due'])
        else:
            served += 1
        clock += nodes[node]['service']
        current = node
        order.append(node)
        done += 1
        if block is not None and done == block['after_stops'] + 1:
            clock += block['minutes']
    distance += instance['distance'][current][0]
    clock += table[current][0]
    overrun = max(0.0, clock - nodes[0]['due'])
    return {'served_on_time': served, 'late_stops': late, 'lateness_minutes': lateness,
            'worst_lateness_minutes': worst, 'unserved': len(dropped),
            'distance': distance, 'finish_time': clock,
            'depot_return': clock, 'depot_overrun': overrun,
            'unserved_node_ids': [int(nodes[n]['id']) for n in dropped],
            'order': [int(nodes[n]['id']) for n in order]}


def resplit_route(instance, table, route, block):
    """Keep B's order and every window by starting as many couriers as needed."""
    nodes, capacity = instance['nodes'], instance['capacity']
    segments, dropped = [], []
    clock, current = nodes[0]['ready'], 0
    distance, seg_stops, cur_load = 0.0, 0, 0.0
    served, done = 0, 0
    overrun_minutes, overrun_vehicles = 0.0, 0
    for node in route[1:-1]:
        start = max(clock + table[current][node], nodes[node]['ready'])
        over_load = cur_load + nodes[node]['demand'] > capacity + 1e-9
        if (start > nodes[node]['due'] + 1e-9 or over_load) and seg_stops:
            distance += instance['distance'][current][0]
            segments.append(seg_stops)
            back = clock + table[current][0]
            if back > nodes[0]['due'] + 1e-9:
                overrun_minutes += back - nodes[0]['due']
                overrun_vehicles += 1
            clock, current, seg_stops, cur_load = nodes[0]['ready'], 0, 0, 0.0
            start = max(clock + table[current][node], nodes[node]['ready'])
        if start > nodes[node]['due'] + 1e-9:
            dropped.append(node)
            continue
        distance += instance['distance'][current][node]
        clock = start + nodes[node]['service']
        current = node
        cur_load += nodes[node]['demand']
        seg_stops += 1
        served += 1
        done += 1
        if block is not None and done == block['after_stops'] + 1:
            clock += block['minutes']
    distance += instance['distance'][current][0]
    back = clock + table[current][0]
    if back > nodes[0]['due'] + 1e-9:
        overrun_minutes += back - nodes[0]['due']
        overrun_vehicles += 1
    if seg_stops:
        segments.append(seg_stops)
    return {'served_on_time': served, 'late_stops': 0, 'lateness_minutes': 0.0,
            'worst_lateness_minutes': 0.0, 'unserved': len(dropped),
            'distance': distance, 'couriers': len(segments),
            'depot_return': back, 'depot_overrun': overrun_minutes,
            'depot_overrun_vehicles': overrun_vehicles,
            'unserved_node_ids': [int(nodes[n]['id']) for n in dropped]}


def replay_instance(instance, routes, response, family, level, seed):
    rng = random.Random(f"{instance['name']}|{family}|{level}|{seed}")
    table = travel_table(instance, family, level, rng)
    block = block_plan(routes, level, rng) if family == 'courier_block' else None
    totals = {'served_on_time': 0, 'late_stops': 0, 'lateness_minutes': 0.0,
              'worst_lateness_minutes': 0.0, 'unserved': 0, 'distance': 0.0,
              'couriers': 0, 'depot_overrun_minutes': 0.0, 'depot_overrun_vehicles': 0,
              'max_depot_overrun': 0.0, 'unserved_node_ids': []}
    for index, route in enumerate(routes):
        blocked = block if (block is not None and block['route'] == index) else None
        if response == 'resplit':
            row = resplit_route(instance, table, route, blocked)
            totals['couriers'] += row['couriers']
            totals['depot_overrun_vehicles'] += row['depot_overrun_vehicles']
        else:
            row = replay_route(instance, table, route, response, blocked)
            totals['couriers'] += 1
            if row['depot_overrun'] > 1e-9:
                totals['depot_overrun_vehicles'] += 1
        for key in ('served_on_time', 'late_stops', 'lateness_minutes', 'unserved', 'distance'):
            totals[key] += row[key]
        totals['depot_overrun_minutes'] += row['depot_overrun']
        totals['max_depot_overrun'] = max(totals['max_depot_overrun'], row['depot_overrun'])
        totals['worst_lateness_minutes'] = max(totals['worst_lateness_minutes'], row['worst_lateness_minutes'])
        totals['unserved_node_ids'].extend(row['unserved_node_ids'])
    return totals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', type=Path, required=True, help='the 56 Solomon .txt instances')
    parser.add_argument('--plan', type=Path, required=True, help="B's b_100.json")
    parser.add_argument('--out', type=Path, required=True, help='output json')
    parser.add_argument('--csv', type=Path, default=None, help='optional per-scenario csv')
    parser.add_argument('--seeds', type=int, default=5)
    parser.add_argument('--instances', nargs='+', default=None)
    args = parser.parse_args()

    plan = json.loads(args.plan.read_text(encoding='utf-8'))
    if plan['customer_limit'] != 0:
        raise SystemExit("B's plan is not the full 100-customer run")
    names = args.instances or sorted(plan['instances'])
    seeds = list(range(1, args.seeds + 1))

    report = {
        'setting': 'Delay stress on a frozen dispatch plan; no re-assignment between couriers.',
        'plan_source': args.plan.name,
        'customer_limit': 0,
        'seeds': seeds,
        'families': FAMILIES,
        'responses': {
            'as_is': "B's order kept; the delay propagates and breaks windows.",
            'shed': "B's order kept; a stop that can no longer meet its window is handed back unserved.",
            'resplit': "B's order kept; extra couriers are started so that no window breaks.",
        },
        'instances': {},
    }
    rows = []
    started = time.perf_counter()
    for name in names:
        instance = load_instance(args.data / (name.lower() + '.txt'), 0)
        lookup = {int(node['id']): i for i, node in enumerate(instance['nodes'])}
        routes = [[lookup[int(node)] for node in route]
                  for route in plan['instances'][name]['member_b']['routes']]
        checked = grade(instance, routes, 0.0)
        reported = plan['instances'][name]['member_b']['total_distance']
        if abs(checked['total_distance'] - reported) > 1e-6:
            raise SystemExit(f"replay of B's plan does not reproduce the reported distance on {name}")
        control = replay_instance(instance, routes, 'as_is', 'none', 1.0, 0)
        if control['late_stops'] or control['served_on_time'] != checked['served_customers']:
            raise SystemExit(f"the delay-free replay breaks the plan on {name}")
        if control['depot_overrun_vehicles']:
            raise SystemExit(f"B's plan already returns after the depot deadline on {name}")
        block = {
            'fleet': instance['fleet'],
            'capacity': instance['capacity'],
            'baseline': {'served': checked['served_customers'], 'couriers': checked['vehicles_used'],
                         'distance': checked['total_distance'], 'distance_reported': reported},
            'control': {'served_on_time': control['served_on_time'],
                        'late_stops': control['late_stops'], 'distance': control['distance'],
                        'depot_overrun_vehicles': control['depot_overrun_vehicles'],
                        'depot_overrun_minutes': control['depot_overrun_minutes']},
            'scenarios': [],
        }
        for family, levels in FAMILIES.items():
            for level in levels:
                for seed in seeds:
                    block['scenarios'].append({
                        'family': family, 'level': level, 'seed': seed,
                        'responses': {response: replay_instance(instance, routes, response, family, level, seed)
                                      for response in RESPONSES}})
                    for response in RESPONSES:
                        row = block['scenarios'][-1]['responses'][response]
                        rows.append({'instance': name, 'family': family, 'level': level, 'seed': seed,
                                     'response': response, 'couriers': row['couriers'],
                                     'served_on_time': row['served_on_time'],
                                     'late_stops': row['late_stops'],
                                     'lateness_minutes': round(row['lateness_minutes'], 3),
                                     'worst_lateness_minutes': round(row['worst_lateness_minutes'], 3),
                                     'unserved': row['unserved'],
                                     'depot_overrun_vehicles': row['depot_overrun_vehicles'],
                                     'depot_overrun_minutes': round(row['depot_overrun_minutes'], 3),
                                     'distance': round(row['distance'], 3)})
        report['instances'][name] = block
        probe = next(s for s in block['scenarios']
                     if s['family'] == 'travel_multiplier' and s['level'] == 1.25 and s['seed'] == 1)
        print(f"{name}: {checked['vehicles_used']} couriers {checked['total_distance']:.2f} "
              f"| x1.25 late {probe['responses']['as_is']['late_stops']} "
              f"depot-late {probe['responses']['as_is']['depot_overrun_vehicles']} "
              f"| shed {probe['responses']['shed']['unserved']} "
              f"| resplit {probe['responses']['resplit']['couriers']}", flush=True)

    report['runtime_seconds'] = round(time.perf_counter() - started, 2)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    print(f"wrote {args.out} in {report['runtime_seconds']} s", flush=True)

    if args.csv:
        with args.csv.open('w', encoding='utf-8', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        print(f"wrote {args.csv} ({len(rows)} rows)", flush=True)


if __name__ == "__main__":
    main()
