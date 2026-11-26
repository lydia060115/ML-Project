"""Publish and independently verify the local, shareable Stage 12 package."""

import argparse
import ast
from datetime import datetime
import hashlib
import logging
from pathlib import Path
import shutil
from statistics import median
import struct
from tempfile import NamedTemporaryFile

import numpy as np
import pandas as pd

from audit_support import HERE, read_json, sha256, write_json
from final_delivery_summary import build_report, group_brief
from final_docs import acceptance, acceptance_text, root_readme
from historical_freeze import preflight, read_seal
from optimization_support import checkpoint, code_hashes
from stress_support import FIT, PHASE1, csv_out, verified_checkpoint


STRESS = HERE / "runs" / "stages_6_9"
DELIVERY = HERE / "delivery"
BUDGETS = [5,10,20]


def validate(run, plan, h, paths):
    prerequisites = {
        "frozen":run / "frozen","test":run / "test_summary","bench":run / "benchmark",
        "gate":run / "outcome_gate","score_seal":run / "score_seal","historical_figures":run / "figures",
        "validation":FIT / "results","validation_figures":STRESS / "figures","stress":STRESS / "reports",
        "paired_validation":STRESS / "paired_summary","boundary":STRESS / "boundary_summary",
        "cases":STRESS / "cases",
    }
    components = {key:verified_checkpoint(path)["files"] for key,path in prerequisites.items()}
    frozen=read_json(run / "frozen/freeze.json")
    sealed,seal_hash=read_seal(run,frozen,h,paths["a_historical_archive"])
    gate=read_json(run / "outcome_gate/outcomes.json")
    test=read_json(run / "test_summary/historical_test.json")
    bench=read_json(run / "benchmark/inference_benchmark.json")
    if not (datetime.fromisoformat(frozen["frozen_at_utc"]) <= datetime.fromisoformat(sealed["sealed_at_utc"])
            < datetime.fromisoformat(gate["outcomes_opened_at_utc"])):
        raise ValueError("Freeze, score seal and first outcome access are out of order")
    if (gate["score_seal_sha256_verified"]!=seal_hash or test["score_seal_sha256"]!=seal_hash
            or not gate["outcomes_byte_identical"] or len(set(gate["outcome_members_sha256"].values()))!=1
            or gate["known_late"]!=8170 or test["budget_records"]!=60 or test["case_count"]!=15):
        raise ValueError("Historical Test gate, counts or outcome signatures changed")
    expected={(scene,model,k) for scene in plan["historical_test"]["scenarios"]
              for model in frozen["models"] for k in BUDGETS}
    table=pd.read_csv(run / "test_summary/historical_test_all.csv")
    if (len(table)!=60 or set(zip(table.scenario,table.model,table.K))!=expected
            or not table.candidate_rows.eq(2600831).all() or not table.known_late.eq(8170).all()):
        raise ValueError("Published CSV historical grid is incomplete")
    for numer,denom,key in (("identified_late","known_late","known_late_coverage"),
                            ("identified_late","known_alerts","known_alert_precision"),
                            ("early_hit_count","known_late","early_coverage_60min")):
        if not np.allclose(table[numer]/table[denom],table[key],atol=1e-12,rtol=0):
            raise ValueError("Historical metric calculation disagrees with counts")
    for entry,row in zip(table.to_dict("records"),test["rows"],strict=True):
        for key in ("scenario","K","model","identified_late","alerts","early_hit_count","score_sha256"):
            if entry[key]!=row[key]:
                raise ValueError("Historical JSON and CSV differ")
    for p in test["pairs"]:
        case=run / "replay" / p["scenario"]
        data=pd.read_parquet(case / f"orders_K{p['K']}.parquet")
        draws=pd.read_parquet(case / f"draws_K{p['K']}.parquet")
        if (len(data)!=8170 or not data.order_id.is_unique or len(draws)!=5000 or not draws.known_late.gt(0).all()
                or not np.allclose(draws.coverage_delta_pp.quantile([.025,.975]),[p["ci_low_pp"],p["ci_high_pp"]],atol=1e-12,rtol=0)
                or not p["newly_hit"]-p["lost_hit"]==p["order_weighted_hits"]-p["enhanced_hits"]):
            raise ValueError("Historical Test paired statuses or intervals differ")
    for m in bench["models"]:
        spec=frozen["models"][m["model"]]
        if (m["model_sha256"]!=spec["model_sha256"] or m["trees"]!=spec["trees"]
                or m["median_seconds"]!=median(m[f"measurement_{i}_seconds"] for i in (1,2,3))):
            raise ValueError("Benchmark references different models")
    sample=run / "benchmark/benchmark_input.parquet"
    if (len(pd.read_parquet(sample,columns=["order_id"]))!=100000 or sha256(sample)!=bench["sample_parquet_sha256"]
            or bench["threads"]!=4 or len(bench["rotation"])!=3):
        raise ValueError("Benchmark sources or configuration changed")
    scripts=sorted(HERE.glob("*.py"))
    for script in scripts:
        ast.parse(script.read_text(encoding="utf-8"),filename=script.name)
    figures=list((run / "figures").glob("*.png"))+list((STRESS / "figures").glob("*.png"))
    if len(figures)!=12:
        raise ValueError("Final figure set incomplete")
    for path in figures:
        with path.open("rb") as stream:
            prefix=stream.read(24)
        if prefix[:8]!=b"\x89PNG\r\n\x1a\n" or min(struct.unpack(">II",prefix[16:24]))<700:
            raise ValueError(f"Invalid figure {path}")
    return components,test,bench,frozen,scripts,figures


