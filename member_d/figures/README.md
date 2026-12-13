# Two figures

Both are drawn from the shipped JSON; no number is typed in by hand.

`fig1_group_panel.png` — the paired coverage gap of the with-load arm over region
competition (x) and the courier's own open orders (y), Test mixed, K=10, first-eligible
attribution, on the order-weighted arms. Every cell prints the gap and its denominator, so a
cell with n=163 cannot be read like a cell with n=2,550. The pattern is visible at a glance:
the gain is concentrated in heavy regions with a loaded courier (101+ × 16+, **+9.14 pp** on
2,550 orders, 101+ × 2-3 +8.59 pp on 163), while light and mid loads inside a heavy region
lose (**−7.78 pp** on 270 orders at 101+ × 4-7, −6.26 pp on 894 at 101+ × 8-15), and the
small-n corner on the left is flat at zero.

`fig2_column_panel.png` — left: the four single-column views on validation, two bars per view
(with and without the workload column) at K=10, with the paired gap printed above (+3.37 /
+3.48 / +3.05 / +2.91 pp); right: the Test outage-only view, the blackout case, where the
with-load arm still leads **94.04 % against 91.32 %**, plus the two traced orders.

Regenerate with:

```bash
python member_d/figures/make_figures.py
```

The script reads `latest_c/D_group_cross_test_mixed_ow.json`,
`latest_c/D_order_weighted_single_column.json`, `latest_c/D_order_weighted_sync.json` and
`latest_c/D_outage_rounds_test_mixed_ow.json`, so the pictures quote the same model as the
tables. It needs matplotlib, which is the only dependency in the package beyond the ones
listed in `cost/README.md`.
