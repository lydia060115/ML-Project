"""English presentation figures and editable architecture diagram."""
from pathlib import Path
import xml.etree.ElementTree as ET
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch
from sources import HERE, read

OUT=HERE/"figures"
MODELS=["B0","B4","order_weighted","Hybrid 1"]
LABEL={"order_weighted":"Weighted C","Hybrid 1":"Hybrid 1","B0":"B0","B4":"B4"}
COLOR={"B0":"#87949c","B4":"#245387","order_weighted":"#926126","Hybrid 1":"#008575"}
VIEWS=["clean","noise_only","missing_only","outage_only","mixed"]
SHORT=["Clean","Noise","Missing","Outage","Mixed"]
NOTE="Shanghai Historical Test  ·  25 Sep – 31 Oct 2022  ·  8,170 eligible late orders"
def chart(title,ylabel,subtitle,wide=False):
    f,ax=plt.subplots(figsize=(9.2 if wide else 8,4.8))
    f.subplots_adjust(left=.115,right=.965,top=.77,bottom=.18)
    f.text(.05,.94,title,fontsize=17,fontweight="bold",color="#173146",va="top")
    f.text(.05,.85,subtitle,fontsize=9,color="#4a616f")
    ax.set_ylabel(ylabel)
    ax.spines[["top","right"]].set_visible(False)
    ax.grid(axis="y",alpha=.18)
    ax.set_axisbelow(True)
    return f,ax
def save(f,name):
    f.savefig(OUT/(name+".png"),dpi=175,bbox_inches="tight",facecolor="white")
    plt.close(f)
def lines(ax,model,x,y):
    ax.plot(x,y,marker="o",ms=4,color=COLOR[model],label=LABEL[model],lw=2 if model=="Hybrid 1" else 1.45)
def legend(ax):
    ax.legend(frameon=False,ncol=4,fontsize=9,loc="best")
def architecture():
    labels=["Current region / round\nFull candidate pool","B4 dual ETA\nETA − deadline horizon","Order-weighted C\nLate probability","Within-round\npercentile ranks","Weighted sum\nFrozen alpha","A replay\nDeduplicate + backfill"]
    xy=[(0,1),(2,2),(2,0),(4,1),(6,1),(8,1)]
    edges=[(0,1),(0,2),(1,3),(2,3),(3,4),(4,5)]
    mx=ET.Element("mxfile",host="app.diagrams.net")
    root=ET.SubElement(ET.SubElement(ET.SubElement(mx,"diagram",name="Hybrid 1"),"mxGraphModel"),"root")
    ET.SubElement(root,"mxCell",id="0")
    ET.SubElement(root,"mxCell",id="1",parent="0")
    fig,ax=plt.subplots(figsize=(12,3.5))
    ax.set(xlim=(-.15,10),ylim=(-.1,3.05),aspect="auto")
    ax.axis("off")
    for i,((x,y),label) in enumerate(zip(xy,labels)):
        face=["#f0f3f5","#e6eff7","#f5ecdc","#e1f1ee","#e1f1ee","#f0f3f5"][i]
        n=ET.SubElement(root,"mxCell",id=str(i+2),parent="1",vertex="1",value=label.replace("\n","<br>"),style=f"rounded=1;html=1;whiteSpace=wrap;fillColor={face};strokeColor=#496677;fontSize=15;")
        ET.SubElement(n,"mxGeometry",x=str(110*x+20),y=str(100*(2-y)+20),width="182",height="64",attrib={"as":"geometry"})
        ax.add_patch(FancyBboxPatch((x,y+.15),1.65,.62,boxstyle="round,pad=.04",fc=face,ec="#496677"))
        ax.text(x+.825,y+.46,label,ha="center",va="center",fontsize=10)
    for i,(s,d) in enumerate(edges):
        n=ET.SubElement(root,"mxCell",id="edge"+str(i),parent="1",edge="1",source=str(s+2),target=str(d+2),style="endArrow=block;html=1;")
        ET.SubElement(n,"mxGeometry",relative="1",attrib={"as":"geometry"})
        x,y=xy[s]; X,Y=xy[d]
        ax.annotate("",xy=(X-.04,Y+.46),xytext=(x+1.69,y+.46),arrowprops=dict(arrowstyle="->",color="#496677"))
    ET.ElementTree(mx).write(OUT/"architecture.drawio",encoding="utf-8",xml_declaration=True)
    ax.set_title("Hybrid 1   |   From candidate scores to one alert per order",loc="left",fontweight="bold",fontsize=17)
    save(fig,"01_architecture")
