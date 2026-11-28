"""Compare deterministic construction heuristics and OR-Tools on Solomon VRPTW."""

import argparse
import json
import math
from pathlib import Path
import time


def load_instance(path, customer_limit):
    lines = path.read_text(encoding='utf-8-sig').splitlines()
    vehicle_heading = next(i for i, line in enumerate(lines) if 'VEHICLE' in line.upper())
    fleet, capacity = next(tuple(map(int, line.split())) for line in lines[vehicle_heading + 1:]
                           if len(line.split()) == 2 and all(s.isdigit() for s in line.split()))
    heading = next(i for i, line in enumerate(lines) if 'CUSTOMER' in line.upper())
    nodes = []
    for line in lines[heading + 1:]:
        tokens = line.split()
        if len(tokens) == 7:
            try:
                values = list(map(float, tokens))
            except ValueError:
                continue
            nodes.append(dict(zip(['id', 'x', 'y', 'demand', 'ready', 'due', 'service'], values)))
    if customer_limit:
        nodes = nodes[:customer_limit + 1]
    if not nodes or nodes[0]['id'] != 0:
        raise ValueError('Expected node zero as the depot.')
    return {'name': path.stem.upper(), 'fleet': fleet, 'capacity': capacity, 'nodes': nodes,
            'distance': [[math.hypot(a['x'] - b['x'], a['y'] - b['y']) for b in nodes] for a in nodes]}


def route_details(instance, route):
    nodes, distance = instance['nodes'], instance['distance']
    clock = nodes[0]['ready']
    load = 0
    visits = []
    for before, after in zip(route, route[1:]):
        clock += nodes[before]['service'] + distance[before][after]
        clock = max(clock, nodes[after]['ready'])
        load += nodes[after]['demand']
        if clock > nodes[after]['due'] + 1e-7 or load > instance['capacity']:
            return None
        visits.append({'node_id': int(nodes[after]['id']), 'service_start': clock,
                       'time_window_end': nodes[after]['due']})
    return {'distance': sum(distance[a][b] for a, b in zip(route, route[1:])),
            'load': load, 'finish_time': clock, 'visits': visits}


def nearest_feasible(instance):
    remaining = set(range(1, len(instance['nodes'])))
    routes = []
    for _ in range(instance['fleet']):
        route = [0, 0]
        while remaining:
            options = [node for node in remaining if route_details(instance, route[:-1] + [node, 0]) is not None]
            if not options:
                break
            chosen = min(options, key=lambda node: (instance['distance'][route[-2]][node], node))
            route.insert(-1, chosen)
            remaining.remove(chosen)
        if len(route) > 2:
            routes.append(route)
        if not remaining:
            break
    return routes


def cheapest_insertion(instance):
    remaining = set(range(1, len(instance['nodes'])))
    routes = []
    distance = instance['distance']
    while remaining:
        best = None
        for r, route in enumerate(routes):
            for node in sorted(remaining):
                for at in range(1, len(route)):
                    proposed = route[:at] + [node] + route[at:]
                    if route_details(instance, proposed) is None:
                        continue
                    extra = distance[route[at-1]][node] + distance[node][route[at]] - distance[route[at-1]][route[at]]
                    option = (extra, node, r, at)
                    if best is None or option < best:
                        best = option
        if best is not None:
            _, node, r, at = best
            routes[r].insert(at, node)
            remaining.remove(node)
            continue
        if len(routes) == instance['fleet']:
            break
        feasible = [node for node in remaining if route_details(instance, [0, node, 0]) is not None]
        if not feasible:
            break
        node = min(feasible, key=lambda n: (distance[0][n], n))
        routes.append([0, node, 0])
        remaining.remove(node)
    return routes


