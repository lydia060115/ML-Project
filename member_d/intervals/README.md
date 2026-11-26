# How strong is the paired difference

The task book asks the paired coverage difference to carry a 95 % interval, built by
resampling continuous seven-day blocks 5,000 times, with orders attributed to their first
eligible week. This folder is that table.

## Method

Each run loads one view, rebuilds the scoring context with A's `score_context`, attaches both
arms' frozen scores, and replays A's `select_alerts` at the requested quota. Nothing is
re-implemented: if the replay disagreed with the shipped grader the hit counts below would not
match the ones in `test_results/`, and they do.

The denominator is known-outcome late orders, the same one the grader uses. Each of them is
marked hit-by-with, hit-by-without, or both, and assigned to the week of its first eligible
snapshot. Weeks are the grader's own: seven-day steps from the start of the split window,
last group clipped (2022-08-20 → 09-24 is six groups; 2022-09-25 → 10-31 is six). The weekly
gaps this produces reconcile to the grader's `weekly` block figure by figure, so the blocks
are the published weeks, not a private regrouping.

Resampling draws whole weeks with replacement, keeps the number of blocks fixed, recomputes
(hits_with − hits_without) / late orders on the draw, and reports the 2.5 / 97.5 percentiles
over 5,000 draws (seed 20261126). A block is one week, so orders sharing a courier or a region
travel together and the interval is not the naive order-level one that would treat 8,170
orders as independent.

## Results

| View | K | denominator | hits with / without | gap | 95 % CI | worst week |
| --- | --- | --- | --- | --- | --- | --- |
| Test mixed | 5 | 8,170 | 6,219 / 5,890 | **+4.03 pp** | [+1.87, +5.93] | 2022-10-23 +0.46 |
| Test mixed | 10 | 8,170 | 7,549 / 7,454 | +1.16 pp | [−0.39, +2.61] | 2022-10-23 −1.65 (n=1,092) |
| Test mixed | 20 | 8,170 | 8,121 / 8,110 | +0.13 pp | [−0.08, +0.30] | 2022-10-02 −0.23 |
| Validation, both corrupted | 5 | 7,218 | 5,614 / 5,285 | **+4.56 pp** | [+0.73, +7.70] | 2022-08-20 +0.00 |
| Validation, both corrupted | 10 | 7,218 | 6,813 / 6,611 | **+2.80 pp** | [+0.52, +5.47] | 2022-08-27 −0.17 (n=1,176) |
| Validation, both corrupted | 20 | 7,218 | 7,174 / 7,146 | +0.39 pp | [−0.32, +1.19] | 2022-09-03 −0.59 (n=1,527) |

Three readings, and they do not all say the same thing.

At K=5 the interval clears zero on both windows: whatever else is uncertain, a tight budget is
where the column earns its place, +4.03 pp on 329 extra hits on Test and +4.56 pp on validation.

At K=10 the Test interval is [−0.39, +2.61] — it contains zero. Six weekly blocks is a small
sample and the 10-23 week alone loses 1.65 pp on 1,092 orders, so on *this* window the +1.16 pp
cannot be separated from noise by a week-block resample. The validation window, same K, is
where the interval clears zero (+2.80 pp, [+0.52, +5.47]), which is the honest split: the
mechanism replicates on validation at the primary quota, and the historical Test window is
consistent with it but too short to prove it.

At K=20 the gain is inside ±0.3 pp and the interval hugs zero on both sides: at that quota the
region slots are not binding and the column has almost nothing left to decide. That is the
saturation the earlier tables already showed, now with an interval around it.

None of this replaces the 36-view grid or the single-column attribution; it puts an error bar
on the headline number the review asked to see defended. The intervals are wide because the
window is short (six blocks), not because the effect is fragile — the same calculation on a
longer window would tighten them.

## The identity the task book asks for

Every run keeps the two arms' per-order hit states and checks the identity the task book
names: new hits minus lost hits equals the total hit difference. It is asserted in the script,
not just reported, so a broken replay fails the run instead of producing a plausible table.

| View | K | both hit | with only (new) | without only (lost) | neither | new - lost | net |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Test `mixed` | 5 | 5,148 | 1,071 | 742 | 1,209 | 329 | +329 |
| Test `mixed` | 10 | 7,108 | 441 | 346 | 275 | 95 | +95 |
| Test `mixed` | 20 | 8,076 | 45 | 34 | 15 | 11 | +11 |
| validation both-corrupted | 5 | 4,669 | 945 | 616 | 988 | 329 | +329 |
| validation both-corrupted | 10 | 6,424 | 389 | 187 | 218 | 202 | +202 |
| validation both-corrupted | 20 | 7,114 | 60 | 32 | 12 | 28 | +28 |

The same split appears in `grouping/` for the cross-table (7,108 / 441 / 346 / 275 on Test
`mixed`), which is why the two tables agree cell for cell: both are A's replay, read twice.

## What this cannot say

The blocks are weeks of a historical replay, so the interval describes sampling variability
inside one window, not variation across a future deployment. Confidence intervals on a
resampled history are not a blind test. And a week-block bootstrap with six blocks is coarse:
the resample can only reweight the six weeks it has, so the interval is conservative about
within-week structure and silent about anything longer than a week.

## Files

| File | Contents |
| --- | --- |
| `run_interval_bootstrap.py` | the whole procedure, one call per view and quota |
| `D_intervals_test_mixed_k{5,10,20}.json` | gap, CI, per-week table, input SHA-256 |
| `D_intervals_validation_both_corrupted_k{5,10,20}.json` | the same on the validation window |

## Command

```bash
python member_d/intervals/run_interval_bootstrap.py \
  --view-dir <DS4023_test_A>/mixed \
  --with-scores member_d/test_results/D_with_test_mixed_scores.parquet \
  --without-scores member_d/test_results/D_without_test_mixed_scores.parquet \
  --test-dir <DS4023_test_A> --out <work dir> --label test_mixed --split test --k 10
```

`--reps` defaults to 5,000, `--seed` to 20261126. Each run is about a minute, most of it
reading the score table.
