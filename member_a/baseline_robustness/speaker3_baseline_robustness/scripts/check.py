from pathlib import Path
import os,json,sys,zipfile,hashlib,subprocess,platform,importlib.metadata as meta
import pandas as pd,numpy as np
from PIL import Image
os.chdir(Path(__file__).resolve().parents[1])
D=Path('source_data');H=Path('../Hybrid-ML/member_hybrid').resolve();sys.path.insert(0,str(H))
import sources as s
r=pd.read_csv('baseline_robustness_results.csv')
assert len(r)==168 and not r.isna().any().any() and not r.duplicated(['model','scenario','K','split']).any()
assert (r.groupby(['split','scenario','K']).size()==8).all()
assert np.allclose(r.coverage_pct,r.identified_late*100/np.where(r.split=='test',8170,7218))
ar=json.loads((D/'A_validation_metrics.json').read_text(encoding='utf-8-sig'))['baselines']
for n,m in [('EDF','earliest_deadline'),('LR','logistic_regression')]:
 for row in r[(r.split=='validation')&(r.scenario=='clean')&(r.model==n)].itertuples():
  a=ar[m][str(row.K)]
  assert row.identified_late==a['identified_late'] and row.alerts==a['alerts'] and np.isclose(row.precision_pct,100*a['known_alert_precision'])
sha=lambda b:hashlib.sha256(b).hexdigest()
for n,v in json.loads((D/'A_input_files.json').read_text(encoding='utf-8-sig')).items():
 if n in ['train_snapshots.parquet','validation_snapshots.parquet','validation_outcomes.parquet']:assert sha((s.BINPUT/'clean'/n).read_bytes())==v['sha256']
with zipfile.ZipFile(s.archive()) as z:
 for n in z.namelist():
  if n.endswith('corruption_manifest.json'):
   assert json.loads(z.read(n).decode('utf-8-sig'))['config']['seed']==20261124
   (D/n.replace('/','_')).write_bytes(z.read(n))
for f in Path('figures').glob('*.png'):
 assert Image.open(f).info['dpi'][0]>=300 and f.with_suffix('.pdf').read_bytes().startswith(b'%PDF') and '<svg' in f.with_suffix('.svg').read_text(encoding='utf8')
with zipfile.ZipFile('Speaker3_Baseline_Robustness.docx') as z:
 assert z.testzip() is None and len([n for n in z.namelist() if n.startswith('word/media/')])==5
print('168 unique rows, 21 complete cells, archived clean validation counts and precision, input hashes, seeds, figures and DOCX passed')
(D/'environment.txt').write_text(platform.python_version()+'\n'+'\n'.join(n+'=='+meta.version(n) for n in ['numpy','pandas','scikit-learn','pyarrow','matplotlib','joblib','threadpoolctl'])+'\nlightgbm==4.6.0\npython-docx (separate reporting runtime)')
(D/'SHA256SUMS.txt').write_text('\n'.join(sha(f.read_bytes())+'  '+f.as_posix() for f in sorted([*D.glob('*'),*Path('scripts').glob('*.py'),*Path('.').glob('*.csv'),*Path('figures').glob('*')]) if f.is_file() and f.name!='SHA256SUMS.txt'))

