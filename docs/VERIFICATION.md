# Verification of the 2026-12-12 integration repairs

Base: `61af5685da18a52b400f1792fe8d29cecddd588e` (the original handoff audited `1fa3f66`). The successor only repairs D's console cell selection. Work was performed in a separate checkout on `handoff-fixes-20261212`; original workspaces, original reports, frozen algorithms, models and result tables were preserved. During the recorded pre-publication checks, no branch was merged into main, no shared history was rewritten, no model was refitted and no public upload was performed. The later review-branch export omits the internal LR handoff cover note and retains the technical artifacts; its original full checksum verification remains a local provenance record.

## Checks actually run

| Check | Observed result |
|---|---|
| C pinned smoke, existing verification environment | PASS: 62 original input hashes, 75 unit cases, four policy/online-adapter fingerprints, four released cases |
| C pinned smoke, newly installed isolated environment | PASS with `requirements-release.txt`; no inherited system site-packages |
| C technical check | PASS: 75 unit cases, 224 no-transfer controls, 126 paired development scenarios |
| C read-only archived table check | PASS: 842 reconstructed trajectories, 82,800 order slots, 1,008 paired rows, 24 historical Phase 5A files |
| B static route checker | PASS on stored routes; no OR-Tools re-optimization |
| Latest D response checker | PASS: 56 instances, 7,560 response cells, maximum numerical gap zero |
| D two-plan comparison | 10,080 regenerated CSV rows and JSON equal the original artifacts. C101's corrected multiplier cell is 1.2, not 41.8 |
| Exact A inputs | Raw Shanghai SHA-256, two original group ZIP hashes/CRCs and corruption ZIP hash/CRC pass |
| B4 W2 Mixed inference and A replay | 2,568,244 rows; K=10: 6,907 hits, 182,971 alerts, 560 unknown-outcome alerts |
| B4 with clean B requirements environment | Independently installed pinned requirements; same 6,907 hits and 182,971 alerts |
| Historical saved-score replay | B4: 7,758 hits / 185,053 alerts. Hybrid: 7,768 / 185,019. These are retrospective hits |
| Original C Unicode/newline loader repair | Five views, 2,600,831 rows per view, keys and numeric scores exactly equal their respective archived tables |
| Hybrid portable score export | New weighted-C inference plus archived B4 scores gives exactly the archived Hybrid score table, row for row. Existing destination rejection checked |
| Hybrid explicit input resolution | Explicit `HYBRID_TEST_A` passes the original hash; omitting it fails clearly and no private chat-folder search occurs |
| LR supplement integrity | All 62 supplied checksum entries pass before import |
| LR/other aggregate evidence | 168 unique rows, 21 eight-model cells; matched C rows and B Mixed rows agree with their source artifacts |
| Supplement paired intervals | All four seed-42, 5,000-draw circular seven-day intervals recompute within 1e-10; no model fitting |
| RankETPA separate portability copies | All 48 original archive entries mapped to new hashes, Python syntax checked, local paths parameterized/redacted; pilot tensor bytes unchanged |

The B installation first encountered a network failure and then completed successfully on retry. The C clean environment uses Python 3.14.4, jsonschema 4.26.0 and matplotlib 3.11.2. B's clean environment uses Python 3.14.4 and the exact module requirements (including LightGBM 4.6.0 and PyArrow 25.0.1). Existing inference checks also ran with LightGBM 4.7.0 and PyArrow 26.0.1. A's full environment and the neural environment were not cold-installed. Passing the grader with B's environment does not satisfy A's separate declared PyArrow requirement.

## Re-run the new entry points

From the repository root:

```powershell
python -X utf8 -B tools/recheck_dispatch.py --out ../fresh-c-smoke --stage smoke
python -X utf8 -B tools/recheck_dispatch.py --out ../fresh-c-tables --stage tables
python -X utf8 -B tools/check_paper_evidence.py --out ../fresh-paper-evidence.json
python -X utf8 -B tools/export_ranketpa.py --out ../fresh-ranketpa-copy
```

See [input checks](../DATA_ACCESS.md), [complete dispatch commands](DISPATCH_REPRODUCTION.md), [LR evidence](../member_a/baseline_robustness/README.md) and the [paper map](PAPER_EVIDENCE.md). New output paths prevent accidentally overwriting published evidence. Small portable receipts are included in `docs/verification/`; full local logs and large temporary predictions are kept outside the repository.

## What this does not certify

- The owner has not confirmed that the supplied PDF is the final version, and its full LaTeX source is unavailable. A corrected table and textual revision fragments are supplied; the PDF was not silently edited.
- The later external LR-v2 handoff supplies the previously missing frozen fit and per-order tables. Historical Mixed inference and ordered LR alerts are now independently verified, and saved individual alerts reconstruct New/Lost sets and the four intervals. The other six views were structurally/hash checked but not re-inferred. Public or authorized-recipient access is still a separate requirement.
- Full RankETPA training/inference, every controlled seed checkpoint, full C held-out policy recomputation, OR-Tools solving, all ablation training, new bootstrap estimates for the other studies, live frontend interactions and real-world interventions were not performed.
- External recipient access to the original course bundles remains untested. Local presence and a correct hash are not proof that a reviewer has download permission.
- The historical release manifest remains a statement about its original snapshot. The new documentation is an overlay. Frozen Phase 3 content was retained and a corrected reading copy was added, preserving the Phase 5 custody chain.
- A targeted scan of changed/new text found no common token/private-key patterns. This is not a credential revocation check or a proof that all historical objects and binaries are free of sensitive data. Internal security handling remains separate from this public technical record.

## LR-v2 addendum (2026-12-12)

The [portable frozen LR verifier](../tools/check_lr_evidence.py) checks 79 supplied file hashes, the pinned model and Test ZIP, seven saved score tables, and Historical Mixed inference with the canonical A grader. All 2,600,831 probabilities match exactly (maximum difference 0), and all 185,841 ordered alerts, scores and labels match, identifying 7,547 of 8,170 late orders. The four original alert tables also reconstruct the 37-day aggregates and all four paired New/Lost and bootstrap results. No refit or publication occurred. Raw score/alert data stay external; only [aggregate receipts](verification/lr_v2.json) and their [file manifest](verification/lr_v2_manifest.json) are included here.

The supplement's original read-only script and the independent canonical-grader check both passed. B's already installed isolated environment was used; its NumPy/threadpoolctl versions differ from the original recorded runtime as noted in the receipt. The current D branch tips are unchanged: D `065f455`, dispatch D `87a10bb`, integrated console-label fix `61af568`. That fix is already an ancestor of the local candidate; no duplicate patch or changed D experiment was introduced.
