"""Register AutoGluon predictors in MLflow, gate them, and deploy the champion.

An AutoGluon predictor is a directory (Lab 07), not an MLflow model flavor. A
registry version therefore points at the artifact folder ``predictor/`` of one
MLflow run, which holds the directory exactly as Lab 07 wrote it, including
``lab07-model.json``. MLflow is the control plane: it decides *which* model should
serve. The API is the data plane: it serves whatever ``serving/current.json``
names and never talks to MLflow.

You implement two functions, ``register_version`` and ``promote``; everything
else is supplied. Read ``api-cards.md`` for the MLflow calls you need.
"""

import hashlib
import json
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import mlflow
from mlflow.exceptions import MlflowException
from mlflow.tracking import MlflowClient

from highrev.registry.release import manifest

ARTIFACT_PATH = "predictor"
METADATA = "lab07-model.json"
# The run metrics a registered version must carry: card() and deploy() read them.
METRICS = ("validation_roc_auc", "prediction_p95_ms", "artifact_bytes")


class RegistryError(Exception):
    """A refused registry operation; the message says what to do instead."""


# --------------------------------------------------------------------------- supplied
def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def artifact_bytes(model_dir: Path) -> int:
    """Size of the predictor files, without the metadata Lab 07 writes after training."""
    return sum(
        p.stat().st_size for p in Path(model_dir).rglob("*") if p.is_file() and p.name != METADATA
    )


def read_model(model_dir: Path) -> dict:
    """``lab07-model.json`` of a complete predictor folder, or a RegistryError."""
    path = Path(model_dir) / METADATA
    if not path.is_file():
        raise RegistryError(f"No {path.as_posix()}: not a Lab 07 predictor folder.")
    metadata = json.loads(path.read_text(encoding="utf-8"))
    for key in (
        "model_version",
        "protocol_id",
        "validation_roc_auc",
        "prediction_p95_ms",
        "artifact_bytes_before_metadata",
        "source_provenance",
    ):
        if key not in metadata:
            raise RegistryError(f"{path.as_posix()} lacks {key}")
    size = artifact_bytes(model_dir)
    if size != metadata["artifact_bytes_before_metadata"]:
        raise RegistryError(
            f"{Path(model_dir).as_posix()} holds {size} bytes but {METADATA} records "
            f"{metadata['artifact_bytes_before_metadata']}: incomplete or modified model."
        )
    return metadata


def lineage(project: Path, model_dir: Path, run_dir: Path) -> tuple[dict, dict]:
    """Tags and metrics that travel with a registry version (decision 2026-11-18).

    Refuses a model that was not trained on the given Lab 06 run's partitions.
    """
    metadata = read_model(model_dir)
    protocol_path = Path(run_dir) / "comparison" / "protocol.json"
    if not protocol_path.is_file():
        raise RegistryError(f"No {protocol_path.as_posix()}: check the Lab 06 run path.")
    protocol_id = json.loads(protocol_path.read_text(encoding="utf-8"))["protocol_id"]
    if metadata["protocol_id"] != protocol_id:
        raise RegistryError(
            "The model was not trained on this run's partitions (protocol differs)."
        )
    source = metadata["source_provenance"]
    tags = {
        "model_version": metadata["model_version"],
        "protocol_id": metadata["protocol_id"],
        "git_commit": source["git_commit"],
        "data_hash": source["data_hash"],
        "training_lock_sha256": source["original_lock_sha256"],
        "project_lock_sha256": sha256(Path(project) / "uv.lock"),
        "autogluon_lock_sha256": sha256(Path(project) / "lab07" / "uv.lock"),
    }
    metrics = {
        "validation_roc_auc": float(metadata["validation_roc_auc"]),
        "prediction_p95_ms": float(metadata["prediction_p95_ms"]),
        "artifact_bytes": float(metadata["artifact_bytes_before_metadata"]),
    }
    return tags, metrics


def versions(client: MlflowClient, name: str) -> list:
    try:
        return list(client.search_model_versions(f"name='{name}'"))
    except MlflowException as exc:
        if exc.error_code == "RESOURCE_DOES_NOT_EXIST":
            return []
        raise


def refuse_duplicate(client: MlflowClient, name: str, model_version: str) -> None:
    """A model version is registered once; a new model needs a new Lab 07 version."""
    for version in versions(client, name):
        if version.tags.get("model_version") == model_version:
            raise RegistryError(
                f"{model_version} is already registered as version {version.version}; "
                "train a new model version instead of registering it again."
            )


def ensure_registered_model(client: MlflowClient, name: str) -> None:
    try:
        client.create_registered_model(name)
    except MlflowException as exc:
        if exc.error_code != "RESOURCE_ALREADY_EXISTS":
            raise


