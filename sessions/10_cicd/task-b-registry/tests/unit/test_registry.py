"""Behaviour of the registry stages against a throwaway local MLflow store.

Run in the project environment: uv run --locked pytest tests/unit/test_registry.py -q
No server, no Docker, no AutoGluon: the "predictor" is a folder of small files.
"""

import json
import os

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


def lab06_like_gate(candidate, champion, policy):
    """A stand-in with the Lab 06 signature; your own gate_reasons runs in the CLI."""
    reasons = []
    auc = candidate["metrics"]["validation_roc_auc"]
    if auc < policy["min_validation_roc_auc"]:
        reasons.append("validation AUC below minimum")
    floor = (
        None
        if champion is None
        else (champion["metrics"]["validation_roc_auc"] - policy["max_auc_drop"])
    )
    if floor is not None and auc < floor:
        reasons.append("validation AUC regression exceeds limit")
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
    yield c
    reset_mlflow()


def predictor(folder, version, auc, protocol="p1"):
    folder.mkdir(parents=True)
    (folder / "learner.pkl").write_bytes(b"x" * 100)
    (folder / "models").mkdir()
    (folder / "models" / "m.pkl").write_bytes(b"y" * 50)
    metadata = {
        "model_version": version,
        "protocol_id": protocol,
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


def register(client, tmp_path, version, auc, protocol="p1"):
    folder = predictor(tmp_path / "models" / version, version, auc, protocol)
    tags = {"model_version": version, "protocol_id": protocol, "data_hash": "d1.dir"}
    metrics = {"validation_roc_auc": auc, "prediction_p95_ms": 40.0, "artifact_bytes": 150.0}
    return core.register_version(client, NAME, EXPERIMENT, folder, tags, metrics)


def promote(client, tmp_path, number):
    return core.promote(
        client, NAME, ALIAS, number, POLICY, lab06_like_gate, tmp_path / "decisions"
    )


# ------------------------------------------------------------------- TODO 1: register
def test_register_creates_a_version_with_lineage_and_the_predictor(client, tmp_path):
    version = register(client, tmp_path, "lab07-v1", 0.72)
    assert str(version.version) == "1"
    assert version.tags["model_version"] == "lab07-v1"
    run = client.get_run(version.run_id)
    assert run.info.run_name == "candidate-lab07-v1"
    assert run.data.tags["protocol_id"] == "p1"
    assert run.data.metrics["validation_roc_auc"] == pytest.approx(0.72)
    assert version.source.rstrip("/").endswith(f"/{core.ARTIFACT_PATH}")
    files = {f.path for f in client.list_artifacts(version.run_id, core.ARTIFACT_PATH)}
    assert f"{core.ARTIFACT_PATH}/{core.METADATA}" in files


def test_registering_is_not_approving(client, tmp_path):
    register(client, tmp_path, "lab07-v1", 0.72)
    assert core.champion(client, NAME, ALIAS) is None


def test_the_same_model_version_is_registered_once(client, tmp_path):
    register(client, tmp_path, "lab07-v1", 0.72)
    runs_before = len(mlflow.search_runs(experiment_names=[EXPERIMENT]))
    folder = tmp_path / "models" / "lab07-v1"
    with pytest.raises(core.RegistryError, match="already registered"):
        core.register_version(
            client,
            NAME,
            EXPERIMENT,
            folder,
            {"model_version": "lab07-v1"},
            {"validation_roc_auc": 0.72},
        )
    assert len(mlflow.search_runs(experiment_names=[EXPERIMENT])) == runs_before


# -------------------------------------------------------------------- TODO 2: promote
def test_first_promotion_passes_and_moves_the_alias(client, tmp_path):
    register(client, tmp_path, "lab07-v1", 0.72)
    record = promote(client, tmp_path, "1")
    assert record["status"] == "approved" and record["reasons"] == []
    assert record["champion_before"] is None and record["champion_after"] == "1"
    assert str(core.champion(client, NAME, ALIAS).version) == "1"
    assert client.get_model_version(NAME, "1").tags["gate.status"] == "approved"
    assert len(list((tmp_path / "decisions").glob("*-promote-v1.json"))) == 1


def test_a_rejected_candidate_leaves_the_champion_in_place(client, tmp_path):
    register(client, tmp_path, "lab07-v1", 0.72)
    promote(client, tmp_path, "1")
    register(client, tmp_path, "lab07-v2", 0.69)
    record = promote(client, tmp_path, "2")
    assert record["status"] == "rejected"
    assert "validation AUC below minimum" in record["reasons"]
    assert record["champion_after"] == "1"
    assert str(core.champion(client, NAME, ALIAS).version) == "1"
    tags = client.get_model_version(NAME, "2").tags
    assert tags["gate.status"] == "rejected"
    assert json.loads(tags["gate.reasons"]) == record["reasons"]


def test_a_better_candidate_replaces_the_champion(client, tmp_path):
    register(client, tmp_path, "lab07-v1", 0.72)
    promote(client, tmp_path, "1")
    register(client, tmp_path, "lab07-v2", 0.725)
    record = promote(client, tmp_path, "2")
    assert record["status"] == "approved" and record["champion_before"] == "1"
    assert str(core.champion(client, NAME, ALIAS).version) == "2"


# ------------------------------------------------------------------------- supplied
def test_different_partitions_are_not_compared(client, tmp_path):
    register(client, tmp_path, "lab07-v1", 0.72)
    promote(client, tmp_path, "1")
    register(client, tmp_path, "lab07-v2", 0.80, protocol="p2")
    with pytest.raises(core.RegistryError, match="different partitions"):
        promote(client, tmp_path, "2")


def test_deploy_reuses_a_matching_folder_and_writes_the_lab09_pointer(client, tmp_path):
    register(client, tmp_path, "lab07-v1", 0.72)
    promote(client, tmp_path, "1")
    serving = tmp_path / "serving"
    predictor(serving / "models" / "lab07-v1", "lab07-v1", 0.72)
    result = core.deploy(client, NAME, ALIAS, serving)
    assert result["folder"] == "reused"
    pointer = json.loads((serving / "current.json").read_text(encoding="utf-8"))
    assert pointer == {
        "model_version": "lab07-v1",
        "path": "models/lab07-v1",
        "registry_version": "1",
        "data_hash": "d1.dir",
    }


def test_deploy_reuses_an_untouched_folder_without_changing_it(client, tmp_path):
    register(client, tmp_path, "lab07-v1", 0.72)
    promote(client, tmp_path, "1")
    serving = tmp_path / "serving"
    folder = predictor(serving / "models" / "lab07-v1", "lab07-v1", 0.72)
    before = release.manifest(folder)
    assert before == core.registered_manifest(core.champion(client, NAME, ALIAS))
    assert core.deploy(client, NAME, ALIAS, serving)["folder"] == "reused"
    assert release.manifest(folder) == before


def test_deploy_refuses_a_same_size_change_to_a_model_file(client, tmp_path):
    register(client, tmp_path, "lab07-v1", 0.72)
    promote(client, tmp_path, "1")
    serving = tmp_path / "serving"
    folder = predictor(serving / "models" / "lab07-v1", "lab07-v1", 0.72)
    (folder / "models" / "m.pkl").write_bytes(b"y" * 49 + b"z")  # same size, one byte differs
    before = release.manifest(folder)
    with pytest.raises(core.RegistryError, match="is not registry version 1") as refused:
        core.deploy(client, NAME, ALIAS, serving)
    assert "changed ['models/m.pkl'], extra [], missing []" in str(refused.value)
    assert release.manifest(folder) == before
    assert not (serving / "current.json").exists()


def test_deploy_refuses_an_extra_file(client, tmp_path):
    register(client, tmp_path, "lab07-v1", 0.72)
    promote(client, tmp_path, "1")
    serving = tmp_path / "serving"
    folder = predictor(serving / "models" / "lab07-v1", "lab07-v1", 0.72)
    (folder / "models" / "stale.pkl").write_bytes(b"")  # the byte total still matches
    with pytest.raises(core.RegistryError, match="is not registry version 1") as refused:
        core.deploy(client, NAME, ALIAS, serving)
    assert "changed [], extra ['models/stale.pkl'], missing []" in str(refused.value)
    assert (folder / "models" / "stale.pkl").is_file()
    assert not (serving / "current.json").exists()


def test_deploy_downloads_a_missing_folder(client, tmp_path):
    register(client, tmp_path, "lab07-v1", 0.72)
    promote(client, tmp_path, "1")
    serving = tmp_path / "serving"
    serving.mkdir()
    assert core.deploy(client, NAME, ALIAS, serving)["folder"] == "downloaded"
    assert core.read_model(serving / "models" / "lab07-v1")["model_version"] == "lab07-v1"


def test_rollback_needs_an_approved_version_and_a_reason(client, tmp_path):
    register(client, tmp_path, "lab07-v1", 0.72)
    promote(client, tmp_path, "1")
    register(client, tmp_path, "lab07-v2", 0.725)
    promote(client, tmp_path, "2")
    with pytest.raises(core.RegistryError, match="reason"):
        core.rollback(client, NAME, ALIAS, "1", " ", tmp_path / "decisions")
    record = core.rollback(client, NAME, ALIAS, "1", "users report errors", tmp_path / "decisions")
    assert record["champion_after"] == "1"
    assert str(core.champion(client, NAME, ALIAS).version) == "1"


def test_the_version_names_its_decision_files(client, tmp_path):
    register(client, tmp_path, "lab07-v1", 0.72)
    promoted = promote(client, tmp_path, "1")
    assert (tmp_path / "decisions" / promoted["decision_file"]).is_file()
    core.tag_decision(client, NAME, promoted)  # the CLI does this after promote
    register(client, tmp_path, "lab07-v2", 0.725)
    promote(client, tmp_path, "2")
    rolled = core.rollback(client, NAME, ALIAS, "1", "users report errors", tmp_path / "decisions")
    assert (tmp_path / "decisions" / rolled["decision_file"]).is_file()
    tags = client.get_model_version(NAME, "1").tags
    assert tags["promote.decision_file"] == promoted["decision_file"]
    assert tags["rollback.decision_file"] == rolled["decision_file"]


def test_two_decisions_in_one_second_get_two_files(tmp_path):
    record = {
        "operation": "promote",
        "decided_at": "2026-12-03T01:00:00+00:00",
        "candidate_version": "2",
        "registered_model": NAME,
        "status": "approved",
    }
    first = core.write_decision(tmp_path, dict(record))
    second = core.write_decision(tmp_path, dict(record))
    assert first.name == "20261203T010000+0000-promote-v2.json"
    assert second.name == "20261203T010000+0000.02-promote-v2.json"
    assert release.approving_decision(tmp_path, NAME, "2")[0] == second.name  # newest last


def test_a_local_file_error_is_not_reported_as_mlflow(capsys):
    from mlflow.exceptions import MlflowException

    from highrev.registry.__main__ import report

    assert report(FileExistsError("decisions/x.json"), "http://mlflow:5000") == 4
    assert capsys.readouterr().err.startswith("error: local file operation failed")
    assert (
        report(MlflowException("RESOURCE_DOES_NOT_EXIST: no version 9"), "http://mlflow:5000") == 1
    )
    assert capsys.readouterr().err.startswith("refused: MLflow at http://mlflow:5000 rejected")


def test_an_unreachable_mlflow_is_not_a_refusal(tmp_path, monkeypatch, capsys):
    """An outage exits 3 with ``unreachable:``; refusals and rejections exit 1."""
    import socket

    from highrev.registry.__main__ import main

    with socket.socket() as probe:  # a local port that nothing listens on
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    monkeypatch.chdir(tmp_path)
    for name in MLFLOW_ENVIRONMENT:
        monkeypatch.delenv(name, raising=False)
    reset_mlflow()
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"http://127.0.0.1:{port}")
    monkeypatch.setenv("MLFLOW_HTTP_REQUEST_MAX_RETRIES", "0")
    monkeypatch.setenv("SERVING_DIR", str(tmp_path / "serving"))
    pointer = {
        "model_version": "lab07-v1",
        "path": "models/lab07-v1",
        "registry_version": "1",
        "data_hash": "d1.dir",
    }
    (tmp_path / "serving").mkdir()
    (tmp_path / "serving" / "current.json").write_text(json.dumps(pointer), encoding="utf-8")
    assert main(["status"]) == 3
    out, err = capsys.readouterr()
    assert err.startswith(f"unreachable: MLflow at http://127.0.0.1:{port}")
    assert json.loads(out) == {"serving_pointer": pointer}  # status still shows what serves
    reset_mlflow()
