"""Resolve immutable Git objects and verify released artifacts before reusing them."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
CACHE = HERE / "cache"
WS = Path(os.environ.get("HYBRID_WORKSPACE", HERE.parents[1]))
REPO = Path(os.environ.get("HYBRID_SOURCE_REPO", WS / ".member-b-github")).resolve()
BINPUT = WS / "B_robustness" / "inputs"
RAW = WS / "final project" / "0000 (1).parquet"
EARLY = Path(os.environ.get("HYBRID_B_EARLY", Path(tempfile.gettempdir()) / "b_top10_01a20d64_fit"))
REV = dict(a="73988716833ef63857978f8673b08a6a472d61fd", b="b825d8fa185d1a02f9b2ccfbe24f3fb1933be6ac", c="4e84430bd289299ada6aa99ad9bad308ab68a109", d="065f4557ba0a03b292f318df79f3441dbbd49dbd")
CBASE = "member_c/topk_optimization/"
BBASE = "member_b/B_robustness/"
def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))
def dump(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix+".tmp")
    tmp.write_text(json.dumps(obj, indent=2, allow_nan=False, ensure_ascii=False),encoding="utf-8")
    tmp.replace(path)
def sha(path):
    with Path(path).open("rb") as fd:
        return hashlib.file_digest(fd,"sha256").hexdigest()
def check(path, expected):
    if sha(path) != expected:
        raise ValueError(f"SHA-256 mismatch: {path}")
    return path
def gitfile(branch, name):
    dest = CACHE / "github" / REV[branch] / name
    if not dest.exists():
        dest.parent.mkdir(parents=True,exist_ok=True)
        cmd = ["git","-c",f"safe.directory={REPO.as_posix()}","-C",str(REPO),"show",REV[branch]+":"+name]
        tmp = dest.with_suffix(dest.suffix+".tmp")
        with tmp.open("wb") as out:
            subprocess.run(cmd,stdout=out,check=True)
        tmp.replace(dest)
    return dest
def cfile(name):
    return gitfile("c", CBASE+name)
def bfile(name):
    return gitfile("b", BBASE+name)
def setup():
    for name in ("pickup_benchmark.py","pickup_pilot.py","make_corrupted_pickup_dataset.py"):
        a = gitfile("a","member_a/code/member_a/code/"+name)
    for name in ("models.py","top10/eta_candidate.py","run_sensitivity.py"):
        bfile(name)
    for name in ("fit_optimization.py","audit_support.py","optimization_support.py"):
        cfile(name)
    sys.path[:0] = [str(a.parent),str(bfile("models.py").parent),str(bfile("top10/eta_candidate.py").parent),str(cfile("fit_optimization.py").parent)]
def archive():
    supplied = os.getenv("HYBRID_TEST_A")
    paths = [Path(supplied)] if supplied else list((Path.home()/"Documents"/"xwechat_files").glob("*/msg/file/*/DS4023_test_A.zip"))
    if not paths:
        raise FileNotFoundError("Set HYBRID_TEST_A to DS4023_test_A.zip")
    return check(paths[0],"c359f3dbfbce090bab431c05a0ff54f907bc2651d776e9ffcbbb87db0f1b3cbc")
