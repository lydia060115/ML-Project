"""Post-freeze validation checks for the chosen alpha, budget and severity."""
from historical import frozen
from experiment import *
def main():
    cfg=frozen()
    rows=[]
    for split in SEEDS:
        for view in ("clean","noise","mixed","mixed_light","mixed_heavy"):
            out=CACHE/split/(view+"_sensitivity.json")
            signature={"freeze":sha(HERE/"model_config.json"),"data":sha(CACHE/split/(view+".parquet")),"code":sha(Path(__file__))}
            if out.exists() and read(out)["signature"]==signature:
                rows+=read(out)["rows"]
                continue
            f=input_frame(split,view)
            labels=pd.read_parquet(CACHE/split/"labels.parquet")
            ctx=a.score_context(f,labels)
            names=["B4","order_weighted","B0","B2","EDF"]
            if split=="w2": names+=["original","enhanced"]
            if view in ("clean","noise"): names+=["Logistic"]
            s,_=score_view(split,view,f,names)
            ranks=RoundRanks(f[KEY],{name:s[name] for name in ("B4","order_weighted")})
            s["Hybrid 1"]=ranks.blend(round(10*cfg["alpha"]))
            cell=[]
            for k in (5,10,20):
                for name,score in s.items():
                    m,al=metrics(ctx,labels,score,k)
                    if k==10: validate_reference(split,view,name,m)
                    if name in ("B4","order_weighted") and k!=10:
                        ep,_=a.select_alerts(ctx,ranks.blend(10 if name=="B4" else 0),k)
                        pd.testing.assert_frame_equal(al[KEY],ep[KEY],check_exact=True)
                    cell.append(dict(period=split,scenario=view,K=k,model=name,**m))
            dump(out,dict(signature=signature,rows=cell))
            rows+=cell
            print(split,view,"fixed-alpha sensitivity complete",flush=True)
    pd.DataFrame(rows).to_csv(HERE/"validation_sensitivity.csv",index=False)
if __name__=="__main__": main()
