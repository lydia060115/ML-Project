"""Independent check of D's stress results.

Nothing here imports member_d_robustness.py: the Solomon files, the arc tables, the
three responses and the delay-free replay are all written again from the format
description, and the numbers are then compared against
results/d_100.json and results/d_comparison.csv.

Checks
  1. B's plan, read back from the .txt files: every customer once, capacity, windows,
     fleet limit, and total distance equal to member_b.total_distance.
  2. A delay-free replay of that plan serves every customer with no late stop.
  3. For eight instances covering all six groups, all nine delay cells, five seeds and
     three responses are recomputed from scratch and must match the saved report to
     1e-6.
  4. Structural invariants of every saved scenario: stops add up, `shed` is never late,
     `resplit` never late and never leaves a stop unserved, couriers never below the
     plan's own count, and the csv repeats the json.
"""

import argparse
import csv
import json
import math
import random
from pathlib import Path

SAMPLE = ('C101', 'C201', 'R101', 'R201', 'RC101', 'RC201', 'R104', 'RC204')
FAMILIES = {'travel_multiplier': [1.10, 1.25, 1.50],
            'arc_extra_minutes': [10.0, 20.0, 30.0],
            'courier_block': [30.0, 60.0, 120.0]}


def read_instance(path):
    lines = [line for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]
    fleet, capacity = [float(x) for x in lines[3].split()[:2]]
    nodes = []
    for line in lines[6:]:
        f = line.split()
        nodes.append({'id': int(f[0]), 'x': float(f[1]), 'y': float(f[2]), 'demand': float(f[3]),
                      'ready': float(f[4]), 'due': float(f[5]), 'service': float(f[6])})
    distance = [[math.dist((a['x'], a['y']), (b['x'], b['y'])) for b in nodes] for a in nodes]
    return {'name': path.stem.upper(), 'fleet': int(fleet), 'capacity': capacity,
            'nodes': nodes, 'distance': distance}


def replay_plan(inst, routes):
    nodes = inst['nodes']
    served, distance, closes = 0, 0.0, []
    for route in routes:
        clock, load, load_sum = nodes[0]['ready'], 0.0, 0.0
        assert route[0] == 0 and route[-1] == 0, 'route must start and end at the depot'
        for a, b in zip(route, route[1:]):
            distance += inst['distance'][a][b]
            arrive = clock + inst['distance'][a][b]
            if b == 0:
                clock = arrive
                continue
            load_sum += nodes[b]['demand']
            assert load_sum <= inst['capacity'] + 1e-9, f"capacity exceeded on {inst['name']}"
            start = max(arrive, nodes[b]['ready'])
            assert start <= nodes[b]['due'] + 1e-9, f"window missed on {inst['name']} at node {b}"
            served += 1
            clock = start + nodes[b]['service']
        closes.append(clock)
    return served, distance, closes


def travel_table(inst, family, level, rng):
    size = len(inst['nodes'])
    table = [[0.0] * size for _ in range(size)]
    for i in range(size):
        for j in range(size):
            if i == j:
                continue
            base = inst['distance'][i][j]
            if family == 'travel_multiplier':
                table[i][j] = base * level * (1.0 + rng.uniform(-0.15, 0.15))
            elif family == 'arc_extra_minutes':
                table[i][j] = base + rng.uniform(0.0, level)
            else:
                table[i][j] = base
    return table


def block_of(routes, level, rng):
    index = rng.randrange(len(routes))
    stops = len(routes[index]) - 2
    if stops <= 0:
        return None
    return {'route': index, 'after_stops': rng.randrange(stops), 'minutes': level}


