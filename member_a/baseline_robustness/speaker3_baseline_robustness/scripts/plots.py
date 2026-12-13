import os
from pathlib import Path
os.chdir(Path(__file__).resolve().parents[1])
import matplotlib as mpl
mpl.use('Agg')
import matplotlib.pyplot as plt,pandas as pd
plt.rcParams.update({'font.family':'Times New Roman','font.size':16,'axes.spines.top':False,'axes.spines.right':False,'pdf.fonttype':42})
p=pd.read_csv('historical_test_comparison.csv',index_col=0)
m=pd.read_csv('mixed_comparison.csv',index_col=0)
colors=['#4D4D4D','#B3B3B3','#355C7D','#8B9BA8','#B85C38','#A4A4A4','#6B8068','#854C59']
N=list(p.index);L=['Logistic + imputation' if n=='LR' else n for n in N]
def start(title):
 global f,a
 f,a=plt.subplots(figsize=(11,5.9),layout='constrained')
 a.set_title(title,loc='left',pad=16,fontsize=20)
 a.set_axisbelow(True)
def save(n):
 for ext in ['png','pdf','svg']:f.savefig('figures/'+n+'.'+ext,dpi=330)
 plt.close(f)
def dot(i,x,y):
 a.scatter(x,y,s=140,marker='os^DvPhX'[i],color=colors[i],edgecolors='black',linewidths=.7,zorder=4)
start('Mixed corruption   /   Historical test, K = 10')
order=sorted(range(8),key=lambda i:p.mixed.iloc[i])
for j,i in enumerate(order):
 x=p.mixed.iloc[i];dot(i,x,j);a.text(x+.06,j,f'{x:.2f}%',va='center')
a.set(yticks=range(8),yticklabels=[L[i] for i in order],xlabel='Known late orders covered (%)',xlim=(92,95.6),ylim=(-.6,7.6))
a.grid(axis='x',alpha=.25);save('1_mixed')
for full in [False,True]:
 start('Coverage under five conditions   /   Historical test, K = 10')
 for i,n in enumerate(N):
  if not full and i in [3,6]:continue
  a.plot(['Clean','Noise','Missing','Outage','Mixed'],p.loc[n],label=L[i],color=colors[i],marker='os^DvPhX'[i],mec='black',mew=.5,ms=9,lw=2.2,ls=['-','--','-.',':'][i%4])
 a.legend(loc='center left',bbox_to_anchor=(1,0.5),frameon=False,fontsize=14);a.set_ylabel('Coverage (%)');a.grid(axis='y',alpha=.25);save('2_all' if full else '2_scenarios')
start('Change from clean to mixed   /   Historical test, K = 10')
for i,x in enumerate(p.mixed-p.clean):
 a.barh(i,x,color=colors[i],edgecolor='black',lw=.6,hatch=['','//','..','xx'][i%4])
 a.text(x-.012,i,f'{x:.3f}',ha='right',va='center')
a.axvline(0,color='black');a.set(yticks=range(8),yticklabels=L,xlim=(-.78,.08),xlabel='Mixed minus clean coverage (percentage points)');a.invert_yaxis();save('3_change')
start('Coverage and alert volume   /   Mixed historical test, K = 10')
for i,(dx,dy) in enumerate([(-25,-28),(-112,22),(-100,0),(34,-26),(-55,27),(28,0),(28,0),(28,0)]):
 x=m.alerts.iloc[i]/1000;y=p.mixed.iloc[i];dot(i,x,y)
 a.annotate(L[i],(x,y),xytext=(dx,dy),textcoords='offset points',va='center',arrowprops=dict(arrowstyle='-',lw=.8,shrinkB=9))
a.set(xlabel='Total alerts (thousands)',ylabel='Coverage (%)',xlim=(175,188),ylim=(91.85,95.45));a.grid(alpha=.2);save('4_cost')

