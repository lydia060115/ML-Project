"""Four-thread rotating Mixed-candidate inference benchmark."""

import ctypes
import hashlib
import os
import platform
from statistics import median
from time import perf_counter
from zipfile import ZipFile

import lightgbm as lgb
import numpy as np

from audit_support import ordered_key_hash, read_json, sha256, write_json
from fit_optimization import features
from historical_freeze import from_zip, read_seal
from optimization_support import checkpoint, code_hashes
from stress_support import csv_out, verified_checkpoint


def hardware():
    memory = None
    cpu = platform.processor() or platform.machine()
    if os.name == "nt":
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
            cpu = winreg.QueryValueEx(key, "ProcessorNameString")[0]
        class Memory(ctypes.Structure):
            _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32),
                        ("phys_total", ctypes.c_uint64), ("rest", ctypes.c_uint64*6)]
        status = Memory()
        status.length = ctypes.sizeof(status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            memory = status.phys_total
    elif hasattr(os,"sysconf"):
        memory = os.sysconf("SC_PAGE_SIZE")*os.sysconf("SC_PHYS_PAGES")
    if memory is None:
        raise ValueError("Unable to measure physical memory")
    return {"cpu":cpu,"logical_processors":os.cpu_count(),"physical_memory_bytes":memory,
            "os":platform.platform(),"architecture":platform.machine()}


def benchmark(out, run, plan, frozen, archive_path, s):
    bench = plan["benchmark"]
    count = bench["historical_or_frozen_mixed_rows"]
    threads = bench["threads"]
    fixed_names = plan["layout"]["features"]
    with ZipFile(archive_path) as archive:
        source, digest = from_zip(archive,"mixed/test_snapshots.parquet")
    if digest!=s["scenarios"]["mixed"]["input_sha256"] or len(source)<count:
        raise ValueError("Benchmark source does not match the sealed Mixed scenario")
    indices = np.linspace(0,len(source)-1,count,dtype=np.int64)
    sample = source.iloc[indices].reset_index(drop=True)
    sample.to_parquet(out / "benchmark_input.parquet",index=False)
    boosters = {m:lgb.Booster(model_file=str(run / "frozen" / spec["file"])) for m,spec in frozen["models"].items()}
    def predict(name, rows):
        x = features(rows, fixed_names, frozen["models"][name]["region_categories"])
        return boosters[name].predict(x,num_threads=threads,validate_features=True)

    ordered = list(boosters)
    measurements = {m:[] for m in ordered}
    rotation = []
    for m in ordered:
        predict(m,sample.iloc[:bench["warmup_rows"]])
    for n in range(bench["repeats"]):
        rotated = ordered[n:]+ordered[:n]
        rotation.append(rotated)
        for model in rotated:
            start = perf_counter()
            predictions = predict(model,sample)
            elapsed = perf_counter()-start
            if not np.isfinite(predictions).all():
                raise ValueError("Benchmark produced a nonfinite score")
            measurements[model].append(elapsed)
    records = []
    for m in ordered:
        train = frozen["models"][m]
        seconds=median(measurements[m])
        records.append({"model":m, "trees":boosters[m].num_trees(), "model_bytes":train["model_bytes"],
                        "model_sha256":train["model_sha256"], "training_seconds":train["train_seconds"],
                        "measurement_1_seconds":measurements[m][0], "measurement_2_seconds":measurements[m][1],
                        "measurement_3_seconds":measurements[m][2], "median_seconds":seconds,
                        "snapshots_per_second":len(sample)/seconds})
    csv_out(out / "inference_benchmark.csv",records)
    write_json(out / "inference_benchmark.json",{
        "models":records,"period":"Historical Test","hardware":hardware(),"environment":frozen["environments"]["model"],
        "rows":len(sample),"threads":threads,"warmup_rows":bench["warmup_rows"],"rotation":rotation,
        "mixed_source_sha256":digest,"sample_parquet_sha256":sha256(out / "benchmark_input.parquet"),
        "sample_keys_sha256":ordered_key_hash(sample),"indices_sha256":hashlib.sha256(indices.astype("<i8").tobytes()).hexdigest(),
        "timed_operations":"Feature projection, native missing-value validation, categorical conversion, and LightGBM predict call.",
        "untimed_operations":"File I/O, model loading, sampling and post-predict finite score check.",
        "sample_weight":"Order weights were applied at fit time. All four inference paths use the same seven features.",
    })


def run_timing(run,plan,h,paths):
    verified_checkpoint(run / "test_summary")
    verified_checkpoint(run / "frozen")
    frozen=read_json(run / "frozen" / "freeze.json")
    archive=paths["a_historical_archive"]
    seal,seal_hash=read_seal(run,frozen,h,archive)
    sig={"plan":h,"seal":seal_hash,"environment":frozen["environments"]["model"],"hardware":hardware(),
         "model_hashes":{m:x["model_sha256"] for m,x in frozen["models"].items()},
         "code":code_hashes("historical_timing.py","fit_optimization.py","historical_freeze.py")}
    checkpoint(run / "benchmark",sig,lambda out:benchmark(out,run,plan,frozen,archive,seal))
