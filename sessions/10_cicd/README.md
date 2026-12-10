# Lab 10 student assets

Start with the [student brief](../10-cicd-and-model-registry.md). Work in your own
individual exercise project at its Lab 09 exit, never in the course checkout or the
team project. The brief has the exact copy commands for each file, at the step where
you need it. Copy blocks for new files refuse to overwrite an existing destination;
blocks that replace an earlier lab's file first check that your copy has no
uncommitted changes, and Git keeps the old version.

Inside each folder below, paths are the paths in your project: for example
`task-b-registry/src/highrev/registry/core.py` goes to `src/highrev/registry/core.py`.
The files in `ci/`, `api-cards.md` and the two checklists are the exceptions; their
destinations are in the table.

## What you implement and what is supplied

| TODO | Where | Exercise | Your work |
| --- | --- | --- | --- |
| TODO 1 | `register_version` in `src/highrev/registry/core.py` | L10-E2 | log the predictor folder as one MLflow run and create a registry version from it |
| TODO 2 | `promote` in `src/highrev/registry/core.py` | L10-E3 | the decision: call your Lab 06 gate, move the alias only on approval, tag, record |
| TODO 3 | `.github/workflows/lab07.yml` | L10-E5 | merge the `release-gate` job and make `image` wait for it |
| TODO 4 | `registry_lineage` in `src/highrev/monitoring/track.py` | L10-E6 | look the served version up in the registry and return its gate result and lineage |

Everything else is supplied: the command line, deploy, rollback, export and the
release check, the tests, and the Lab 10 replacements of three Lab 09 files. The
docstrings of the four TODOs are their contracts; [api-cards.md](task-b-registry/api-cards.md)
names the MLflow calls for TODO 1 and TODO 2.

## Asset map

| Course asset | Destination in your exercise project | When | Purpose | Your work |
| --- | --- | --- | --- | --- |
| [lab09-replacements/compose.yaml](lab09-replacements/compose.yaml) | `compose.yaml` (replaces the Lab 09 file) | Before class | Lab 09 system with the Lab 09 repairs; jobs `project` and `ag` run as `${HOST_UID:-0}:${HOST_GID:-0}` with `HOME=/tmp` | review the diff; Linux: add the `.env` line |
| [lab09-replacements/scripts/cycle.sh](lab09-replacements/scripts/cycle.sh) | `scripts/cycle.sh` (replaces the Lab 09 file) | Before class | One monitoring window; checks served = pointer before scoring and scored = served before Track; a failing Track stops with `STOP at Track:` | run (E1, E6) |
| [lab09-replacements/src/highrev/monitoring/validate.py](lab09-replacements/src/highrev/monitoring/validate.py) | `src/highrev/monitoring/validate.py` (replaces the Lab 08 file) | Before class | Keeps `drift.html` reports it was not asked for; the Lab 09 version deleted them | read |
| [task-b-registry/ci/preflight.yml](task-b-registry/ci/preflight.yml) | `.github/workflows/preflight.yml` on a `preflight` branch, never on `main` | Before class | Workflow that runs on a pull request and checks your self-hosted runner at the Lab 09 exit: shell, `uv`, MLflow, `uv sync`, imports of `highrev` and `mlflow` | run from a pull request, then close it unmerged |
| [task-b-registry/src/highrev/registry/\_\_init\_\_.py](task-b-registry/src/highrev/registry/__init__.py) | `src/highrev/registry/__init__.py` | L10-E2 | Package docstring | read |
| [task-b-registry/src/highrev/registry/\_\_main\_\_.py](task-b-registry/src/highrev/registry/__main__.py) | `src/highrev/registry/__main__.py` | L10-E2 | Command line: `register`, `promote`, `deploy`, `rollback`, `status`, `export`, `check-release`; prefixes and exit codes | read |
| [task-b-registry/src/highrev/registry/core.py](task-b-registry/src/highrev/registry/core.py) | `src/highrev/registry/core.py` | L10-E2 | Lineage tags, duplicate refusal, cards, decision files, rollback, deploy from the alias | **implement** TODO 1 (E2) and TODO 2 (E3) |
| [task-b-registry/src/highrev/registry/release.py](task-b-registry/src/highrev/registry/release.py) | `src/highrev/registry/release.py` | L10-E2 (imported by the command line) | `export` (champion → `lab07/model`, `lab07/release.json`) and `check-release` (the CI rule) | read; run in E5 |
| [task-b-registry/conf/base/parameters_registry.yml](task-b-registry/conf/base/parameters_registry.yml) | `conf/base/parameters_registry.yml` | L10-E2 | Experiment, registered model, alias, gate limits | change a limit only with a written reason |
| [task-b-registry/tests/unit/test_registry.py](task-b-registry/tests/unit/test_registry.py) | `tests/unit/test_registry.py` | L10-E2 | 17 tests against a throwaway local store | run |
| [task-b-registry/tests/unit/test_release.py](task-b-registry/tests/unit/test_release.py) | `tests/unit/test_release.py` | L10-E2 | 10 tests of `export` and `check-release` | run |
| [task-b-registry/api-cards.md](task-b-registry/api-cards.md) | read only | L10-E2, L10-E3 | MLflow calls for TODO 1 and TODO 2 | read |
| [task-b-registry/ci/release-gate.yml](task-b-registry/ci/release-gate.yml) | merge into `.github/workflows/lab07.yml` | L10-E5 | The `release-gate` job for your self-hosted runner, with instructions in its comments | **TODO 3** |
| [task-c-full-trip/src/highrev/monitoring/track.py](task-c-full-trip/src/highrev/monitoring/track.py) | `src/highrev/monitoring/track.py` (replaces the Lab 09 file) | L10-E6 | Monitoring run that records the served model's registry version, gate result, champion, release and lock SHA-256s; prints the `Trip:` line | **implement** TODO 4 |
| [task-c-full-trip/tests/unit/test_track_lineage.py](task-c-full-trip/tests/unit/test_track_lineage.py) | `tests/unit/test_track_lineage.py` | L10-E6 | 7 tests; 6 need TODO 4 | run |
| [observation-checklist.md](observation-checklist.md) | `notes/session-10.md` | B0 | Predictions and observations per exercise, the trip table | fill in |
| [exit-checklist.md](exit-checklist.md) | read, or append to your notes | L10-E6 | Ungraded self-check | tick |

