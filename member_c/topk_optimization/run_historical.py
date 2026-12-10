"""Stages 10–11 using the selected, verified Window 2 model artifacts."""

import argparse
import logging
from pathlib import Path

from audit_support import HERE
from historical_freeze import freeze, preflight, score
from historical_replay import run_replay
from historical_timing import run_timing


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run",type=Path)
    parser.add_argument("--through",choices=("freeze","score","replay","benchmark"),default="benchmark")
    args=parser.parse_args()
    run=args.run.resolve()
    if run.parent!=(HERE / "runs").resolve() or run.name in ("phase1","stages_2_5","stages_6_9"):
        raise ValueError("Use a separate direct run directory")
    run.mkdir(exist_ok=True)
    logging.basicConfig(level=logging.INFO,format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.StreamHandler(),logging.FileHandler(run/"historical.log",encoding="utf-8")])
    try:
        context=preflight()
        plan, h, paths, _, _, graders, _, _, accepted=context
        logging.info("Verified frozen validation checkpoints (%d), models, input fingerprints and selection",len(accepted))
        freeze(run,*context)
        if args.through!="freeze":
            score(run,plan,h,paths,graders)
        if args.through in ("replay","benchmark"):
            run_replay(run,plan,h,paths,graders)
        if args.through=="benchmark":
            run_timing(run,plan,h,paths)
    except Exception:
        logging.exception("Historical Test stopped at the failed stage; prior checkpoints were preserved")
        raise


if __name__=="__main__":
    main()
