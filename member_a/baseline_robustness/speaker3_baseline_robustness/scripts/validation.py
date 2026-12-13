import os,sys
from pathlib import Path
os.chdir(Path(__file__).resolve().parents[1])
sys.path.insert(0,str(Path('../Hybrid-ML/member_hybrid').resolve()))
import experiment as e,pandas as pd,numpy as np
f='baseline_robustness_results.csv'
r=pd.read_csv(f);rows=[]
names=dict(B0='B0',B2='B2',B4='B4',original='Original C',enhanced='Enhanced C',order_weighted='Order-weighted C')
y=pd.read_parquet(e.BINPUT/'clean/validation_outcomes.parquet')
for v in ['clean','mixed']:
 x=e.input_frame('w2',v);c=e.a.score_context(x,y)
 scores,_=e.score_view('w2',v,x,list(names))
 for n,s in scores.items():
  for k in (10,5,20):
   z,_=e.metrics(c,y,s,k)
   row=dict(split='validation',scenario=v,K=k,model=names[n],identified_late=z['identified_late'],coverage_pct=100*z['known_late_coverage'],precision_pct=100*z['known_alert_precision'],alerts=z['alerts'],early_pct=100*z['early_coverage'],median_lead_minutes=z['median_lead_minutes'],source='validation_extra.csv')
   if k==10:
    old=r[(r.split=='validation')&(r.scenario==v)&(r.K==10)&(r.model==names[n])].iloc[0]
    assert all(np.isclose(old[j],row[j]) for j in r.columns[4:-1])
   else:rows.append(row)
  print(v,n,flush=True)
extra=pd.DataFrame(rows);extra.to_csv('source_data/validation_extra.csv',index=False)
out=pd.concat([r[r.source!='validation_extra.csv'],extra]);assert len(out)==168
out.to_csv(f,index=False,encoding='utf-8-sig')

