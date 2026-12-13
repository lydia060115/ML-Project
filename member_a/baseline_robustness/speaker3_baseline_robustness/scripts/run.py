from pathlib import Path
import os,sys,json,io,zipfile,hashlib,joblib,sklearn
import pandas as pd,numpy as np
import pickup_benchmark as a,pickup_pilot as p
os.chdir(Path(__file__).resolve().parents[1])
H=Path('../Hybrid-ML/member_hybrid').resolve()
sys.path.insert(0,str(H))
import sources as s
D=Path('source_data')
z=zipfile.ZipFile(s.archive())
sha=lambda b:hashlib.sha256(b).hexdigest()
t=pd.read_parquet(s.BINPUT/'clean/train_snapshots.parquet')
assert t.snapshot.max()<a.VALIDATION_START.timestamp() and not t[p.NUMERICAL].isna().any().any()
med=t[p.NUMERICAL].median()
m=p.make_pipeline(p.ColumnTransformer([('numeric',p.StandardScaler(),p.NUMERICAL),('region',p.OneHotEncoder(handle_unknown='ignore'),['region_id'])]),p.LogisticRegression(max_iter=300))
with p.threadpool_limits(limits=4):m.fit(t,t.late)
joblib.dump((med,m),D/'lr.joblib')
audit=dict(commits=s.REV,train_rows=len(t),median=med.to_dict(),params=m.get_params(),sklearn=sklearn.__version__,iterations=m[-1].n_iter_.tolist(),views={})
del t
rows=[]
for split,views,N,O,L in [('test',['clean','mixed','noise_only','missing_only','outage_only'],2600831,332319,8170),('validation',['clean','mixed'],2568244,323731,7218)]:
 for v in views:
  def read(kind):
   f=f'{split}_{kind}.parquet'
   return z.read(v+'/'+f) if split=='test' else (s.BINPUT/('clean' if v=='clean' else 'corrupted')/f).read_bytes()
  b,l=read('snapshots'),read('outcomes')
  x,y=[pd.read_parquet(io.BytesIO(q)) for q in (b,l)]
  keys=a.SNAPSHOT_KEYS
  assert (len(x),x.order_id.nunique(),len(y),y.late.sum())==(N,O,O,L) and not x.duplicated(keys).any()
  c=a.score_context(x,y)
  if v=='clean':base=c.copy();lab=y.copy()
  pd.testing.assert_frame_equal(c,base);pd.testing.assert_frame_equal(y,lab)
  rec=audit['views'][split+v]=dict(snapshot_sha=sha(b),outcome_sha=sha(l),rows=N,orders=O,late=L,missing=int(x.waiting.isna().sum()),dates=str(pd.to_datetime(x.snapshot.agg(['min','max']),unit='s')))
  x[p.NUMERICAL]=x[p.NUMERICAL].fillna(med)
  with p.threadpool_limits(limits=4):lr=m.predict_proba(x)[:,1]
  ed=-x.remaining.to_numpy()
  if v=='clean':ref=ed.copy()
  assert np.array_equal(ed,ref)
  x[keys].assign(EDF=ed,LR=lr).to_parquet(D/f'{split}_{v}.parquet',index=False)
  for k in a.BUDGETS:
   for name,score in [('EDF',ed),('LR',lr)]:
    al,_=a.select_alerts(c,score,k)
    digest=sha(pd.util.hash_pandas_object(al[keys],index=False).values.tobytes())
    rec[name+str(k)]=digest
    if name=='EDF':assert digest==audit['views'][split+'clean'][name+str(k)]
    r=a.stats(al,L)
    rows.append(dict(split=split,scenario=v,K=k,model=name,identified_late=r['identified_late'],coverage_pct=100*r['known_late_coverage'],precision_pct=100*r['known_alert_precision'],alerts=len(al),early_pct=100*(al.late & al.remaining.ge(60)).sum()/L,median_lead_minutes=r['median_lead_minutes']))
    if k==10:
     print(rows[-1],flush=True)
     if v=='mixed' and split=='test':al.to_parquet(D/(name+'_alerts.parquet'))
   pd.DataFrame(rows).to_csv(D/'baseline.csv',index=False)
   (D/'audit.json').write_text(json.dumps(audit,default=str,indent=2))

