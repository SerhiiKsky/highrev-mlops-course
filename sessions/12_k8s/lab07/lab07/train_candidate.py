"""Train one assigned candidate variant (Lab 10 Gatekeeper bonus; supplied, do not edit).

Same partitions, checks (protocol contract, partition membership, no shared row IDs),
timing and metadata as ``lab07.train``; the AutoGluon model settings come from your
assigned variant in ``variants.json``, and the card also records ``variant`` and
``hyperparameters``. ``--seconds`` defaults to 120 (``lab07.train``: 60): an upper
limit for AutoGluon, which some variants need; every variant trained in under 15 s in
the course probe. The card records no training time. Run it as the AutoGluon job, like
the Lab 09 E5 training command:

    docker compose run --rm -T --no-deps -v "$run:/run:ro" ag python -m lab07.train_candidate \
      --comparison /run/comparison --variant C --version lab07-S001-C \
      --output ../serving/models/lab07-S001-C
"""

import argparse
import json
import time
from pathlib import Path

import numpy as np
from autogluon.tabular import TabularPredictor
from sklearn.metrics import roc_auc_score

from lab07.contracts import FEATURES, TARGET
from lab07.train import check_membership, read_partition

VARIANTS = Path(__file__).with_name("variants.json")


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--comparison", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--version", required=True)
    parser.add_argument("--variant", required=True)
    parser.add_argument("--seconds", type=int, default=120)
    args = parser.parse_args()
    variants = json.loads(VARIANTS.read_text(encoding="utf-8"))
    if args.variant not in variants:
        parser.error(f"variant must be one of {sorted(variants)}")
    if not args.version.strip() or args.seconds < 1:
        parser.error("version must be nonempty and seconds must be positive")
    if args.output.exists():
        raise FileExistsError(f"Preserve existing model; choose another output: {args.output}")
    hyperparameters = variants[args.variant]["hyperparameters"]

    protocol = json.loads((args.comparison / "protocol.json").read_text(encoding="utf-8"))
    if protocol.get("features") != FEATURES or protocol.get("target") != TARGET:
        raise ValueError("Lab 06 protocol has an incompatible feature/target contract")
    inputs = args.comparison / "training-input"
    fit, holdout, validation = [read_partition(inputs / f"{part}.csv")
                                for part in ("fit", "holdout", "validation")]
    check_membership(args.comparison, protocol,
                     {"fit": fit, "holdout": holdout, "validation": validation})
    ids = [set(part.row_id) for part in (fit, holdout, validation)]
    if any(ids[i] & ids[j] for i, j in ((0, 1), (0, 2), (1, 2))):
        raise ValueError("Training partitions share row IDs")
    predictor =TabularPredictor(label=TARGET, eval_metric="roc_auc", path=str(args.output)).fit(
        train_data=fit.drop(columns="row_id"),
        tuning_data=holdout.drop(columns="row_id"),
        time_limit=args.seconds,
        hyperparameters=hyperparameters,
        num_bag_folds=0,
        num_stack_levels=0,
        num_cpus=1,
        fit_weighted_ensemble=False,
    )
    data = validation[FEATURES]
    probabilities = predictor.predict_proba(data)[1].to_numpy(dtype=float)
    auc = float(roc_auc_score(validation[TARGET], probabilities))
    sample = data.iloc[: min(32, len(data))]
    for _ in range(2):
        predictor.predict_proba(sample)
    times = []
    for _ in range(10):
        start = time.perf_counter()
        predictor.predict_proba(sample)
        times.append((time.perf_counter() - start) * 1000)
    predictor.save_space(remove_data=True)
    model_bytes = sum(p.stat().st_size for p in args.output.rglob("*") if p.is_file())
    metadata = {
        "model_version": args.version,
        "protocol_id": protocol["protocol_id"],
        "source_provenance": protocol["provenance"],
        "validation_roc_auc": auc,
        "artifact_bytes_before_metadata": model_bytes,
        "prediction_p95_ms": float(np.percentile(times, 95)),
        "prediction_batch_size": len(sample),
        "repeats": len(times),
        "variant": args.variant,
        "hyperparameters": hyperparameters,
    }
    (args.output / "lab07-model.json").write_text(
        json.dumps(metadata, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps(metadata, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