def manifested_inputs(paths):
    info=read_json(HERE / "input_manifest.json")
    data=paths["a_historical_archive"].parent.resolve()
    repository=HERE.parent.parent.resolve()
    portable={}
    for name,record in info["files"].items():
        path=Path(record["path"]).resolve()
        root,alias=(repository,"repository") if path.is_relative_to(repository) else (data,"data_root")
        portable[name]={**{k:record[k] for k in ("bytes","sha256")},
                        "base":alias,"relative_path":path.relative_to(root).as_posix()}
    return {"experiment_plan_sha256":info["experiment_plan_sha256"],"files":portable}


def copy_group(out, source, destination, names):
    for name in names:
        rel=Path(destination) / name
        (out / rel.parent).mkdir(parents=True,exist_ok=True)
        shutil.copyfile(source / name,out / rel)


def public_environment(env):
    return {k:v for k,v in env.items() if k!="python_executable"}


def documents(out,test,stress,selection,bench,case,boundary,manifest_count):
    report=build_report(test,stress,selection,bench,case,boundary)
    (out / "FINAL_REPORT.md").write_text(report,encoding="utf-8")
    (out / "GROUP_BRIEF.md").write_text(group_brief(test,stress,selection,bench),encoding="utf-8")
    rows=acceptance(test,stress,case,bench,selection,manifest_count)
    (out / "ACCEPTANCE.md").write_text(acceptance_text(rows),encoding="utf-8")
    csv_out(out / "ACCEPTANCE.csv",[dict(zip(("要求","状态","文件","实际证据","局限"),row)) for row in rows])
    (out / "INDEX.md").write_text("""# 最终交付索引

| 目录 | 内容 |
|---|---|
| [01_protocol](01_protocol/) | 冻结计划、选择、输入指纹、模型配置、评分封存与结局门控 |
| [02_validation](02_validation/) | 历史基线复现、四模型双窗逐种子、聚合、训练和审计 |
| [03_stress](03_stress/) | 444 条总体、2,664 条分周、种子范围与退化 |
| [04_historical](04_historical/) | 60 条重拟合结果、单列的归档基线、配对和分周 |
| [05_diagnostics](05_diagnostics/) | 两窗缩减池、真实名额、权重迁移和逐单汇总 |
| [06_runtime](06_runtime/) | 三轮推理、吞吐、训练耗时和平台 |
| [models](models/) | 四个锁定的 Window 2 文本模型 |
| [FIGURES](FIGURES.md) | Verification 与 Historical Test 分开标注的 12 张图 |

[研究报告](FINAL_REPORT.md) · [小组速览](GROUP_BRIEF.md) · [任务书验收](ACCEPTANCE.md) · [Git 提交准备](GITHUB_PREP.md) · [哈希清单](CHECKSUMS.sha256)

完整分数和逐单结果在 `../runs` 下。保留原始清单以便本机回放。`01_protocol/score_seal.json` 的评分路径基于 `runs/stages_10_12`。精简模型记录标明原本机冻成文件的哈希，环境记录省略机器上的解释器绝对位置。
""".replace("Verification","Validation"),encoding="utf-8")
    (out / "FIGURES.md").write_text("""# 图表索引

| 主题 | 直接查看 | 口径 |
|---|---|---|
| 四方法 | [双窗方法对照](figures/validation_methods.png) | Validation，K=10、固定配对种子 |
| 权重 | [训练权重迁移](figures/training_weight_distribution.png) | Window 2 训练，使用相同训练行 |
| 轻中重 | [Coverage](figures/coverage_by_severity.png) | Validation，四类扰动、三种子范围、明确标注 92%–96% 纵轴 |
| 覆盖与提前覆盖 | [Validation 差值](figures/coverage_and_early_delta.png) · [Historical Test 差值](figures/historical_tradeoffs.png) | 百分点，均相对重拟合 Enhanced |
| 五场景 | [Historical Test Coverage](figures/historical_coverage.png) | K=10，每视图 8,170 已知超时单 |
| 预算 | [K=5、10、20](figures/historical_budget_sensitivity.png) | Historical Test 五场景等权描述 |
| 提醒和提前量 | [Historical Test 权衡](figures/historical_tradeoffs.png) | 实际提醒量与中位提前量 |
| 推理 | [时间和模型大小](figures/inference_and_model_size.png) | Historical Mixed 同批 100,000 行、4 线程 |
| 真实换位 | [第 10 个名额](figures/validation_slot_10.png) | Validation，moderate Mixed seed 20261124 |
| 配对 | [Validation 区间](figures/paired_bootstrap_intervals.png) · [Historical Test 区间](figures/historical_paired_intervals.png) | 逐视图区间，未调整多重比较 |
| 分周 | [Validation 主案例分周](figures/weekly_coverage_delta.png) | 首次符合资格周和各周分母 |
""",encoding="utf-8")


