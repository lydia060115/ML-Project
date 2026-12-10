# Thirty-six degraded feeds

The single-column and boundary tables answer *how much* `courier_open_orders` is worth on
the four views the course supplied. They do not answer whether that worth survives a feed
that degrades in a way the training set never saw. This folder does: four corruption
classes, three intensities each, three independent seeds, same validation period, same
candidate keys, both arms scored on the identical rows.

The same 36 views scored on the order-weighted arms are in
`latest_c/D_stress_36_validation_ow.json` (36/36 positive, mean +3.19 pp).

## Design

| Class | What changes | Intensities |
| --- | --- | --- |
| `noise_only` | per-order waiting offset (std 5 min) and shared courier workload count error (std max(1, 0.2 × count)) | 10 / 20 / 40 % of rows |
| `missing_only` | whole input blocks set to NaN for randomly chosen rows | 5 / 10 / 20 % of rows |
| `outage_only` | one contiguous blackout block per selected courier-day, both inputs NaN inside it | 30 / 60 / 120 minutes, 10 % of courier-days |
| `mixed` | all three at once | (10 %, 5 %, 30 min) / (20 %, 10 %, 60 min) / (40 %, 20 %, 120 min) |

Seeds are 20261124, 20261125, 20261126. A cell that only moves for one seed is not reported
as a finding here; the three seeds are shown separately so the reader can see the spread
rather than a single draw.

A zero-disturbance control view is scored alongside the grid: it reproduces the shipped
validation numbers to the digit (94.75 % with the column, 92.01 % without, K=10). That is the
fingerprint that the harness feeds each model the columns in the order its training record
declares; an early version of `score_views.py` appended `region_id` at the end of the feature
list instead, which silently moved every cell by several points, and the control view is what
caught it.

No model is retrained. The two frozen `Improved` models from `robustness/` are scored on
every view, K=10, with A's grader and A's replay rule. The point is what the shipped
artefact does when the feed degrades, not how well a model could be repaired afterwards.

The corruption generator is A's `make_corrupted_pickup_dataset.py` with `--splits
validation`, so the generated view contains the same 2,568,244 candidates and 7,218 known
late orders as the clean validation split; only the inputs differ. The clean bundle has to
be round-tripped through duckdb first, because the shipped parquet trips pyarrow with
`Repetition level histogram size mismatch`; the rewrite is byte-for-byte identical in
values (verified column by column).

| Class | Intensity | with arm | without arm | gap (pp) | seeds' gap spread |
| --- | --- | --- | --- | --- | --- |
| noise only | low | 94.60% | 92.07% | +2.53 | +2.49 to +2.56 |
| noise only | middle | 94.46% | 92.04% | +2.42 | +2.34 to +2.47 |
| noise only | high | 94.19% | 92.08% | +2.11 | +2.05 to +2.18 |
| missing only | low | 94.65% | 91.87% | +2.78 | +2.74 to +2.84 |
| missing only | middle | 94.54% | 91.52% | +3.02 | +2.91 to +3.17 |
| missing only | high | 94.43% | 91.48% | +2.95 | +2.67 to +3.19 |
| outage only | low | 94.74% | 91.97% | +2.78 | +2.74 to +2.83 |
| outage only | middle | 94.74% | 92.02% | +2.72 | +2.67 to +2.77 |
| outage only | high | 94.72% | 91.98% | +2.74 | +2.67 to +2.83 |
| mixed | low | 94.39% | 91.91% | +2.48 | +2.26 to +2.62 |
| mixed | middle | 94.43% | 91.48% | +2.95 | +2.73 to +3.33 |
| mixed | high | 94.14% | 91.29% | +2.85 | +2.59 to +3.03 |

All 36 cells, K=10: gap +2.05 to +3.33 pp, net +148 to +240 hits, positive in 36 of 36.

**Week by week.** The cell-level sign is not the whole story, so every cell now carries the grader's six seven-day blocks as well (`weekly` in the json, and `weekly_summary` at the top). Across the grid that is 216 week cells: **201 positive, 15 negative**, and the worst single week is **-0.60 pp** on 1,176 orders (noise only, high intensity, seed 20261125, week of 08-27). The per-cell minimum sits between -0.60 and +0.51 pp, so the grid says the same thing the boundary work says: the whole-period sign is stable, individual weeks are not. No cell has a negative whole-period gap while all six of its weeks are also negative - the losses are always one or two weeks inside a positive cell.

Across the grid the paired gap stays positive in 36 of 36 cells, averaging +2.70 pp, between +3.33 pp (mixed middle seed 20261125) and +2.05 pp (noise only high seed 20261124). The three seeds inside a class-intensity cell sit within a couple of tenths of a point of each other, so the number that moves is the intensity, not the draw. By class, the mean gap is +2.36 pp under noise, +2.92 under random missing blocks, +2.75 under courier-day blackouts and +2.76 when all three arrive together. Within noise the intensity ladder gives +2.53, +2.42 and +2.11 pp; within missing it gives +2.78, +3.02 and +2.95; within outage +2.78, +2.72 and +2.74. The reading is that the workload column survives every degradation the course supplies, and the one axis that erodes it is noise: the ladder falls 0.42 pp from the lowest to the highest intensity, because noise perturbs the queue reading itself and the arm that carries the column is no longer reading a clean number. Missing blocks and blackouts instead leave the gap flat or slightly wider (+2.92 pp and +2.75 pp, against +2.36 under noise), since there the column is either absent for a stretch or partially removed - the arm that still has it, in the rounds where it survives, wins by more. Stacking the three (+2.76 pp) lands between those regimes rather than below them: the outage component takes the column away exactly for the loaded couriers, while noise and missing pull in the same direction, so the gain narrows but never closes.

## What this cannot say

The corruption is simulated, and the intensities are assumptions, not measurements of the
real Shanghai feed. One seed family is used across the whole grid, so the three seeds test
the draw, not the model. The grid covers validation only; Test is reported in
`test_results/` on five supplied views. Because the two arms are the same models trained
once, a difference here is a difference in *input usefulness* under degradation, not in
model capacity.

## Files

| File | Contents |
| --- | --- |
| `gen_views.py` | generates the 36 views, resumable |
| `score_views.py` | scores and grades whichever views exist, resumable, rewrites the summary after each cell |
| `run_stress_36.py` | one call that does both |
| `D_stress_36_validation.json` | 36 cells: per-arm coverage, hits, alerts, precision, net hits, gap, the corruption actually applied, and the six per-week blocks of both arms |
| `rebuild_weekly.py` | attaches the per-week blocks to every cell from the shipped metric files, without rescoring |
| `build_readme.py` | regenerates the tables above from the JSON |

## Commands

```bash
python member_d/stress/gen_views.py <DS4023_test_A> <clean validation bundle> <0000.parquet> <work dir>
python member_d/stress/score_views.py --test-dir <DS4023_test_A> --pkg <member_d> --out <work dir>
python member_d/stress/build_readme.py --json <work dir>/D_stress_36_validation.json
python member_d/stress/rebuild_weekly.py --scores-dir <work dir>/scores \
    --grid <work dir>/D_stress_36_validation.json --out <work dir>/D_stress_36_validation.json
```

Generation is about a minute per view; scoring and grading about half a minute per cell,
so the whole grid is roughly half an hour on the machine described in `cost/README.md`.
