import os,sys,io,zipfile,shutil,json,subprocess
from pathlib import Path
import pandas as pd,numpy as np
import pickup_benchmark as a
from paired import paired
os.chdir(Path(__file__).resolve().parents[1])
D=Path('source_data');H=Path('../Hybrid-ML/member_hybrid').resolve();S=Path('../speaker3_visualization/source_data')
sys.path.insert(0,str(H))
import sources as s
names={'B0':'B0','B2':'B2','B4':'B4','original':'Original C','enhanced':'Enhanced C','order_weighted':'Order-weighted C'}
M=['EDF','LR',*names.values()]
V=['clean','noise_only','missing_only','outage_only','mixed']
b=pd.read_csv(D/'baseline.csv')
parts=[b]
for split,file in [('test','evaluation_results.csv'),('validation','validation_results.csv')]:
 shutil.copy(H/file,D)
 f=pd.read_csv(D/file);f=f[f.model.isin(names)].copy()
 if split=='validation':
  f=f[(f.period=='w2')&f.scenario.isin(['clean','mixed'])]
  for v,folder in [('clean','clean'),('mixed','corrupted')]:
   pd.testing.assert_frame_equal(pd.read_parquet(H/f'cache/w2/{v}.parquet'),pd.read_parquet(s.BINPUT/folder/'validation_snapshots.parquet'),check_exact=True)
 f['split']=split;f.model=f.model.map(names)
 for col,src in zip(['coverage_pct','precision_pct','early_pct'],['known_late_coverage','known_alert_precision','early_coverage']):f[col]=100*f[src]
 parts.append(f[b.columns])
r=pd.concat(parts,ignore_index=True)
t=r[r.split=='test'];q=t[t.K==10]
old=pd.read_csv(S/'historical.csv').replace({'Refit Original C':'Original C','Refit Enhanced C':'Enhanced C','Weighted C':'Order-weighted C'})
idx=['model','scenario','K'];cols=list(b.columns[4:])
u=t[t.model.isin(names.values())].set_index(idx)
assert len(u)==90 and np.allclose(u[cols],old.set_index(idx).loc[u.index,cols])
def save(d,file,index=True):d.to_csv(file+'.csv',index=index,encoding='utf-8-sig')
mix=q[q.scenario=='mixed'].set_index('model').loc[M,cols]
for n in M[:2]:mix['gain_vs_'+n+'_pp']=mix.coverage_pct-mix.loc[n,'coverage_pct']
save(mix,'mixed_comparison')
with zipfile.ZipFile(s.archive()) as z:
 y=pd.read_parquet(io.BytesIO(z.read('mixed/test_outcomes.parquet')))
 x=pd.read_parquet(io.BytesIO(z.read('mixed/test_snapshots.parquet')))
scores=pd.read_parquet(H/'cache/historical/mixed/scores.parquet')
assert x[a.SNAPSHOT_KEYS].equals(scores[a.SNAPSHOT_KEYS])
c=a.score_context(x,y);pairs=[]
for n in ['B4','order_weighted']:
 al,_=a.select_alerts(c,scores[n],10)
 assert (len(al),al.late.sum())==tuple(mix.loc[names[n],['alerts','identified_late']])
 al.to_parquet(D/(n+'_alerts.parquet'))
 for ref in M[:2]:pairs.append(paired(al,pd.read_parquet(D/(ref+'_alerts.parquet')),y,10,names[n],ref,'mixed'))
save(pd.DataFrame(pairs),'paired_comparison',False)
print(pairs,flush=True)
assert len(t)==120 and not r.duplicated(['split']+idx).any()
p=q.pivot(index='model',columns='scenario',values='coverage_pct').loc[M,V]
save(p,'historical_test_comparison');save(p.sub(p.clean,axis=0)[V[1:]],'robustness_degradation')
v=r[(r.split=='validation')&(r.K==10)].pivot(index='model',columns='scenario',values='coverage_pct').loc[M]
assert np.allclose(v.clean.iloc[:2],[6660/7218*100,6733/7218*100])
save(v,'validation_comparison')
r['source']=np.where(r.model.isin(M[:2]),'baseline.csv',np.where(r.split=='test','evaluation_results.csv','validation_results.csv'))
save(r,'baseline_robustness_results',False)
for path in [S/'historical.csv',S/'B4_vs_B0_intervals.csv',S/'weighted_vs_enhanced.csv',H/'cache/models.json',H/'model_config.json',s.BINPUT/'corrupted/corruption_manifest.json',s.BINPUT/'clean/A_metrics.json',s.cfile('delivery/01_protocol/frozen_models.json'),s.bfile('top10/results/validation_comparison.csv')]:shutil.copy(path,D)
for f in ['results/A_validation_metrics.json','data_manifests/test_manifest.json','data_manifests/A_input_files.json']:
 (D/Path(f).name).write_bytes(subprocess.check_output(['git','-c','safe.directory='+s.REPO.as_posix(),'-C',str(s.REPO),'show',s.REV['a']+':member_a/code/member_a/'+f]))