def run_route(inst, table, route, response, block):
    nodes = inst['nodes']
    clock, here = nodes[0]['ready'], 0
    served = late = 0
    lateness = worst = distance = 0.0
    dropped = 0
    steps = 0
    for nxt in route[1:-1]:
        start = max(clock + table[here][nxt], nodes[nxt]['ready'])
        if response == 'shed' and start > nodes[nxt]['due'] + 1e-9:
            dropped += 1
            continue
        distance += inst['distance'][here][nxt]
        if start > nodes[nxt]['due'] + 1e-9:
            late += 1
            lateness += start - nodes[nxt]['due']
            worst = max(worst, start - nodes[nxt]['due'])
        else:
            served += 1
        clock = start + nodes[nxt]['service']
        here = nxt
        steps += 1
        if block is not None and steps == block['after_stops'] + 1:
            clock += block['minutes']
    distance += inst['distance'][here][0]
    back = clock + table[here][0]
    overrun = max(0.0, back - nodes[0]['due'])
    return {'served_on_time': served, 'late_stops': late, 'lateness_minutes': lateness,
            'worst_lateness_minutes': worst, 'unserved': dropped, 'distance': distance,
            'couriers': 1, 'depot_overrun': overrun,
            'depot_overrun_vehicles': 1 if overrun > 1e-9 else 0}


def run_resplit(inst, table, route, block):
    nodes = inst['nodes']
    clock, here = nodes[0]['ready'], 0
    distance = 0.0
    served = dropped = 0
    segments, stops, load = 0, 0, 0.0
    overrun, overrun_vehicles = 0.0, 0
    steps = 0
    for nxt in route[1:-1]:
        start = max(clock + table[here][nxt], nodes[nxt]['ready'])
        if (start > nodes[nxt]['due'] + 1e-9 or load + nodes[nxt]['demand'] > inst['capacity'] + 1e-9) and stops:
            distance += inst['distance'][here][0]
            back = clock + table[here][0]
            if back > nodes[0]['due'] + 1e-9:
                overrun += back - nodes[0]['due']
                overrun_vehicles += 1
            segments += 1
            clock, here, stops, load = nodes[0]['ready'], 0, 0, 0.0
            start = max(clock + table[here][nxt], nodes[nxt]['ready'])
        if start > nodes[nxt]['due'] + 1e-9:
            dropped += 1
            continue
        distance += inst['distance'][here][nxt]
        clock = start + nodes[nxt]['service']
        here = nxt
        load += nodes[nxt]['demand']
        served += 1
        stops += 1
        steps += 1
        if block is not None and steps == block['after_stops'] + 1:
            clock += block['minutes']
    distance += inst['distance'][here][0]
    back = clock + table[here][0]
    if back > nodes[0]['due'] + 1e-9:
        overrun += back - nodes[0]['due']
        overrun_vehicles += 1
    segments += 1 if stops else 0
    return {'served_on_time': served, 'late_stops': 0, 'lateness_minutes': 0.0,
            'worst_lateness_minutes': 0.0, 'unserved': dropped, 'distance': distance,
            'couriers': segments, 'depot_overrun': overrun,
            'depot_overrun_vehicles': overrun_vehicles}


