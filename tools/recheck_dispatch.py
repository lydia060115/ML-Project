"""Recheck published C results against their locked D inputs, without changing D.

Run from any directory with a full Git history and the C release dependencies.
No frozen implementation, lock, model or published result is rewritten.
"""
import argparse
import hashlib
import json
import platform
from pathlib import Path
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
MEMBER = ROOT / "member_dispatch/member_c"
PIN = "7e0fd75ce2d0d0855ca95ad346871f1f8d1aa6ac"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="New, non-existing output directory")
    parser.add_argument("--stage", choices=("smoke", "technical", "tables"), default="smoke")
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    receipt = {"status": "RUNNING", "upstream_commit": PIN, "python": platform.python_version(),
               "stage": args.stage, "published_results_modified": False, "lock_modified": False}
    try:
        lock = json.loads((MEMBER / "dependency_lock.json").read_text(encoding="utf-8"))
        if lock["commits"]["d-solomon"] != PIN:
            raise ValueError("The wrapper pin and published dependency lock disagree")
        archive = out / "locked_inputs.zip"
        # Resolve the commit tree first. Export only the 62 locked files; unlike
        # git archive, this does not prefetch unrelated blobs in a partial clone.
        tree = subprocess.check_output(["git", "-C", str(ROOT), "ls-tree", "-r", PIN], text=True)
        blobs = {line.split("\t", 1)[1]: line.split()[2] for line in tree.splitlines()}
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
            for rel, meta in lock["files"].items():
                name = "member_dispatch/" + rel
                if blobs.get(name) != meta["git_blob"]:
                    raise ValueError("Commit does not contain the locked blob: " + rel)
                content = subprocess.check_output(["git", "-C", str(ROOT), "cat-file", "blob", meta["git_blob"]])
                bundle.writestr(name, content)
        with zipfile.ZipFile(archive) as bundle:
            for item in bundle.infolist():
                if not (out / "frozen" / item.filename).resolve().is_relative_to(out / "frozen"):
                    raise ValueError("Unsafe archive member")
            bundle.extractall(out / "frozen")
        upstream = out / "frozen/member_dispatch"
        matched = 0
        for rel, meta in lock["files"].items():
            content = (upstream / rel).read_bytes()
            digests = {hashlib.sha256(content).hexdigest(),
                       hashlib.sha256(content.replace(b"\r\n", b"\n")).hexdigest()}
            if not digests.intersection((meta["snapshot_sha256"], meta["git_content_sha256"])):
                raise ValueError("Locked input differs: " + rel)
            matched += 1
        receipt["locked_files_verified"] = matched
        final = MEMBER / "phase5/final"
        results = MEMBER / "phase5/results/heldout_v1"
        if args.stage == "tables":
            # Read-only function; the legacy CLI also regenerates presentation files.
            code = ("import sys,json; from pathlib import Path; sys.path.insert(0,sys.argv[1]); "
                    "from verify_artifacts import verify_tables,verify_phase5a_index; "
                    "print(json.dumps({'tables':verify_tables(Path(sys.argv[2]),Path(sys.argv[3])),"
                    "'historical_outputs':verify_phase5a_index()},ensure_ascii=False))")
            command = [sys.executable, "-X", "utf8", "-B", "-c", code,
                       str(final), str(upstream), str(results)]
        else:
            command = [sys.executable, "-X", "utf8", "-B", str(final / "recheck.py"),
                       args.stage, "--upstream", str(upstream)]
            command += (["--results", str(results), "--with-unit-tests"] if args.stage == "smoke"
                        else ["--out", str(out / "technical")])
        with (out / "recheck.log").open("w", encoding="utf-8") as log:
            result = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
        if result.returncode:
            raise RuntimeError("Recheck failed; inspect recheck.log (exit %s)" % result.returncode)
        receipt["status"] = "PASS"
    except Exception as error:
        receipt.update(status="FAIL", error=str(error))
        raise
    finally:
        (out / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(receipt, ensure_ascii=False))


if __name__ == "__main__":
    main()
