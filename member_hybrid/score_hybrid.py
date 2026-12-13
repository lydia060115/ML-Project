"""Apply the frozen rank fusion to two keyed, precomputed Parquet score files."""
import argparse
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import numpy as np
import pandas as pd
from fusion import KEY, RoundRanks
from sources import HERE, read, check

def align(pool,path,column):
    frame=pd.read_parquet(path,columns=KEY+[column])
    if len(frame)!=len(pool) or frame[KEY].isna().any().any() or frame.duplicated(KEY).any():
        raise ValueError(f"Incomplete, duplicated or null keys in {path}")
    if not frame[KEY].equals(pool):
        frame=pool.merge(frame,on=KEY,how="left",sort=False,validate="one_to_one")
    values=frame[column].to_numpy(dtype=float,na_value=np.nan)
    if not np.isfinite(values).all(): raise ValueError(f"Missing key or non-finite score in {path}")
    return values

def score(pool_path,b_path,c_path,out,b_column="score",c_column="score"):
    cfg=read(check(HERE/"model_config.json",(HERE/"model_config.sha256").read_text().split()[0]))
    check(HERE/"fusion.py",cfg["fusion_sha256"])
    if out.exists(): raise FileExistsError(f"Choose a new output file: {out}")
    pool=pd.read_parquet(pool_path,columns=KEY)
    if pool.empty or pool[KEY].isna().any().any() or pool.duplicated(KEY).any():
        raise ValueError("Invalid canonical candidate pool")
    b=align(pool,b_path,b_column)
    c=align(pool,c_path,c_column)
    if np.any((c<0)|(c>1)): raise ValueError("C must contain probabilities")
    scores=RoundRanks(pool,{"B4":b,"order_weighted":c}).blend(round(10*cfg["alpha"]))
    out.parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as tmp:
        staged=Path(tmp)/"scores.parquet"
        pool.assign(score=scores).to_parquet(staged,index=False)
        # Match B's portable, no-overwrite export. Some Windows installations
        # cannot create hard links; rename is atomic on this same volume and
        # raises if the destination already exists.
        if os.name == "nt":
            staged.rename(out)
        else:
            os.link(staged,out)

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for arg in ("pool","b","c","output"): p.add_argument(arg,type=Path)
    p.add_argument("--b-column",default="score")
    p.add_argument("--c-column",default="score")
    args=p.parse_args()
    score(args.pool,args.b,args.c,args.output,args.b_column,args.c_column)
