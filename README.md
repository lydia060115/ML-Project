# Robust Early Warning for Overdue Pickups and Simulated Courier Reassignment

DS4023 Machine Learning group project · Review candidate, 2026-12-13

Which pickup orders should receive attention when a region can issue only ten alerts every half hour? We compare deadline rules, estimated time of arrival (ETA), late-pickup probabilities and combinations of their ranks on historical Shanghai pickups. A separate simulation study asks how routing and reassignment policies perform when a simulated courier is delayed.

The two studies use **different data and outcomes**. LaDe-P records whether an alerted order was eventually late. Solomon simulations let us change a route and measure the resulting service times. The repository does not run a live intervention or feed LaDe predictions into the Solomon simulator.

**Reproduction additions (2026-12-12).** See [input access](DATA_ACCESS.md), [pinned dispatch entry](docs/DISPATCH_REPRODUCTION.md), [LR evidence](member_a/baseline_robustness/README.md), [paper-to-evidence map](docs/PAPER_EVIDENCE.md) and [verification record](docs/VERIFICATION.md).

**For reviewers** — Start with the [matched historical results](member_hybrid/evaluation_results.csv), [ETA comparison](member_b/B_robustness/top10/README.md), [classification study](member_c/topk_optimization/delivery/FINAL_REPORT.md), [workload ablation](member_d/latest_c/README.md) and [held-out dispatch report](member_dispatch/member_c/phase5/PHASE5_FINAL_EVALUATION_REPORT.md). The [reproduction audit](docs/VERIFICATION.md) distinguishes checks run on the integrated snapshot from results read from the original reports.

## Research questions and contributions

| Contributor | Pickup prediction and alert ranking | Dispatch and routing |
|---|---|---|
| A | Built the chronological candidate pools, shared grader, earliest-deadline-first (EDF) and logistic baselines, synthetic corruption generator and an adapted RankETPA experiment. | Imported the Solomon instances, implemented the baseline comparisons and checked route feasibility. |
| B | Trained LightGBM ETA regressors, tested mixtures of clean and corrupted data, then weighted examples near the alert cutoff and combined two ETA estimates. | Built deterministic initial routes using insertion and savings heuristics, route elimination and relocation. |
| C | Compared clean and corruption-trained classifiers, equal total training weight per order and within-round LambdaRank. | Simulated transfers from a delayed courier to a fixed fleet, with simple insertion and bounded search over unlocked stops. |
| D | Isolated the contribution of courier workload, repeated the experiment with order weighting and measured sensitivity to missing or noisy inputs. | Replayed fixed plans under three delay families, tracking late stops, missed service, extra vehicles and depot overruns. |
| Joint ranking study | Tested whether combining B4 and order-weighted C improves coverage consistently across validation windows. | The fusion experiment uses pickup scores only. |

## Framework and repository map

**Pickup replay.** Construct a candidate row for each eligible order at a decision time. Estimate risk from information available then. Rank within each region and half-hour, skip previously alerted orders, and fill the remaining slots. Join outcomes only for evaluation. This makes the order of decisions important. A high score on a later snapshot cannot generate a second alert for the same order.

**Dispatch simulation.** Construct feasible depot-to-depot routes, freeze the initial plan, inject a delay and replay a response. Evaluate customer service starts, unserved orders, vehicle use, distance and depot return times separately.

