"""``export`` and the CI rule ``check-release``, asked of a throwaway local registry.

Run in the project environment: uv run --locked pytest tests/unit/test_release.py -q
These tests need your TODO 1 (register) and TODO 2 (promote).
"""

import json
import os
import shutil

import mlflow
import pytest
from mlflow.tracking import MlflowClient

from highrev.registry import core, release

NAME, ALIAS, EXPERIMENT = "test-autogluon", "champion", "test-registry"
POLICY = {
    "min_validation_roc_auc": 0.7,
    "max_auc_drop": 0.01,
    "max_artifact_bytes": 10_000,
    "max_predict_p95_ms": 200,
}


def gate(candidate, champion, policy):
    """Same rules as the Lab 06 reference gate_reasons."""
    reasons = []
    auc = candidate["metrics"]["validation_roc_auc"]
    if auc < policy["min_validation_roc_auc"]:
        reasons.append("validation AUC below minimum")
    if champion is not None and auc < (
        champion["metrics"]["validation_roc_auc"] - policy["max_auc_drop"]
    ):
        reasons.append("validation AUC regression exceeds limit")
    if candidate["artifact_bytes"] > policy["max_artifact_bytes"]:
        reasons.append("model bundle exceeds size limit")
    if candidate["metrics"]["predict_p95_ms"] > policy["max_predict_p95_ms"]:
        reasons.append("prediction latency exceeds limit")
    return reasons


MLFLOW_ENVIRONMENT = (
    "MLFLOW_TRACKING_URI",
    "MLFLOW_REGISTRY_URI",
    "MLFLOW_EXPERIMENT_ID",
    "MLFLOW_EXPERIMENT_NAME",
)


def reset_mlflow(tracking_uri=None):
    """End any active run, forget the active experiment, then use ``tracking_uri``.

    ``mlflow.set_experiment`` (``register_version`` calls it) keeps the experiment id for
    the whole pytest process, in a module variable and in ``MLFLOW_EXPERIMENT_ID``; a new
    tracking URI clears neither. Without this reset, the next test's new store is asked
    for an experiment it does not have: "No Experiment with id=1 exists".
    The registry follows the tracking URI.
    """
    while mlflow.active_run() is not None:
        mlflow.end_run()
    mlflow.tracking.fluent._active_experiment_id = None
    os.environ.pop("MLFLOW_EXPERIMENT_ID", None)
    mlflow.set_tracking_uri(tracking_uri)


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for name in MLFLOW_ENVIRONMENT:  # put back after the test if they were set
        monkeypatch.delenv(name, raising=False)
    reset_mlflow(f"sqlite:///{(tmp_path / 'mlflow.db').as_posix()}")
    c = MlflowClient()
    c.create_experiment(EXPERIMENT, artifact_location=(tmp_path / "artifacts").as_uri())
    (tmp_path / "serving").mkdir()
    yield c
    reset_mlflow()


def predictor(folder, version, auc):
    folder.mkdir(parents=True)
    (folder / "learner.pkl").write_bytes(b"x" * 100)
    (folder / "models").mkdir()
    (folder / "models" / "m.pkl").write_bytes(b"y" * 50)
    metadata = {
        "model_version": version,
        "protocol_id": "p1",
        "validation_roc_auc": auc,
        "prediction_p95_ms": 40.0,
        "artifact_bytes_before_metadata": 150,
        "source_provenance": {
            "git_commit": "abc",
            "data_hash": "d1.dir",
            "original_lock_sha256": "lock",
        },
    }
    (folder / core.METADATA).write_text(json.dumps(metadata), encoding="utf-8")
    return folder


def register_and_promote(client, tmp_path, version, auc):
    folder = predictor(tmp_path / "models" / version, version, auc)
    tags = {
        "model_version": version,
        "protocol_id": "p1",
        "git_commit": "abc",
        "data_hash": "d1.dir",
    }
    metrics = {"validation_roc_auc": auc, "prediction_p95_ms": 40.0, "artifact_bytes": 150.0}
    number = core.register_version(client, NAME, EXPERIMENT, folder, tags, metrics).version
    return core.promote(client, NAME, ALIAS, str(number), POLICY, gate, tmp_path / "decisions")


def export(client, tmp_path, replace=False):
    return release.export_release(
        client,
        NAME,
        ALIAS,
        tmp_path / "serving",
        tmp_path / "decisions",
        tmp_path / "lab07",
        replace=replace,
    )


def check(client, tmp_path, policy=POLICY):
    return release.check_release(client, NAME, ALIAS, tmp_path / "lab07", policy, gate)


