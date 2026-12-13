# Dispatch reproduction on the integrated tree

C's published Phase 5 uses D commit `7e0fd75ce2d0d0855ca95ad346871f1f8d1aa6ac`. The integrated tree also retains the updated D experiment from `87a10bb131d64affda0bf2ef9bbdb1d4e9435f73`. These are two distinct input versions. Replacing C's hashes with the newer files would not reproduce the published C experiment.

From the repository root, use a Python environment with `member_dispatch/member_c/requirements-release.txt` installed:

```powershell
python -X utf8 -B tools/recheck_dispatch.py --out ../c-smoke-new --stage smoke
python -X utf8 -B tools/recheck_dispatch.py --out ../c-tables-new --stage tables
python -X utf8 -B tools/recheck_dispatch.py --out ../c-technical-new --stage technical
```

Each output directory must be new. The wrapper resolves the pinned Git tree, exports only the 62 dependency-locked inputs, validates their original object IDs and SHA-256 values, and runs the frozen implementation unchanged. `receipt.json` reports PASS/FAIL and `recheck.log` contains the actual test output. No lock bypass, overwrite of the current D files, model fitting or replacement of reported results is performed. A checkout must contain the pinned history; GitHub's branch ZIP alone is insufficient for automatic export.

On a full Git clone this is offline. A partial clone may fetch missing objects; finish that download before claiming offline reproduction. `--stage tables` calls the read-only table verifier, avoiding the legacy CLI's presentation-regeneration side effects.

For a fresh full C evaluation, use the exported directory from a successful wrapper run:

```powershell
$upstream = '../c-smoke-new/frozen/member_dispatch'
python -X utf8 -B member_dispatch/member_c/phase5/final/run_evaluation.py run --upstream $upstream --out ../c-evaluation-new
python -X utf8 -B member_dispatch/member_c/phase5/final/analyse_evaluation.py --results ../c-evaluation-new
```

This last full-policy rerun was not performed in the 2026-12-12 repair. Smoke verifies four policy fingerprints, technical recheck verifies 75 unit cases, 224 no-transfer controls and 126 development scenarios, and table verification reconstructs all 842 archived trajectories. These checks have different scopes.

For the latest D, independently run:

```powershell
$ids = Get-ChildItem member_dispatch/data/*.txt | ForEach-Object { $_.BaseName.ToUpperInvariant() }
python -B member_dispatch/code/check_member_d_results.py --data member_dispatch/data --plan member_dispatch/results/b_100.json --results member_dispatch/results --instances $ids
```

The repaired `member_d_plan_compare.py` selects the printed cell by `family == travel_multiplier` and `level == 1.25`. C101 now prints B = 1.2 late stops; 41.8 belonged to a different delay family. Regenerated JSON/CSV remain equal to the published results (10,080 rows).

## Frozen document errata

The original [Phase 3 report](../member_dispatch/member_c/phase3/PHASE3_ENHANCED_C_REPORT.md) itself appears in the Phase 5 custody hash chain. It is therefore retained byte-for-byte. Read the [corrected reading copy](../member_dispatch/member_c/phase3/PHASE3_ENHANCED_C_REPORT_CORRECTED.md), whose omitted `candidates.jsonl.gz` link points to the [release manifest](../member_dispatch/member_c/RELEASE_MANIFEST.md#本地保留的归档). To rebuild it, pass the exported old upstream to `phase3/run_phase3.py run --upstream ... --out <new-directory>`. The large omitted candidate archive is not required by the smoke/table checks.

The original release-file manifest describes its historical source snapshot. The updated README and corrected reading copy are an integration documentation overlay, not changes to the frozen algorithms or a newly measured C experiment. Do not regenerate historical locks to accommodate documentation changes.
