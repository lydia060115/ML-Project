"""Measure elapsed time and sampled process working set on complete historical rounds."""
import argparse
import os
import subprocess
import sys
import threading
from time import perf_counter
import psutil
from historical import frozen
from experiment import *

def measure(name):
    cfg=frozen()
    f=input_frame("test","mixed")
    by_time=f.groupby("snapshot",sort=True).size().cumsum()
    cutoff=by_time[by_time>=100000].index[0]
    f=f[f.snapshot<=cutoff].reset_index(drop=True)
    info=read(CACHE/"models.json")
    paths=[info["w2/"+n]["path"] for n in ("edge_mean","edge_schedule_median","order_weighted")]
    b=None if name=="Weighted C" else [(r,read_booster(paths[i])) for i,r in enumerate(("edge_mean","edge_schedule_median"))]
    c=None if name=="B4" else read_booster(paths[2])
    def run():
        if b:
            risk=sum(component_eta(m,n,f) for n,m in b)*.5-f.remaining.to_numpy()
        if c:
            prob=c.predict(cf.features(f,c.feature_name(),c.pandas_categorical[0]),num_threads=4,validate_features=True)
        if b and c:
            return RoundRanks(f[KEY],{"B4":risk,"order_weighted":prob}).blend(round(cfg["alpha"]*10))
        return risk if b else prob
    process=psutil.Process()
    gc.collect()
    start_rss=process.memory_info().rss
    values=[start_rss]
    stop=threading.Event()
    def sample():
        while not stop.wait(.01):
            values.append(process.memory_info().rss)
    thread=threading.Thread(target=sample)
    thread.start()
    times=[]
    try:
        for i in range(4):
            t=perf_counter()
            score=run()
            elapsed=perf_counter()-t
            if not np.isfinite(score).all(): raise ValueError("benchmark score")
            if i: times.append(elapsed)
    finally:
        stop.set()
        thread.join()
    used=[*paths[:2]] if b else []
    if c: used.append(paths[2])
    return dict(model=name,rows=len(f),rounds=f.groupby(KEY[:2]).ngroups,last_snapshot=int(cutoff),median_seconds=float(np.median(times)),seconds_3=times,model_bytes=sum(Path(p).stat().st_size for p in used),sampled_peak_process_mib=max(values)/2**20,pre_scoring_process_mib=start_rss/2**20,incremental_peak_mib=(max(values)-start_rss)/2**20,threads=4)
if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--model")
    arg=parser.parse_args()
    if arg.model:
        dump(CACHE/("benchmark_"+arg.model+".json"),measure(arg.model))
    else:
        rows=[]
        for n in ("B4","Weighted C","Hybrid 1"):
            subprocess.run([sys.executable,"-B",__file__,"--model",n],check=True)
            rows.append(read(CACHE/("benchmark_"+n+".json")))
        pd.DataFrame(rows).to_csv(HERE/"inference_benchmark.csv",index=False)
