from pathlib import Path
import csv
import numpy as np

here = Path(__file__).resolve().parent
with (here / 'daily_hits.csv').open(encoding='utf-8') as f:
    days = list(csv.DictReader(f))
def column(key):
    return np.array([int(row[key]) for row in days])

totals = column('known_late')
assert len(days) == 37 and totals.sum() == 8170
starts = np.random.default_rng(42).integers(0, 37, size=(5000, 6))
idx = ((starts[:, :, None] + np.arange(7)) % 37).reshape(5000, -1)[:, :37]
with (here.parent / 'work3/02_New_Baselines/paired_comparison.csv').open(encoding='utf-8-sig') as f:
    rows = list(csv.DictReader(f))
assert len(rows) == 4
for row in rows:
    diff = column(row['model']) - column(row['comparator'])
    values = 100 * diff[idx].sum(axis=1) / totals[idx].sum(axis=1)
    lo, hi = np.quantile(values, [.025, .975])
    assert diff.sum() == int(row['net_hits'])
    np.testing.assert_allclose([100 * diff.sum() / totals.sum(), lo, hi],
        [float(row[k]) for k in ('gain_pp', 'lower95_pp', 'upper95_pp')], atol=1e-10, rtol=0)
    print(row['model'], 'vs', row['comparator'], int(diff.sum()), round(lo, 4), round(hi, 4))
