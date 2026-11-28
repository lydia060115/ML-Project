"""Basic-first insertion with optional exact/adaptive local fallback and risk confirmation."""
from collections import Counter,defaultdict
from dataclasses import asdict
from time import perf_counter

import paths
from enhanced import cheapest, pool
from eta import predict, predicted_start, risk
from joint import Joint, apply_joint
from online import State, apply, event_risks, public_state, ticks
from policy import Proposal, choose
from replay import Block, simulate
from risk_trigger import Confirmation, forecasts
from search import scan


def standard_risks(public,donor):
    forecast=predict(public,donor)
    return [order for order in donor["pending_ids"] if risk(
        public,order,predicted_start(public,donor,forecast,order))]


def add_profile(profile,values):
    for name,amount in values.items():
        profile[name]+=amount


def execute(case,event,*,method=None,confirm=False,collect_snapshots=0):
    """Policy actions depend only on public_state, shared ETA, and earlier ticks."""
    state=State(simulate(case.instance,case.routes,Block.from_event(event)))
    moves,timings,decisions,searches,requests,snapshots=[],[],[],[],[],[]
    counts=Counter()
    profile=defaultdict(float)
    confirmation=Confirmation()

    def transfer(current,public,donor,order,candidate,label):
        source=donor["vehicle_id"]
        recipient=candidate["receiver_id"]
        before_r=pool(public)[recipient]
        old=predict(public,donor)
        at=public["as_of"]
        op=candidate.get("operation")
        if op:
            proposal=Joint(current.revision,order,source,recipient,candidate["insert_at"],op,
                           candidate["from_index"],candidate["to_index"])
        else:
            proposal=Proposal(current.revision,order,source,recipient,candidate["insert_at"])
        start=perf_counter()
        updated=apply_joint(current,at,proposal) if op else apply(current,at,proposal)
        profile["state_update_seconds"]+=perf_counter()-start
        forecast=public_state(updated,at)
        after=pool(forecast)[recipient]
        log={**asdict(proposal),"decided_at":at,"new_revision":updated.revision,"phase":label,
             "predicted_service_before":old.starts[order],
             "predicted_service_after":candidate["projected_target_start"],
             "extra_remaining_distance":candidate["distance_delta"],
             "receiver_pending_before":before_r["pending_ids"],"receiver_pending_after":after["pending_ids"],
             "receiver_locked":before_r["locked_ids"]}
        moves.append(log)
        counts[label+"_actions"]+=1
        return updated

    for at in ticks(event):
        started=perf_counter()
        diagnostic_before=profile['risk_diagnostic_seconds']
        public=public_state(state,at)
        source=public["events"][-1]["affected_vehicle_id"]
        donor=pool(public)[source]
        initial_locked=list(donor["locked_ids"])
        if confirm:
            confirmation.observe_tick(public,donor)
        logs={}
        def admissible(public,donor,order):
            if not confirm:
                return True
            revision=public["state_revision"]
            key=(order,revision)
            if key in logs:
                return logs[key]["decision"]!="WAIT_FOR_SECOND_TICK"
            std,short=forecasts(public,donor)
            info=confirmation.classify(public,donor,order,std,short)
            logs[key]={"order":order,"revision":revision,"locked":order in donor["locked_ids"],**info}
            if info["decision"]=="WAIT_FOR_SECOND_TICK" and order in donor["pending_ids"]:
                start=perf_counter()
                _,choices,_=choose(public,donor,order)
                profile["risk_diagnostic_seconds"]+=perf_counter()-start
                logs[key]["feasible_simple_when_waiting"]=sum(c["feasible"] for c in choices)
            return info["decision"]!="WAIT_FOR_SECOND_TICK"
        def best_simple(public,donor,order):
            start=perf_counter()
            _,candidates,best=choose(public,donor,order)
            profile["simple_assessment_seconds"]+=perf_counter()-start
            counts["simple_positions"]+=len(candidates)
            counts["simple_feasible_positions"]+=sum(c["feasible"] for c in candidates)
            if confirm and (order,public["state_revision"]) in logs:
                log=logs[order,public["state_revision"]]
                log["feasible_simple_when_allowed"]=sum(c["feasible"] for c in candidates)
            return best

        # Match the Phase 2 one-pass order. Do not revisit an earlier failure in this first pass.
        basic_started=perf_counter()
        original=event_risks(public,donor)
        for order,_ in original:
            public=public_state(state,at)
            donor=pool(public)[source]
            prediction=predict(public,donor)
            if not risk(public,order,predicted_start(public,donor,prediction,order)):
                continue
            permitted=admissible(public,donor,order)
            if order not in donor["pending_ids"] or order in state.transferred or not permitted:
                continue
            chosen=best_simple(public,donor,order)
            if chosen:
                state=transfer(state,public,donor,order,chosen,"simple")
        profile["basic_pass_seconds"]+=perf_counter()-basic_started

        if method is not None:
            joint_started=perf_counter()
            while True:
                public=public_state(state,at)
                donor=pool(public)[source]
                remaining=[order for order in standard_risks(public,donor)
                           if order not in state.transferred and admissible(public,donor,order)]
                changed=False
                # Complete any newly feasible ordinary insertion before any local move.
                for order in remaining:
                    chosen=best_simple(public,donor,order)
                    if chosen:
                        state=transfer(state,public,donor,order,chosen,"simple_refresh")
                        changed=True
                        break
                if changed:
                    continue
                for order in remaining:
                    counts["joint_search_calls"]+=1
                    choices,receivers,stats,times,_=scan(public,donor,order,method)
                    counts.update(stats)
                    add_profile(profile,times)
                    record={"at":at,"revision":state.revision,"source":source,"order":order,
                            "receivers":receivers,"feasible":choices}
                    searches.append(record)
                    if method=="adaptive" and any(r["exhausted"] and r["cap"]<200 for r in receivers):
                        requests.append((public,source,order,record))
                    if len(snapshots)<collect_snapshots:
                        snapshots.append({"public":public,"source":source,"order":order})
                    if not choices:
                        continue
                    counts["joint_calls_feasible"]+=1
                    state=transfer(state,public,donor,order,cheapest(choices),"joint")
                    changed=True
                    break
                if not changed:
                    break
            profile["fallback_seconds"]+=perf_counter()-joint_started
        timing=perf_counter()-started-(profile['risk_diagnostic_seconds']-diagnostic_before)
        timings.append(timing)
        decisions.append({"at":at,"revision":state.revision,"event_type":public["events"][-1]["event_type"],
                          "initial_locked":initial_locked,"confirmation":list(logs.values())})
    return {"state":state,"moves":moves,"timings":timings,"decisions":decisions,
            "searches":searches,"counts":dict(counts),"profile":dict(profile),
            "requests":requests,"snapshots":snapshots}
