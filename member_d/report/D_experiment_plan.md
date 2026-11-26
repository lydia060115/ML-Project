# Experiment plan (locked before scoring)

This is the plan the results were read against. It was written down before the sixteen-cell
tables were scored, and the bins and the primary comparison were fixed here rather than chosen
afterwards.

## The question

Does the courier's own count of open orders earn its place in a seven-feature delay model, and
under what conditions does it stop earning it? Three sub-questions: which of the two
telemetry columns carries the loss that corruption causes; where in the population (region
competition × courier load) the gain sits; and how much of it survives a feed that degrades in
ways the training set never saw.

## Locked decisions

| Item | Decision | Why |
| --- | --- | --- |
| Primary comparison | Test mixed, K=10, Improved with minus Improved without, paired by order | the task book's primary comparison; everything else explains it |
| Secondary quotas | K=5 and K=20, same views | the effect is quota-dependent; hiding that would be a choice, not a result |
| Attribution | first eligible snapshot per order; `alert_round` reported as a second rule | first-eligible is the grader's weekly attribution, so weeks reconcile |
| Bins | region volume 1–20 / 21–50 / 51–100 / 101+, load 1 / 2–3 / 4–7 / 8–15 / 16+ / missing | fixed before scoring; five points for load because 16+ is the interesting edge |
| Windows | 2022-07-16→08-19 and 08-20→09-24 | B's split, so numbers can be read side by side |
| Models | frozen for every scoring run; retraining only in the robustness pair | the question is what the shipped artefact does, not what a better model could do |
| Stress grid | 4 classes × 3 intensities × 3 seeds, shared validation window | paired sensitivity on the same orders |
| Intervals | seven-day blocks, 5,000 draws, grader's own week groups | order-level resampling would pretend 8,170 orders are independent |

## Order of work, and what each step had to return

1. **Fix the protocol first.** 20% disturbance per the manifest, percentages not fractions,
   `courier_open_orders` separated from region candidate volume, and the without-load arm no
   longer described as untouched by corrupted waiting. Reproduce +184 and the mixed-Test
   7,549→7,602 / 7,454→7,427 before anything new is scored.
2. **Separate the two columns.** Sixteen cells per window on four views; the without-load
   model is the control and must return identical scores where the column is the only thing
   that changed (max |difference| 0.0).
3. **Locate the gain.** Cross table with denominators in every cell, cell totals asserted
   against the whole view, both attribution rules reported.
4. **Test the edges.** Weeks, the hardest first-look cohort, boundary orders dropped and
   replayed, outage rounds, two traced orders (one rescued, one crowded out).
5. **Break the feed on purpose.** 36 views, frozen models, control view as the fingerprint.
6. **Put an interval on it.** Week-block bootstrap at K=5/10/20 on both windows.
7. **Cost it.** 100,000 rows, warm, median of five, same machine, real commands in the README.

## What would have falsified the conclusion

- A negative gap in any of the four single-column views on either window.
- The without-load model's scores changing when only the workload column is corrupted.
- Cell totals that do not add back to the whole-view net difference.
- Any of the 36 stress cells turning negative, or the control view failing to reproduce
  94.75 / 92.01.
- An interval at the primary quota that excludes zero on validation while the point estimate
  is negative, or a week set where the sign flips more often than it holds.

Three of those were checked and held; one did not (the Test K=10 interval contains zero), and
the report says so rather than quoting the point estimate alone.

## Deliverables and where they live

`single_column/`, `grouping/`, `boundaries/`, `stress/`, `intervals/`, `cost/`, `results/`,
`figures/`, plus the two archives — the window-1 score tables on release `v1.1` and the
robustness/Test tables on `v1.0`. The report is `D_report.pdf`, the deck is `D_slides.pdf`,
both generated from the shipped json by the scripts named in each folder's README.
