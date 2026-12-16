"""Offline checks of the manifests in k8s/ (no cluster needed).

Run all:        uv run --locked pytest tests/unit/test_k8s_manifests.py -q
Your Job only:  uv run --locked pytest tests/unit/test_k8s_manifests.py -k job -q
The supplied files: ... -k "not job"

The tests whose names start with test_job_ fail until TODO 1 in k8s/job-loop.yaml is done.
"""

from pathlib import Path

import pytest
import yaml

K8S = Path(__file__).resolve().parents[2] / "k8s"
STAGES = ["replay", "collect", "validate", "score", "track", "decide"]
CLUSTER_SCOPED = {"Namespace", "PersistentVolume"}


def load(name):
    path = K8S / name
    if not path.exists():
        pytest.fail(f"k8s/{name} is missing")
    return [d for d in yaml.safe_load_all(path.read_text(encoding="utf-8")) if d]


def find(docs, kind, name=None):
    for d in docs:
        if d["kind"] == kind and (name is None or d["metadata"]["name"] == name):
            return d
    pytest.fail(f"no {kind} {name or ''} found")


def pod_spec(doc):
    spec = doc["spec"]
    if doc["kind"] == "CronJob":
        spec = spec["jobTemplate"]["spec"]
    return (spec["template"] if "template" in spec else spec)["spec"]


def all_docs():
    return [(p.name, d) for p in sorted(K8S.glob("*.yaml")) for d in load(p.name)]


# ---- supplied files ---------------------------------------------------------------------------


def test_api_runs_strict_with_local_image_and_ready_probe():
    deploy = find(load("api.yaml"), "Deployment", "api")
    c = pod_spec(deploy)["containers"][0]
    env = {e["name"]: e.get("value") for e in c["env"]}
    assert env.get("STRICT_STARTUP") == "1", (
        "api.yaml: STRICT_STARTUP must be '1' (the pod must fail loudly without a model)"
    )
    assert c["imagePullPolicy"] == "Never", "api.yaml: imagePullPolicy must be Never (local image)"
    assert c["readinessProbe"]["httpGet"]["path"] == "/ready", "api.yaml: readiness must use /ready"


def test_api_service_exposes_10000():
    svc = find(load("api.yaml"), "Service", "api")
    assert svc["spec"]["ports"][0]["port"] == 10000


def test_base_has_mlflow_external_name_and_uri():
    docs = load("base.yaml")
    svc = find(docs, "Service", "mlflow")
    assert svc["spec"]["type"] == "ExternalName", "base.yaml: Service mlflow must be ExternalName"
    cm = find(docs, "ConfigMap", "highrev-env")
    assert cm["data"]["MLFLOW_TRACKING_URI"] == "http://mlflow:5000"


def test_no_manifest_mounts_at_run():
    # A read-only mount at /run breaks the service-account token mount.
    for name, doc in all_docs():
        if doc["kind"] not in {"Deployment", "Job", "CronJob", "Pod"}:
            continue
        spec = pod_spec(doc)
        for c in spec.get("containers", []) + spec.get("initContainers", []):
            for m in c.get("volumeMounts", []):
                path = m["mountPath"].rstrip("/")
                assert path != "/run" and not path.startswith("/run/"), (
                    f"{name}: {c['name']} mounts {m['name']} at {m['mountPath']}; use /lab06-run"
                )


def test_namespace_is_highrev_everywhere():
    for name, doc in all_docs():
        meta = doc["metadata"]
        if doc["kind"] == "Namespace":
            assert meta["name"] == "highrev", f"{name}: namespace object must be highrev"
        elif doc["kind"] == "PersistentVolume":
            assert doc["spec"]["claimRef"]["namespace"] == "highrev", f"{name}: claimRef namespace"
        else:
            assert meta.get("namespace") == "highrev", (
                f"{name}: {doc['kind']} {meta['name']} must set namespace: highrev"
            )


# ---- TODO 1: k8s/job-loop.yaml ----------------------------------------------------------------


def job_spec():
    return find(load("job-loop.yaml"), "Job", "loop")["spec"]


def test_job_args_are_the_scenario_then_six_stages_in_order():
    containers = job_spec()["template"]["spec"]["containers"]
    args = containers[0].get("args")
    assert args, "TODO 1 (a): the loop container has no args; add [scenario, six stages]"
    assert args[0] == "concept", (
        f"TODO 1 (a): the first arg is the scenario 'concept', not {args[0]!r}"
    )
    stages = args[1:]
    unknown = [s for s in stages if s not in STAGES]
    assert not unknown, f"TODO 1 (a): unknown stage(s) {unknown}; stages are {sorted(STAGES)}"
    assert len(set(stages)) == len(stages), f"TODO 1 (a): a stage is listed twice: {stages}"
    missing = [s for s in STAGES if s not in stages]
    assert not missing, f"TODO 1 (a): stage(s) missing from args: {missing}"
    pos = {s: stages.index(s) for s in stages}
    for first, second in zip(STAGES[:4], STAGES[1:5], strict=True):
        assert pos[first] < pos[second], (
            f"TODO 1 (a): {first} must run before {second} (stage order matters); got {stages}"
        )
    assert pos["decide"] > pos["score"], (
        "TODO 1 (a): decide reads scores.csv, so it runs after score"
    )


def test_job_restart_policy_never():
    policy = job_spec()["template"]["spec"].get("restartPolicy")
    assert policy == "Never", (
        "TODO 1 (b): a failed container must not be restarted in place: the pod must stay as it "
        f"is, with its log. Set the pod's restartPolicy accordingly (now {policy!r})"
    )


def test_job_backoff_limit_zero():
    limit = job_spec().get("backoffLimit")
    assert limit == 0, (
        "TODO 1 (b): a failed run must not be retried, because the replay guard would refuse "
        f"a retry. Set the Job's retry limit (backoffLimit) accordingly (now {limit!r})"
    )


def test_job_active_deadline_between_60_and_1800_seconds():
    deadline = job_spec().get("activeDeadlineSeconds")
    assert isinstance(deadline, int), "TODO 1 (c): set activeDeadlineSeconds (an integer)"
    assert 60 <= deadline <= 1800, (
        f"TODO 1 (c): activeDeadlineSeconds is {deadline}. Choose a deadline longer than a normal "
        "run (about 30 s, slower on a slow laptop) and short enough to notice a hang; "
        "the test accepts 60 to 1800"
    )