def main():
    OUT.mkdir(exist_ok=True)
    architecture()
    df=pd.read_csv(HERE/"evaluation_results.csv")
    hist=df[df.model.isin(MODELS)]
    kk=hist[hist.K==10]
    mix=hist[hist.scenario=="mixed"]
    alpha=read(HERE/"model_config.json")["alpha"]
    f,ax=chart("Coverage across five input views","Order-level coverage (%)",NOTE+f"  ·  K=10  ·  α={alpha:g}")
    for m in MODELS:
        a=kk[kk.model==m].set_index("scenario").loc[VIEWS]
        lines(ax,m,SHORT,a.known_late_coverage*100)
    legend(ax); save(f,"02_scenario_coverage")
    f,ax=chart("Alert volume and late-order coverage","Order-level coverage (%)",NOTE+"  ·  Mixed  ·  observed K=5, 10, 20")
    for m in MODELS:
        a=mix[mix.model==m].sort_values("K")
        lines(ax,m,a.alerts/1000,a.known_late_coverage*100)
    ax.set_xlabel("Total alerts (thousands)"); legend(ax); save(f,"03_alert_cost")
    f,ax=chart("Sensitivity to the per-round alert budget","Order-level coverage (%)",NOTE+"  ·  Mixed  ·  one alert per order")
    for m in MODELS:
        a=mix[mix.model==m].sort_values("K")
        lines(ax,m,a.K,a.known_late_coverage*100)
    ax.set_xticks([5,10,20]); ax.set_xlabel("K alerts per region and half hour"); legend(ax); save(f,"04_budget")
    f,ax=chart("Change from clean to mixed input","Mixed − clean coverage (pp)",NOTE+"  ·  K=10  ·  same candidate keys")
    vals=kk.pivot(index="model",columns="scenario",values="known_late_coverage").loc[MODELS]
    ax.bar([LABEL[m] for m in MODELS],100*(vals.mixed-vals.clean),color=[COLOR[m] for m in MODELS]); ax.axhline(0,color="#444",lw=.7); save(f,"05_clean_to_mixed")
    v=pd.read_csv(HERE/"validation_results.csv")
    f,ax=chart("Alpha sensitivity on the two validation windows","Gain vs stronger endpoint (pp)","K=10  ·  W1 Jul 16 – Aug 19 (4,006 late)  ·  W2 Aug 20 – Sep 24 (7,218 late)")
    for (window,sc),g in v[v.scenario!="clean"].groupby(["period","scenario"]):
        h=g[g.model=="Hybrid 1"].sort_values("alpha")
        base=g[g.model.isin(["B4","order_weighted"])].known_late_coverage.max()
        ax.plot(h.alpha,100*(h.known_late_coverage-base),label=window.upper()+" "+sc,marker=".",ls="-" if sc=="mixed" else "--")
    ax.axhline(0,color="#777",lw=.8); ax.axvline(alpha,color="#555",ls=":",lw=.9); ax.set_xlabel("B4 weight α"); legend(ax); save(f,"06_alpha")
    p=pd.read_csv(HERE/"paired_comparison.csv")
    p=p[(p.K==10)&(p.model=="Hybrid 1")&(p.comparator=="B4")].set_index("scenario").loc[VIEWS]
    f,ax=chart("Hybrid 1 coverage gain over B4","Coverage difference (pp)",NOTE+"  ·  K=10  ·  paired 7-day blocks, 5,000 draws")
    ax.errorbar(SHORT,p.gain_pp,yerr=np.vstack([p.gain_pp-p.lower95_pp,p.upper95_pp-p.gain_pp]),fmt="o",capsize=5,color=COLOR["Hybrid 1"])
    ax.axhline(0,color="#666",lw=.8); save(f,"07_paired_gain")
    er=pd.read_csv(HERE/"mixed_order_errors.csv")
    masks=er[[n+"_snapshot" for n in ("B4","order_weighted","Hybrid 1")]].notna()
    combos=["".join("1" if i else "0" for i in row) for row in masks.itertuples(index=False,name=None)]
    counts=pd.Series(combos).value_counts()
    f,ax=chart("Which late orders did each model identify?","Late orders (log scale)",NOTE+"  ·  Mixed, K=10  ·  exact disjoint groups",True)
    lookup={"111":"All three","110":"B4 + C","101":"B4 + Hybrid","011":"C + Hybrid","100":"B4 only","010":"C only","001":"Hybrid only","000":"None"}
    x=np.arange(8); y=counts.reindex(lookup,fill_value=0).to_numpy()
    ax.bar(x,y,color="#347a80"); ax.set_yscale("log"); ax.set_ylim(.65,max(y)*3)
    ax.set_xticks(x,lookup.values(),rotation=18,ha="right")
    for i,n in enumerate(y): ax.text(i,max(1,n)*1.14,str(n),ha="center",fontsize=8)
    save(f,"08_overlap")
    w=pd.read_csv(HERE/"weekly_results.csv")
    f,ax=chart("Weekly coverage by first-eligibility cohort","Cohort coverage (%)","Mixed, K=10  ·  Shanghai Historical Test  ·  last cohort contains two days")
    for m in MODELS:
        a=w[(w.K==10)&(w.scenario=="mixed")&(w.model==m)]
        lines(ax,m,[d[5:]+"\n(n="+str(n)+")" for d,n in zip(a.week,a.known_late)],a.coverage*100)
    ax.set_xlabel("Cohort start and number of known late orders"); legend(ax); save(f,"09_weekly")
    f,ax=chart("Full-view scoring cost","Elapsed seconds","Historical Mixed  ·  2,600,831 candidates  ·  4 CPU threads  ·  excludes replay and file I/O")
    a=kk[kk.scenario=="mixed"].set_index("model").loc[MODELS]
    bars=ax.bar([LABEL[m] for m in MODELS],a.score_seconds,color=[COLOR[m] for m in MODELS]); ax.bar_label(bars,fmt="%.1f")
    ax.set_ylim(0,1.17*a.score_seconds.max()); save(f,"10_inference")
if __name__=="__main__": main()
