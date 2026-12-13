# RankETPA archive portability and scope

The root archives are immutable historical evidence. To make separate path-redacted reading copies:

```powershell
python -X utf8 tools/export_ranketpa.py --out ../ranketpa-portable-new
```

The new directory contains `adapter_portable.zip`, `stability_portable.zip` and `PORTABILITY_MANIFEST.json`. The manifest maps every original entry to its new SHA-256 and marks modifications. The exporter checks every Python file's syntax, removes local user-directory paths from metadata, and parameterizes the hard-coded LaDe/raw paths. It preserves model tensor bytes and all numeric JSON values. It does not remove necessary outcome definitions or change reported scores.

After extraction, the relevant explicit inputs are:

| Script | Required external inputs |
|---|---|
| `work/reproduce_ranketpa.py` | `--lade <LaDe-clone> --raw <Shanghai.parquet> --bundle <A-validation-directory>` |
| `work/ranketpa_controlled.py` | `--lade <LaDe-clone> --raw <Shanghai.parquet> --bundle <A-validation-directory> --mixed-train <train_snapshots.parquet>` |
| `work/pickup_frozen_robustness.py` | `--raw <Shanghai.parquet> --run <complete-frozen-controlled-run> --bundle <A-validation-directory>` |

The author implementation lives under `LaDe/time_prediction/algorithm/rankepta` (the upstream directory spelling is `rankepta`). The shared A directory must contain training/validation snapshots and validation outcomes. Scripts also use optional sibling dependency directories for the original neural environment; install the archive's requirements in an isolated environment and supply external inputs explicitly.

The adapter archive includes one pilot checkpoint and author architecture files. The stability archive includes study scripts and reports, but not every seed checkpoint and complete controlled run panel. Without those external artifacts it cannot cold-start replay every reported neural result. No neural training or inference was performed during this repair; Python parsing and archive/model-byte preservation were verified.

The controlled cohort restricts courier-round groups to at most 24 candidates. Its controls share the raw allowlist but have different context representations. This is an adapted-method comparison, not replication of the original paper's published benchmark score or proof of current SOTA performance. Its numbers cannot be substituted for the full W2 cohort.
