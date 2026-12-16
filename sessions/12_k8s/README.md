# Lab 12 student assets

Start with the [student brief](../12-kubernetes-and-kubeflow.md). Work in your own exercise
project at the end of Lab 11, on the branch `lab12-k8s`. Never work in the course checkout.
One block in the brief ("Copy the Lab 12 files") copies eleven new files and two Lab 07 files
before class. It copies nothing if one of the eleven already exists, it skips a Lab 07 file that is
byte for byte the supplied one (your project has it from the Lab 10 Gatekeeper bonus), and it
stops if your Lab 07 file differs: keep yours and ask the teacher. No file of Labs 01 to 11 is replaced.
Lab 12 edits no `pyproject.toml` and no `uv.lock`.

Paths in this folder are the paths in your project: `k8s/api.yaml` here goes to `k8s/api.yaml`
there.

## What you write

| TODO | File in your project | Exercise | Your work |
|---|---|---|---|
| TODO 1 | `k8s/job-loop.yaml` (three marked blocks) | L12-E3 | the order of the six stages, what Kubernetes does when the pod fails, how long the Job may run |

In L12-E4 you write no code. You read the supplied training-and-promotion Job and its script, write
a **prediction** before each run, set two values in `k8s/job-train.yaml` (`VARIANT` and `CANDIDATE`,
one anchor), run variant D and then variant C, and fill an evidence table in your notes. The teacher
shows a CronJob in the Close; its file is not in this folder, and the teacher decides whether to
publish it after class. Everything else is supplied. The comments in each file are the contract.

## Asset map

| Course asset | In your project | Purpose | Your work |
|---|---|---|---|
| [k8s/base.yaml](k8s/base.yaml) | `k8s/base.yaml` | namespace `highrev`, ConfigMap `highrev-env`, Service `mlflow` (the door from a pod to MLflow in Docker Compose) | apply, read |
| `k8s/volumes.yaml` | generated, not in this folder | three PersistentVolumes and claims over **your** folders: `project`, `serving`, `run` | create with `scripts/k8s_volumes.sh`; never commit |
| [k8s/api.yaml](k8s/api.yaml) | `k8s/api.yaml` | Secret, Deployment and Service `api`: the prediction API in the cluster | apply, read, delete its pod |
| [k8s/job-loop.yaml](k8s/job-loop.yaml) | `k8s/job-loop.yaml` | the served loop as one Job; an init container makes the labelled stream | **implement** TODO 1; apply |
| [k8s/job-train.yaml](k8s/job-train.yaml) | `k8s/job-train.yaml` | one training-and-promotion run as a Job: an init container trains a candidate, the main container registers it, runs the Lab 06 gate and deploys it only if approved | read; set `VARIANT` and `CANDIDATE`; apply (L12-E4) |
| [scripts/promote.sh](scripts/promote.sh) | `scripts/promote.sh` | the main container's script: status, register, promote, deploy, reload the API, verify; the last line is `OUTCOME ...` | read; the Job runs it |
| [lab07/lab07/train_candidate.py](lab07/lab07/train_candidate.py) | `lab07/lab07/train_candidate.py` | trains one model variant for the init container; the same file as in the Lab 10 Gatekeeper bonus | none (skipped by the copy block if yours is identical) |
| [lab07/lab07/variants.json](lab07/lab07/variants.json) | `lab07/lab07/variants.json` | the model variants A to D that `train_candidate.py` knows | read (the copy block skips it if yours is identical) |
| [scripts/loop.sh](scripts/loop.sh) | `scripts/loop.sh` | runs named stages in order inside a pod; stops at the first failure; keeps the two identity checks of `cycle.sh` | read; the Job runs it |
| [scripts/k8s_volumes.sh](scripts/k8s_volumes.sh) | `scripts/k8s_volumes.sh` | writes `k8s/volumes.yaml` for your folders; with `--apply` tests them with a short pod | run (E1) |
| [scripts/l12_entry_check.sh](scripts/l12_entry_check.sh) | `scripts/l12_entry_check.sh` | read-only check that everything from Lab 11 is in place, including the two Lab 07 training files, the `training-input` folder of your Lab 06 run, and that the registry champion and `serving/current.json` name the same model | run (before class) |
| [scripts/l12_reset.sh](scripts/l12_reset.sh) | `scripts/l12_reset.sh` | removes namespace `highrev` and the three volumes; optionally starts the Compose `api`; it does **not** undo a promotion | run (end of class) |
| [tests/unit/test_k8s_manifests.py](tests/unit/test_k8s_manifests.py) | `tests/unit/test_k8s_manifests.py` | offline tests of the manifests; the four `test_job_` tests are TODO 1 | run |
| [tests/unit/test_k8s_train_job.py](tests/unit/test_k8s_train_job.py) | `tests/unit/test_k8s_train_job.py` | offline tests of `k8s/job-train.yaml` (Job name and namespace, the two containers and images, no retry and a deadline, memory, the three claims and never `/run`, `CANDIDATE` as one value) | run |
| [observation-checklist.md](observation-checklist.md) | `notes/session-12.md` | the observations you cannot reconstruct later, with the E4 evidence table | fill in |
| [exit-checklist.md](exit-checklist.md) | read only | ungraded self-check | tick |
| [homework.md](homework.md) | the report template (the block at the end) goes to `notes/session-12-homework.md` | optional bonus homework | write, hand in a report |

## Test results to expect

| Test file | Before your work | After your TODO |
|---|---|---|
| `tests/unit/test_k8s_manifests.py` | 5 passed, 4 failed (`-k job` shows the 4) | TODO 1: 9 passed |
| `tests/unit/test_k8s_train_job.py` | 7 passed (supplied; none is a TODO) | 7 passed, also after you edit `VARIANT` and `CANDIDATE` |

Every failure of the first file names `TODO 1`. The numbers are the instructor's run on Windows
(12 passed and 4 failed before TODO 1 for both files together, 16 passed after). Run them in the
project root with `uv run --locked pytest tests/unit/test_k8s_manifests.py tests/unit/test_k8s_train_job.py -q`.

## Where Lab 12 state lives

| State | Location | In Git? |
|---|---|---|
| The API, the Job, the claims, the Service names | the cluster, namespace `highrev` | no (gone after `l12_reset.sh`) |
| Your folders as seen by the cluster | `k8s/volumes.yaml` (your paths) | no: the script lists it in `.git/info/exclude` |
| Prediction logs of the Job | `serving/predictions/2026-11-01.jsonl` to `2026-11-10.jsonl` | no |
| Simulated labels, frozen stream, reports of the Job | `data/05_serving/l12/concept`, `data/05_serving/served/l12-concept`, `data/08_reporting/monitoring/served/l12-concept` | no |
| The Job's MLflow run | experiment `lab09-monitoring`; the tag `window` ends with `served/l12-concept` | no (MLflow volume) |
| Trained candidates of the Job `train` | `serving/models/<CANDIDATE>` (for example `lab12-D-1`); never delete or edit one | no |
| Registry versions and decision files of the Job `train` | the MLflow registry (MLflow volume); `data/08_reporting/registry/decisions/` | no |
| The served model | `serving/current.json`: changed only by an **approved** run; `l12_reset.sh` does not undo it | no |
| Manifests, supplied files, notes | `k8s/`, `scripts/`, `lab07/`, `tests/`, `notes/session-12.md` | yes |

`l12` is the value of the variable `LOOP_TAG`. A new monitoring run needs a new tag **and** new dates:
`replay` refuses a date that is already logged. A new training run needs a new `CANDIDATE`: a name is used once.
