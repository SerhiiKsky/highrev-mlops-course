"""TODO 4: the monitoring run knows where the served model came from.

Run in the project environment: uv run --locked pytest tests/unit/test_track_lineage.py -q
No server: a throwaway local registry with one hand-made version.
"""

import json
import os

import mlflow
import pytest
from mlflow.tracking import MlflowClient

from highrev.monitoring.track import registry_lineage, trip_context

NAME = "test-autogluon"
TAGS = {
    "model_version": "lab07-v2",
    "protocol_id": "p1",
    "git_commit": "abc",
    "training_lock_sha256": "train-lock",
    "project_lock_sha256": "lock-at-registration",
    "gate.status": "approved",
}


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
    tracking URI clears neither. Without this reset, the run below would be started in
    an experiment the new store does not have: "No Experiment with id=1 exists".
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
    c.create_registered_model(NAME)
    with mlflow.start_run() as run:
        pass
    c.create_model_version(NAME, (tmp_path / "predictor").as_uri(), run.info.run_id, tags=TAGS)
    c.run_id = run.info.run_id
    yield c
    reset_mlflow()


def test_a_hand_written_pointer_is_reported_as_unregistered(client):
    assert registry_lineage(client, NAME, None, "lab07-v1", "lock") == {
        "registry_version": "none",
        "gate_status": "unregistered",
    }


def test_the_served_version_is_traced_to_its_registry_lineage(client):
    lineage = registry_lineage(client, NAME, "1", "lab07-v2", "lock-at-registration")
    assert lineage == {
        "registry_version": "1",
        "registry_run_id": client.run_id,
        "gate_status": "approved",
        "protocol_id": "p1",
        "git_commit": "abc",
        "training_lock_sha256": "train-lock",
        "project_lock_sha256_registered": "lock-at-registration",
        "project_lock_sha256_now": "lock-at-registration",
        "project_lock_unchanged": "true",
    }


def test_a_changed_project_lock_is_visible(client):
    lineage = registry_lineage(client, NAME, "1", "lab07-v2", "lock-today")
    assert lineage["project_lock_unchanged"] == "false"
    assert lineage["project_lock_sha256_now"] == "lock-today"


def test_pointer_and_registry_disagreeing_is_an_error(client):
    with pytest.raises(ValueError):
        registry_lineage(client, NAME, "1", "lab07-v1", "lock")


def test_an_ungated_version_says_so(client):
    client.delete_model_version_tag(NAME, "1", "gate.status")
    assert registry_lineage(client, NAME, "1", "lab07-v2", "x")["gate_status"] == "not gated"


def test_every_value_is_a_string_for_mlflow_params(client):
    lineage = registry_lineage(client, NAME, 1, "lab07-v2", "x")  # an int from JSON
    assert all(isinstance(value, str) for value in lineage.values())


# ------------------------------------------------------------------------- supplied
def test_the_run_records_the_champion_and_the_release_at_track_time(client, tmp_path):
    lab07 = tmp_path / "lab07"
    assert trip_context(client, NAME, "champion", lab07) == (
        {"registry.champion_version": "none", "release.registry_version": "none"},
        None,
    )
    client.set_registered_model_alias(NAME, "champion", "1")
    lab07.mkdir()
    release = {"registry_version": "1", "decision_file": "20261203T010000+0000-promote-v1.json"}
    (lab07 / "release.json").write_text(json.dumps(release), encoding="utf-8")
    params, path = trip_context(client, NAME, "champion", lab07)
    assert params == {
        "registry.champion_version": "1",
        "release.registry_version": "1",
        "release.decision_file": "20261203T010000+0000-promote-v1.json",
    }
    assert path == lab07 / "release.json"
