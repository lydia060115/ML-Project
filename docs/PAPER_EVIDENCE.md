# Paper-to-evidence map and integration corrections

The supplied manuscript PDF has 12 pages including the cover and the title **Robust Early Warning for Overdue Pickups and Simulated Courier Reassignment**. The owner has not confirmed that it is the final manuscript. Its main LaTeX source was not supplied with the repair inputs, so the PDF itself has not been overwritten or relabeled as a corrected final version.

The original audit snapshot was `1fa3f66`. During this repair the remote integration branch advanced to `61af5685da18a52b400f1792fe8d29cecddd588e`, a D print-label-only fix. The candidate adopts that update; the experiment artifacts did not change.

## Evidence map

All paths below are relative to the repository root. Historical predictions concern September 25–October 31, Mixed, K=10 unless specified. Warning counts are retrospective identification, not prevented delays.

| Manuscript object | Model/version and data | Evidence | This repair's verification |
|---|---|---|---|
| Table 1, shared data | A chronological snapshots; training / W2 / historical | `member_a/code/member_a/data_manifests/` | Input archive hashes/CRCs checked; counts compared with manuscript. No new LR fit. |
| Table 2, ETA MAE/RMSE | B0 / B2 / B4; five historical views | `member_b/B_robustness/top10/test/comparison.csv` | Stored figures checked against paper; full ETA errors not recomputed. |
| Table 3, EDF and LR | EDF; separate median-imputed LR refit | `member_a/baseline_robustness/work3/02_New_Baselines/mixed_comparison.csv`, `source_data/audit.json` | LR-v2 frozen model and individual alerts supplied externally. Fresh Mixed inference reproduces 2,600,831 probabilities (max error 0), all 185,841 ordered alerts and 7,547 hits. |
| Table 3, B rows | Frozen B0 / B2 / dual-regression B4 | `member_b/B_robustness/top10/test/comparison.csv`, `model_config.json` | B4 W2 Mixed inference replays 6,907 hits; saved historical B4 replays 7,758. |
| Table 3, C rows | Matched W2 refits: original / enhanced / order_weighted | `member_c/topk_optimization/delivery/01_protocol/frozen_models.json`, `04_historical/historical_test_K10.csv` | Mixed rows match 7,539 / 7,605 / 7,651 hits and 176,614 / 176,611 / 175,946 alerts. These are not the older C archive. |
| Figure 4, B4 vs EDF/LR | Fixed-model paired day bootstrap | Supplement `verify/daily_hits.csv`, `verify/check_intervals.py`, `paired_comparison.csv` | 5,000 draws recomputed: +2.656 pp [1.355,3.787] vs EDF; +2.583 pp [1.519,3.496] vs LR. LR-v2 saved alerts additionally reproduce the New/Lost sets, all 37 day aggregates and the same intervals. |
| Figure 4, B4 vs B0/B2 | Original B paired evidence | `member_b/B_robustness/top10/test/paired_hits.csv` | Point estimates/intervals read from original artifact, not resampled in this repair. B4 vs B0 interval includes zero. |
| Table 4, weighted C effect | Same Mixed view, equal total weight per order | `member_c/topk_optimization/delivery/04_historical/`, supplement `source_data/weighted_vs_enhanced.csv` | Stored results checked; +46 hits = +0.563 pp, archived interval [0.214,1.008]. Not freshly resampled here. |
| Static / Figure 5 delay results | B fixed plans; latest D `87a10bb` lineage | `member_dispatch/results/b_100.json`, `d_100.json`, `d_comparison.csv` | 56 instances, all 7,560 response cells recomputed, gap zero. Two-plan 10,080 CSV rows unchanged. |
| Dynamic reassignment result | C Phase 5, old D `7e0fd75` | `member_dispatch/member_c/phase5/results/heldout_v1/summary.csv`, paired tables and traces | 75 unit cases; four smoke fingerprints; 224 controls; 126 development scenarios; 842 archived trajectories and 1,008 paired rows verified. Design A: 366 / 216 / 207 late observations. |
| Workload ablation / Figure 6 | D order-weighted 7-input vs 6-input pair | `member_d/latest_c/D_test_metrics_ow.json`, `D_intervals_test_mixed_ow_k10.json` | Archived version/figures checked; no new full ablation training or bootstrap. |
| Hybrid diagnostic (if discussed) | alpha 0.9 B4 + 0.1 weighted C rank blend | `member_hybrid/model_config.json`, `alpha_selection.csv`, `evaluation_results.csv` | Saved historical score replays 7,768 hits. Cross-window selection does not support replacing B4. |

The LR and C rows are now traceable to the newly supplied experiment and matched-refit artifacts. LR-v2 also closes the missing-checkpoint and Mixed row-level replay gap. Full training, fresh inference on the other six score tables and external reviewer download permissions remain outside that verification.

## Changes for the manuscript owner

1. **PDF page 9, Table 3 caption:** replace “The three matched C rows are pending confirmation by Member C” with “The three C rows use the matched W2 refits.” The numeric/version match has been checked; authorship sign-off is still the owner's decision. A drop-in [corrected table](paper/tab_shared_alerts.tex) is provided; the supplied original table is preserved in the supplement.
2. **Section 6.1, PDF page 8:** do not describe the LR comparison as using “the same features” or attribute its gap solely to linearity/last-slot separability. LR omits appointment duration and workload; B/C use these. The aggregate ranking comparison also does not prove a specific cause of the difference. Suggested replacement is in [the TeX revision fragment](paper/review_replacements.tex).
3. **Section 6.1:** precision near 4% is observed for the evaluated policies. It is not proven necessary for every possible policy. Likewise, this experiment cannot quantify “most of the achievable gain” against unknown alternatives. Use the scoped wording in the revision fragment.
4. **Limitations / availability:** retain the separation of LaDe warning and Solomon simulation, the retrospective nature of the historical window and the absence of live intervention outcomes. State that LR-v2 frozen Mixed predictions and alerts have been replayed and the four interval calculations reconstructed from saved individual alerts. The v2 data remain external and require authorized reviewer access. Complete controlled RankETPA checkpoints were not supplied.

No claim of current SOTA superiority, an architecture-only comparison, causal delay prevention, or a fully reproduced end-to-end system is supported by these materials. Final source integration and PDF recompilation remain the manuscript owner's step until the actual source project is provided.
