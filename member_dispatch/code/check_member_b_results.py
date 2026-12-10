"""Replay saved route IDs with A's checker and export one row per result."""

import argparse
import csv
import json
from pathlib import Path

from solomon_dispatch_baselines import grade, load_instance


def main():
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--results', type=Path, default=root / 'results')
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    rows = []
    pilot_insertions = {}
    for filename, count in [('pilot_25.json', 25), ('b_25.json', 25), ('b_100.json', 100)]:
        report = json.loads((args.results / filename).read_text(encoding='utf-8'))
        expected = ({p.stem.upper() for p in (root / 'data').glob('*.txt')} if count == 100
                    else {'C101', 'R101', 'RC101'})
        if set(report['instances']) != expected or report['customer_limit'] != (0 if count == 100 else 25):
            raise ValueError(f'Unexpected benchmark selection in {filename}')
        for name, methods in report['instances'].items():
            instance = load_instance(root / 'data' / (name.lower() + '.txt'), count)
            lookup = {int(n['id']): i for i, n in enumerate(instance['nodes'])}
            required = ({'cheapest_insertion', 'nearest_feasible', 'ortools'} if filename == 'pilot_25.json'
                        else {'cheapest_insertion', 'member_b'})
            if set(methods) != required:
                raise ValueError(f'Missing or unexpected methods in {filename}/{name}')
            for method, result in methods.items():
                routes = [[lookup[i] for i in route] for route in result['routes']]
                checked = grade(instance, routes, result['runtime_seconds'])
                if (checked['served_customers'] != count or
                        any(result[k] != v for k, v in checked.items())):
                    raise ValueError(f'Replay failed for {filename}/{name}/{method}')
                if count == 25 and method == 'cheapest_insertion':
                    if name in pilot_insertions:
                        if routes != pilot_insertions[name]:
                            raise ValueError(f'Insertion baseline differs from A on {name}')
                        continue
                    pilot_insertions[name] = routes
                rows.append(dict(customers=count, instance=name, method=method, **{
                    k: checked[k] for k in ('served_customers', 'vehicles_used', 'total_distance',
                                            'runtime_seconds')}))
    with args.out.open('x', encoding='utf-8', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


if __name__ == '__main__':
    main()