Unit tests of the supplied starter, run in the project environment
(`uv run --locked pytest …`), before your TODOs:

| Test file | Before your work | After your work |
| --- | --- | --- |
| `tests/unit/test_registry.py` | 14 failed, 3 passed | 17 passed (TODO 1 and 2) |
| `tests/unit/test_release.py` | 9 failed, 1 passed | 10 passed (TODO 1 and 2) |
| `tests/unit/test_track_lineage.py` | 6 failed, 1 passed | 7 passed (TODO 4) |

Every failure before your work stops at `NotImplementedError: TODO 1: register_version`
(registry and release tests) or `NotImplementedError: TODO 4: registry_lineage` (track
tests). Your own tests from earlier labs keep their results.

## Command line contract (`python -m highrev.registry`)

Run it as a `project` job with the brief's `J` helper; CI runs `check-release` on your
runner. Every command prints JSON on stdout when it succeeds and one line on stderr
when it does not:

| Exit | Prefix on stderr | Meaning |
| --- | --- | --- |
| 0 | none | done |
| 1 | `refused:`, or `"status": "rejected"` in the JSON | a rule said no; something was decided, and the reason is printed |
| 2 | argparse usage, or `error: MLFLOW_TRACKING_URI is not set` | usage error |
| 3 | `unreachable: MLflow at … did not answer (…); is the Compose stack up?` | MLflow did not answer; no decision was made |
| 4 | `error: local file operation failed (…)` | a file in `serving/` or `data/08_reporting/registry/` could not be written; run `J status` before retrying |

## Where Lab 10 state lives

| State | Location | In Git? |
| --- | --- | --- |
| Registered model `highrev-autogluon`, versions, tags, alias `champion` | MLflow backend store: `mlflow.db` in the Docker volume `highrev_mlflow` | no; `docker compose down -v` deletes it |
| Registered predictor files (`predictor/` of run `candidate-<model_version>`) | MLflow artifact store: `/mlflow/artifacts` in the same volume | no |
| Decision files (one per promote or rollback) | `data/08_reporting/registry/decisions/` | no (ignored since Lab 04) |
| Serving pointer and model folders | `serving/current.json`, `serving/models/<model_version>/` | no (ignored since Lab 09) |
| Released model and its audit record | `lab07/model/`, `lab07/release.json` on your release branch | yes |
| Monitoring runs with `registry.*` params | experiment `lab09-monitoring` in MLflow | no |
| `release-gate` runs | GitHub Actions of your private repository | no |
| Your user and group ids for job containers (Linux only) | `.env` | no (ignored by the Before class check) |

The pointer keeps the Lab 09 contract; `deploy` fills `registry_version` as a JSON
string:

```json
{"model_version": "lab07-v2", "path": "models/lab07-v2", "registry_version": "2", "data_hash": "<md5 line of data/01_raw.dvc>"}
```

Teacher solutions are not part of this folder or of the course repository.