def git_preparation(out,scripts):
    (out / "GITHUB_PREP.md").write_text("""# GitHub 提交准备

## 建议纳入 Git

按照 [明细](suggested_git_files.txt) 精确暂存。包括独立目录的源代码、规范、README、固定依赖、精简表、四个封存模型和图。目录内的 .gitattributes 固定交付文件字节，便于不同平台检出后复核 SHA-256。模型文本约 3.4 MB，保留四份便于完整复现历史对照。新模型与各阶段本地副本的字节相同，Git 建议仅保留精简交付副本。

建议提交说明为 `feat(member_c): add order-weighted classification and top-k optimization study`。

## 建议留在本地或按小组权限用于 Release

- `runs/stages_10_12/predictions/` 中的 20 份完整评分及原始 score seal 检查点。
- `runs/stages_6_9/` 的完整模拟视图、逐单换位、逐单 Bootstrap 和原子缓存。
- 历史与验证逐单文件、候选全量表、大型数据和中间特征。目录路径、生成命令和哈希保留在复现说明。
- 运行日志和完整本地冻结信息仅按小组需要分享，其中有本机路径。

## 仅本地输入及环境

- 原始 LaDe-P 上海数据、A 数据包、临时文件、虚拟环境和机器特定配置。
- `input_manifest.json` 及其校验文件由本地数据路径生成，精简交付保留相对路径及内容指纹。
- 既有归档原模型与历史产物继续保存在原目录。

本次只准备本地文件和提交建议。
""",encoding="utf-8")
    files=[s.name for s in scripts]+[
        ".gitignore",".gitattributes","README.md","PHASE1.md","STAGES_2_5.md","STAGES_6_9.md",
        "experiment_plan.json","experiment_plan.sha256","requirements-model.txt","requirements-corruption.txt"]
    files += ["delivery/"+p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()]
    files += ["delivery/suggested_git_files.txt","delivery/CHECKSUMS.sha256"]
    (out / "suggested_git_files.txt").write_text("\n".join(
        "member_c/topk_optimization/"+p for p in sorted(set(files)))+"\n",encoding="utf-8")


