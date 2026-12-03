"""Order-level risk fusion. Only candidate keys and contemporaneous scores enter ranks."""
import numpy as np
import pandas as pd
KEY = ["region_id","snapshot","order_id"]
class RoundRanks:
    def __init__(self, keys, scores):
        if keys.empty or keys[KEY].isna().any().any() or keys.duplicated(KEY).any():
            raise ValueError("Candidate keys must be nonempty, unique and present")
        if any(len(x)!=len(keys) or not np.isfinite(x).all() for x in scores.values()):
            raise ValueError("Every score must be aligned and finite")
        groups = keys.groupby(KEY[:2],sort=False).ngroup().to_numpy()
        self.n = np.bincount(groups)[groups]
        self.rank = {model:(2*pd.Series(np.asarray(score)).groupby(groups,sort=False).rank(method="average")).to_numpy(dtype=np.int64) for model,score in scores.items()}
    def blend(self, j, b="B4", c="order_weighted"):
        if j not in range(11):
            raise ValueError("j must be an integer in [0,10]")
        return (j*self.rank[b]+(10-j)*self.rank[c])/(20*self.n)
