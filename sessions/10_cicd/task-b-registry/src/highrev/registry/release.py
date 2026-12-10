"""Release: put the champion in the image folder, and let CI ask the registry (supplied).

* ``export`` (your machine, a ``project`` job) copies the champion's verified predictor
  into ``lab07/model/``, the folder the Lab 07 image bakes, and writes
  ``lab07/release.json``: an audit record of the version, lineage, card and approving
  decision. You commit both.
* ``check_release`` (CI, ``release-gate`` job on your self-hosted runner) asks the live
  MLflow registry who the champion is, checks that the gate approved it, compares a
  SHA-256 of every file in ``lab07/model/`` with the registered artifacts, and reruns
  the gate's absolute limits under the committed policy (D2, 2026-12-02).
"""

import hashlib
import json
import shutil
from datetime import UTC, datetime
from pathlib import Path

METADATA = "lab07-model.json"
RECORD = "release.json"
LINEAGE = (
    "model_version",
    "protocol_id",
    "git_commit",
    "data_hash",
    "training_lock_sha256",
    "project_lock_sha256",
    "autogluon_lock_sha256",
)


class ReleaseError(Exception):
    """A refused release; the message names the rule that failed."""


def _sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _bytes(model_dir: Path) -> int:
    return sum(
        p.stat().st_size for p in Path(model_dir).rglob("*") if p.is_file() and p.name != METADATA
    )


def approving_decision(decisions: Path, name: str, version: str) -> tuple[str, dict]:
    """The newest approved promote decision for ``version`` in the decision folder."""
    found = []
    for path in sorted(Path(decisions).glob(f"*-promote-v{version}.json")):
        record = json.loads(path.read_text(encoding="utf-8"))
        if record.get("registered_model") == name and record.get("status") == "approved":
            found.append((path.name, record))
    if not found:
        raise ReleaseError(
            f"No approved promote decision for version {version} in {Path(decisions).as_posix()}: "
            "only a version that passed the gate can be released."
        )
    return found[-1]


def export_release(
    client,
    name: str,
    alias: str,
    serving: Path,
    decisions: Path,
    lab07: Path,
    replace: bool = False,
) -> dict:
    """Write the champion into ``lab07/model`` and record why it may be released."""
    from highrev.registry import core  # MLflow is needed here, not in check_release

    version = core.champion(client, name, alias)
    if version is None:
        raise ReleaseError(f"No {alias} in {name}: promote a version first.")
    if version.tags.get("gate.status") != "approved":
        raise ReleaseError(f"Version {version.version} is {alias} but not approved by the gate.")
    decision_file, decision = approving_decision(decisions, name, str(version.version))
    core.deploy(client, name, alias, serving)  # verified copy in serving/models/<model_version>
    model_version = version.tags["model_version"]
    source = Path(serving) / "models" / model_version
    target = Path(lab07) / "model"
    if target.exists():
        if (
            (target / METADATA).is_file()
            and _sha256(target / METADATA) == _sha256(source / METADATA)
            and _bytes(target) == _bytes(source)
        ):
            how = "unchanged"
        elif not replace:
            raise ReleaseError(
                f"{target.as_posix()} holds a different model. Commit or inspect it, then "
                "rerun with --replace (Git keeps the old one)."
            )
        else:
            shutil.rmtree(target)
            how = "replaced"
    else:
        how = "created"
    if how != "unchanged":
        shutil.copytree(source, target)
    record = {
        "registered_model": name,
        "alias": alias,
        "registry_version": str(version.version),
        "run_id": version.run_id,
        "lineage": {key: version.tags.get(key) for key in LINEAGE},
        "card": core.card(client, version),
        "model_metadata_sha256": _sha256(target / METADATA),
        "decision_file": decision_file,
        "decision": decision,
        "exported_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    (Path(lab07) / RECORD).write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return {
        "release": (Path(lab07) / RECORD).as_posix(),
        "model": how,
        "registry_version": record["registry_version"],
        "model_version": model_version,
    }


def manifest(folder: Path) -> dict:
    """SHA-256 of every file in a model folder, by relative path."""
    folder = Path(folder)
    return {
        p.relative_to(folder).as_posix(): _sha256(p)
        for p in sorted(folder.rglob("*"))
        if p.is_file()
    }


def check_release(client, name: str, alias: str, lab07: Path, policy: dict, gate_reasons) -> dict:
    """CI rule, asked of the live registry: is ``lab07/model`` the approved champion?

    Runs on the self-hosted runner next to your Compose MLflow. ``release.json`` is not
    consulted: the registry, not a committed file, decides.
    """
    import tempfile

    import mlflow

    from highrev.registry import core

    model = Path(lab07) / "model"
    if not (model / METADATA).is_file():
        raise ReleaseError(f"No {(model / METADATA).as_posix()}: nothing to release.")
    version = core.champion(client, name, alias)
    if version is None:
        raise ReleaseError(f"No {alias} in {name}: nothing has been approved.")
    failures = []
    if version.tags.get("gate.status") != "approved":
        failures.append(
            f"{alias} points at version {version.version}, which the gate did not "
            f"approve (gate.status={version.tags.get('gate.status')!r})"
        )
    committed = manifest(model)
    with tempfile.TemporaryDirectory() as folder:
        local = Path(
            mlflow.artifacts.download_artifacts(artifact_uri=version.source, dst_path=folder)
        )
        registered = manifest(local)
    if committed != registered:
        differing = sum(
            1 for k in committed.keys() | registered.keys() if committed.get(k) != registered.get(k)
        )
        failures.append(
            f"lab07/model is not {alias} version {version.version} "
            f"({version.tags.get('model_version')}): "
            f"{differing} {'file differs' if differing == 1 else 'files differ'}, "
            f"{core.manifest_differences(committed, registered)}"
        )
    reasons = gate_reasons(core.card(client, version), None, policy)
    if reasons:
        failures.append(
            f"the committed gate policy rejects version {version.version} now: {reasons}"
        )
    if failures:
        raise ReleaseError("; ".join(failures))
    return {
        "status": "releasable",
        "registry_version": str(version.version),
        "model_version": version.tags.get("model_version"),
        "run_id": version.run_id,
        "files": len(committed),
    }
