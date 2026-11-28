"""Post-run technical regressions and clean-checkout smoke testing."""
from argparse import ArgumentParser
from pathlib import Path
import subprocess
import sys

from frozen import MEMBER,phase5_inputs,read,sha,upstream_default,POLICIES
from hybrid import execute
from run import write_json
from run_phase2 import regression,write_jsonl
from run_phase4 import stable
from verify_phase5a import verify_development,verify_snapshots


def units(folder):
    if folder is not None:
        folder.mkdir(parents=True,exist_ok=False)
    passed={}
    for level,expected in enumerate((18,23,18,16),1):
        parent=MEMBER if level==1 else MEMBER/f"phase{level}"
        command=[sys.executable,"-X","utf8","-B",str(parent/f"test_phase{level}.py")]
        if folder is not None:
            target=folder/f"unit_phase{level}.json"
            command+=["--report",str(target.resolve())]
        subprocess.run(command,check=True)
        if folder is not None and read(target)["tests_run"]!=expected:
            raise ValueError("Unexpected regression test count")
        passed[str(level)]=expected
    return passed


def technical(upstream,folder):
    data=phase5_inputs(upstream)
    run_info=units(folder)
    bundle=data["bundle"]
    cases={name:bundle.case(name) for name in bundle.names}
    controls=regression(bundle,data["p1_manifest"],cases)
    if controls["total"]!=224 or controls["strategy_invoked_for_held_out"]:
        raise ValueError("No-transfer validation scope changed")
    old=verify_snapshots({r["scenario_id"] for r in data["development"]})
    development,evidence=verify_development(data["development"],cases)
    write_json(folder/"verification.json",{"status":"PASS","unit_tests":run_info,"unit_total":sum(run_info.values()),
               "no_transfer_regression":controls,"development_regression":development,
               "previous_pruning_proofs_rechecked":old})
    write_jsonl(folder/"development_fingerprints.jsonl",evidence)
    print("Technical recheck passed: 75 unit cases, 224 controls, 126 paired development scenarios",flush=True)


def smoke(upstream,results,include_units):
    from dispatch_interface import export_case
    data=phase5_inputs(upstream)
    if include_units:
        units(None)
    location=read(results/"representative_cases_index.json")
    wanted=[r["physical_event_sha256"] for r in location if r["label"] in ("simple_success","joint_success")]
    if not wanted:
        raise ValueError("No real released example is available for the smoke test")
    fingerprints=read(results/"fingerprints.json")
    matches=[]
    for physical in dict.fromkeys(wanted):
        row=data["index"][physical]
        case=data["bundle"].case(row["instance"])
        for strategy,method in zip(POLICIES,(None,"exact"),strict=True):
            result=execute(case,row["event"],method=method,confirm=False)
            digest=stable(result["state"],result["moves"],result["decisions"],result["searches"])
            if fingerprints[f"{strategy}|{physical}"]!=digest:
                raise ValueError("Clean checkout changed the frozen replay")
            payload=export_case(case,row["event"],strategy,verify_online=True)
            if payload["strategy_fingerprint"]!=digest:
                raise ValueError("Integration path changed the frozen replay")
            matches.append({"strategy":strategy,"physical_event_sha256":physical,"fingerprint":digest,
                            "move_count":len(payload["transfers"])})
    for item in location:
        payload=read(results/item["file"])
        if not {"coordinates","baseline","actual","observations","transfers","frozen_event"}.issubset(payload):
            raise ValueError("Web artifact is missing required fields")
    print({"status":"PASS","policy_and_online_adapter_matches":matches,"published_cases":len(location)})


def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("stage",choices=("technical","smoke"))
    parser.add_argument("--upstream",type=Path,default=upstream_default())
    parser.add_argument("--out",type=Path)
    parser.add_argument("--results",type=Path)
    parser.add_argument("--with-unit-tests",action="store_true")
    args=parser.parse_args()
    if args.stage=="technical":
        if args.out is None:
            parser.error("technical requires --out")
        technical(args.upstream,args.out)
    else:
        if args.results is None:
            parser.error("smoke requires --results")
        smoke(args.upstream,args.results,args.with_unit_tests)


if __name__=="__main__":
    main()