def champion(client: MlflowClient, name: str, alias: str):
    """The version the alias points to, or None before the first promotion."""
    try:
        return client.get_model_version_by_alias(name, alias)
    except MlflowException as exc:
        if exc.error_code in ("RESOURCE_DOES_NOT_EXIST", "INVALID_PARAMETER_VALUE"):
            return None
        raise


def card(client: MlflowClient, version) -> dict:
    """The numbers the Lab 06 gate reads, taken from the registered version's run."""
    metrics = client.get_run(version.run_id).data.metrics
    missing = [key for key in METRICS if key not in metrics]
    if missing:
        raise RegistryError(f"Version {version.version}'s run lacks metrics {missing}")
    return {
        "metrics": {
            "validation_roc_auc": metrics["validation_roc_auc"],
            "predict_p95_ms": metrics["prediction_p95_ms"],
        },
        "artifact_bytes": int(metrics["artifact_bytes"]),
    }


def write_decision(folder: Path, record: dict) -> Path:
    """Every decision, approved or rejected, is a new file (never overwritten).

    The file name is also stored in ``record["decision_file"]``, so the version can be
    tagged with it (``tag_decision``) and MLflow names the file that decided. A second
    decision in the same second gets ``.02``, ``.03``, ... after the time stamp, so names
    stay unique and still sort oldest first.
    """
    folder.mkdir(parents=True, exist_ok=True)
    stamp = record["decided_at"].replace(":", "").replace("-", "")
    tail = f"-{record['operation']}-v{record['candidate_version']}.json"
    for attempt in range(1, 100):
        path = folder / (stamp + (f".{attempt:02d}" if attempt > 1 else "") + tail)
        try:
            stream = path.open("x", encoding="utf-8")
        except FileExistsError:
            continue
        record["decision_file"] = path.name
        with stream:
            json.dump(record, stream, indent=2)
        return path
    raise RegistryError(f"Too many decisions in one second in {folder.as_posix()}.")


def tag_decision(client: MlflowClient, name: str, record: dict) -> None:
    """Tag the decided version with its decision file: ``promote.decision_file`` or
    ``rollback.decision_file`` (the newest one wins; the folder keeps them all)."""
    client.set_model_version_tag(
        name,
        record["candidate_version"],
        f"{record['operation']}.decision_file",
        record["decision_file"],
    )


# ------------------------------------------------------------------------ TODO 1 of 2
def register_version(
    client: MlflowClient, name: str, experiment: str, model_dir: Path, tags: dict, metrics: dict
):
    """Log one predictor folder as an MLflow run and create a registry version from it.

    Contract (the tests and the supplied ``card``/``deploy`` rely on it):

    * one run in ``experiment``, named ``candidate-<model_version>``;
    * the run has every entry of ``tags`` as a run tag and every entry of ``metrics``
      as a metric;
    * the whole ``model_dir`` is logged as artifacts under ``ARTIFACT_PATH``;
    * the registered model ``name`` exists (``ensure_registered_model``);
    * one new model version of ``name`` whose source is the run's ``predictor/``
      artifact folder, whose run id is that run, and which carries ``tags`` as
      model-version tags;
    * a model version that is already registered is refused first
      (``refuse_duplicate``), before anything is logged.

    Returns the ``ModelVersion`` that ``create_model_version`` returns.
    Registering is not approving: do not touch any alias here.
    """
    raise NotImplementedError("TODO 1: register_version")


# ------------------------------------------------------------------------ TODO 2 of 2
def promote(
    client: MlflowClient,
    name: str,
    alias: str,
    version_number: str,
    policy: dict,
    gate_reasons,
    decisions: Path,
) -> dict:
    """Gate one registry version; move ``alias`` to it only if the gate passes.

    ``gate_reasons(candidate_card, champion_card_or_None, policy)`` is your Lab 06
    gate: it returns a list of reasons to reject, and an empty list passes.

    Supplied below: the candidate and the current champion, their cards, and the
    refusal to compare models trained on different partitions. You write the
    decision:

    * call the gate;
    * move the alias to the candidate only when there are no reasons;
    * always tag the candidate version with ``gate.status`` (``approved`` or
      ``rejected``) and ``gate.reasons`` (the reasons as a JSON list);
    * fill ``record["status"]``, ``record["reasons"]`` and
      ``record["champion_after"]`` (the version the alias names afterwards, or None);
    * write the record with ``write_decision(decisions, record)`` and return it.
    """
    candidate = client.get_model_version(name, version_number)
    before = champion(client, name, alias)
    if before is not None and str(before.version) == str(candidate.version):
        raise RegistryError(f"Version {candidate.version} is already {alias}.")
    if before is not None and before.tags.get("protocol_id") != candidate.tags.get("protocol_id"):
        raise RegistryError(
            "Candidate and champion were validated on different partitions: their "
            "validation AUCs come from different rows and cannot be compared."
        )
    candidate_card = card(client, candidate)
    champion_card = card(client, before) if before is not None else None
    record = {
        "operation": "promote",
        "decided_at": now(),
        "registered_model": name,
        "alias": alias,
        "candidate_version": str(candidate.version),
        "candidate": candidate.tags.get("model_version"),
        "champion_before": str(before.version) if before is not None else None,
        "candidate_card": candidate_card,
        "champion_card": champion_card,
        "policy": policy,
        "status": None,
        "reasons": None,
        "champion_after": None,
    }
    raise NotImplementedError(f"TODO 2: promote (the decision on {record['candidate']})")


