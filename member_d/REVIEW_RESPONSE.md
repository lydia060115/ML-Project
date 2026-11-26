# Review response: `BCD_Project_Review.md` -> what stands today

The external review audited branch `d` at `333275a`. Everything below is checked against the
branch as it stands now, and every row names the file and the numbers a reader can verify.
Status vocabulary: **closed** (the criticism no longer applies), **disclosed** (the limitation is
real and is now stated in the material instead of being papered over), **structural** (cannot be
changed without falsifying the experiment).

## 1. The two observations about D in section 5

| # | Review observation | Status | Where it stands |
|---|---|---|---|
| 1 | D says the design was fixed before scoring, but the repository shows no period isolated from the already-known Test conclusion | **disclosed** | `README.md`, caveat "The Test period is a historical replay, not a blind test": all three members publish on 2022-09-25 -> 11-01, that window was scored before this revision, and no later or earlier unseen period exists in the shipped data (clean bundle ends 2022-10-31, the raw file covers the same span). The same sentence appears in `report/D_report.html` ("No new blind period") and `report/D_slides.html`. The claims therefore rest on the parts nobody had scored before the freeze: the without-column arm, the 16-cell column isolation, the two-dimensional cross-table, the boundary checks, the 36 stress cells and the interval. |
| 2 | D's with-load Test numbers are item for item identical to C's (ten pairs of metrics objects) | **structural** | It cannot be otherwise: D ships C's model, C's rows, C's replay and C's grader. `PARITY.md` lists the ten quantities and shows the equality on purpose, `README.md` calls it the calibration check, and the value D adds is located in the without-column arm and in the analyses above. Making the two disagree would mean changing the experiment, not the documentation. |

## 2. The four follow-ups section 5 asked of D

| # | Requested | Status | Where it stands |
|---|---|---|---|
| 1 | A new blind scoring period | **not available** | No unseen window exists in the material the course shipped. Stated as a limitation, not as a result. A new period would need data that was never distributed. |
| 2 | Re-run the boundary-order variants | **closed** | `boundaries/run_boundary_checks.py`, `D_boundary_checks_{test_mixed,validation_both_corrupted}.json`: week blocks, the first-look cohort whose load was blanked (765 / 877 orders, still +2.22 / +3.88 pp), the boundary orders removed and both arms replayed (575 / 16 orders, +2.76 against +2.80 pp and +1.17 against +1.16), and two traced cases. |
| 3 | Separate region candidate volume from the courier's own load | **closed** | `grouping/run_group_cross.py`, `D_group_cross_*.{json,csv}`: 101+ x 16+ is +181 on Test and +228 on validation, while 101+ x 8-15 is -74 and -23. The two quantities now have different names in `README.md` (Naming), `test_results/D_test_report.md` (lines 6-11) and `METRICS.md`, and internal `*_workload` file names are mapped explicitly. |
| 4 | Assess the high-load group and robustness under realistic failures | **closed** | `grouping/` carries the load axis; `stress/` repeats four corruption classes at three intensities under three seeds, 36 of 36 cells positive, mean +2.70 pp, with the blackout class (30 / 60 / 120 minutes) at +2.75 pp and the mixed stack at +2.76 pp. `single_column/` adds the column-level split. |

## 3. The four protocol errors in section 6.5

All four are closed. Line numbers refer to the files in this folder.

| # | Error as reported | Fix | Evidence |
|---|---|---|---|
| 1 | `robustness/README.md` said "2% noise" while the manifest carries `noise_rate = 0.2` | The density is 20 % of rows per input, and the file now also reports the rows actually set to missing (10.5 % / 10.3 %) and the rows visibly noisy (17.7 % `waiting`, 13.9 % `courier_open_orders`), all read from `corruption_manifest.json` | `robustness/README.md`, row "Corruption" |
| 2 | The without-load arm still reads the corrupted `waiting` column, so "no telemetry column is affected" did not hold | The arm is labelled **not a clean control**: it drops only `courier_open_orders`, so its 0.12 pp loss is the `waiting` channel alone, and the four-cell grid can only speak about the pair | `robustness/README.md` ("Without the feature"), `README.md` caveat "The `without` arm is not a clean control" |
| 3 | `test_results/D_test_report.md` printed 0.9304 as "0.93 %" | Proportions are printed as **93.04 % / 90.99 %**, drift stays in pp | `test_results/D_test_report.md`, section 2 |
| 4 | The bucket axis called "workload" was the region candidate volume, not the courier's own load | The axis is **region candidate volume** everywhere; the column is always `courier_open_orders`; the page labels the models "with / without courier_open_orders" | `README.md` (Naming), `test_results/D_test_report.md` (Naming), `METRICS.md` |

