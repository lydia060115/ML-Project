"""Freeze-checked retrospective evaluation, paired bootstrap and workload ablations."""
from experiment import *
from datetime import timedelta
from collections import defaultdict

PAIRS={"Hybrid 1":("B4","order_weighted"),"B0 + weighted C":("B0","order_weighted"),"B4 + original C":("B4","original"),"B4 + enhanced C":("B4","enhanced"),"B4 + C without workload":("B4","without_workload")}
def frozen():
    expected=(HERE/"model_config.sha256").read_text().split()[0]
    config=read(check(HERE/"model_config.json",expected))
    for f,key in (("experiment.py","inference_sha256"),("fusion.py","fusion_sha256"),("experiment_protocol.md","protocol_sha256"),("validation_results.csv","validation_sha256")):
        check(HERE/f,config[key])
    return config
def seal_views(config):
    paths={}
    keys_hash=None
    for view in VIEWS:
        f=input_frame("test",view)
        h=ordered_key_hash(f)
        if len(f)!=2600831 or f[KEY].isna().any().any() or f.duplicated(KEY).any() or (keys_hash and h!=keys_hash):
            raise ValueError("Historical candidate contract failed")
        keys_hash=h
        folder=CACHE/"historical"/view
        folder.mkdir(parents=True,exist_ok=True)
        dst=folder/"scores.parquet"
        meta=folder/"seal.json"
        signature={"freeze":sha(HERE/"model_config.json"),"archive":sha(archive()),"ordered_keys":h,"scorer":sha(HERE/"experiment.py"),"historical":sha(Path(__file__))}
        if meta.exists() and read(meta)["signature"]==signature:
            check(dst,read(meta)["sha256"])
        else:
            names=["B0","B2","B4","original","enhanced","order_weighted","without_workload","EDF"]
            if view in ("clean","noise_only"): names.append("Logistic")
            scores,times=score_view("test",view,f,names)
            archived={"B0":bfile("test/submissions/"+("B_test_scores.parquet" if view=="clean" else f"B0_test_{view}_scores.parquet")),
                      "B2":bfile(f"test/submissions/B2_test_{view}_scores.parquet")}
            if view=="mixed":
                archived["B4"]=bfile("top10/test/B4_test_mixed_scores.parquet")
            for name,path in archived.items():
                old=pd.read_parquet(path)
                if not old[KEY].equals(f[KEY]):
                    if len(old)!=len(f) or old.duplicated(KEY).any(): raise ValueError("Archived candidate mismatch")
                    old=f[KEY].merge(old,on=KEY,validate="one_to_one",how="left",sort=False)
                np.testing.assert_array_equal(old.score.to_numpy(),scores[name])
                scores[name]=old.score.to_numpy()
            f[KEY].assign(**scores).to_parquet(dst,index=False)
            dump(meta,dict(signature=signature,sha256=sha(dst),times=times,rows=len(f),reused_scores={n:sha(p) for n,p in archived.items()}))
        paths[view]=read(meta)
        print("Sealed historical scores",view,flush=True)
    dump(HERE/"historical_score_seal.json",paths)
    return paths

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
def weekly_metrics(al,labels):
    start=pd.Timestamp("2022-09-25").value//10**9
    cohort=labels.set_index("order_id").first_snapshot
    hits=al[al.late]
    late=labels[labels.late.fillna(False)]
    out=[]
    for i in range(0,37,7):
        lo=start+i*86400
        hi=start+min(i+7,37)*86400
        issue=al[al.snapshot.between(lo,hi,inclusive="left")]
        count=int(late.first_snapshot.between(lo,hi,inclusive="left").sum())
        found=int(hits.order_id.map(cohort).between(lo,hi,inclusive="left").sum())
        out.append(dict(week=pd.Timestamp(lo,unit="s").date().isoformat(),known_late=count,cohort_hits=found,coverage=found/count if count else None,issue_alerts=len(issue),issue_hits=int(issue.late.sum()),known_issue_alerts=int(issue.label_known.sum()),known_nonlate_alerts=int((issue.label_known&~issue.late).sum())))
    return out
def error_cases(alerts,frame,labels,scores,outage,alpha):
    keys=["B4","order_weighted","Hybrid 1"]
    late=labels[labels.late.fillna(False)].set_index("order_id")[["first_snapshot","region_id"]].copy()
    for name in keys:
        selected=alerts[name]
        first=selected[selected.late].set_index("order_id")
        late[name+"_snapshot"]=first.snapshot
        issued=frame.order_id.map(selected.set_index("order_id").snapshot)
        available=frame.loc[issued.isna()|frame.snapshot.le(issued),KEY].copy()
        available["score"]=scores[name][available.index]
        available=available.sort_values(["snapshot","region_id","score","order_id"],ascending=[True,True,False,True])
        groups=available.groupby(KEY[:2],sort=False)
        band=groups.cumcount().between(7,11)&groups.order_id.transform("size").gt(10)
        late[name+"_ever_rank_8_12"]=late.index.isin(available.order_id[band])
    count=frame.groupby(KEY[:2],sort=False).order_id.transform("size")
    q=float(frame.courier_open_orders.quantile(.75))
    c=float(count.quantile(.75))
    masks={"outage":outage,"high_workload":frame.courier_open_orders>=q,"high_competition":count>=c,"missing_workload":frame.courier_open_orders.isna()}
    for name,mask in masks.items(): late["ever_"+name]=late.index.isin(frame.order_id[mask])
    late.to_csv(HERE/"mixed_order_errors.csv")
    return dict(workload_row_q75=q,candidate_count_row_q75=c,alpha=alpha,known_late=len(late))
