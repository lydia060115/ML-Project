"""Score candidate snapshots with the frozen Member B model, with no outcomes input."""

import argparse
import hashlib
import json
from pathlib import Path

import pandas as pd

from models import HERE, INPUT_COLUMNS, load_model, predict_eta, write_scores


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshots", type=Path, help="Candidate Parquet supplied by the group")
    parser.add_argument("scores", type=Path, help="New Parquet destination for group scores")
    parser.add_argument("--config", type=Path, default=HERE / "model_config.json")
    args = parser.parse_args()
    if args.scores.exists():
        raise FileExistsError(f"Choose a new score path: {args.scores}")
    config = json.loads(args.config.read_text(encoding="utf-8"))
    model_path = args.config.parent / config["model_file"]
    digest = hashlib.sha256(model_path.read_bytes()).hexdigest()
    if digest != config["model_sha256"]:
        raise ValueError("Model hash differs from the frozen configuration")
    booster = load_model(model_path)
    if (booster.feature_name() != config["feature_order"] or
            booster.pandas_categorical[0] != config["region_categories"]):
        raise ValueError("Model preprocessing metadata differs from the configuration")
    frame = pd.read_parquet(args.snapshots, columns=INPUT_COLUMNS)
    eta = predict_eta(booster, frame)
    args.scores.parent.mkdir(parents=True, exist_ok=True)
    write_scores(frame, eta, args.scores)
    print(f"Wrote {len(frame):,} candidate scores to {args.scores}", flush=True)


if __name__ == "__main__":
    main()