## 4. What is still open, stated plainly

1. **No new blind period.** Disclosed, not solvable: the data ends where it ends.
2. **The with-load Test cells equal C's.** Structural. What D adds is the without arm and the
   analyses listed in section 1.
3. **The candidate pool is a fixed input, not an unfinished check.** D's column study is an ablation
   on C's pipeline, so the pool geometry (the half-hour snapshot grid and the region radius) is
   inherited and held fixed. No member rebuilt it: B ships training-edge weighting inside the pool
   plus a hyper-parameter grid, and C's `C_boundary_sensitivity.json` drops 566 orders accepted before
   validation start from the common pool (20,766 candidate rows) rather than changing the grid or the
   radius. What `boundaries/` does cover is the orders sitting on the edge of that fixed pool, and
   every effect reported here is therefore conditional on the shipped candidate pool - a scope
   definition, not a missing run.
4. **The column singles do not add up to the joint effect.** Joint +184 hits against singles -12
   and -50 means the four views interact; `single_column/README.md` reports this as a limit of the
   design rather than hiding it.
5. **Six weekly blocks are a coarse interval.** On Test the K=10 step cannot be separated from
   week noise ([+1.87, +5.93] at K=5, [-0.39, +2.61] at K=10). That is a finding about the evidence,
   not a defect that more arithmetic repairs.

## 5. The task-book items that were still short, closed on 2026-11-26

Four items in the task book were only partly answered by the first version of this folder.
They are closed now, and each row names the file that carries the result:

| Item the task book asks for | What it used to be | What it is now |
|---|---|---|
| Hits in the outage round, and the hits recovered after it | The folder reported the outage-only view as a whole (93.00% / 90.95%) and a first-look cohort, but never split hits into "during the block" and "after the block" | `boundaries/run_outage_rounds.py` reads the shipped `*_corruption_flags.parquet` and `*_outage_windows.parquet`, so each alert is marked by the flag file itself. On validation: 1,847 alerts / 50 hits (2.71%) inside blocks against 1,605 / 64 (3.99%); on the 274 exposed orders, 265 against 270 (-1.82 pp), split -14 during / +9 after. Test mixed: 2,674 / 54 (2.02%) against 1,804 / 52 (2.88%); 209 exposed orders, 206 against 208 (-0.96 pp), +2 during / -4 after |
| Per-level **and per-week** stress results | `D_stress_36_validation.json` held 36 cell totals only | every cell now carries the grader's six blocks (`rebuild_weekly.py`, no rescoring): 216 week cells, 201 positive, 15 negative, worst -0.60 pp on 1,176 orders |
| New hits minus lost hits equals the total hit difference | The four-way split existed in `grouping/` but the interval folder did not assert it | `intervals/run_interval_bootstrap.py` now asserts the identity and stores the split: Test 441 - 346 = 95 at K=10, 45 - 34 = 11 at K=20; validation 389 - 187 = 202 and 60 - 32 = 28 |
| The single-column figure, with a blackout case attached | `fig2_column_panel.png` carried the outage-only bars but the cases lived only in the README | the figure now prints the during-block alert/hit comparison and both cases (10,496 rescued +204 places; 15,752 crowded out -46 places) under the right panel |

The report and the deck were re-printed with the blackout finding: `report/D_report.pdf`
(section IV-C, fourth check) and `report/D_slides.pdf` (slide 7). The one item the task book
does not let anyone close is a new blind period, because no unseen data exists; the candidate
pool geometry is a fixed input of the shared pipeline and was not rebuilt by any member
(section 4, item 3).

## 6. How to verify this page

- `git log --oneline d` - the review's `333275a` is followed by `6ac81f8` (protocol), `79fe288`,
  `b997468`, `97439dd`, `2b36d66`, `f9d890c`, `5145291`, `d6cae63` and the 2026-11-26 commits.
- `python member_d/boundaries/run_boundary_checks.py`, `python member_d/boundaries/run_outage_rounds.py`,
  `python member_d/grouping/run_group_cross.py`, `python member_d/single_column/run_single_column.py`,
  `python member_d/intervals/run_interval_bootstrap.py`
  regenerate the tables quoted above; each folder's `README.md` carries the exact command.
- `stress/` is the slow one: `python member_d/stress/score_views.py` resumes from the metrics already
  on disk instead of rescoring 36 cells; `python member_d/stress/rebuild_weekly.py` adds the weekly
  blocks without touching the scores.
