"""Verify delivery consistency, historical paired counts, ranks and weekly totals."""
from pathlib import Path
import numpy as np
import pandas as pd
from sources import HERE, CACHE, read, sha, check, dump
from fusion import RoundRanks, KEY

def main():
    h=pd.read_csv(HERE/"evaluation_results.csv")
    v=pd.read_csv(HERE/"validation_results.csv")
    p=pd.read_csv(HERE/"paired_comparison.csv")
    w=pd.read_csv(HERE/"weekly_results.csv")
    s=pd.read_csv(HERE/"validation_sensitivity.csv")
    alphas=pd.read_csv(HERE/"alpha_selection.csv")
    key=["scenario","K","model"]
    assert not h.duplicated(key).any() and set(h.K)=={5,10,20}
    policies={"B0","B2","B4","order_weighted","original","enhanced","EDF","without_workload","Hybrid 1","B4 + original C","B4 + enhanced C","B4 + C without workload","B0 + weighted C"}
    for (view,k),g in h.groupby(["scenario","K"]):
        assert set(g.model)==policies|({"Logistic"} if view in {"noise_only","clean"} else set())
    assert len(h.groupby(["scenario","K"]))==15
    assert np.allclose(h.known_late_coverage,h.identified_late/h.known_late)
    assert (h.known_nonlate_alerts+h.identified_late+h.alerts_with_unknown_outcome==h.alerts).all()
    assert np.allclose(h.known_alert_precision,h.identified_late/(h.alerts-h.alerts_with_unknown_outcome))
    assert (h.known_late==8170).all() and (h.candidate_orders==332319).all() and (h.candidate_rows==2600831).all()
    idx=h.set_index(key)
    for pair in p.itertuples():
        x=idx.loc[(pair.scenario,pair.K,pair.model)]
        y=idx.loc[(pair.scenario,pair.K,pair.comparator)]
        assert pair.net_hits==pair.new_hits-pair.lost_hits==x.identified_late-y.identified_late
        assert pair.delta_alerts==x.alerts-y.alerts
        assert pair.common_hits+pair.new_hits==x.identified_late
        assert pair.common_hits+pair.lost_hits==y.identified_late
        assert sum([pair.common_hits,pair.common_misses,pair.new_hits,pair.lost_hits])==8170
        assert np.isclose(pair.gain_pp,100*pair.net_hits/8170)
    weekly=w.groupby(key).agg({"cohort_hits":"sum","issue_alerts":"sum","known_late":"sum","week":"nunique"})
    assert (weekly.week==6).all() and (weekly.known_late==8170).all()
    np.testing.assert_array_equal(weekly.cohort_hits,idx.identified_late.reindex(weekly.index))
    np.testing.assert_array_equal(weekly.issue_alerts,idx.alerts.reindex(weekly.index))
    assert not s.duplicated(["period","scenario","K","model"]).any()
    assert len(s[s.model=="Hybrid 1"])==30
    assert len(v[v.model=="Hybrid 1"])==66 and len(alphas)==11
    cfg=read(HERE/"model_config.json")
    check(HERE/"model_config.json",(HERE/"model_config.sha256").read_text().split()[0])
    for source,keyname in [("experiment.py","inference_sha256"),("fusion.py","fusion_sha256"),("experiment_protocol.md","protocol_sha256"),("validation_results.csv","validation_sha256")]:
        check(HERE/source,cfg[keyname])
    fixed=v[(v.model=="Hybrid 1")&(v.alpha==cfg["alpha"])]
    for row in fixed.itertuples():
        entry=s[(s.model=="Hybrid 1")&(s.K==10)&(s.period==row.period)&(s.scenario==row.scenario)].iloc[0]
        assert row.identified_late==entry.identified_late and row.alerts==entry.alerts
    for f in (HERE/"models/window_1").glob("*.txt"):
        check(f,cfg["base_models"]["w1/"+f.stem]["sha256"])
    seals=read(HERE/"historical_score_seal.json")
    for view,seal in seals.items(): check(CACHE/"historical"/view/"scores.parquet",seal["sha256"])
    check(HERE/"scores/Hybrid1_historical_mixed.parquet","7879b672e3cb11d735e41799b46ffbc74e85a7233e67be392c866963252e7406")
    keys=pd.DataFrame({KEY[0]:[1,1,1,2],KEY[1]:[10,10,10,10],KEY[2]:[4,3,1,5]})
    ranks=RoundRanks(keys,{"B4":np.array([2,2,0,3]),"order_weighted":np.array([3,3,1,9])})
    np.testing.assert_allclose(ranks.blend(5),[2.5/3,2.5/3,1/3,1])
    assert len(list((HERE/"figures").glob("*.png")))==10
    dump(HERE/"verification.json",dict(validation_grid_rows=len(fixed)*11,historical_policy_rows=len(h),pairwise_rows=len(p),weekly_rows=len(w),fixed_alpha_validation_rows=len(s),historical_submissions_verified=len(seals),historical_endpoint_sequence_comparisons=30,figures=10,frozen_sha256=sha(HERE/"model_config.json"),status="passed"))
if __name__=="__main__": main()
