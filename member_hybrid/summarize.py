"""Summarize observed policy operating points and disjoint retrospective order groups."""
import pandas as pd
from sources import HERE

def main():
    overall=pd.read_csv(HERE/"evaluation_results.csv")
    comparisons=[]
    for view,group in overall.groupby("scenario"):
        for h in group[group.model=="Hybrid 1"].itertuples():
            for ref in ("B0","B4","order_weighted"):
                choices=group[group.model==ref].copy()
                choices["distance"]=(choices.alerts-h.alerts).abs()
                best=choices.sort_values(["distance","K"]).iloc[0]
                comparisons.append(dict(scenario=view,hybrid_K=h.K,baseline=ref,baseline_K=int(best.K),hybrid_alerts=h.alerts,baseline_alerts=int(best.alerts),alert_gap_pct=100*(h.alerts/best.alerts-1),coverage_difference_pp=100*(h.known_late_coverage-best.known_late_coverage)))
    pd.DataFrame(comparisons).to_csv(HERE/"nearest_alert_cost.csv",index=False)
    orders=pd.read_csv(HERE/"mixed_order_errors.csv")
    b,c,h=[orders[n+"_snapshot"].notna() for n in ("B4","order_weighted","Hybrid 1")]
    groups={"All late":b|~b,"B4 only vs C":b&~c,"C only vs B4":c&~b,"Both bases miss":~b&~c,"New vs B4":h&~b,"Lost vs B4":b&~h,"New vs both bases":h&~b&~c}
    rows=[]
    for name,mask in groups.items():
        group=orders[mask]
        rows.append(dict(group=name,orders=len(group),hybrid_hits=int(h[mask].sum()),**{key:int(group[key].sum()) for key in orders if "ever_" in key}))
    pd.DataFrame(rows).to_csv(HERE/"error_summary.csv",index=False)
if __name__=="__main__": main()
