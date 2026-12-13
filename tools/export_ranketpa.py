"""Make separate portable, path-redacted reading copies of the two historical ZIPs.

Does not train, infer, change model tensors, or replace either original archive.
The controlled study still needs external complete checkpoints and run inputs.
"""
import argparse
import ast
import hashlib
import json
from pathlib import Path
import re
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SOURCES = {"adapter": "RankETPA_适配复现试验包.zip", "stability": "稳定性与干扰实验报告包.zip"}
LOCAL = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:[/\\]|/(?:Users|home)/[^/]+|\\Users\\[^\\]+")


def redact(value):
    if isinstance(value, dict):
        return {key: redact(item) for key, item in value.items()}
    if isinstance(value, list):
        return [redact(item) for item in value]
    if isinstance(value, str) and LOCAL.search(value):
        return "<EXTERNAL_PATH_REDACTED>"
    return value


def portable(name, content):
    if name.endswith(".json"):
        return (json.dumps(redact(json.loads(content.decode("utf-8-sig"))), indent=2, ensure_ascii=False)+"\n").encode("utf-8")
    if name.endswith(".py"):
        text = content.decode("utf-8-sig")
        if name.endswith("reproduce_ranketpa.py"):
            text = re.sub(r"(p.add_argument\('--(?:lade|raw)', type=Path), default=Path\(r'[^']+'\)\)", r"\1, required=True)", text)
        elif name.endswith("pickup_frozen_robustness.py"):
            text = text.replace("p = argparse.ArgumentParser(description=__doc__)", "p = argparse.ArgumentParser(description=__doc__)")
            # This script uses compressed spacing in its parser definition.
            anchor = "p.add_argument('--run'"
            pos = text.index(anchor)
            text = text[:pos]+"p.add_argument('--raw',type=Path,required=True)\n    "+text[pos:]
            text = re.sub(r"pd.read_parquet\(r'[A-Za-z]:[^']+'", "pd.read_parquet(args.raw", text)
        elif name.endswith("ranketpa_controlled.py"):
            anchor = "p.add_argument('--out'"
            pos = text.index(anchor)
            text = text[:pos]+("p.add_argument('--lade',type=Path,required=True)\n    "
                             "p.add_argument('--raw',type=Path,required=True)\n    "
                             "p.add_argument('--bundle',type=Path,required=True)\n    "
                             "p.add_argument('--mixed-train',type=Path,required=True)\n    ")+text[pos:]
            text = re.sub(r"source = Path\(r'[A-Za-z]:[^']+'\)", "source = args.lade/'time_prediction/algorithm/rankepta'", text)
            text = re.sub(r"raw_path = Path\(r'[A-Za-z]:[^']+'\)", "raw_path = args.raw", text)
            text = text.replace("mixed = ROOT/'outputs/pickup_corrupted_v1/train_snapshots.parquet'", "mixed = args.mixed_train")
            text = text.replace("bundle = ROOT/'outputs/A_跑分结果'", "bundle = args.bundle")
        ast.parse(text, filename=name)
        if LOCAL.search(text):
            raise ValueError("Unparameterized code path: " + name)
        return text.encode("utf-8")
    if name.endswith((".txt", ".md")):
        text = content.decode("utf-8-sig")
        text = "\n".join("[Machine-specific path omitted; see RANKETPA_PORTABILITY.md]" if LOCAL.search(line) else line for line in text.splitlines())+"\n"
        return text.encode("utf-8")
    return content


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    report = {"scope": "separate portable reading copies; not a completed neural reproduction", "archives": {}}
    for label, source in SOURCES.items():
        records = []
        target = args.out/(label+"_portable.zip")
        with zipfile.ZipFile(ROOT/source) as old, zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as new:
            for item in old.infolist():
                if item.is_dir():
                    continue
                data = old.read(item)
                changed = portable(item.filename, data)
                new.writestr(item.filename, changed)
                records.append({"path": item.filename, "original_sha256": hashlib.sha256(data).hexdigest(),
                                "portable_sha256": hashlib.sha256(changed).hexdigest(), "changed": data != changed})
        report["archives"][label] = {"source_sha256": hashlib.sha256((ROOT/source).read_bytes()).hexdigest(),
                                    "portable_sha256": hashlib.sha256(target.read_bytes()).hexdigest(), "files": records}
    (args.out/"PORTABILITY_MANIFEST.json").write_text(json.dumps(report, indent=2, ensure_ascii=False)+"\n", encoding="utf-8")
    print(json.dumps({k:len(v["files"]) for k,v in report["archives"].items()}))


if __name__ == "__main__":
    main()