# --------------------------------------------------------------------------- supplied
def rollback(
    client: MlflowClient, name: str, alias: str, version_number: str, reason: str, decisions: Path
) -> dict:
    """Point the alias back at an earlier version that once passed the gate."""
    if not reason.strip():
        raise RegistryError("A rollback needs a recorded reason (--reason).")
    version = client.get_model_version(name, version_number)
    if version.tags.get("gate.status") != "approved":
        raise RegistryError(f"Version {version_number} never passed the gate; refuse to serve it.")
    before = champion(client, name, alias)
    client.set_registered_model_alias(name, alias, version.version)
    record = {
        "operation": "rollback",
        "decided_at": now(),
        "registered_model": name,
        "alias": alias,
        "candidate_version": str(version.version),
        "champion_before": str(before.version) if before is not None else None,
        "champion_after": str(version.version),
        "reason": reason,
    }
    write_decision(decisions, record)
    tag_decision(client, name, record)
    return record


def write_pointer(serving: Path, pointer: dict) -> Path:
    """Atomic: a temporary file, then a rename (the Lab 09 ``point`` helper in Python)."""
    path = serving / "current.json"
    temporary = serving / ".current.json.tmp"
    temporary.write_text(json.dumps(pointer) + "\n", encoding="utf-8")
    os.replace(temporary, path)
    return path


def registered_manifest(version) -> dict:
    """SHA-256 of every registered file of ``version``, by relative path.

    MLflow keeps no checksums, so the registered folder is downloaded to a temporary
    directory (about 4 MB for the Lab 07 predictor) and hashed there.
    """
    with tempfile.TemporaryDirectory() as folder:
        local = Path(
            mlflow.artifacts.download_artifacts(artifact_uri=version.source, dst_path=folder)
        )
        return manifest(local)


def manifest_differences(found: dict, registered: dict) -> str:
    """Every changed, extra and missing file of ``found`` against ``registered``."""
    changed = sorted(k for k in found.keys() & registered.keys() if found[k] != registered[k])
    extra = sorted(found.keys() - registered.keys())
    missing = sorted(registered.keys() - found.keys())
    return f"changed {changed}, extra {extra}, missing {missing}"


def deploy(client: MlflowClient, name: str, alias: str, serving: Path) -> dict:
    """Write the serving pointer from the alias. The API loads it on ``reload``.

    The model folder ``serving/models/<model_version>/`` is reused when it already
    holds exactly the registered predictor (Lab 09 copied v1 and v2 there by hand):
    the SHA-256 of every file, ``lab07-model.json`` included, equals the registered
    artifacts'. It is downloaded from MLflow when it is absent, and refused when it
    differs. A fresh ``.partial`` folder receives only the registered files, so a
    download needs no second comparison.
    The pointer keeps the Lab 09 contract; only ``registry_version`` is new.
    """
    version = champion(client, name, alias)
    if version is None:
        raise RegistryError(f"No {alias} in {name}: promote a version first.")
    model_version = version.tags["model_version"]
    expected = card(client, version)["artifact_bytes"]
    folder = serving / "models" / model_version
    if folder.exists():
        metadata = read_model(folder)
        found, registered = manifest(folder), registered_manifest(version)
        if (
            found != registered
            or metadata["model_version"] != model_version
            or artifact_bytes(folder) != expected
        ):
            raise RegistryError(
                f"{folder.as_posix()} is not registry version {version.version} "
                f"({manifest_differences(found, registered)}); "
                "inspect it, never overwrite a served model folder."
            )
        how = "reused"
    else:
        partial = folder.with_name(folder.name + ".partial")
        if partial.exists():
            raise RegistryError(f"{partial.as_posix()} is left from a failed download; remove it.")
        partial.mkdir(parents=True)
        local = Path(
            mlflow.artifacts.download_artifacts(artifact_uri=version.source, dst_path=str(partial))
        )
        if read_model(local)["model_version"] != model_version:
            raise RegistryError("Registry tag and lab07-model.json disagree on the model version.")
        local.rename(folder)
        partial.rmdir()
        how = "downloaded"
    pointer = {
        "model_version": model_version,
        "path": f"models/{model_version}",
        "registry_version": str(version.version),
        "data_hash": version.tags.get("data_hash"),
    }
    write_pointer(serving, pointer)
    return {"pointer": pointer, "folder": how}