def build(out,run,paths,components,figures,test,bench,frozen,scripts,readme,alternate):
    inputs=manifested_inputs(paths)
    stress=read_json(STRESS / "reports/summary.json")
    select=read_json(FIT / "results/selection.json")
    case=read_json(STRESS / "cases/cases.json")
    boundary=read_json(STRESS / "boundary_summary/boundary_summary.json")
    copy_group(out,run / "frozen","01_protocol",["experiment_plan.json","selection.json"])
    copy_group(out,HERE,"01_protocol",["experiment_plan.sha256"])
    copy_group(out,run / "score_seal","01_protocol",["score_seal.json"])
    shutil.copyfile(run / "outcome_gate/outcomes.json",out / "01_protocol/outcome_gate.json")
    source=run / "frozen/freeze.json"
    write_json(out / "01_protocol/frozen_models.json",{
        **frozen,"environments":{k:public_environment(v) for k,v in frozen["environments"].items()},
        "model_file_base":"delivery","original_local_freeze_sha256":sha256(source)})
    write_json(out / "01_protocol/input_fingerprints.json",inputs)
    copy_group(out,run / "frozen","", [x["file"] for x in frozen["models"].values()])
    copy_group(out,FIT / "results","02_validation",["window_audits.json","training_summary.json",
                 "validation_by_seed.csv","validation_aggregate.csv","historical_refits.json","model_comparisons.csv"])
    base=read_json(PHASE1 / "baselines/reproduction.json")
    write_json(out / "02_validation/baseline_reproduction.json",{
        k:base[k] for k in ("candidate_rows","known_late_orders","ordered_key_sha256","clean_and_mixed_outcomes_identical")} | {
        "models":{m:{"score_comparison":v["score_comparison"],"budgets":v["budgets"],
                     "complete_grader_json_matches_archive":v["complete_grader_json_matches_archive"]}
                  for m,v in base["models"].items()}})
    copy_group(out,STRESS / "reports","03_stress",["complete_stress.csv","stress_mean_range.csv",
               "weighted_vs_enhanced_mean_range.csv","clean_drop_by_seed.csv","worst_week_by_model.csv",
               "worst_scenario_by_model.csv","tradeoff_views.csv","summary.json"])
    copy_group(out,STRESS / "stress","03_stress",["stress_weekly.csv"])
    copy_group(out,run / "test_summary","04_historical",[
        "historical_test.json","historical_test_all.csv","historical_test_K10.csv","historical_test_archived_reference.csv",
        "historical_test_pairs.csv","historical_test_pair_weeks.csv","historical_test_weekly.csv"])
    copy_group(out,STRESS / "cases","05_diagnostics",["cases.json","slot_10_cases.csv","slot_10_neighbors.csv",
               "mechanism_summary.csv","training_exposure.csv"])
    copy_group(out,STRESS / "boundary_summary","05_diagnostics",["boundary_summary.json","boundary_aggregate.csv",
               "boundary_by_seed.csv"])
    for name in ("paired_by_view.csv","paired_weeks.csv"):
        shutil.copyfile(STRESS / "paired_summary" / name,out / "05_diagnostics" / ("validation_"+name))
    copy_group(out,run / "benchmark","06_runtime",["inference_benchmark.csv"])
    write_json(out / "06_runtime/inference_benchmark.json",
               {**bench,"environment":public_environment(bench["environment"])})
    (out / "figures").mkdir()
    for image in figures:
        shutil.copyfile(image,out / "figures" / image.name)
    documents(out,test,stress,select,bench,case,boundary,len(inputs["files"]))
    write_json(out / "DELIVERY_RECEIPT.json",{
        "plan_sha256":frozen["plan_sha256"],"score_seal_sha256":test["score_seal_sha256"],
        "historical_budget_rows":60,"historical_pair_groups":15,"source_checkpoints":components,
        "source_scripts_parsed":len(scripts),"figure_count":len(figures),
        "readme_sha256":hashlib.sha256(readme.encode("utf-8")).hexdigest()})
    git_preparation(out,scripts)
    if alternate:
        (out / "ROOT_README_REBUILT.md").write_bytes(readme.encode("utf-8"))
    digests=[f"{sha256(f)}  {f.relative_to(out).as_posix()}" for f in sorted(out.rglob("*")) if f.is_file()]
    (out / "CHECKSUMS.sha256").write_text("\n".join(digests)+"\n",encoding="utf-8")


