"""Rebuild W1's eligible pool and just one missing fixed C fit."""
import time
from types import SimpleNamespace
import numpy as np
import pandas as pd
from sources import *
setup()
import pickup_benchmark as a
import make_corrupted_pickup_dataset as gen
import fit_optimization as cf
from audit_support import ordered_key_hash
from models import INPUT_COLUMNS
from run_sensitivity import ValidationCorruptor, scenario_grid

KEY = a.SNAPSHOT_KEYS
PLAN = read(cfile("experiment_plan.json"))
FINGER = read(cfile("delivery/01_protocol/input_fingerprints.json"))["files"]
AUDITS = read(cfile("delivery/02_validation/window_audits.json"))
SEEDS = {"w1":20261127, "w2":20261124}
FEATURES = PLAN["layout"]["features"]
PACKED = HERE/"models/window_1"

def early_file(name, external):
    shipped = PACKED/(name+".txt")
    return shipped if shipped.is_file() else external

def checked_model_sources():
    b = read(bfile("top10/results/training.json"))["model_hashes"]
    paths = {}
    for name in ("edge_mean","edge_schedule_median"):
        paths["w1/"+name] = check(early_file(name, EARLY/"early"/(name+".txt")), b["early/"+name+".txt"])
        paths["w2/"+name] = check(bfile("top10/results/"+name+".txt"), b["original/"+name+".txt"])
    for name in ("B0","B2"):
        paths["w1/"+name] = check(early_file(name, EARLY/("early_"+name+".txt")), b["early_"+name+".txt"])
    paths["w2/B0"] = gitfile("b","member_b/final project/part_b/group_validation/results/B_model.txt")
    paths["w2/B2"] = bfile("B_robust_model.txt")
    for name, record in read(cfile("delivery/01_protocol/frozen_models.json"))["models"].items():
        if name != "lambdarank":
            paths["w2/"+name] = check(cfile("delivery/models/"+name+".txt"),record["model_sha256"])
    paths["w2/without_workload"] = gitfile("d","member_d/latest_c/order_weighted_without.txt")
    return paths

