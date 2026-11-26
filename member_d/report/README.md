# Report and deck

Two PDFs, both generated from HTML with the same CSS that ships here, plus the plan they were
read against.

| File | What it is |
| --- | --- |
| `D_report.pdf` | the paper, four pages, two-column, IEEE-ish layout: abstract, protocol, design, six result sections, threats, conclusion, references |
| `D_report.html` | its source; print it to PDF with Edge, see below |
| `D_slides.pdf` | twelve slides, 16:9, for the presentation slot |
| `D_slides.html` | its source, same printing route |
| `D_experiment_plan.md` | the plan locked before scoring: question, fixed bins and primary comparison, work order, what would have falsified the conclusion |

Rebuild both PDFs:

```bash
msedge --headless=new --disable-gpu --no-sandbox --no-pdf-header-footer \
  --print-to-pdf=report/D_report.pdf file:///<abs path>/report/D_report.html
```

(Substitute `D_slides.html` for the deck. The HTML references the two figures at
`../figures/`; if you print from a copy elsewhere, point those `img` paths at the figures
folder first, or Edge will drop them.)

Every number in the paper and the deck comes from the json in the sibling folders — the
sixteen-cell gaps from `single_column/D_column_gaps.json`, the cross table from
`grouping/D_group_cross_test_mixed.json`, the stress grid from
`stress/D_stress_36_validation.json`, the intervals from `intervals/D_intervals_*.json`, the
cost from `cost/D_cost_measurement.json`. Nothing is typed by hand that cannot be read back.

The paper's claims are deliberately conditional; the sentence to check first is the one in
§IV-E: the K=10 difference clears zero on validation and does not on the historical Test
window, and the report says why rather than rounding it away.
