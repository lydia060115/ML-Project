# Two figures

Both are drawn from the shipped JSON; no number is typed in by hand.

`fig1_group_panel.png` — the paired coverage gap of the with-load arm over region
competition (x) and the courier's own open orders (y), Test mixed, K=10, first-eligible
attribution. Every cell prints the gap and its denominator, so a cell with n=48 cannot be
read like a cell with n=2,550. The pattern the table in `grouping/README.md` describes is
visible at a glance: the gain is concentrated in heavy regions with a loaded courier
(101+ × 16+, +7.10 pp on 2,550 orders), while light and mid loads inside a heavy region
lose (−8.28 pp on 894 orders at 101+ × 8-15), and the small-n corner on the left is
flat at zero.

`fig2_column_panel.png` — left: the four single-column views on validation, four bars per
view (Original and Improved, each with and without the workload column), with the
Improved paired gap printed above; right: the Test outage-only view, the blackout case,
where the with-load arm still leads 93.00 % against 90.95 %.

Regenerate with:

```bash
python member_d/figures/make_figures.py
```

The script reads `grouping/D_group_cross_test_mixed.json`, `single_column/D_column_cells.json`
and the two `test_results/D_*_test_outage_only_metrics.json` files. It needs matplotlib,
which is the only dependency in the package beyond the ones listed in `cost/README.md`.
