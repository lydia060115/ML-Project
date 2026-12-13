"""Two nominal hold hypotheses from observable state, with distinct-tick confirmation."""
from eta import predicted_start, project, predict, risk


def forecasts(public,donor):
    standard=predict(public,donor)
    short=standard
    if donor["phase"]=="blocked":
        short=project(public["nodes"],donor["vehicle_id"],donor["position"]["node_id"],
                      public["as_of"]+10,donor["onboard_load"],donor["pending_ids"])
    return standard,short


class Confirmation:
    def __init__(self):
        self.last_time=None
        self.current=set()
        self.previous=set()

    def observe_tick(self,public,donor):
        at=public["as_of"]
        if self.last_time==at:
            return
        if self.last_time is not None and at<self.last_time:
            raise ValueError("Risk confirmation requires monotonic observation ticks")
        self.previous=self.current
        standard,_=forecasts(public,donor)
        self.current={order for order in donor["remaining_route"] if order and
                      risk(public,order,predicted_start(public,donor,standard,order))}
        self.last_time=at

    def classify(self,public,donor,order,standard,short):
        predicted=predicted_start(public,donor,standard,order)
        short_start=predicted_start(public,donor,short,order)
        eligible=risk(public,order,predicted)
        decision="NO_RISK"
        if eligible:
            if donor["phase"]!="blocked":
                decision="RELEASED_RISK"
            elif risk(public,order,short_start):
                decision="HIGH_CONFIDENCE"
            elif order in self.previous and order in self.current:
                decision="CONFIRMED_UNCERTAIN"
            else:
                decision="WAIT_FOR_SECOND_TICK"
        return {"decision":decision,"standard_start":predicted,"short_start":short_start,
                "previous_risk":order in self.previous,"initial_tick_risk":order in self.current}