def historical():
    cfg=frozen()
    seals=seal_views(cfg)
    with zipfile.ZipFile(archive()) as z:
        outcome=z.read("clean/test_outcomes.parquet")
        if any(z.read(view+"/test_outcomes.parquet")!=outcome for view in VIEWS):
            raise ValueError("Historical outcomes differ across views")
        labels=pd.read_parquet(io.BytesIO(outcome))
        flags=pd.read_parquet(io.BytesIO(z.read("mixed/test_corruption_flags.parquet")),columns=KEY+["continuous_outage"])
    if len(labels)!=332319 or not labels.order_id.is_unique or labels.late.sum()!=8170: raise ValueError("Historical outcome contract failed")
    brows=pd.read_csv(bfile("top10/test/comparison.csv"))
    crows=pd.read_csv(cfile("delivery/04_historical/historical_test_all.csv"))
    combined=defaultdict(list)
    for view in VIEWS:
        folder=CACHE/"historical"/view
        checkpoint=folder/"replay.json"
        if checkpoint.exists() and read(checkpoint)["seal"]==seals[view]:
            record=read(checkpoint)
        else:
            frame=input_frame("test",view)
            s=pd.read_parquet(check(folder/"scores.parquet",seals[view]["sha256"]))
            if not s[KEY].equals(frame[KEY]): raise ValueError("Sealed row order mismatch")
            ctx=a.score_context(frame,labels)
            scores={n:s[n].to_numpy() for n in s if n not in KEY}
            base_times=seals[view]["times"]
            times=dict(base_times)
            j=round(10*cfg["alpha"])
            for name,(b,c) in PAIRS.items():
                t=perf_counter()
                ranks=RoundRanks(frame[KEY],{b:scores[b],c:scores[c]})
                scores[name]=ranks.blend(j,b,c)
                times[name]=base_times[b]+base_times[c]+perf_counter()-t
            # Full sequence parity at every requested budget, including ties.
            ends=RoundRanks(frame[KEY],{n:scores[n] for n in ("B4","order_weighted")})
            record=dict(seal=seals[view],results=[],weekly=[],pairs=[])
            for k in (5,10,20):
                alerts={}
                for name,sc in scores.items():
                    m,al=metrics(ctx,labels,sc,k)
                    if name in ("B4","order_weighted"):
                        # Compare order and time for each alert via the actual A selector.
                        endpoint,_=a.select_alerts(ctx,ends.blend(10 if name=="B4" else 0),k)
                        pd.testing.assert_frame_equal(al[KEY],endpoint[KEY],check_exact=True)
                    if name in ("B0","B2","B4","original","enhanced","order_weighted"):
                        source=brows if name.startswith("B") else crows
                        r=source[(source.scenario==view)&(source.K==k)&(source.model==name)]
                        if len(r)!=1 or any(int(r.iloc[0][f])!=m[f] for f in ("identified_late","alerts")):
                            raise ValueError(f"Historical parity failed {view} {k} {name}")
                        if name in ("B0","B2","B4"):
                            for field in ("mae_minutes","rmse_minutes","eta_snapshot_count"):
                                m[field]=float(r.iloc[0][field])
                    params=dict(period="Historical Test",scenario=view,K=k,model=name)
                    record["results"].append(dict(**params,alpha=cfg["alpha"] if name in PAIRS else None,candidate_rows=len(ctx),candidate_orders=len(labels),score_seconds=times[name] if name!="Logistic" else None,**m))
                    record["weekly"].extend(dict(**params,**w) for w in weekly_metrics(al,labels))
                    alerts[name]=al[["region_id","snapshot","order_id","late","remaining","label_known"]]
                for name in ("Hybrid 1","B4"):
                    for ref in ("B0","B4","order_weighted"):
                        if name!=ref: record["pairs"].append(paired(alerts[name],alerts[ref],labels,k,name,ref,view))
                if view=="mixed" and k==10:
                    if not flags[KEY].equals(frame[KEY]): raise ValueError("Outage identity mismatch")
                    info=error_cases(alerts,frame,labels,scores,flags.continuous_outage,cfg["alpha"])
                    dump(HERE/"error_cohorts.json",info)
                print("Replayed",view,k,flush=True)
            dump(checkpoint,record)
        for key in ("results","weekly","pairs"): combined[key].extend(record[key])
    hist=pd.DataFrame(combined["results"])
    hist.to_csv(HERE/"evaluation_results.csv",index=False)
    hist[hist.model.isin([*PAIRS,"B0","B4","original","enhanced","order_weighted","without_workload"])].to_csv(HERE/"ablation_results.csv",index=False)
    pd.DataFrame(combined["weekly"]).to_csv(HERE/"weekly_results.csv",index=False)
    pd.DataFrame(combined["pairs"]).to_csv(HERE/"paired_comparison.csv",index=False)
if __name__=="__main__": historical()