def main():
    t = time.perf_counter()
    models = checked_model_sources()
    files = dict(raw_shanghai=RAW,clean_train=BINPUT/"clean/train_snapshots.parquet",clean_validation=BINPUT/"clean/validation_snapshots.parquet",clean_outcomes=BINPUT/"clean/validation_outcomes.parquet",mixed_validation=BINPUT/"corrupted/validation_snapshots.parquet",mixed_outcomes=BINPUT/"corrupted/validation_outcomes.parquet",mixed_flags=BINPUT/"corrupted/validation_corruption_flags.parquet")
    for key,path in files.items():
        check(path,FINGER[key]["sha256"])
    check(archive(), FINGER["a_historical_archive"]["sha256"])
    clean_train = pd.read_parquet(files["clean_train"])
    early = clean_train.snapshot + np.rint(clean_train.pickup_eta_target*60) < pd.Timestamp("2022-07-16").timestamp()
    train = clean_train.loc[early].reset_index(drop=True)
    del clean_train
    if len(train)!=AUDITS[0]["train_rows"] or ordered_key_hash(train)!=AUDITS[0]["train_key_sha256"]:
        raise ValueError("W1 training projection differs from C audit")
    folder = CACHE/"w1"
    folder.mkdir(exist_ok=True)
    train_file = folder/"train_snapshots.parquet"
    train.to_parquet(train_file,index=False)
    raw = a.observed_orders(RAW,pd.Timestamp("2022-08-20"))
    w1, labels, notes = a.build_candidates(raw,pd.Timestamp("2022-07-16"),pd.Timestamp("2022-08-20"))
    a.attach_workload(w1,raw,pd.Timestamp("2022-07-16"),pd.Timestamp("2022-08-20"))
    if train.order_id.isin(labels.order_id).any() or ordered_key_hash(w1)!=AUDITS[0]["validation_key_sha256"]:
        raise ValueError("W1 split audit failed")
    config = read(BINPUT/"corrupted/corruption_manifest.json")["config"]
    out = folder/"mixed_train"
    out.mkdir(exist_ok=True)
    cfg = SimpleNamespace(**config)
    gen.corrupt_split(train_file,raw.set_index("order_id").courier_id,out,"train",cfg)
    mixed = pd.read_parquet(out/train_file.name)
    if not train[KEY+["late"]].equals(mixed[KEY+["late"]]):
        raise ValueError("Training identity/label mismatch")
    summary = next(m for m in read(cfile("delivery/02_validation/training_summary.json")) if m["window"]=="window_1" and m["model"]=="order_weighted")
    order = train.sort_values(KEY,kind="stable").index
    x = cf.features(mixed.loc[order],FEATURES,summary["region_categories"])
    y = train.loc[order,"late"].to_numpy(dtype="int32")
    weights, _ = cf.order_weights(train.loc[order,"order_id"])
    if x.isna().sum().to_dict()!=summary["missing_by_feature"] or ordered_key_hash(train.loc[order])!=summary["ordered_key_sha256"]:
        raise ValueError("C W1 ordered training input differs from release")
    recipe = next(r for r in PLAN["training"]["models"] if r["id"]=="order_weighted")
    modelpath = folder/"order_weighted.txt"
    import lightgbm as lgb
    from tempfile import TemporaryDirectory
    if not modelpath.exists() and (PACKED/"order_weighted.txt").is_file():
        modelpath.write_bytes(check(PACKED/"order_weighted.txt",summary["model_sha256"]).read_bytes())
    if modelpath.exists():
        booster = lgb.Booster(model_str=modelpath.read_text(encoding="utf-8"))
    else:
        fitted,_ = cf.fitting(PLAN,recipe,x,y,weights,None)
        booster = fitted.booster_
    with TemporaryDirectory() as tmp:
        saved = Path(tmp)/"model.txt"
        booster.save_model(saved)
        check(saved,summary["model_sha256"])
        modelpath.write_bytes(saved.read_bytes())
    models["w1/order_weighted"]=modelpath
    del train,mixed,x,booster
    for split in SEEDS:
        folder = CACHE/split
        folder.mkdir(exist_ok=True)
        if split=="w1":
            clean, ids = w1[INPUT_COLUMNS],w1[KEY+["courier_id"]]
            labels.to_parquet(folder/"labels.parquet",index=False)
        else:
            clean = pd.read_parquet(files["clean_validation"])
            ids = pd.read_parquet(files["mixed_flags"],columns=KEY+["courier_id"])
            pd.read_parquet(files["clean_outcomes"]).to_parquet(folder/"labels.parquet",index=False)
        if ordered_key_hash(clean)!=AUDITS[int(split[-1])-1]["validation_key_sha256"]:
            raise ValueError("Validation pool key mismatch")
        clean.to_parquet(folder/"clean.parquet",index=False)
        sim = ValidationCorruptor(clean,ids,gen)
        for case in scenario_grid():
            if case.scenario not in ("noise_only","mixed_corruption"):
                continue
            if case.severity!="moderate" and case.scenario!="mixed_corruption":
                continue
            view,_,_,_ = sim.generate(case,SEEDS[split])
            name = "noise" if case.scenario=="noise_only" else "mixed"
            if split=="w2" and case.severity=="moderate" and name=="mixed":
                pd.testing.assert_frame_equal(view,pd.read_parquet(files["mixed_validation"]),check_exact=True)
            suffix = "" if case.severity=="moderate" else "_"+case.severity
            view.to_parquet(folder/(name+suffix+".parquet"),index=False)
    model_info = {k:{"path":str(v),"sha256":sha(v),"bytes":v.stat().st_size} for k,v in models.items()}
    dump(CACHE/"models.json",model_info)
    dump(HERE/"input_audit.json",{"github":REV,"inputs":{k:sha(v) for k,v in files.items()},"windows":AUDITS,"historical_archive":sha(archive()),"models":{k:{a:b for a,b in v.items() if a!="path"} for k,v in model_info.items()},"w1_c_release_hash":summary["model_sha256"],"w1_c_refit_hash":sha(modelpath),"training_rows":summary["rows"],"preparation_seconds":time.perf_counter()-t})
    print("Prepared both windows; W1 C byte parity:",sha(modelpath)==summary["model_sha256"],flush=True)
if __name__=="__main__":
    main()