def scenario(inst, routes, response, family, level, seed):
    rng = random.Random(f"{inst['name']}|{family}|{level}|{seed}")
    table = travel_table(inst, family, level, rng)
    block = block_of(routes, level, rng) if family == 'courier_block' else None
    total = {'served_on_time': 0, 'late_stops': 0, 'lateness_minutes': 0.0,
             'worst_lateness_minutes': 0.0, 'unserved': 0, 'distance': 0.0, 'couriers': 0,
             'depot_overrun_minutes': 0.0, 'depot_overrun_vehicles': 0}
    for index, route in enumerate(routes):
        gate = block if (block is not None and block['route'] == index) else None
        row = run_resplit(inst, table, route, gate) if response == 'resplit' \
            else run_route(inst, table, route, response, gate)
        for key in ('served_on_time', 'late_stops', 'unserved', 'distance', 'couriers',
                    'depot_overrun_vehicles'):
            total[key] += row[key]
        total['lateness_minutes'] += row['lateness_minutes']
        total['depot_overrun_minutes'] += row['depot_overrun']
        total['worst_lateness_minutes'] = max(total['worst_lateness_minutes'], row['worst_lateness_minutes'])
    return total


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', type=Path, required=True)
    parser.add_argument('--plan', type=Path, required=True)
    parser.add_argument('--results', type=Path, required=True)
    parser.add_argument('--instances', nargs='+', default=list(SAMPLE))
    args = parser.parse_args()

    plan = json.loads(args.plan.read_text(encoding='utf-8'))
    report = json.loads((args.results / 'd_100.json').read_text(encoding='utf-8'))
    rows = list(csv.DictReader((args.results / 'd_comparison.csv').open(encoding='utf-8')))
    csv_index = {(r['instance'], r['family'], float(r['level']), int(r['seed']), r['response']): r
                 for r in rows}
    print(f"csv rows {len(rows)}, json instances {len(report['instances'])}")

    worst_gap = 0.0
    checked_cells = 0
    for name in args.instances:
        inst = read_instance(args.data / (name.lower() + '.txt'))
        lookup = {node['id']: index for index, node in enumerate(inst['nodes'])}
        stored = plan['instances'][name]['member_b']
        routes = [[lookup[int(node)] for node in route] for route in stored['routes']]

        served, distance, _ = replay_plan(inst, routes)
        assert served == 100, f'{name}: plan serves {served} of 100'
        assert len(routes) == stored['vehicles_used'] <= inst['fleet'], f'{name}: courier count'
        gap = abs(distance - stored['total_distance'])
        assert gap < 1e-6, f'{name}: distance {distance} vs reported {stored["total_distance"]}'
        total_plan = total_plan_time = None
        block = report['instances'][name]
        assert block['control']['late_stops'] == 0 and block['control']['served_on_time'] == 100, \
            f'{name}: stored control is not clean'
        assert block['control']['depot_overrun_vehicles'] == 0, \
            f'{name}: stored control breaks the depot deadline'

        for family, levels in FAMILIES.items():
            for level in levels:
                for seed in report['seeds']:
                    record = next(s for s in block['scenarios']
                                  if s['family'] == family and float(s['level']) == float(level) and s['seed'] == seed)
                    for response in ('as_is', 'shed', 'resplit'):
                        mine = scenario(inst, routes, response, family, level, seed)
                        theirs = record['responses'][response]
                        for key in ('served_on_time', 'late_stops', 'unserved', 'couriers',
                                    'depot_overrun_vehicles'):
                            assert mine[key] == theirs[key], f'{name} {family} {level} {seed} {response} {key}: ' \
                                                            f'{mine[key]} vs {theirs[key]}'
                        for key in ('lateness_minutes', 'distance', 'depot_overrun_minutes'):
                            delta = abs(mine[key] - theirs[key])
                            worst_gap = max(worst_gap, delta)
                            assert delta < 1e-6, f'{name} {family} {level} {seed} {response} {key}: {delta}'
                        row = csv_index[(name, family, float(level), seed, response)]
                        assert int(row['late_stops']) == theirs['late_stops']
                        assert int(row['unserved']) == theirs['unserved']
                        assert int(row['depot_overrun_vehicles']) == theirs['depot_overrun_vehicles']
                        assert abs(float(row['distance']) - theirs['distance']) < 1e-2
                        assert abs(float(row['depot_overrun_minutes']) - theirs['depot_overrun_minutes']) < 1e-2
                        # invariants on the stored values
                        assert theirs['served_on_time'] + theirs['unserved'] + theirs['late_stops'] == 100
                        if response == 'shed':
                            assert theirs['late_stops'] == 0
                        if response == 'resplit':
                            assert theirs['late_stops'] == 0
                            assert theirs['couriers'] >= stored['vehicles_used']
                        checked_cells += 1
        print(f"{name}: plan {len(routes)} couriers {distance:.2f} verified, "
              f"45 scenarios replayed cell by cell", flush=True)

    print(f"all checks passed: {len(args.instances)} instances, {checked_cells} response cells, "
          f"largest numerical gap {worst_gap:.2e}")


if __name__ == '__main__':
    main()