| Location | What to inspect |
|---|---|
| [member_a/code/member_a](member_a/code/member_a/) | [Benchmark and grader](member_a/code/member_a/code/pickup_benchmark.py), [candidate and ranking logic](member_a/code/member_a/code/pickup_pilot.py), [manifests](member_a/code/member_a/data_manifests/) |
| [RankETPA adaptation](RankETPA_适配复现试验包.zip) and [stability study](稳定性与干扰实验报告包.zip) | Two separate archives with scripts, protocol details and reports. The first includes a pilot checkpoint. |
| [datasets/noise_outage](datasets/noise_outage/) | Original training and validation corruption archive, digest and license |
| [member_b](member_b/) | [Early experiments](member_b/final%20project/part_b/), [robustness](member_b/B_robustness/), [boundary-aware ETA](member_b/B_robustness/top10/) |
| [member_c](member_c/) | [Original classifier](member_c/results/), [robustness](member_c/robustness/), [matched optimization study](member_c/topk_optimization/), [demo](member_c/demo/preview.html) |
| [member_d](member_d/) | [Feature ablation](member_d/ABLATION.md), [single-column tests](member_d/single_column/), [order-weighted results](member_d/latest_c/), [demo](member_d/demo/combined_demo.html) |
| [member_hybrid](member_hybrid/) | [Fusion rule](member_hybrid/fusion.py), [validation selection](member_hybrid/alpha_selection.csv), [retrospective comparisons](member_hybrid/FINAL_REPORT.md) |
| [member_dispatch](member_dispatch/) | [Instances](member_dispatch/data/), [solvers and checkers](member_dispatch/code/), [stored plans and delay results](member_dispatch/results/), [dynamic reassignment](member_dispatch/member_c/) |

## Datasets and availability

