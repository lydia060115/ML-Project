"""Run validation cells, freeze weights, then seal and replay historical scores."""
import argparse
import gc
import io
from time import perf_counter
import zipfile
from prepare import *
from eta_candidate import batched_eta, component_eta, read_booster
from models import predict_eta
from fusion import RoundRanks

VIEWS=["clean","noise_only","missing_only","outage_only","mixed"]
GIT_B = pd.read_csv(bfile("top10/results/validation_comparison.csv"))
GIT_C = pd.read_csv(cfile("delivery/02_validation/validation_by_seed.csv"))
def input_frame(split,view):
    if split=="test":
        with zipfile.ZipFile(archive()) as z:
            return pd.read_parquet(io.BytesIO(z.read(view+"/test_snapshots.parquet")))
    return pd.read_parquet(CACHE/split/(view+".parquet"))
def score_view(split,view, frame, names):
    info = read(CACHE/"models.json")
    window = "w2" if split=="test" else split
    result, times = {},{}
    def model(name):
        entry = info[window+"/"+name]
        return read_booster(check(entry["path"],entry["sha256"]))
    for name in names:
        t=perf_counter()
        if name=="EDF":
            s=-frame.remaining.to_numpy(dtype=float)
        elif name=="Logistic":
            train = pd.read_parquet(CACHE/"w1/train_snapshots.parquet" if split=="w1" else BINPUT/"clean/train_snapshots.parquet")
            s = a.logistic_scores(train,frame)
        elif name=="B4":
            components = [(m,model(m)) for m in ("edge_mean","edge_schedule_median")]
            t=perf_counter()
            eta = batched_eta(frame,lambda block:sum(component_eta(m,n,block) for n,m in components)*0.5)
            s=eta-frame.remaining.to_numpy()
        elif name in ("B0","B2"):
            m=model(name)
            t=perf_counter()
            s=batched_eta(frame,lambda block:predict_eta(m,block,validate=False))-frame.remaining.to_numpy()
        else:
            m=model(name)
            t=perf_counter()
            s=batched_eta(frame,lambda block:m.predict(cf.features(block,m.feature_name(),m.pandas_categorical[0]),validate_features=True,num_threads=4))
            if (s.min()<0 or s.max()>1):
                raise ValueError("C scores are outside the probability range")
        times[name]=perf_counter()-t
        if s.shape!=(len(frame),) or not np.isfinite(s).all(): raise ValueError(name+" produced invalid scores")
        result[name]=s
    return result,times

def metrics(ctx, labels, scores, k):
    alerts,_=a.select_alerts(ctx,scores,k)
    hits=alerts[alerts.late]
    denom=int(labels.late.sum())
    if not alerts.order_id.is_unique: raise ValueError("duplicate alert")
    m=a.stats(alerts,denom)
    m.update(known_late=denom,early_hit_count=int((hits.remaining>=60).sum()),known_nonlate_alerts=int((alerts.label_known & ~alerts.late).sum()))
    m["early_coverage"]=m["early_hit_count"]/denom
    return m,alerts

def validate_reference(split,view,name,m):
    if view not in ("clean","noise","mixed"):
        return
    scenario={"clean":"clean","noise":"noise_only","mixed":"mixed_corruption"}[view]
    if name in ("B0","B2","B4"):
        ref=GIT_B[(GIT_B.period=={"w1":"early","w2":"original"}[split])&(GIT_B.scenario==scenario)&(GIT_B.seed==(0 if view=="clean" else SEEDS[split]))&(GIT_B.model==("edge_blend" if name=="B4" else name))]
    elif name in ("order_weighted","original","enhanced"):
        ref=GIT_C[(GIT_C.window=="window_"+split[-1])&(GIT_C.scenario==scenario)&(GIT_C.model==name)&(GIT_C.K==10)&(GIT_C.seed.fillna(0)==(0 if view=="clean" else SEEDS[split]))]
    else: return
    if len(ref)!=1 or any(int(ref.iloc[0][f])!=m[f] for f in ("alerts","identified_late","alerts_with_unknown_outcome")):
        raise ValueError(f"{split}/{view}/{name} disagrees with GitHub: ours {m}, released {ref.to_dict('records')}")

