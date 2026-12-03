"""Command line for the registry stages (supplied; run it as a ``project`` job).

    python -m highrev.registry register --model serving/models/lab07-v1 --run /run
    python -m highrev.registry promote --version 1
    python -m highrev.registry deploy
    python -m highrev.registry rollback --version 1 --reason "v2 rejected by users"
    python -m highrev.registry status
    python -m highrev.registry export [--replace]   # champion -> lab07/model + lab07/release.json
    python -m highrev.registry check-release        # CI: ask the registry about lab07/model

Configuration: ``conf/base/parameters_registry.yml`` (sections ``mlflow`` and
``quality_gate``). Tracking server: ``MLFLOW_TRACKING_URI`` (Compose sets
``http://mlflow:5000`` for jobs). Serving folder: ``SERVING_DIR`` (``/serving``).
``check-release`` runs in CI on the self-hosted runner (MLFLOW_TRACKING_URI set by the job).
Exit codes: 0 done, 1 refused or rejected (the reason is printed), 2 usage error,
3 MLflow unreachable (``unreachable:``: no decision was made; start the stack and rerun),
4 local file error (``error:``; run ``status`` before retrying).
"""

import argparse
import json
import os
import sys
from pathlib import Path

import yaml

import highrev
from highrev.registry import release

ROOT = Path(__file__).resolve().parents[3]
PARAMETERS = ROOT / "conf" / "base" / "parameters_registry.yml"
DECISIONS = ROOT / "data" / "08_reporting" / "registry" / "decisions"
LAB07 = ROOT / "lab07"


def lab06_gate():
    """Your Lab 06 ``gate_reasons`` from ``lab06/src`` (copied in Lab 06, not installed)."""
    portion = str((ROOT / "lab06" / "src" / "highrev").resolve())
    if portion not in highrev.__path__:
        highrev.__path__.append(portion)
    from highrev.lab06.learning_tasks import gate_reasons

    return gate_reasons


def parameters() -> dict:
    params = yaml.safe_load(PARAMETERS.read_text(encoding="utf-8"))
    for section, keys in {
        "mlflow": ("experiment", "registered_model", "alias"),
        "quality_gate": (
            "min_validation_roc_auc",
            "max_auc_drop",
            "max_artifact_bytes",
            "max_predict_p95_ms",
        ),
    }.items():
        for key in keys:
            if key not in params.get(section, {}):
                raise release.ReleaseError(f"{PARAMETERS.name} lacks {section}.{key}")
    return params


def status(client, name: str, alias: str, serving: Path) -> dict:
    from highrev.registry import core

    best = core.champion(client, name, alias)
    rows = []
    for version in sorted(core.versions(client, name), key=lambda v: int(v.version)):
        rows.append(
            {
                "version": str(version.version),
                "model_version": version.tags.get("model_version"),
                "gate": version.tags.get("gate.status", "not gated"),
                "alias": alias if best is not None and best.version == version.version else "",
            }
        )
    return {"registered_model": name, "versions": rows, "serving_pointer": read_pointer(serving)}


def read_pointer(serving: Path):
    """``serving/current.json``, a local file: readable even when MLflow is down."""
    pointer = serving / "current.json"
    return json.loads(pointer.read_text(encoding="utf-8")) if pointer.is_file() else None


def unreachable(exc: BaseException) -> bool:
    """True when MLflow did not answer at all (the connection failed or timed out).

    MLflow wraps the ``requests`` error in an ``MlflowException``; the original stays in
    the exception chain (``__cause__`` or ``__context__``).
    """
    import requests

    seen = set()
    while exc is not None and id(exc) not in seen:
        if isinstance(
            exc,
            (
                requests.exceptions.ConnectionError,
                requests.exceptions.Timeout,
                ConnectionError,
                TimeoutError,
            ),
        ):
            return True
        seen.add(id(exc))
        exc = exc.__cause__ or exc.__context__
    return False