def ortools_routes(instance, seconds):
    from ortools.constraint_solver import pywrapcp, routing_enums_pb2

    size, fleet = len(instance['nodes']), instance['fleet']
    scale = 1_000_000
    distance = [[math.ceil(d * scale) for d in row] for row in instance['distance']]
    nodes = instance['nodes']
    manager = pywrapcp.RoutingIndexManager(size, fleet, 0)
    model = pywrapcp.RoutingModel(manager)

    def travel_cost(i, j):
        return distance[manager.IndexToNode(i)][manager.IndexToNode(j)]

    def travel_time(i, j):
        a, b = manager.IndexToNode(i), manager.IndexToNode(j)
        return int(nodes[a]['service'] * scale) + distance[a][b]

    cost_index = model.RegisterTransitCallback(travel_cost)
    time_index = model.RegisterTransitCallback(travel_time)
    model.SetArcCostEvaluatorOfAllVehicles(cost_index)
    # Dominate total arc cost to prioritize fewer used vehicles.
    model.SetFixedCostOfAllVehicles((size + fleet) * max(map(max, distance)) + 1)
    horizon = math.ceil(nodes[0]['due'] * scale)
    model.AddDimension(time_index, horizon, horizon, False, 'Time')
    times = model.GetDimensionOrDie('Time')
    for node in range(1, size):
        times.CumulVar(manager.NodeToIndex(node)).SetRange(
            math.ceil(nodes[node]['ready'] * scale), math.floor(nodes[node]['due'] * scale),
        )
    for vehicle in range(fleet):
        for index in [model.Start(vehicle), model.End(vehicle)]:
            times.CumulVar(index).SetRange(math.ceil(nodes[0]['ready'] * scale), horizon)
    demand = model.RegisterUnaryTransitCallback(lambda i: int(nodes[manager.IndexToNode(i)]['demand']))
    model.AddDimensionWithVehicleCapacity(demand, 0, [int(instance['capacity'])] * fleet, True, 'Capacity')
    params = pywrapcp.DefaultRoutingSearchParameters()
    params.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PARALLEL_CHEAPEST_INSERTION
    params.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    params.time_limit.seconds = seconds
    solution = model.SolveWithParameters(params)
    if solution is None:
        return [], int(model.status())
    routes = []
    for vehicle in range(fleet):
        index = model.Start(vehicle)
        route = [0]
        while not model.IsEnd(index):
            index = solution.Value(model.NextVar(index))
            route.append(manager.IndexToNode(index))
        if len(route) > 2:
            routes.append(route)
    return routes, int(model.status())


def grade(instance, routes, elapsed):
    if len(routes) > instance['fleet']:
        raise ValueError('The solution uses more vehicles than are available.')
    for route in routes:
        if len(route) < 3 or route[0] != 0 or route[-1] != 0:
            raise ValueError('Every used route must start and end at the depot.')
        if any(node < 1 or node >= len(instance['nodes']) for node in route[1:-1]):
            raise ValueError('A route contains an invalid customer index.')
    visited = [node for route in routes for node in route[1:-1]]
    if len(visited) != len(set(visited)):
        raise ValueError('A customer is assigned more than once.')
    details = [route_details(instance, route) for route in routes]
    if any(item is None for item in details):
        raise ValueError('Independent floating-point checker found an infeasible route.')
    missing = sorted(set(range(1, len(instance['nodes']))) - set(visited))
    return {'served_customers': len(visited), 'unserved_customers': len(missing),
            'complete_feasible_solution': not missing,
            'vehicles_used': len(routes), 'total_distance': sum(d['distance'] for d in details),
            'runtime_seconds': elapsed,
            'routes': [[int(instance['nodes'][node]['id']) for node in route] for route in routes],
            'route_details': details,
            'unserved_node_ids': [int(instance['nodes'][node]['id']) for node in missing]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--instances', nargs='+', default=['c101', 'r101', 'rc101'])
    parser.add_argument('--customers', type=int, default=25, help='Zero selects all customers.')
    parser.add_argument('--seconds', type=int, default=10)
    args = parser.parse_args()
    if args.customers < 0 or args.seconds < 1:
        parser.error('customers must be non-negative; seconds must be positive')
    if args.out.exists():
        parser.error('Choose a new result path.')
    results = {'setting': 'Static Solomon VRPTW, all requests known initially; no reassignment events.',
               'customer_limit': args.customers, 'ortools_time_limit_seconds': args.seconds,
               'objective': 'Serve every customer feasibly, then fewer vehicles, then shorter distance.',
               'distance_rule': 'Euclidean distance equals travel time; original service times and time windows.',
               'ortools_integer_scale': 1_000_000, 'instances': {}}
    for name in args.instances:
        instance = load_instance(args.data / (name.lower() + '.txt'), args.customers)
        comparison = {}
        for label, method in [('nearest_feasible', nearest_feasible), ('cheapest_insertion', cheapest_insertion)]:
            started = time.perf_counter()
            routes = method(instance)
            comparison[label] = grade(instance, routes, time.perf_counter() - started)
        started = time.perf_counter()
        routes, status = ortools_routes(instance, args.seconds)
        comparison['ortools'] = grade(instance, routes, time.perf_counter() - started)
        comparison['ortools']['solver_status_code'] = status
        results['instances'][name.upper()] = comparison
        print(name, {label: {key: value for key, value in row.items() if key in [
            'served_customers', 'vehicles_used', 'total_distance', 'complete_feasible_solution']}
            for label, row in comparison.items()}, flush=True)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(results, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