def valid_cell(split,view):
    target=CACHE/split/(view+"_grid.json")
    sig={"protocol":sha(HERE/"experiment_protocol.md"),"fusion":sha(HERE/"fusion.py"),"models":sha(CACHE/"models.json"),"view":sha(CACHE/split/(view+".parquet")),"labels":sha(CACHE/split/"labels.parquet")}
    if target.exists() and read(target)["signature"]==sig: return read(target)["rows"]
    frame=input_frame(split,view)
    lbl=pd.read_parquet(CACHE/split/"labels.parquet")
    ctx=a.score_context(frame,lbl)
    if not ctx[KEY].equals(frame[KEY]): raise ValueError("A context changed order")
    names=["B4","order_weighted","B0","B2","EDF"]
    if split=="w2": names+=["original","enhanced"]
    if view in ("clean","noise"): names+=["Logistic"]
    scores,times=score_view(split,view,frame,names)
    ranks=RoundRanks(frame[KEY],{k:scores[k] for k in ("B4","order_weighted")})
    rows=[]
    ends={}
    def record(name,alpha,m):
        rows.append(dict(period=split,scenario=view,K=10,model=name,alpha=alpha,candidate_rows=len(ctx),candidate_orders=len(lbl),**m))
    for name,s in scores.items():
        m,al=metrics(ctx,lbl,s,10)
        validate_reference(split,view,name,m)
        record(name,None,m)
        if name in ("B4","order_weighted"): ends[name]=al[KEY].reset_index(drop=True)
    for j in range(11):
        m,al=metrics(ctx,lbl,ranks.blend(j),10)
        if j in (0,10):
            raw=ends["B4" if j==10 else "order_weighted"]
            pd.testing.assert_frame_equal(al[KEY].reset_index(drop=True),raw,check_exact=True)
        record("Hybrid 1",j/10,m)
    dump(target,dict(signature=sig,rows=rows,times=times))
    print(split,view,"complete; endpoints exact",flush=True)
    return rows

def validate():
    rows=[row for split in SEEDS for view in ("clean","noise","mixed") for row in valid_cell(split,view)]
    df=pd.DataFrame(rows)
    df.to_csv(HERE/"validation_results.csv",index=False)
    base=df[df.model.isin(["B4","order_weighted"])].groupby(["period","scenario"]).known_late_coverage.max()
    cand=df[df.model=="Hybrid 1"].copy()
    cand["gain_pp"]=100*(cand.known_late_coverage-base.reindex(pd.MultiIndex.from_frame(cand[["period","scenario"]])).to_numpy())
    choices=[]
    for alpha, g in cand.groupby("alpha"):
        stress=g[g.scenario!="clean"]
        choices.append(dict(alpha=alpha,worst_pp=stress.gain_pp.min(),mean_pp=stress.gain_pp.mean(),clean_min_pp=g[g.scenario=="clean"].gain_pp.min(),precision=stress.known_alert_precision.mean(),early=stress.early_coverage.mean(),mean_alerts=stress.alerts.mean()))
    table=pd.DataFrame(choices)
    table["qualifies"]=(table.worst_pp>=0)&(table.mean_pp>0)&(table.clean_min_pp>=-.5)&table.alpha.between(.1,.9)
    table.to_csv(HERE/"alpha_selection.csv",index=False)
    interior=table[table.alpha.between(.1,.9)].sort_values(["qualifies","worst_pp","mean_pp","precision","early","mean_alerts","alpha"],ascending=[False,False,False,False,False,True,False])
    eligible=interior[interior.clean_min_pp>=-.5]
    best=(eligible if len(eligible) else interior).iloc[0]
    cfg=dict(method="within-round percentile midrank fusion",alpha=float(best.alpha),recommended_validation_policy="Hybrid 1" if best.qualifies else "B4",challenger_status="selected" if best.qualifies else "diagnostic only",base_models=read(HERE/"input_audit.json")["models"],features=FEATURES,scoring="B ETA - remaining; C late probability; A global deduplication and backfill",seed=42,validation_seeds=SEEDS,protocol_sha256=sha(HERE/"experiment_protocol.md"),validation_sha256=sha(HERE/"validation_results.csv"),fusion_sha256=sha(HERE/"fusion.py"),replay_sha256=sha(Path(a.__file__)),inference_sha256=sha(HERE/"experiment.py"))
    dump(HERE/"model_config.json",cfg)
    (HERE/"model_config.sha256").write_text(sha(HERE/"model_config.json")+"  model_config.json\n")
    print("Frozen:",cfg["alpha"],cfg["recommended_validation_policy"],flush=True)
if __name__=="__main__": validate()