def report(exc: BaseException, uri: str) -> int:
    """Print one line for an MLflow or file failure; return the exit code (3, 1 or 4)."""
    import requests
    from mlflow.exceptions import MlflowException

    if unreachable(exc):  # an outage, not a decision: exit 3, never 1
        print(
            f"unreachable: MLflow at {uri} did not answer ({exc}); is the Compose stack up?",
            file=sys.stderr,
        )
        return 3
    if isinstance(exc, (MlflowException, requests.exceptions.RequestException)):
        print(f"refused: MLflow at {uri} rejected the request ({exc})", file=sys.stderr)
        return 1
    print(
        f"error: local file operation failed ({exc}); MLflow may already have changed, "
        "so run status before retrying",
        file=sys.stderr,
    )
    return 4


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m highrev.registry",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    stages = parser.add_subparsers(dest="stage", required=True)
    register = stages.add_parser("register", help="log a predictor folder and create a version")
    register.add_argument("--model", required=True, type=Path)
    register.add_argument("--run", required=True, type=Path, help="the Lab 06 run directory")
    promote = stages.add_parser("promote", help="gate a version; move the alias if it passes")
    promote.add_argument("--version", required=True)
    stages.add_parser("deploy", help="write serving/current.json from the alias")
    rollback = stages.add_parser("rollback", help="alias back to an approved version")
    rollback.add_argument("--version", required=True)
    rollback.add_argument("--reason", required=True)
    stages.add_parser("status", help="versions, gate results, alias and serving pointer")
    export = stages.add_parser("export", help="champion -> lab07/model and lab07/release.json")
    export.add_argument(
        "--replace",
        action="store_true",
        help="replace a different committed lab07/model (Git keeps the old one)",
    )
    stages.add_parser("check-release", help="CI: is lab07/model the approved champion?")
    args = parser.parse_args(argv)

    if not os.environ.get("MLFLOW_TRACKING_URI"):
        print("error: MLFLOW_TRACKING_URI is not set; run this as a project job", file=sys.stderr)
        return 2
    from mlflow.exceptions import MlflowException
    from mlflow.tracking import MlflowClient

    from highrev.registry import core

    client = MlflowClient()
    serving = Path(os.environ.get("SERVING_DIR", ROOT / "serving"))
    try:
        params = parameters()
        name, alias = params["mlflow"]["registered_model"], params["mlflow"]["alias"]
        if args.stage == "register":
            tags, metrics = core.lineage(ROOT, args.model, args.run)
            version = core.register_version(
                client, name, params["mlflow"]["experiment"], args.model, tags, metrics
            )
            result = {
                "registered_model": name,
                "version": str(version.version),
                "model_version": tags["model_version"],
                "run_id": version.run_id,
            }
        elif args.stage == "promote":
            result = core.promote(
                client, name, alias, args.version, params["quality_gate"], lab06_gate(), DECISIONS
            )
            if result.get("decision_file"):  # set by write_decision
                core.tag_decision(client, name, result)
        elif args.stage == "deploy":
            result = core.deploy(client, name, alias, serving)
        elif args.stage == "export":
            result = release.export_release(
                client, name, alias, serving, DECISIONS, LAB07, replace=args.replace
            )
        elif args.stage == "check-release":
            result = release.check_release(
                client, name, alias, LAB07, params["quality_gate"], lab06_gate()
            )
        elif args.stage == "rollback":
            result = core.rollback(client, name, alias, args.version, args.reason, DECISIONS)
        else:
            result = status(client, name, alias, serving)
    except (core.RegistryError, release.ReleaseError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    except (OSError, MlflowException) as exc:
        if args.stage == "status":  # the pointer is local: show what serves anyway
            print(json.dumps({"serving_pointer": read_pointer(serving)}, indent=2))
        return report(exc, os.environ["MLFLOW_TRACKING_URI"])
    print(json.dumps(result, indent=2))
    return 1 if result.get("status") == "rejected" else 0


if __name__ == "__main__":
    raise SystemExit(main())
