"""Offline checks of k8s/job-train.yaml (no cluster needed).

Run:  uv run --locked pytest tests/unit/test_k8s_train_job.py -q
"""

from pathlib import Path

import yaml

JOB = Path(__file__).resolve().parents[2] / "k8s" / "job-train.yaml"


def job():
    docs = [d for d in yaml.safe_load_all(JOB.read_text(encoding="utf-8")) if d]
    assert len(docs) == 1 and docs[0]["kind"] == "Job", "job-train.yaml must hold one Job"
    return docs[0]


def pod():
    return job()["spec"]["template"]["spec"]


def env(container):
    return {e["name"]: e.get("value") for e in container.get("env", [])}


def test_job_is_train_in_namespace_highrev():
    meta = job()["metadata"]
    assert meta["name"] == "train"
    assert meta["namespace"] == "highrev"


def test_init_container_trains_with_autogluon_then_main_promotes_with_project_image():
    spec = pod()
    init, main = spec["initContainers"], spec["containers"]
    assert [c["name"] for c in init] == ["train"]
    assert [c["name"] for c in main] == ["promote"]
    assert init[0]["image"] == "highrev-autogluon:local"
    assert main[0]["image"] == "highrev-project:local"
    for c in init + main:
        assert c["imagePullPolicy"] == "Never", f"{c['name']}: images are local, never pulled"
    assert init[0]["securityContext"]["runAsUser"] == 0, "the AutoGluon image needs root to write /serving"


def test_no_retry_and_a_deadline():
    spec = job()["spec"]
    assert spec["backoffLimit"] == 0, "a retry meets the same CANDIDATE name and fails"
    assert pod()["restartPolicy"] == "Never"
    assert isinstance(spec["activeDeadlineSeconds"], int) and spec["activeDeadlineSeconds"] > 0


def test_every_container_has_memory_requests_and_limits():
    spec = pod()
    for c in spec["initContainers"] + spec["containers"]:
        res = c["resources"]
        assert "memory" in res["requests"] and "memory" in res["limits"], c["name"]


def test_uses_the_three_claims_and_never_mounts_run():
    spec = pod()
    claims = {v["name"]: v["persistentVolumeClaim"]["claimName"] for v in spec["volumes"]}
    assert claims == {"project": "project", "serving": "serving", "run": "run"}
    for c in spec["initContainers"] + spec["containers"]:
        paths = {m["name"]: m["mountPath"] for m in c["volumeMounts"]}
        assert paths == {"project": "/workspace", "serving": "/serving", "run": "/lab06-run"}, c["name"]
        for m in c["volumeMounts"]:
            assert m["mountPath"].rstrip("/") != "/run", f"{c['name']}: mount at /lab06-run, not /run"
    assert not any("hostPath" in v for v in spec["volumes"]), "paths belong in volumes.yaml"


def test_candidate_is_one_value_used_as_version_and_folder():
    spec = pod()
    train, promote = spec["initContainers"][0], spec["containers"][0]
    assert env(train)["CANDIDATE"] and env(train)["VARIANT"]
    assert env(train) == env(promote), "one CANDIDATE and VARIANT for both containers"
    script = "\n".join(train["args"])
    assert '--version "$CANDIDATE"' in script and '--output "$out"' in script
    assert "out=/serving/models/$CANDIDATE" in script, "the folder name must equal the version"
    assert "lab07-model.json" in script, "the init container skips a model that exists"
    assert 'promote.sh "$CANDIDATE"' in "\n".join(promote["args"])


def test_main_container_reads_the_shared_settings_and_the_admin_token():
    main = pod()["containers"][0]
    refs = main["envFrom"]
    assert {"configMapRef": {"name": "highrev-env"}} in refs
    assert {"secretRef": {"name": "api-admin"}} in refs
