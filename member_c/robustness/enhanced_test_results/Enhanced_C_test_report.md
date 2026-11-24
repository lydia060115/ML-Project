# Original C vs Enhanced C — 2022 formal Test

## Protocol and development order

- A's protocol: `lade-p-sh-pickup-alert-v1`; Test period: 2022-09-25 through 2022-10-31; K=10 is primary, K=5/20 supplemental.
- Each scenario has 2,600,831 candidate snapshots, 332,319 eligible orders and 8,170 known late orders.
- The five scenarios use identical candidate keys and byte-identical outcome files. Both models use the same seven features, LightGBM algorithm, hyperparameters, and A's unmodified `code/pickup_benchmark.py score --split test` replay.
- Enhanced C was trained only on A's corrupted **Training** snapshots. Model choice and settings were settled using Validation; neither model was retrained or tuned on Test data. Test labels were not used for prediction; A's scorer used them for evaluation.
- **Development-order limitation:** Original C's formal Test results had already been viewed before this Enhanced C Test comparison. Therefore this is a supplementary, non-blind Test comparison, even though the Enhanced model was trained without Test labels. It should not be described as a fully independent blind confirmation.
- The existing Original C scores were rescored with the current A script in this directory; all five metric JSON files exactly match the earlier saved results.

## Five-scenario comparison

Coverage and Precision are percentages. Precision uses alerts with known outcomes; all ten scenario/model results have zero unknown-outcome alerts. Lead is the median lead time in minutes.

| Scenario | K | Original Coverage | Enhanced Coverage | Original Precision | Enhanced Precision | Original Alerts | Enhanced Alerts | Original Hits | Enhanced Hits | Original Lead | Enhanced Lead |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| clean | 5 | 77.2950% | 77.2460% | 5.6212% | 5.6234% | 112,343 | 112,227 | 6,315 | 6,311 | 91 | 90 |
| clean | 10 | 93.0355% | 93.2069% | 4.3114% | 4.3202% | 176,302 | 176,267 | 7,601 | 7,615 | 120 | 120 |
| clean | 20 | 99.6328% | 99.6328% | 3.2723% | 3.2699% | 248,753 | 248,935 | 8,140 | 8,140 | 180 | 180 |
| noise_only | 5 | 76.4382% | 76.9278% | 5.5567% | 5.5972% | 112,386 | 112,289 | 6,245 | 6,285 | 90 | 90 |
| noise_only | 10 | 92.9865% | 92.9131% | 4.3099% | 4.3067% | 176,268 | 176,262 | 7,597 | 7,591 | 120 | 120 |
| noise_only | 20 | 99.6083% | 99.5838% | 3.2735% | 3.2695% | 248,600 | 248,843 | 8,138 | 8,136 | 180 | 180 |
| missing_only | 5 | 76.7319% | 77.4786% | 5.5499% | 5.6230% | 112,956 | 112,574 | 6,269 | 6,330 | 90 | 90 |
| missing_only | 10 | 93.0233% | 93.4027% | 4.3039% | 4.3226% | 176,584 | 176,536 | 7,600 | 7,631 | 120 | 120 |
| missing_only | 20 | 99.5349% | 99.5716% | 3.2878% | 3.2695% | 247,339 | 248,811 | 8,132 | 8,135 | 180 | 180 |
| outage_only | 5 | 77.1481% | 77.1971% | 5.6092% | 5.6185% | 112,368 | 112,255 | 6,303 | 6,307 | 90 | 90 |
| outage_only | 10 | 92.9988% | 93.2069% | 4.3107% | 4.3194% | 176,259 | 176,298 | 7,598 | 7,615 | 120 | 120 |
| outage_only | 20 | 99.6328% | 99.6328% | 3.2737% | 3.2703% | 248,650 | 248,904 | 8,140 | 8,140 | 180 | 180 |
| mixed | 5 | 76.1200% | 76.7319% | 5.4998% | 5.5633% | 113,077 | 112,684 | 6,219 | 6,269 | 90 | 90 |
| mixed | 10 | 92.3990% | 93.0477% | 4.2767% | 4.3075% | 176,514 | 176,483 | 7,549 | 7,602 | 120 | 120 |
| mixed | 20 | 99.4002% | 99.5104% | 3.2824% | 3.2692% | 247,407 | 248,688 | 8,121 | 8,130 | 180 | 180 |

## Clean-to-Mixed Coverage decline

A positive decline means Mixed Coverage is lower than Clean Coverage. Percentage points compare the two coverage percentages; relative decline divides by Clean Coverage.

| K | Original decline (pp) | Enhanced decline (pp) | Original relative decline | Enhanced relative decline |
|---:|---:|---:|---:|---:|
| 5 | 1.1750 | 0.5141 | 1.5202% | 0.6655% |
| 10 | 0.6365 | 0.1591 | 0.6841% | 0.1707% |
| 20 | 0.2326 | 0.1224 | 0.2334% | 0.1229% |

## Interpretation

- At primary K=10, Mixed Coverage rises by 0.6487 percentage points (+53 late orders). Precision rises by 0.0308 points, alerts change by -31, and median lead remains 120 minutes.
- At K=10 on Clean, Coverage changes by +0.1714 points (+14 late orders). At K=5 Clean Coverage is slightly lower for Enhanced C, while K=20 Clean Coverage is equal.
- Enhanced C improves Mixed Coverage at all three K values, but gains are small in absolute terms and are not uniform across all scenarios and K values. The fixed single corruption intensity and random seed do not establish statistical stability or broad robustness.

## Artifacts and reproduction

- `Enhanced_C_test_<scenario>_scores.parquet`: four-column (`region_id`, `snapshot`, `order_id`, `score`) predictions for all five Test scenarios.
- `Enhanced_C_test_<scenario>_metrics.json`: A's complete replay results, including weekly metrics and K=5/10/20.
- `Original_C_test_<scenario>_rescored_metrics.json`: audit replay of the already saved Original C predictions.
- `Enhanced_C_test_scoring_record.json`: Enhanced model hash, features, Test period and prediction-stage provenance.
- `Enhanced_C_test_comparison.json`: machine-readable combined comparison and Clean-to-Mixed declines.
- Prediction command used `member_c/score_a_test_scenarios.py --test-root DS4023_test_A --model member_c/robustness/Improved_C_model.txt --record member_c/robustness/Improved_C_training_record.json --output member_c/robustness/enhanced_test_results`; the generated `C_test_*` names were renamed to `Enhanced_C_test_*` within the new output directory.
- Example scoring command: `python DS4023_test_A/code/pickup_benchmark.py score DS4023_test_A/mixed member_c/robustness/enhanced_test_results/Enhanced_C_test_mixed_scores.parquet member_c/robustness/enhanced_test_results/Enhanced_C_test_mixed_metrics.json --split test`.
- The original models, Validation outputs, earlier Test outputs, A data and A scoring code remain unchanged. Publishing this report does not alter the scored experiment artifacts.
