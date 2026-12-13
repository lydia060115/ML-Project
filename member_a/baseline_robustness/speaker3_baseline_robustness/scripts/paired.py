import pandas as pd,numpy as np
def paired(al, ref, labels, k, name, comparator, view):
    late=labels[labels.late.fillna(False)].set_index("order_id")
    a_hit=late.index.isin(al.loc[al.late,"order_id"])
    b_hit=late.index.isin(ref.loc[ref.late,"order_id"])
    day=(late.first_snapshot-pd.Timestamp("2022-09-25").value//10**9)//86400
    totals=np.bincount(day,minlength=37)
    changes=np.bincount(day,weights=a_hit.astype(int)-b_hit.astype(int),minlength=37)
    rng=np.random.default_rng(42)
    starts=rng.integers(0,37,size=(5000,6))
    indices=((starts[:,:,None]+np.arange(7))%37).reshape(5000,-1)[:,:37]
    values=100*changes[indices].sum(axis=1)/totals[indices].sum(axis=1)
    lo,hi=np.quantile(values,[.025,.975])
    return dict(scenario=view,K=k,model=name,comparator=comparator,new_hits=int((a_hit&~b_hit).sum()),lost_hits=int((~a_hit&b_hit).sum()),net_hits=int(a_hit.sum()-b_hit.sum()),common_hits=int((a_hit&b_hit).sum()),common_misses=int((~a_hit&~b_hit).sum()),gain_pp=100*(a_hit.sum()-b_hit.sum())/len(late),lower95_pp=lo,upper95_pp=hi,delta_alerts=len(al)-len(ref))