- **LaDe-P Shanghai.** Use the [Cainiao-AI dataset card](https://huggingface.co/datasets/Cainiao-AI/LaDe-P) and the [Shanghai pickup Parquet file](https://huggingface.co/datasets/Cainiao-AI/LaDe-P/blob/main/data/pickup_sh-00000-of-00001-79fabe8088e723a2.parquet). The raw file is external. Its SHA-256 is `b2e52986c9e3f9c9b62bf966cfa54db2034337922a9b6baa2aede12a663179a2`. The project anchors the month-day timestamps to 2022. See the [input audit](member_hybrid/input_audit.json) and [Apache 2.0 license](datasets/noise_outage/LICENSE-2.0.txt).
- **Synthetic telemetry errors.** The [72,622,051-byte ZIP](datasets/noise_outage/含噪音中断数据.zip) includes corrupted training and validation snapshots, validation outcomes, flags, outage windows and the generator. Verify its [SHA-256](datasets/noise_outage/README.md). The [default configuration](member_a/code/member_a/data_manifests/corruption_manifest.json) applies noise and missingness to waiting time and courier open-order counts, with 60-minute outages on selected courier-days. Flags are for audits. They are excluded from predictor inputs.
- **Original group bundles.** The exact `DS4023_A_validation_bundle.zip` and `DS4023_test_A.zip` used by some scripts are outside Git and the public Releases. The latter contains Clean, Noise Only, Missing Only, Outage Only and Mixed views. Its [recorded digest](member_b/B_robustness/top10/test/score_seal.json) is checked by some workflows. The commands below rebuild the Clean and Mixed historical tables from raw data. A regenerated directory cannot replace a byte-checked ZIP in every pipeline.
- **Solomon VRPTW.** All [56 text instances](member_dispatch/data/) are included. Each has one depot and 100 customers. See [SINTEF](https://www.sintef.no/projectweb/top/vrptw/100-customers/) and the [source URL and archive hash](member_dispatch/data/source.json). The 25-customer pilot uses only the first 25 customers in three instances.

## Evaluation protocol

Dates below include the last day. Training uses completed orders available before the corresponding cutoff. The standard fit uses 5,453,640 training snapshots from May 3 through August 19. The earlier validation window uses its own earlier fit.

| 2022 period | Purpose | Eligible known late orders |
|---|---|---:|
| July 16 – August 19 (W1) | Earlier validation for model selection and sensitivity | 4,006 |
| August 20 – September 24 (W2) | Shared validation, including A's baselines | 7,218 |
| September 25 – October 31 | Historical evaluation, called “Test” in the files | 8,170 |

The [historical manifest](member_a/code/member_a/data_manifests/test_manifest.json) records 2,600,831 candidate rows for 332,319 eligible orders. Earlier experiments had already examined this period. Treat later comparisons as retrospective. The five input views share orders and outcomes.

- An observed pickup is late if it occurs after the appointment deadline. An order still open at cutoff counts as late if its deadline has passed. Otherwise its outcome is unknown. Candidates must still be waiting with at least 15 minutes to the deadline. Earlier pending orders can enter a window. Alert history resets at its start.
- The grader accepts one finite `score` per `(region_id, snapshot, order_id)`. Higher scores rank first, with smaller order IDs breaking ties. The main cap is K = 10 per region per half-hour. K = 5 and 20 measure sensitivity.
- **Coverage** equals identified late orders divided by eligible known late orders. **Known precision** equals late hits divided by alerts with known outcomes. Unknown outcomes remain selectable and are reported separately. **Lead** measures time from alert to deadline among hits. ETA MAE and RMSE are measured in minutes over eligible labeled snapshots.
- In Solomon, service must start by the customer deadline. Early arrivals may wait. The route checker also enforces capacity, customer uniqueness and depot return. Delay studies report return overruns separately. Distances and times use benchmark units.

## Models and key results

### Validation

On [clean W2](member_a/code/member_a/results/A_validation_metrics.json) at K = 10, EDF identified 6,660 of 7,218 late orders (92.27%) and logistic regression identified 6,733 (93.28%). The [B robustness study](member_b/B_robustness/B_robustness_comparison.csv) selected B2 with 75% of training keys using the corrupted view. On W2 Mixed, B2 identified 6,896 late orders versus 6,849 for clean-trained B0.

B4 uses a weighted direct ETA regression and a weighted residual regression relative to the appointment start. It averages the two nonnegative ETA estimates and subtracts time remaining to the deadline. Out-of-fold ranks near positions 8–12 guide the training weights. The [selection table](member_b/B_robustness/top10/results/selection.csv) records the cross-window decision.

C's [matched refits](member_c/topk_optimization/delivery/01_protocol/frozen_models.json) use 240 trees. Order weighting gives each order the same total weight across snapshots. [Selection](member_c/topk_optimization/delivery/01_protocol/selection.json) favored this classifier over the LambdaRank alternative. D reran that recipe with and without `courier_open_orders`, keeping the candidate pool fixed.

The separate **adapted RankETPA** study predicts route order before ETA. Its stability report restricts each courier-round to at most 24 candidates, leaving 2,349,119 validation snapshots and 6,748 known late orders. Within that scope, clean K = 10 coverage was 90.77% for adapted RankETPA, 93.29% for the ETA tree control and 93.60% for C. See `outputs/ranketpa_stability_robustness_v1/report/` in the [stability archive](稳定性与干扰实验报告包.zip). These results use a separate cohort and do not reproduce the original paper's benchmark scores.

### Historical evaluation on Mixed inputs

Every row below uses the same historical pool and K = 10. The C rows are the matched versions used for model selection. All listed policies had a median lead of 120 minutes.

| Policy | Late hits / 8,170 | Coverage | Known precision | Alerts |
|---|---:|---:|---:|---:|
| EDF | 7,541 | 92.301% | 4.047% | 186,352 |
| LR, training-median imputation refit | 7,547 | 92.375% | 4.061% | 185,841 |
| B0, clean ETA | 7,753 | 94.896% | 4.177% | 185,629 |
| B2, mixed training | 7,734 | 94.663% | 4.165% | 185,673 |
| B4, boundary-aware dual regression | 7,758 | 94.957% | 4.192% | 185,053 |
| Original C, refit | 7,539 | 92.277% | 4.269% | 176,614 |
| Enhanced C, refit | 7,605 | 93.084% | 4.306% | 176,611 |
| Order-weighted C, also D's with-workload arm | 7,651 | 93.647% | 4.348% | 175,946 |
| D, order-weighted without workload | 7,459 | 91.297% | 4.233% | 176,198 |
| Hybrid 1, diagnostic | 7,768 | 95.080% | 4.198% | 185,019 |

The LR row is the separately refitted baseline from the [newly supplied study](member_a/baseline_robustness/work3/02_New_Baselines/FINAL_EXPERIMENT_REPORT.md), not the original A validation pipeline. The later LR-v2 handoff supplies the frozen checkpoint and per-order tables externally. Independent Historical Mixed inference matched all 2,600,831 probabilities exactly and all 185,841 ordered alerts. Four paired intervals and New/Lost sets were reconstructed from saved alerts. No refit was performed; see [the receipt](docs/verification/lr_v2.json) and [authorized input access](DATA_ACCESS.md).

Sources include the [matched table](member_hybrid/evaluation_results.csv), [C historical results](member_c/topk_optimization/delivery/04_historical/historical_test_K10.csv) and [D paired counts](member_d/latest_c/D_intervals_test_mixed_ow_k10.json).

**What changed?** [Mixed ETA MAE / RMSE](member_b/B_robustness/top10/test/comparison.csv) were 71.08 / 308.06 for B0, 70.28 / 303.23 for B2 and 63.08 / 250.00 for B4. B4 caught 131 late orders missed by B0 and missed 126 caught by B0. The net difference was five hits, with a [paired 95% interval](member_b/B_robustness/top10/test/paired_hits.csv) of −0.332 to +0.440 percentage points for coverage. B4 issued over 185,000 alerts. Historical hits measure identification. The data cannot tell us how many late pickups an intervention would have prevented.

**Should fusion replace B4?** [Hybrid 1](member_hybrid/model_config.json) combines within-round percentile midranks with weights 0.9 for B4 and 0.1 for order-weighted C. Its ten extra historical hits over B4 came with a [coverage interval](member_hybrid/paired_comparison.csv) spanning zero. It lost three Noise hits and five Mixed hits to B4 in W1. None of the nine interior weights met the [validation rule](member_hybrid/experiment_protocol.md), so the study retained B4.

### Solomon routing and simulated delays

| Experiment | Matched comparison | Interpretation |
|---|---|---|
| [A pilot](member_dispatch/results/pilot_25.json) | Nearest feasible, cheapest insertion and OR-Tools on C101, R101 and RC101 | All nine 25-customer plans served every selected customer. |
| [B static planning](member_dispatch/results/b_comparison.csv) | Across 56 complete instances, cheapest insertion used 497 routes and 85,846.41 distance. B used 448 and 63,623.28. | Both served 5,600 customers. The 25.89% distance reduction uses insertion as its comparator. OR-Tools ran only in the pilot. |
| [D delay stress](member_dispatch/member_d.md) | 56 instances × 9 delay settings × 5 seeds. At a 1.25 travel multiplier with jitter, the unchanged B plan averaged 13.475 late stops per 100. | Dropping stops sacrifices service. Splitting routes adds vehicles and provides an upper bound outside the fixed-fleet policy. |
| [C held-out reassignment](member_dispatch/member_c/phase5/results/heldout_v1/summary.csv) | On 14 held-out instances, design A had 366 delayed-baseline late stops. Basic C restored 150 to on-time service and C-H2 restored 159. | C-H2 gained nine over Basic C at 415.62 additional distance units. Design B, with fixed pause anchors, gave 173 and 188 respectively. Report the two designs separately. |

These are simulated outcomes. C uses single-courier pauses, route locks and a fixed fleet. The [two designs](member_dispatch/member_c/phase5/PHASE5_FINAL_EVALUATION_REPORT.md) share some events. Their counts cannot be added together or compared directly with LaDe hit counts.

## Installation and reproduction

Use a full Git checkout for the archived dispatch dependency. Run the PowerShell examples from the repository root, in order where variables are reused. The examples use new output paths and require no model fitting. Review the [test record and dependency matrix](docs/VERIFICATION.md) for the environment used in the audit.

### 1. Score the bundled validation data

Use Python 3.13 for the example. The B requirements pin PyArrow 25.0.1. A's separate requirements specify PyArrow 26 or later. The grading path below also ran with 25.0.1. Keep full experiment environments separate.

```powershell
$out = "../ml-review-$([guid]::NewGuid().ToString('N'))"
New-Item -ItemType Directory -Path $out | Out-Null
python -m venv "$out/env"
$py = "$out/env/Scripts/python.exe"
& $py -m pip install -r member_b/B_robustness/requirements.txt
$grader = 'member_a/code/member_a/code/pickup_benchmark.py'
$predict = 'member_b/B_robustness/predict.py'
$b4 = 'member_b/B_robustness/top10/results/model_config.json'
& $py -m zipfile -e 'datasets/noise_outage/含噪音中断数据.zip' $out
$val = "$out/pickup_corrupted_v1"
& $py -B -X utf8 $predict "$val/validation_snapshots.parquet" "$out/b4-val.parquet" --config $b4
& $py -B -X utf8 $grader score $val "$out/b4-val.parquet" "$out/b4-val.json" --split validation
```

Read `results → 10 → identified_late` in the new JSON. Expect **6,907** for this fixed W2 Mixed view. Omitting `--config` selects B2. A's own [requirements](member_a/code/member_a/requirements.txt) and scripts live under the nested `member_a/code/member_a/` directory.

### 2. Rebuild historical inputs and replay saved submissions

Download the Shanghai Parquet above. Supply its actual path when prompted. The benchmark's `build-test` command constructs the historical pool without fitting a model. The separate `build` command fits logistic regression and is outside this walkthrough.

```powershell
$raw = Read-Host 'Path to the Shanghai pickup Parquet file'
& $py -B -X utf8 $grader build-test $raw "$out/clean"
& $py -B -X utf8 member_a/code/member_a/code/make_corrupted_pickup_dataset.py --bundle "$out/clean" --raw $raw --out "$out/mixed" --splits test
$mix = "$out/mixed"
& $py -B -X utf8 $grader score $mix member_b/B_robustness/top10/test/B4_test_mixed_scores.parquet "$out/b4-test.json" --split test
& $py -B -X utf8 $grader score $mix member_hybrid/scores/Hybrid1_historical_mixed.parquet "$out/hybrid-test.json" --split test
```

Expect 7,758 and 7,768 hits at K = 10. To recompute the fusion, download [D's v1.3 score ZIP](https://github.com/lydia060115/ML-Project/releases/download/v1.3/D_test_scores_ow.zip). Its Mixed with-workload probabilities matched the order-weighted C model row for row in the audit.

```powershell
$ow = Read-Host 'Path to D_test_scores_ow.zip'
& $py -m zipfile -e $ow "$out/ow"
& $py -B member_hybrid/score_hybrid.py "$mix/test_snapshots.parquet" member_b/B_robustness/top10/test/B4_test_mixed_scores.parquet "$out/ow/with_test_mixed_scores.parquet" "$out/fused.parquet"
& $py -B -X utf8 $grader score $mix "$out/fused.parquet" "$out/fused.json" --split test
```

### 3. Recheck dispatch results

The stored static routes and D's delayed responses can be checked with the Python standard library. The last command below covers all 56 instances. Without `--instances`, D's checker samples eight.

```powershell
& $py -B member_dispatch/code/check_member_b_results.py --results member_dispatch/results --out "$out/routes.csv"
$ids = Get-ChildItem member_dispatch/data/*.txt | ForEach-Object { $_.BaseName.ToUpperInvariant() }
& $py -B member_dispatch/code/check_member_d_results.py --data member_dispatch/data --plan member_dispatch/results/b_100.json --results member_dispatch/results --instances $ids
```

**Dynamic replay uses the published upstream pin.** Run the new integration wrapper instead of the legacy default, which points at the newer D files:

```powershell
python -m venv "$out/dispatch-env"
$dispatchPy = "$out/dispatch-env/Scripts/python.exe"
& $dispatchPy -m pip install -r member_dispatch/member_c/requirements-release.txt
& $dispatchPy -X utf8 -B tools/recheck_dispatch.py --out "$out/c-smoke" --stage smoke
& $dispatchPy -X utf8 -B tools/recheck_dispatch.py --out "$out/c-tables" --stage tables
```

Create the dispatch environment first with the C release requirements. The wrapper exports only the 62 locked files from `7e0fd75`, verifies their Git objects and original SHA-256 values, and records a receipt. The latest D results stay separate. See [full commands and frozen-document errata](docs/DISPATCH_REPRODUCTION.md).

## Pretrained models and release assets

| Model family | Frozen artifacts and workflow |
|---|---|
| B | [B0](member_b/final%20project/part_b/group_validation/results/B_model.txt), [B2 configuration](member_b/B_robustness/model_config.json), [B4 component hashes](member_b/B_robustness/top10/results/model_config.json) and [inference CLI](member_b/B_robustness/predict.py). Use the supplied loaders to preserve LightGBM text handling. |
| C | [Original](member_c/results/C_model.txt), [Enhanced](member_c/robustness/Improved_C_model.txt) and [four matched models](member_c/topk_optimization/delivery/models/). Follow the [input and environment instructions](member_c/topk_optimization/README.md) for the full study. |
| D | [Original pair](member_d/results/), [corruption-trained models](member_d/robustness/) and [order-weighted pair](member_d/latest_c/). The latter drops only the open-order feature in the six-input arm. |
| Hybrid | [Window 1 checkpoints](member_hybrid/models/window_1/), [frozen configuration](member_hybrid/model_config.json) and [source pins](member_hybrid/sources.py). Full preparation uses external inputs. The score-only CLI works with aligned tables. |

The [GitHub Releases](https://github.com/lydia060115/ML-Project/releases) distribute D's **score tables**. The model weights are in the repository.

| Release | Direct downloads | Contents |
|---|---|---|
| v1.0 | [Robustness](https://github.com/lydia060115/ML-Project/releases/download/v1.0/D_robustness_scores.zip) · [Test submissions](https://github.com/lydia060115/ML-Project/releases/download/v1.0/D_test_submissions.zip) | 18 validation/historical tables and 10 original historical submissions |
| v1.1 | [Single-column scores](https://github.com/lydia060115/ML-Project/releases/download/v1.1/D_column_scores.zip) | 16 W1 tables |
| v1.2 | [Order-weighted column scores](https://github.com/lydia060115/ML-Project/releases/download/v1.2/D_column_scores_ow.zip) | 8 W1 tables |
| v1.3 | [Order-weighted historical scores](https://github.com/lydia060115/ML-Project/releases/download/v1.3/D_test_scores_ow.zip) | Two feature sets across five views |

## Limitations and references

Findings reflect one city's historical events and synthetic telemetry failures. Repeated observations share orders, and reported intervals do not cover model selection or retraining variability. The adapted RankETPA packages depend on external inputs and contain machine-specific paths. They do not provide a complete cold-start reproduction of every reported run. The routing simulations use benchmark geometry and synthetic delays. They provide no estimate of the causal effect of real-world alerts.

- [LaDe-P dataset](https://huggingface.co/datasets/Cainiao-AI/LaDe-P) and [LaDe authors' code](https://github.com/wenhaomin/LaDe) — data and model context.
- [Enough Waiting for the Couriers](https://doi.org/10.1145/3582561) — route-aware pickup ETA method adapted in the pilot.
- [SINTEF Solomon benchmark](https://www.sintef.no/projectweb/top/vrptw/100-customers/) — instance definitions and evaluation conventions.
- [Verification record](docs/VERIFICATION.md) · [Paper evidence and corrections](docs/PAPER_EVIDENCE.md) · [Input access](DATA_ACCESS.md). Internal handoff/security reports are intentionally distributed separately.
