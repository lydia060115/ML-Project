"""Portable loader for the already frozen Phase 5 inputs."""
from hashlib import file_digest
from pathlib import Path
import json
import sys

HERE=Path(__file__).resolve().parent
PHASE5=HERE.parent
MEMBER=PHASE5.parent
WORKSPACE=MEMBER.parents[1]
PHASE4=MEMBER/"phase4"
sys.path.insert(0,str(PHASE4))
sys.path.insert(0,str(PHASE5))

from run_phase4 import load_frozen, DEFAULT_UPSTREAM
from inputs import digest_json
from scoring import SCORING_VERSION
from replay import TIME_TOLERANCE

POLICIES=("Basic C","C-H2")
BASE="Delayed Baseline"
APPROVAL=HERE/"approval.json"
CONFIG=HERE/"evaluation_config.json"


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def sha(path):
    with Path(path).open("rb") as stream:
        return file_digest(stream,"sha256").hexdigest()


def upstream_default():
    repo_dispatch=MEMBER.parent
    if (repo_dispatch/"code"/"solomon_dispatch_baselines.py").is_file():
        return repo_dispatch
    return DEFAULT_UPSTREAM


def phase5_inputs(upstream):
    bundle,part,p1_manifest,development=load_frozen(upstream)
    freeze=PHASE5/"freeze"
    approval,config=read(APPROVAL),read(CONFIG)
    certified=read(freeze/"strategy_freeze.json")
    if not (approval["common_protocol_approved"] is True
            and approval["recipient_unlocked_suffix_reorder_approved"] is True
            and tuple(approval["authorized_policies"])==POLICIES
            and approval["c_h2_method"]=="exact" and approval["c_h2_joint_budget"]==200):
        raise ValueError("Phase 5B approval record is incomplete")
    if (sha(freeze/"frozen_sha256.json")!=approval["historical_freeze_sha256"]
            or SCORING_VERSION!=certified["protocol"]["scoring_version"]
            or TIME_TOLERANCE!=certified["protocol"]["time_tolerance"]
            or certified["strategy_implementations"]["C-H2"]["method"]!="exact"):
        raise ValueError("Frozen protocol differs from authorization")
    index=read(freeze/"frozen_sha256.json")
    for name,expected in index["files"].items():
        if sha(freeze/name)!=expected:
            raise ValueError(f"Frozen Phase 5 item changed: {name}")
    if sha(PHASE5/"prepare_phase5.py")!=index["generation_script_sha256"]:
        raise ValueError("Frozen manifest generator changed")
    custody=read(freeze/"input_sha256.json")
    for rel,expected in custody["workspace_sha256"].items():
        p=WORKSPACE/rel
        if rel=="PHASE0_DISPATCH_AUDIT.md" and not p.is_file():
            p=MEMBER/rel
        if sha(p)!=expected:
            raise ValueError(f"Frozen member dependency changed: {rel}")
    for rel,record in custody["upstream_sha256"].items():
        if sha(bundle.root/rel) not in (record["snapshot_sha256"],record["git_content_sha256"]):
            raise ValueError(f"Frozen upstream bytes differ: {rel}")
    normal=read(freeze/"normal_reference.json")
    groups={v:read(freeze/f"experiment_{v}.json") for v in ("A","B")}
    physical=read(freeze/"physical_event_map.json")
    by_id={r["scenario_id"]:r for group in groups.values() for r in group}
    if (len(normal),len(groups["A"]),len(groups["B"]),len(physical),len(by_id))!=(14,168,168,276,336):
        raise ValueError("Frozen design coverage changed")
    names={x["instance"] for x in normal}
    if names!={r["instance"] for r in part["instances"] if r["split"]=="held_out"}:
        raise ValueError("Frozen held-out split changed")
    index_rows={}
    for event in physical:
        physical_id=event["physical_event_sha256"]
        if digest_json(event["identity"])!=physical_id or physical_id in index_rows:
            raise ValueError("Invalid event identity or duplicate physical fingerprint")
        for scenario in event["scenarios"]:
            row=by_id[scenario["scenario_id"]]
            if (row["physical_event_sha256"]!=physical_id
                    or any(row[k]!=scenario[k] for k in ("experiment","seed","duration"))
                    or row["instance"] not in names or row["split"]!="held_out"):
                raise ValueError("Physical/design mapping is inconsistent")
        row=by_id[event["scenarios"][0]["scenario_id"]]
        if any((row[k] if k in row else row["event"][k])!=value for k,value in event["identity"].items()):
            raise ValueError("Mapped anchor differs from its frozen scenario")
        index_rows[physical_id]=row
    return dict(bundle=bundle,partition=part,p1_manifest=p1_manifest,development=development,
                normal=normal,groups=groups,physical=physical,index=index_rows,config=config)