def atomic_source(path,text):
    with NamedTemporaryFile(dir=path.parent,prefix=".publish-",delete=False) as stream:
        stream.write(text.encode("utf-8"))
        temporary=Path(stream.name)
    temporary.replace(path)


def check_delivery(target,readme_path,readme):
    verified_checkpoint(target)
    for line in (target / "CHECKSUMS.sha256").read_text(encoding="utf-8").splitlines():
        wanted,name=line.split("  ",1)
        if sha256(target / name)!=wanted:
            raise ValueError("Packaged checksum mismatch")
    receipt=read_json(target / "DELIVERY_RECEIPT.json")
    if sha256(readme_path)!=receipt["readme_sha256"] or readme_path.read_bytes()!=readme.encode("utf-8"):
        raise ValueError("Final README differs from actual packaged results")
    prefix="member_c/topk_optimization/delivery/"
    for logical in (target / "suggested_git_files.txt").read_text(encoding="utf-8").splitlines():
        path=(target / logical.removeprefix(prefix) if logical.startswith(prefix)
              else HERE.parent.parent / logical)
        if not path.is_file():
            raise ValueError(f"Git recommendation references missing file: {logical}")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("run",type=Path)
    p.add_argument("--verify-only",action="store_true")
    p.add_argument("--output",type=Path,help="Optional fresh delivery directory directly under the final run")
    args=p.parse_args()
    run=args.run.resolve()
    if run.parent!=HERE / "runs" or run.name in ("phase1","stages_2_5","stages_6_9"):
        raise ValueError("Use the independent final run")
    target=args.output.resolve() if args.output else DELIVERY
    alternate=target!=DELIVERY
    if alternate and (target.parent!=run or (target.exists() and not (target/"DELIVERY_RECEIPT.json").is_file())):
        raise ValueError("Optional output must be a fresh directory directly under the final run")
    readme_path=target/"ROOT_README_REBUILT.md" if alternate else HERE/"README.md"
    logging.basicConfig(level=logging.INFO,format="%(asctime)s %(levelname)s %(message)s")
    context=preflight()
    plan,h,paths,env,_,_,_,_,_=context
    components,test,bench,frozen,scripts,figures=validate(run,plan,h,paths)
    stress=read_json(STRESS / "reports/summary.json")
    select=read_json(FIT / "results/selection.json")
    readme=root_readme(test,stress,select,bench)
    if not args.verify_only:
        if not (HERE / "PHASE1.md").exists():
            shutil.copyfile(HERE / "README.md",HERE / "PHASE1.md")
        sig={"plan":h,"environment":env,"components":components,
             "source_code":code_hashes("publish_final.py","final_delivery_summary.py","final_docs.py","audit_support.py")}
        checkpoint(target,{**sig,"alternate":alternate},
                   lambda out:build(out,run,paths,components,figures,test,bench,frozen,scripts,readme,alternate))
        if not alternate:
            atomic_source(HERE / "README.md",readme)
            ignore=HERE / ".gitignore"
            prior=ignore.read_text(encoding="utf-8")
            required=["/runs/","/.venv/","/input_manifest.json","/input_manifest.sha256","/delivery/checkpoint.json"]
            additions=[line for line in required if line not in prior.splitlines()]
            if additions:
                atomic_source(ignore,prior.rstrip()+"\n\n# Local data paths, model runs and caches\n"+"\n".join(additions)+"\n")
    check_delivery(target,readme_path,readme)
    print(f"Verified local final delivery: {len(scripts)} Python scripts, {len(figures)} figures, "
          f"{test['budget_records']} formal results, {test['case_count']} paired analyses.",flush=True)


if __name__=="__main__":
    main()
