"""Record one monitoring window in MLflow, and the whole trip of the model that served it.

Lab 10 version of the Lab 09 ``track.py`` (decision D5, 2026-12-02). Run it as before,
in the ``project`` job container (``scripts/cycle.sh`` does)::

    python -m highrev.monitoring.track --reports data/08_reporting/monitoring/lab09/none

New in Lab 10: the run also records where the served model came from. ``/health``
names the registry version the API serves (``serving/current.json``, written by
``registry deploy``); ``registry_lineage`` (TODO 4, yours) looks that version up in the
registry and returns its gate result and lineage; the run logs them together with the
SHA-256 of the project lock *now*, so one MLflow run links

    Lab 06 partitions -> Lab 07 training -> registry version + gate -> served -> monitored

The run also records what the registry and the release say *at Track time*
(``trip_context``, supplied): the version the champion alias names now
(``registry.champion_version``, which may differ from the served one) and, if
``lab07/release.json`` exists, its version and approving decision file (``release.*``
params, and the file itself as an artifact). The link to the ``release-gate`` run is in
GitHub Actions, not in MLflow.

Monitoring may ask MLflow: it is control-plane work. Serving never does.
Prints four shell assignments for the driver script::

    MLFLOW_RUN_ID=<run id>
    SERVED_MODEL=<model_version from /health>
    SCORED_MODEL=<model_version in scores.csv>
    REGISTRY_VERSION=<registry version from /health, or none>
"""

import argparse
import hashlib
import json
import os
import sys
import urllib.request
from pathlib import Path

import mlflow
import pandas as pd
import yaml
from mlflow.tracking import MlflowClient

EXPERIMENT = "lab09-monitoring"  # unchanged, so Lab 09 and Lab 10 runs sit side by side
ROOT = Path(__file__).resolve().parents[3]
PARAMETERS = ROOT / "conf" / "base" / "parameters_registry.yml"


def served_identity(api_url: str) -> dict:
    """What the live API says it serves: model_version, registry_version, data_hash
    (all three are logged: ``served_model_version``, ``registry.registry_version``,
    ``served_data_hash``)."""
    with urllib.request.urlopen(f"{api_url.rstrip('/')}/health", timeout=10) as response:
        health = json.load(response)
    return {
        "model_version": str(health.get("model_version") or "none"),
        "registry_version": health.get("registry_version"),
        "data_hash": health.get("data_hash"),
    }


def scored_model(scores: pd.DataFrame) -> str:
    versions = sorted(set(scores["model_version"].dropna().astype(str)))
    if len(versions) != 1:
        raise ValueError(f"scores.csv names {len(versions)} model versions: {versions}")
    return versions[0]


def sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# ------------------------------------------------------------------------- TODO 4
def registry_lineage(
    client: MlflowClient, name: str, registry_version, served_model: str, project_lock_now: str
) -> dict:
    """Where the served model came from, according to the registry.

    Contract (the tests rely on it; every value is a string, because MLflow params are):

    * ``registry_version`` is None (a hand-written Lab 09 pointer): return
      ``{"registry_version": "none", "gate_status": "unregistered"}`` and nothing else.
    * Otherwise read that version of ``name`` (``client.get_model_version``). If its
      ``model_version`` tag is not ``served_model``, raise ``ValueError``: the pointer
      and the registry disagree about what serves, so this window cannot be attributed.
    * Return:
      ``registry_version``, ``registry_run_id`` (the version's run id),
      ``gate_status`` (its ``gate.status`` tag, or ``"not gated"``),
      ``protocol_id``, ``git_commit``, ``training_lock_sha256`` (its tags),
      ``project_lock_sha256_registered`` (its ``project_lock_sha256`` tag),
      ``project_lock_sha256_now`` (``project_lock_now``), and
      ``project_lock_unchanged`` (``"true"`` or ``"false"``: are the two equal?).
    """
    raise NotImplementedError("TODO 4: registry_lineage")


# ------------------------------------------------------------------------ supplied
def trip_context(client: MlflowClient, name: str, alias: str, lab07: Path):
    """What the registry and the release record say at Track time.

    Returns ``(params, release_path)``: ``registry.champion_version`` (the version the
    alias names now, or ``"none"``) and, from ``lab07/release.json`` if it exists,
    ``release.registry_version`` and ``release.decision_file``; ``release_path`` is that
    file, or None (then ``release.registry_version`` is ``"none"``).
    """
    from highrev.registry.core import champion

    best = champion(client, name, alias)
    params = {"registry.champion_version": str(best.version) if best is not None else "none"}
    path = Path(lab07) / "release.json"
    if not path.is_file():
        params["release.registry_version"] = "none"
        return params, None
    record = json.loads(path.read_text(encoding="utf-8"))
    params["release.registry_version"] = str(record.get("registry_version"))
    params["release.decision_file"] = str(record.get("decision_file"))
    return params, path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--reports",
        required=True,
        type=Path,
        help="data/08_reporting/monitoring/<window>/<incident>",
    )
    args = parser.parse_args(argv)
    path = args.reports / "scores.csv"
    if not path.is_file():
        print(f"error: no {path.as_posix()}; run lab07.score_batches first", file=sys.stderr)
        return 1
    scores = pd.read_csv(path)
    scored = scored_model(scores)
    served = served_identity(os.environ.get("API_URL", "http://api:10000"))
    done = scores[scores["status"] == "scored"]

    settings = yaml.safe_load(PARAMETERS.read_text(encoding="utf-8"))["mlflow"]
    name = settings["registered_model"]
    lock_now = sha256(ROOT / "uv.lock")
    client = MlflowClient()
    lineage = registry_lineage(
        client, name, served["registry_version"], served["model_version"], lock_now
    )
    trip, release_path = trip_context(client, name, settings["alias"], ROOT / "lab07")

    mlflow.set_experiment(EXPERIMENT)
    with mlflow.start_run(run_name=f"{args.reports.name}-{scored}") as run:
        mlflow.set_tags(
            {
                "window": args.reports.as_posix(),
                "lab": "10",
                "registered_model": name,
                "registry_version": lineage["registry_version"],
            }
        )
        mlflow.log_params(
            {
                "served_model_version": served["model_version"],
                "scored_model_version": scored,
                "protocol_id": scores["protocol_id"].iloc[0],
                "git_commit": scores["git_commit"].iloc[0],
                "data_hash": scores["data_hash"].iloc[0],  # from scores.csv (the scorer)
                # from /health: the pointer's data_hash, which deploy copies from the
                # registry version's data_hash tag
                "served_data_hash": str(served["data_hash"]),
                **{f"registry.{key}": value for key, value in lineage.items()},
                **trip,
            }
        )
        if release_path is not None:
            mlflow.log_artifact(str(release_path))
        mlflow.log_metrics(
            {
                "days_scored": len(done),
                "days_skipped": len(scores) - len(done),
                "roc_auc_mean": float(done["roc_auc"].mean()) if len(done) else float("nan"),
                "roc_auc_min": float(done["roc_auc"].min()) if len(done) else float("nan"),
            }
        )
        mlflow.log_artifact(str(path))
    print(
        f"Trip: registry version {lineage['registry_version']} "
        f"({lineage['gate_status']}) -> served {served['model_version']} "
        f"-> scored {scored} -> run {run.info.run_id}",
        file=sys.stderr,
    )
    print(f"MLFLOW_RUN_ID={run.info.run_id}")
    print(f"SERVED_MODEL={served['model_version']}")
    print(f"SCORED_MODEL={scored}")
    print(f"REGISTRY_VERSION={lineage['registry_version']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