def ship_by_hand(tmp_path, version):
    """What the hotfix pull request does: copy a model folder over lab07/model."""
    shutil.rmtree(tmp_path / "lab07" / "model")
    shutil.copytree(tmp_path / "models" / version, tmp_path / "lab07" / "model")


# ------------------------------------------------------------------------- export
def test_export_then_check_passes(client, tmp_path):
    register_and_promote(client, tmp_path, "lab07-v1", 0.72)
    result = export(client, tmp_path)
    assert result["model"] == "created" and result["registry_version"] == "1"
    checked = check(client, tmp_path)
    assert checked["status"] == "releasable" and checked["files"] == 3


def test_export_refuses_to_replace_a_different_model_silently(client, tmp_path):
    register_and_promote(client, tmp_path, "lab07-v1", 0.72)
    predictor(tmp_path / "lab07" / "model", "lab07-v0", 0.71)
    with pytest.raises(release.ReleaseError, match="--replace"):
        export(client, tmp_path)
    assert export(client, tmp_path, replace=True)["model"] == "replaced"


def test_after_a_rollback_the_older_approval_is_exported(client, tmp_path):
    register_and_promote(client, tmp_path, "lab07-v1", 0.72)
    register_and_promote(client, tmp_path, "lab07-v2", 0.725)
    core.rollback(client, NAME, ALIAS, "1", "users report errors", tmp_path / "decisions")
    assert export(client, tmp_path)["registry_version"] == "1"
    record = json.loads((tmp_path / "lab07" / release.RECORD).read_text(encoding="utf-8"))
    assert record["decision"]["candidate_version"] == "1"


# ------------------------------------------------------------ check-release (live)
def test_a_rejected_model_copied_by_hand_is_refused(client, tmp_path):
    register_and_promote(client, tmp_path, "lab07-v1", 0.72)
    assert register_and_promote(client, tmp_path, "lab07-v2", 0.69)["status"] == "rejected"
    export(client, tmp_path)
    ship_by_hand(tmp_path, "lab07-v2")
    with pytest.raises(release.ReleaseError, match="is not champion version 1"):
        check(client, tmp_path)


def test_a_same_size_change_inside_the_model_is_refused(client, tmp_path):
    register_and_promote(client, tmp_path, "lab07-v1", 0.72)
    export(client, tmp_path)
    (tmp_path / "lab07" / "model" / "models" / "m.pkl").write_bytes(b"z" * 50)
    with pytest.raises(release.ReleaseError, match=r"changed \['models/m.pkl'\]"):
        check(client, tmp_path)


def test_every_differing_file_is_named(client, tmp_path):
    register_and_promote(client, tmp_path, "lab07-v1", 0.72)
    export(client, tmp_path)
    model = tmp_path / "lab07" / "model"
    (model / "models" / "m.pkl").write_bytes(b"z" * 50)
    extra = [f"models/extra{n}.pkl" for n in range(4)]
    for path in extra:
        (model / path).write_bytes(b"")
    with pytest.raises(release.ReleaseError, match="5 files differ") as refused:
        check(client, tmp_path)
    assert f"changed ['models/m.pkl'], extra {extra}, missing []" in str(refused.value)


def test_moving_the_alias_after_export_is_seen_by_ci(client, tmp_path):
    register_and_promote(client, tmp_path, "lab07-v1", 0.72)
    register_and_promote(client, tmp_path, "lab07-v2", 0.725)
    export(client, tmp_path)  # releases v2
    core.rollback(client, NAME, ALIAS, "1", "users report errors", tmp_path / "decisions")
    with pytest.raises(release.ReleaseError, match="is not champion version 1"):
        check(client, tmp_path)


def test_an_alias_set_by_hand_to_a_rejected_version_is_refused(client, tmp_path):
    register_and_promote(client, tmp_path, "lab07-v1", 0.72)
    register_and_promote(client, tmp_path, "lab07-v2", 0.69)
    client.set_registered_model_alias(NAME, ALIAS, "2")  # the MLflow UI allows this
    shutil.copytree(tmp_path / "models" / "lab07-v2", tmp_path / "lab07" / "model")
    with pytest.raises(release.ReleaseError, match="did not approve"):
        check(client, tmp_path)


def test_a_stricter_committed_policy_blocks_the_current_champion(client, tmp_path):
    register_and_promote(client, tmp_path, "lab07-v1", 0.72)
    export(client, tmp_path)
    with pytest.raises(release.ReleaseError, match="rejects version 1 now"):
        check(client, tmp_path, dict(POLICY, min_validation_roc_auc=0.73))


def test_no_champion_no_release(client, tmp_path):
    predictor(tmp_path / "lab07" / "model", "lab07-v1", 0.72)
    with pytest.raises(release.ReleaseError, match="nothing has been approved"):
        check(client, tmp_path)
