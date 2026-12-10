"""Member B's static pickup planner and reproducible Solomon evaluation."""

import argparse
import json
import time
from pathlib import Path

from solomon_dispatch_baselines import cheapest_insertion, grade, load_instance, route_details


def distance(instance, route):
    matrix = instance['distance']
    return sum(matrix[a][b] for a, b in zip(route, route[1:]))


def savings_routes(instance):
    """Join oriented route ends in descending depot-distance savings order."""
    matrix = instance['distance']
    routes = {i: [0, i, 0] for i in range(1, len(matrix))
              if route_details(instance, [0, i, 0]) is not None}
    owner = {i: i for i in routes}
    edges = sorted((matrix[i][j] - matrix[i][0] - matrix[0][j], i, j)
                   for i in routes for j in routes if i != j)
    for _, i, j in edges:
        left, right = owner[i], owner[j]
        if left == right or routes[left][-2] != i or routes[right][1] != j:
            continue
        merged = routes[left][:-1] + routes[right][1:]
        if route_details(instance, merged) is not None:
            for node in routes[right][1:-1]:
                owner[node] = left
            routes[left] = merged
            del routes[right]
    return list(routes.values())


def insertions(instance, node, routes):
    matrix = instance['distance']
    for r, route in enumerate(routes):
        for pos, (a, b) in enumerate(zip(route, route[1:]), 1):
            delta = matrix[a][node] + matrix[node][b] - matrix[a][b]
            yield delta, r, pos


def close_route(instance, routes):
    """Try to place a whole route elsewhere. Commit only a complete move."""
    for r in sorted(range(len(routes)), key=lambda i: len(routes[i])):
        others = routes[:r] + routes[r+1:]
        for node in sorted(routes[r][1:-1], key=lambda i: instance['nodes'][i]['due']):
            for _, dest, pos in sorted(insertions(instance, node, others)):
                route = others[dest]
                candidate = route[:pos] + [node] + route[pos:]
                if route_details(instance, candidate) is not None:
                    others[dest] = candidate
                    break
            else:
                break
        else:
            return others
    return None


def shorten(instance, routes):
    """Take the best feasible single-customer relocation, including reordering."""
    matrix = instance['distance']
    best_delta = -1e-7
    best = None
    for src, route in enumerate(routes):
        if len(route) == 3:
            continue  # Single-customer routes are handled by close_route.
        for at, node in enumerate(route[1:-1], 1):
            a, b = route[at-1], route[at+1]
            saving = matrix[a][node] + matrix[node][b] - matrix[a][b]
            reduced = route[:at] + route[at+1:]
            candidates = routes.copy()
            candidates[src] = reduced
            for extra, dest, pos in insertions(instance, node, candidates):
                if extra - saving >= best_delta:
                    continue
                target = candidates[dest]
                moved = target[:pos] + [node] + target[pos:]
                if route_details(instance, moved) is not None:
                    best_delta = extra - saving
                    best = candidates.copy()
                    best[dest] = moved
    return best


def plan(instance):
    seeds = [cheapest_insertion(instance), savings_routes(instance)]
    solutions = []
    for routes in seeds:
        while True:
            improved = close_route(instance, routes)
            if improved is None:
                improved = shorten(instance, routes)
            if improved is None:
                break
            routes = improved
        if len(routes) <= instance['fleet']:
            solutions.append(routes)
    return min(solutions, key=lambda rs: (-sum(len(r)-2 for r in rs), len(rs),
                                          sum(distance(instance, r) for r in rs)))


def main():
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--customers', type=int, default=25, help='0 uses all customers')
    parser.add_argument('--instances', nargs='+', default=['c101', 'r101', 'rc101'],
                        help='Instance names, or all')
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    if args.customers < 0 or args.out.exists():
        parser.error('Specify a nonnegative customer count and a new output file.')
    files = (sorted((root / 'data').glob('*.txt')) if args.instances == ['all']
             else [root / 'data' / (name.lower() + '.txt') for name in args.instances])
    results = {}
    for path in files:
        instance = load_instance(path, args.customers)
        comparison = {}
        for name, solve in [('cheapest_insertion', cheapest_insertion), ('member_b', plan)]:
            start = time.perf_counter()
            routes = solve(instance)
            comparison[name] = grade(instance, routes, time.perf_counter() - start)
        results[instance['name']] = comparison
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({'customer_limit': args.customers, 'instances': results},
                                   separators=(',', ':')) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
