# Lab 12: Kubernetes — run the ML lifecycle as Jobs

## Incident and goal

"Two monitoring runs collide on the same prediction log, the service runs only while one person's
laptop is awake and logged in, and a new model reaches the API only when someone types the right
commands in the right order."

At the end of [Lab 11](11-monitoring-served-traffic.md) your loop works, but only when one
person types it. `scripts/cycle.sh` starts containers and calls `curl` from your own computer, and
it reads and writes folders on your disk. The API is one container on one laptop: if the laptop
sleeps, the service is gone. Two people who start the loop together write into the same log, and a
run that stops halfway leaves a partial log that somebody moves by hand. Training, registering,
passing the gate and deploying are commands too, and they are typed one after the other by a person.

Today the same stages run without you at the keyboard, and you change no line of the monitoring
or registry code. Each stage already is a command with an exit code, so a cluster can run it as a
Job. The lab shows the whole lifecycle as Jobs: you set up the cluster, run the API, build the
monitoring Job yourself, and run a supplied training-and-promotion Job.

The question behind every exercise: **how do serving, monitoring and promotion run without a person
typing the commands, and how do they fail loudly when something is wrong?**

By the end you can:

1. apply manifests to a local Kubernetes cluster;
2. say what keeps the API up, and what decides when it receives traffic;
3. run the six monitoring stages as one Job, in an order that works and with a failure policy
   that does not hide errors (TODO 1);
4. read a supplied training-and-promotion Job, predict whether the quality gate approves a candidate,
   run it twice, and show from the registry, the pointer and `/health` what changed;
5. name what Lab 12 still does not automate.

This lab is individual and ungraded. You write the stage list and failure policy of one Job
(`k8s/job-loop.yaml`); the training-and-promotion Job is supplied and you read it, predict and run
it. Keep your notes in `notes/session-12.md`, started from the
[observation checklist](12_k8s/observation-checklist.md).

**This is your orchestration artifact for the final project.** The
[final project rubric](../FINAL_PROJECT_RUBRIC.md) has an orchestration criterion, and the rubric is
the only authority for grading. You leave this lab with Kubernetes manifests that you applied to a
local cluster: the API, the monitoring Job and the training-and-promotion Job. Ask the teacher
which orchestration evidence your team shows.

## Before class

Do this whole section before class: Kubernetes and `uv` download packages. The instructor tested
this lab on Windows with Docker Desktop and Git Bash only; the folder paths use a Docker Desktop
form that Linux and macOS lack.

### Previous state

You need your own exercise project at the end of
[L11-E3](11-monitoring-served-traffic.md#l11-e3--one-model-per-date-and-the-served-cycle-todo-2)
at the least: both Lab 11 TODOs are committed, Compose `mlflow` is healthy, the images
`highrev-project:local` and `highrev-autogluon:local` exist, `serving/current.json` names your
champion, and the Lab 06 run folder is on your disk. The registry from Lab 10 holds your champion
and your Lab 06 gate settings (`conf/base/parameters_registry.yml`). No step of Lab 12 builds an
image, and none adds a package: `pyproject.toml` and `uv.lock` do not change.

**Memory.** Kubernetes needs about 1 to 1.5 GB more RAM. Docker Desktop should have 8 GB or more
(Settings, Resources, or `.wslconfig`). Stop every Compose project that is not this one. A computer
that cannot run the cluster reads `k8s/job-train.yaml` and `scripts/promote.sh`, runs the offline
tests of E4 step 1, and watches the teacher's cluster for the rest. **Model names:** this brief
writes `lab07-v2`; read your own name where yours differs.

### The variable block

Update your course checkout (`git pull` in it) and look at the [asset list](12_k8s/README.md).
Commands are Bash (Git Bash on Windows), in your project root. Run this block in **every new
terminal**, with your own three absolute paths. `run` is your Lab 06 run folder, the one that
holds `comparison/`:

```bash
course='/path/to/highrev-mlops-course'
project='/path/to/your-exercise-project'
run='/path/to/your-lab06-run'
export MSYS_NO_PATHCONV=1 run            # Git Bash: do not rewrite arguments that start with /
cd "$project"
pack="$course/sessions/12_k8s"           # the Lab 12 files
api=http://127.0.0.1:8007                # the Compose api (before and after class)
kapi=http://127.0.0.1:8008               # the API pod, through a port-forward (E2, E3)
wait_api() {
  for attempt in {1..30}; do curl -s -m 2 "$api/ready" > /dev/null && return 0; sleep 1; done
  echo "STOP: API did not answer; inspect docker compose ps -a and docker compose logs api"; return 1
}
git branch --show-current
kubectl config current-context           # must print docker-desktop; if not, stop and run: kubectl config use-context docker-desktop
```

Before you turn Kubernetes on (below) the last line may print an error: that is fine. Afterwards
it must say `docker-desktop` in every terminal, because the plain `kubectl` commands of this lab
act on whatever cluster the context names.

### Your Lab 12 branch

Start from the branch with your finished Lab 11, `lab11-served` (or `main` if you merged it).

```bash
start=lab11-served                       # or: start=main
git status --short                       # must print nothing
git switch "$start" && if grep -q 'raise NotImplementedError' src/highrev/monitoring/served.py; then
  echo "STOP: the Lab 11 TODOs are not done on $start"
else
  git switch -c lab12-k8s
fi
```

After the `STOP`, find the branch with your Lab 11 work (`git branch --all`) and change `start`.
Do not push the new branch in class. If `lab12-k8s` already exists, you did this step before:
`git switch lab12-k8s`.

### Copy the Lab 12 files

Eleven new files, and two Lab 07 files that your project may already have from the Lab 10
Gatekeeper bonus. None of the eleven replaces an earlier file. The block copies nothing if one of them
already exists, skips a Lab 07 file that is byte for byte the supplied one, and stops if yours
differs.

```bash
new=(k8s/base.yaml k8s/api.yaml k8s/job-loop.yaml k8s/job-train.yaml
  scripts/loop.sh scripts/promote.sh scripts/k8s_volumes.sh scripts/l12_entry_check.sh scripts/l12_reset.sh
  tests/unit/test_k8s_manifests.py tests/unit/test_k8s_train_job.py)
shared=(lab07/lab07/train_candidate.py lab07/lab07/variants.json)
copy=()
clash=0
stop() { echo "STOP: $1"; clash=1; }
[ -d "$pack/k8s" ] || stop "no Lab 12 files in $pack; check course="
[ "$(git branch --show-current)" = lab12-k8s ] || stop "not on branch lab12-k8s"
for f in "${new[@]}"; do [ ! -e "$f" ] || stop "$f exists; inspect it before copying"; done
for f in "${shared[@]}"; do
  if [ ! -f "$pack/$f" ]; then stop "$pack/$f is missing; check course="
  elif [ ! -e "$f" ]; then copy+=("$f")
  elif cmp -s "$pack/$f" "$f"; then echo "skip: $f is identical to the supplied file"
  else stop "$f differs from the supplied file; inspect it before copying"; fi
done
if [ "$clash" = 0 ]; then
  mkdir -p k8s scripts tests/unit lab07/lab07
  for f in "${new[@]}" "${copy[@]}"; do cp "$pack/$f" "$f" || stop "$f was not copied"; done
fi
[ "$clash" = 0 ] && git add "${new[@]}" "${copy[@]}" && git commit -m "Lab 12: supplied files"
```

Expected: `11 files changed` when both Lab 07 files were already yours and identical, or `13 files
changed` when your project had neither. If all eleven files "exist", you already ran this block: do
not copy them by hand, you would lose your TODO 1. A `STOP:` line for a Lab 07 file means that your
`train_candidate.py` or `variants.json` is not the supplied one: keep yours, do not overwrite it, and
ask the teacher before you go on.

### Turn on Kubernetes

In Docker Desktop open Settings, then Kubernetes, and enable it, with the cluster type **kubeadm**
(one node), not `kind`. Menu names can differ between versions. The instructor's first start took
two to three minutes and pulled about 0.75 GB of images; running containers kept running.

```bash
kubectl config use-context docker-desktop
kubectl get nodes                        # one node, STATUS Ready
```

### Stop the Compose API, then check

While the API runs in the cluster, the Compose `api` must be **stopped**. The pod and the container
write the same prediction log, and two writers break the replay's line count. Keep `mlflow` up.

```bash
docker compose up -d --wait mlflow
docker compose stop api
docker compose ps                        # only mlflow is running (healthy)
bash scripts/l12_entry_check.sh "$run"
```

The check changes nothing and takes from about ten seconds to a minute (it runs your Lab 11 tests).
It also looks, read-only, for the two Lab 07 files, for `comparison/training-input` in your Lab 06
run folder (the data the training Job reads), and for the same model name in the pointer and on the
registry's `champion`. Every check line starts
with `ok:`, and the last line is `RESULT: ready for Lab 12`. A `WARN:` line is advice;
a `MISSING:` line names its own fix. A missing image or failing Lab 11 tests (TODOs not done): ask
the teacher. `MISSING: highrev-autogluon:local is older than Lab 11`: your image is from before Lab 11; rebuild it
with the Lab 11 step `docker compose build api`, then run the check again (Lab 12's own steps build nothing).

## Concepts

### The whole ML lifecycle as Jobs

Since Lab 06 you have prepared data, trained, registered, gated, deployed, served and monitored a
model, each as a command typed by a person. A cluster can run each command that ends with an exit
code, as an object that starts, finishes and records whether it succeeded. The picture shows the
lifecycle of your project and where Lab 12 puts Kubernetes:

```mermaid
flowchart LR
  KEDRO["Kedro data prep"] --> DS["Lab 06 datasets<br/>comparison/ partitions"]
  subgraph K8S["Kubernetes, namespace highrev (Docker Desktop)"]
    TRAIN["Training Job<br/>AutoGluon image"] --> REG["Register"]
    REG --> GATE{"Quality gate<br/>vs champion"}
    GATE -->|approved| DEP["Deploy<br/>pointer + reload"]
    GATE -->|rejected| KEEP["Keep champion"]
    DEP --> API["API Deployment<br/>+ Service"]
    MON["Monitoring Job"] <-->|"requests / prediction logs"| API
    MON --> SIG["Retrain signal"]
  end
  DS --> TRAIN
  REG -.-> MLF[("MLflow Registry<br/>Compose, outside K8s")]
  GATE -.-> MLF
  DEP -.-> MLF
  SIG -. "not automated" .-> KEDRO
```

Read it from the left. The Kedro pipeline and the Lab 06 datasets stay outside the cluster. Inside,
the training Job trains a candidate; it is registered and the quality gate compares it with the
champion. If it is approved it is deployed (the pointer file changes and the API reloads), and
if it is rejected the champion keeps serving. The monitoring Job calls the API, reads its prediction
logs and writes a retrain signal. MLflow stays in Compose (dashed lines). The dashed arrow from the
signal back to data preparation is a gap: nothing follows it yet. The API receives all seven features
in each request, so there is no feature store and no online features. Register, gate and deploy run in
the same pod as the training step: the picture shows steps, not pods.

### The objects

**Cluster and node.** Kubernetes runs containers for you on one or more computers and keeps them
as you described. Docker Desktop's version has one **node**, your own computer. A **namespace** is a
folder of names inside the cluster; today's objects live in `highrev`. A **manifest** is a YAML
file that says what should exist: `kubectl apply -f file.yaml` hands it to the cluster, which makes
it true and keeps it true.

**Pod and Deployment.** A *pod* is the smallest thing that runs: one or more containers started
together, here from your local images. A pod does not repair itself. A *Deployment* says "keep
this pod running": if it dies or you delete it, a new one is created. The API is a Deployment.

**Service, readiness, liveness.** A *Service* is a stable name in front of pods: inside the cluster,
`http://api:10000` reaches whichever API pod is ready, the address your monitoring code already uses
(`API_URL`). The cluster asks each container two questions. *Readiness*: may you receive traffic
now? A pod that is not ready is left out of the Service. *Liveness*: are you alive? If not, the
container is restarted. Your API answers the first on `/ready` (503 until a model is loaded) and the
second on `/health` (always answers).

**Job and CronJob.** A *Job* means "run this to the end, once": it starts a pod, waits, and records
whether it succeeded. The six monitoring stages are one Job, and the training-and-promotion chain
is another. If the pod fails, the Job decides what happens next: you decide that for the first one
(TODO 1). A Job that is `Complete` says that the process exited with 0, not that its result is the
one you hoped for: the log says what was decided. A *CronJob* is a Job on a schedule; the teacher
shows one, kept **suspended**, so it never fires by itself in class. A pod may also have
*init containers*: they run one at a time, in the order written, each to the end, before the main
containers start, and if one fails the main container never starts.

**ConfigMap and Secret.** Settings that pods read as environment variables: a ConfigMap holds plain
ones (`SERVING_DIR`, `API_URL`, `MLFLOW_TRACKING_URI`, as in `compose.yaml`), a Secret the admin
token of the API.

**PersistentVolume and claim.** A *PersistentVolume* is a piece of storage, here one of your own
folders. A *claim* is what a pod asks for by name. Your manifests only say `project`, `serving` or
`run`; `k8s_volumes.sh` writes the file that connects each name to **your** folder, so no `D:\`
path appears in a manifest.

### Which step runs where

For each step the table names the command, the image that runs it, the Kubernetes object that would
run it, and what it is in this lab. The class reads it with the teacher; in E2 to E4 you run the rows
marked supplied or built by you.

| Step | Command | Image | Kubernetes object | In this lab |
|---|---|---|---|---|
| Data prep and Lab 06 datasets | the Kedro pipeline; the Lab 06 run folder `comparison/` | project | none | not orchestrated (you have the folder from Lab 06) |
| Train candidate | `python -m lab07.train_candidate --variant … --version … --output serving/models/…` | `highrev-autogluon:local` | init container `train` of Job `train` | supplied (E4) |
| Register | `python -m highrev.registry register` | `highrev-project:local` | main container `promote` of Job `train`, through `scripts/promote.sh` | supplied (E4) |
| Quality gate | `python -m highrev.registry promote` (your Lab 06 gate against the champion) | project | same container | supplied (E4) |
| Deploy: pointer and reload | `registry deploy` writes `serving/current.json`; then `POST /admin/reload`, and `/health` is checked | project | same container | supplied (E4) |
| Serve | `uvicorn lab07.live_api:app` (`lab07/lab07/live_api.py`); the model is chosen by `serving/current.json` | `highrev-autogluon:local` | Deployment and Service `api` | supplied (E2) |
| Monitor (six stages: collect, decide, replay, score, track, validate) | `bash scripts/loop.sh …` (`src/highrev/monitoring/`; `scripts/cycle.sh` stays on your computer) | project | Job `loop` | built by you (E3, TODO 1); the CronJob that starts it on a schedule is a teacher demo, suspended |
| Retrain signal | `python -m highrev.monitoring decide` writes `retrain_signal.json` | project | the last stage of Job `loop` | part of E3 |
| Retrain trigger: something starts Job `train` when the signal says `retrain` | none | none | none | not orchestrated |
| Fresh training data: served predictions plus labels become new Lab 06 partitions | none | none | none | not orchestrated |
| Tracking and registry | the MLflow server | project, Compose `mlflow` | none; pods reach it through the Service `mlflow` | stays in Compose |
| Rollback | `registry rollback` (Lab 10) | project | none | not orchestrated: a person runs it |

In short, from `compose.yaml` to the cluster: service `api` becomes a Deployment and a Service;
the job `project` that `cycle.sh` starts becomes the Job `loop`; the Compose job `ag` that trains and the
registry commands you typed in Lab 10 become the Job `train`; `environment:` values become a
ConfigMap and a Secret; bind mounts become volumes and claims; `healthcheck` and `mem_limit` become
probes and memory limits; `mlflow` stays in Compose.

## Resuming after a break

Run the variable block, then look before you change anything (if `kubectl` cannot connect, wait
for Docker Desktop to finish starting Kubernetes):

```bash
git switch lab12-k8s && git log --oneline -3; git status --short
kubectl -n highrev get pods,jobs,pvc     # nothing, or what you applied
docker compose ps                        # mlflow must be running; api stopped
uv run --locked pytest tests/unit/test_k8s_manifests.py -q -k job   # 4 failed: TODO 1 open; 4 passed: done
ls data/05_serving/l12
kubectl -n highrev get job train         # NotFound, or the last training run
ls serving/models                        # a folder per trained candidate: lab12-D-1, lab12-C-1
```

| You see | Continue with |
|---|---|
| no namespace `highrev`, or claims missing | L12-E1 steps 1 and 2 |
| the `-k job` run shows `4 failed` | L12-E3 (E2 first if there is no pod `api`) |
| `4 passed`, and no `data/05_serving/l12` | L12-E3 step 4 |
| `data/05_serving/l12` exists, Job `Complete` | L12-E3 step 6 |
| the Job `loop` is done and `serving/models` has no `lab12-D-1` | L12-E4 (step 1; the supplied files need no TODO) |
| `serving/models/lab12-D-1` exists, no `lab12-C-1` | L12-E4 step 4 to read run D, then step 5 |
| both folders exist | L12-E4 step 6, then the evidence table (step 7) |

A port-forward ends with its terminal and with the pod it was started for: run it again when `curl`
on 8008 gives nothing. Never run `docker compose down -v`: it deletes your MLflow runs and your
registry. After `l12_reset.sh` a new Job with the tag `l12` meets your logs of 2026-11-01 to
2026-11-10 and is refused (E3 step 6). A name in `serving/models` is spent: a run of the Job `train`
needs a new `CANDIDATE` (E4).

## Opening — What still needs a person?

**Purpose:** see which steps of your lifecycle depend on you, and which a cluster can take.
**Start:** "Before class" is done. The teacher runs the Lab 11 cycle on a scenario that is already
logged and shows the guard refuse it; you run nothing. Then the teacher walks the lifecycle picture
and the table of "Concepts", step by step: what is a command today, which image runs it, which
Kubernetes object would run it.

1. Start your notes (the command refuses to overwrite):
   ```bash
   test ! -e notes/session-12.md && cp "$pack/observation-checklist.md" notes/session-12.md \
     && echo "notes started" || echo "STOP: notes/session-12.md exists; inspect it"
   ```

2. Look at the table "Which step runs where" in "Concepts" with the teacher. Today the cluster runs
   three parts: serving (E2), monitoring (E3), and one chain of train, register, gate and deploy (E4).
   Which rows does it not run (data prep, the retrain trigger, fresh data), and which of them does
   Kubernetes at least reach (MLflow)? Write one line in your notes: what in Lab 11 still depends
   on a person, and what happens if two people do it at once?

## L12-E1 — Cluster check and supplied base

**Purpose:** a cluster is a second place to run the same containers; your data stays in your folders.
**Start:** Kubernetes Ready, the Compose `api` stopped, the entry check passed. **Supplied:**
`k8s/base.yaml` and `scripts/k8s_volumes.sh`. **Your work:** apply, read, explain. No code.

1. Check the cluster, then apply the base:
   ```bash
   kubectl config current-context
   kubectl get nodes
   kubectl apply -f k8s/base.yaml
   ```
   Open `k8s/base.yaml`: a namespace, a ConfigMap with the settings every pod shares, and the
   Service `mlflow`, only a name that sends pods to your computer, where Compose runs MLflow. A pod
   that writes `http://mlflow:5000` reaches it, and MLflow accepts that Host name.

2. Create the volumes for **your** folders. The script writes `k8s/volumes.yaml`, applies it,
   tests it with a short pod, and deletes the pod:
   ```bash
   bash scripts/k8s_volumes.sh "$PWD" "$run" --apply
   kubectl -n highrev get pvc,cm,svc
   ```
   `k8s/volumes.yaml` holds your own paths: the script lists it in `.git/info/exclude`; never commit it.

**Expected result:** `docker-desktop` and one node with `Ready`; `created` for the namespace, the
ConfigMap and the Service. Step 2 writes three `path:` lines under
`/run/desktop/mnt/host/<drive>/…` (a lowercase drive letter) and ends with

```text
ok: the pod sees the project, serving and the Lab 06 run folder (6s)
```

after `SMOKE-OK` from the pod (6 s in the instructor's run). The three claims are `Bound`. The
teacher shows, on screen, that a pod reaches MLflow; your first Job proves it again in E3, and
the commands for your own check are in the troubleshooting section ("Check MLflow from the cluster").

**Questions (answer in the check together):** For each object (namespace, ConfigMap, claim,
Service `mlflow`): which lines of `compose.yaml` does it replace? Why does a manifest need no path
like `D:\…`? Why does MLflow stay in Compose, and what would you redo if it moved into the cluster?

**Failure and recovery:** `error: … cannot mount your folders` (exit 3) with a `FailedMount` line:
the path is wrong. Run the script again with the right folder (it replaces the volumes). If it fails
again, copy the project to a plain path such as `D:\asi` (no spaces, no OneDrive) and start from the
variable block with that path. `ErrImageNeverPull`:
the image tag is not in `docker image ls "highrev-*"`. A pod that cannot reach MLflow: `docker compose ps` must show `mlflow` `(healthy)`.

**Checkpoint CP1:** namespace, ConfigMap, three `Bound` claims and Service `mlflow` exist. Resume: variable block; `kubectl -n highrev get pvc,cm,svc`; `apply` is safe to repeat.

## L12-E2 — The supplied API

**Purpose:** the cluster, not a person, keeps the API up and decides when it receives traffic.
**Start:** CP1. **Supplied:** `k8s/api.yaml` complete. **Your work:** apply, break one pod.
No code; the file is read together at the end.

1. Apply and wait until the pod is ready:
   ```bash
   kubectl apply -f k8s/api.yaml
   kubectl -n highrev rollout status deploy/api --timeout=120s
   ```

2. Open a **second terminal** and paste the variable block there. Run only this line in it; it does
   not return, and it must keep running:
   ```bash
   kubectl -n highrev port-forward svc/api 8008:10000    # terminal 2: leave it running
   ```
   Back in the **first terminal**, ask the pod which model it serves:
   ```bash
   curl -s "$kapi/health"; echo
   ```

3. In the **first terminal**, delete the pod and watch the Deployment replace it:
   ```bash
   kubectl -n highrev delete pod -l app=api
   kubectl -n highrev get pods -w         # wait for 1/1, then stop watching with Ctrl+C
   curl -s "$kapi/health"; echo           # nothing useful: see below
   ```
   A port-forward is tied to **one** pod and does not follow a replacement. The **second terminal**
   shows it: `container not running`, then `error: lost connection to pod`, and the prompt is back.
   Start the same line there again (Ctrl+C first if it is still running); then repeat the `curl` in
   the first terminal.

**Expected result:** step 1 ends with `deployment "api" successfully rolled out` (6 s in the
instructor's run, because the image is local). Step 2 shows your champion:

```text
{"status":"live","ready":true,"model_version":"lab07-v2","registry_version":"2",…,"error":null}
```

In step 3 the new pod shows `0/1`, then `1/1` (7 s in the instructor's run). Before you restart the
port-forward, `curl` prints nothing or an error. Afterwards `/health` is as before: the new pod read
the model from `serving/current.json`, and nothing in your commands told it which.

**Check together:** the teacher opens `k8s/api.yaml` with the class (each line that is not obvious
has a comment): find the readiness probe, the liveness probe, `STRICT_STARTUP`, the memory limit
and the volume.

**Questions:** Where did the new pod find its model? Why does readiness ask `/ready` and not
`/health`, and what would a Service do with a pod that has no model if there were no readiness
probe? `STRICT_STARTUP=1` makes a pod without a model crash with the reason in `kubectl logs`,
instead of staying `Running` and never ready: which is easier to notice? Why one replica: what would
two do to the one log file and the replay of Lab 11?

**Failure and recovery:** a pod `0/1` for long, or `CrashLoopBackOff`: `kubectl -n highrev logs
deploy/api` and `kubectl -n highrev describe pod -l app=api`; the usual reasons are the pointer path, the model folder or the volume. After a repair, **delete the pod**
(or call `/admin/reload` with your admin token): a model is loaded only at startup. Port 8008 busy:
use another number in both places and change `kapi`.

**Checkpoint CP2:** the pod is `1/1`, `/health` shows your champion, and you replaced the pod once.
Resume:
variable block; `kubectl -n highrev get pods`; the port-forward in a second terminal.

## L12-E3 — The served loop as a Job (TODO 1)

**Purpose:** the six stages run in a pod in a fixed order, stop at the first failure, and are
never retried blindly.
**Start:** CP2, the port-forward may be closed. **Supplied:** `scripts/loop.sh`,
`k8s/job-loop.yaml` except three marked blocks, the tests. **Your work:** the three
blocks marked `# TODO 1` in `k8s/job-loop.yaml`.

`scripts/loop.sh` runs the stages **you name**, in the order **you give**, directly as Python
commands, and stops at the first one that fails, with its name and exit code. It is
`cycle.sh --source served` without Docker and `curl` (the project image has neither), and it keeps
the two identity checks: the API serves the model of the pointer (before `score`), and the scores
come from that model (before `track`). Read its header. The pod mounts your project folder, so the
script is read from your own disk.

An init container (`simulate`) runs once before the loop and makes the labelled stream for the
scenario `concept`, starting on 2026-11-01; it skips itself if the folder exists, so a second Job
reaches `replay` and meets its guard (step 6). `LOOP_TAG` (here `l12`) names the folders of one run.

Think before you write. Each stage reads what an earlier one wrote: which stage needs the log
that `replay` writes, and which needs the stream that `collect` freezes? `decide` reads only
`scores.csv`. And what should happen when a stage fails? `replay` sends 500 requests per date and
the API appends them to the log. If a pod fails after `replay` and Kubernetes runs the pod again,
the new pod starts at `replay`. What does `replay` say about dates it already logged, and how many
copies of that message would wait in the logs? A Job retries by default. `restartPolicy` accepts
`Never` or `OnFailure`: the failed container restarts in the same pod, or the pod stays as it is,
with its log. Last, a hung API request keeps a Job alive forever unless the Job has a deadline.

1. Run the tests once and read the first message:
   ```bash
   uv run --locked pytest tests/unit/test_k8s_manifests.py -q
   ```
   Four tests fail with `TODO 1 (a)`, `(b)` and `(c)`; the five tests of the supplied files
   pass. While you work, run only yours with `-k job`. Open `k8s/job-loop.yaml` and find the
   three marked blocks.

2. **TODO 1.** Fill the three blocks:
   - (a) the `args` of the container `loop`: the scenario, then the six stage names, in an order
     where each stage finds what it reads (`decide` reads `scores.csv`, so it comes after `score`). The six names are in the header of `scripts/loop.sh`, in no particular order;
   - (b) the retry limit of the Job and the `restartPolicy` of the pod, with **one comment
     line** that says why, in your own words;
   - (c) `activeDeadlineSeconds`: longer than a normal run, short enough to notice a hang (the tests
     accept 60 to 1800). The instructor's whole Job took about 30 seconds. Comment your reason.

3. Run the tests again, then commit:
   ```bash
   uv run --locked pytest tests/unit/test_k8s_manifests.py -q
   git add k8s/job-loop.yaml
   git commit -m "Lab 12 E3: the loop as a Job"
   ```

4. Run the Job and follow it to the end:
   ```bash
   kubectl apply -f k8s/job-loop.yaml
   kubectl -n highrev wait --for=condition=complete job/loop --timeout=300s
   kubectl -n highrev logs job/loop
   kubectl -n highrev get job loop
   ```
   `logs job/loop` shows the container `loop`; the init container has its own log
   (`-c simulate`). A "waiting" message means the pod has not started: repeat in a few seconds.

5. Look at what the Job left behind:
   ```bash
   grep -E '"(latest_date|latest_roc_auc|action)"' data/08_reporting/monitoring/served/l12-concept/retrain_signal.json
   ```
   Open <http://127.0.0.1:5000>, experiment `lab09-monitoring` (**Model training** view), newest run:
   read its `window` tag and the metrics `days_scored` and `days_skipped`.

6. Run it **again**. A finished Job stays, and applying the same file does nothing: remove it
   first. This time the wait is for failure:
   ```bash
   kubectl -n highrev delete job loop --ignore-not-found
   kubectl apply -f k8s/job-loop.yaml
   kubectl -n highrev wait --for=condition=failed job/loop --timeout=120s
   kubectl -n highrev logs job/loop
   kubectl -n highrev get job loop
   ```
   Check in MLflow that there is **no** new run.

7. *Optional, if time remains.* Make the next failure: the API is down, and the dates are fresh.
   The `sed` changes the tag and the start date on the way to the cluster; your file stays as it is:
   ```bash
   kubectl -n highrev scale deploy/api --replicas=0
   kubectl -n highrev delete job loop --ignore-not-found
   sed -e 's/value: l12}/value: l12b}/' -e 's/"2026-11-01"/"2026-12-01"/' k8s/job-loop.yaml | kubectl apply -f -
   kubectl -n highrev wait --for=condition=failed job/loop --timeout=120s
   kubectl -n highrev logs job/loop
   kubectl -n highrev scale deploy/api --replicas=1
   kubectl -n highrev rollout status deploy/api --timeout=120s
   ```
   The old port-forward is dead afterwards.

**Expected result:** the four `job` tests pass, then all nine. The log of step 4 shows six banners,
one per stage, and ends in `DONE`. Shortened:

```text
==> [1/6] replay (scenario concept, tag l12)
2026-11-01: 500 sent, 500 logged, model lab07-v2
<== replay ok in 5s
==> [4/6] score (scenario concept, tag l12)
served (/health): lab07-v2; pointer: lab07-v2
Trip: registry version 2 (approved) -> served lab07-v2 -> scored lab07-v2 -> run <run id>
```

The instructor's stages took 2 to 6 seconds each, and the Job was `Complete` 30 seconds after the
apply. The newest MLflow run is named `l12-concept-<your model>`, with a `window` tag ending in
`served/l12-concept`, `days_scored` 10 and `days_skipped` 0. These are the numbers of Lab 11 E4 on
fresh dates, as a **sample**: `latest_date` `2026-11-10`, `latest_roc_auc` about `0.579`, `"action":
"retrain"`. `wait` prints `job.batch/loop condition met` in both cases.

The second run is **refused**: the log ends with

```text
error: already logged in serving/predictions/: 2026-11-01, 2026-11-02, … Nothing was sent. …
<== STOP: stage 'replay' failed with exit code 1 after 4s; later stages were not run.
```

`get job loop` shows `Failed`, `0/1`, and MLflow has no new run. In the optional case the message is
`error: the API is not ready, nothing was sent: no answer from http://api:10000/ready`
(`Connection refused`), and nothing is logged for 2026-12-01.

**Questions:** What would step 6 look like if the Job could be retried six times? The first Job
ended with exit 0 and a signal `retrain`: which of the two should wake a person, and who should
read the other? What does a `Failed` Job tell you, and what does it not (which stage? which date?)?
Why is a Job without a deadline dangerous when it calls an API?

**Failure and recovery:** the Job does not finish: `kubectl -n highrev describe job loop`, then the
log of the failing container (init container: usually the `run` volume path, E1 step 2).
`identity check failed`: the API serves another model than the pointer names; delete the API pod
(E2) and run with a new tag. `unknown stage`: a typo in `args`. A failed Job leaves partly written
folders. Do not move or delete logs: a new run needs a **new tag and new dates** (the recipe
"Rerun with a new tag" is in the troubleshooting section).

**Checkpoint CP3:** the Job ran once to `Complete`, with one new MLflow run and `"action":
"retrain"`; the second run was refused at `replay`; TODO 1 is committed; then one
notes commit for E1 to E3 (`git add notes/session-12.md && git commit -m "Lab 12 E3: notes"`). Resume:
variable block; `kubectl -n highrev get jobs`; the signal file; do not apply the Job again with
the same tag. E4 needs the cluster and the API pod: if the class runs short, tell the teacher, who may ask you to run only one of the two runs of E4.

## L12-E4 — The training-and-promotion Job

**Purpose:** the last stretch of the lifecycle (train a candidate, register it, let the Lab 06 gate
decide, deploy only if approved) runs as one Job, and a gate that says no is a finished run, not a
crash. After E2 and E3 the API and the monitoring run without you; here the path from a trained model
to the served one does too.
**Start:** CP2 at least (the API pod must be `1/1`: the Job reloads it); normally CP3. The port-forward
of E2 is only needed for the `curl` lines. **Supplied:** `k8s/job-train.yaml`, `scripts/promote.sh`,
`tests/unit/test_k8s_train_job.py`, and `lab07/lab07/train_candidate.py` with `variants.json` (the
model variants of your Lab 10 assignment). **Your work:** read the Job and the script, **write a
prediction before each run**, set two values, run variant D and then variant C, and fill an evidence
table. No code to write.

Read the new ideas before the commands.

**Init container.** A pod may list `initContainers`. They run **one at a time, in the order written,
each to the end**, before the main containers start; if one fails, the pod stops there
(`Init:Error`) and the main container never runs. Job `train` has two containers on purpose, because
the two steps need different images and the second needs the first to be finished:

| Container | Image | What it does |
|---|---|---|
| init `train` | `highrev-autogluon:local` (it has AutoGluon) | `lab07.train_candidate` trains the variant and writes the model folder `serving/models/$CANDIDATE`; it skips the training when that folder already holds `lab07-model.json` |
| main `promote` | `highrev-project:local` (it has the registry code and your Lab 06 gate) | `bash scripts/promote.sh "$CANDIDATE"` |

The manifest has two values you set, `VARIANT` and `CANDIDATE`, written once and shared by both
containers. `CANDIDATE` is the model version and the folder name: use it **once**
(`lab12-<variant>-<number>`). The three volumes and the ConfigMap are the ones of the Job `loop`; the
Secret `api-admin` gives the main container the admin token for the API reload.

**What `promote.sh` does.** Read its header, then the rest: `status` (the champion before) →
`register` the trained folder in the MLflow registry → `promote` (your Lab 06 gate compares it with
the champion) → **only if approved**: save the old pointer, `deploy` (writes `serving/current.json`),
reload the API, check that `/health` shows the model the pointer names → `status` (the champion
after) → one last line, `OUTCOME …`. The registry exits with 1 for a rejection and for a refusal. The
script tells them apart: a **rejection is a finished run**, so it prints the gate reasons and the
`OUTCOME rejected …` line and exits 0; a refusal, an MLflow outage or a file error stops with one
`error:` line and the registry's exit code. So **a Job that is `Complete` does not mean the model was
approved**: the outcome is the `OUTCOME` line.

1. Run the offline tests of the supplied Job. They need no cluster:
   ```bash
   uv run --locked pytest tests/unit/test_k8s_train_job.py -q
   ```
   Then read the Job file once and find: the two containers and their images; the one line in the
   first container that reads `&candidate` (the anchor that the second container reuses with
   `*candidate`); `backoffLimit`; `activeDeadlineSeconds`; the `securityContext` of the init
   container:
   ```bash
   cat k8s/job-train.yaml
   sed -n 1,40p scripts/promote.sh        # the header and the first helpers; read the rest in your editor
   ```
   Questions for the check together: why is training an init container and not a second Job? Why
   `backoffLimit: 0` (what would a retry meet: the same `CANDIDATE`)? The AutoGluon image runs as its
   own user, which cannot write `/serving`: how does the manifest deal with that, and what does the
   Compose job `ag` do? Why does `promote.sh` copy the old `serving/current.json` before `deploy`?

2. Look at what serves **now** and keep the values for the table. The first command needs the
   port-forward of E2 (start it again if it is gone):
   ```bash
   curl -s "$kapi/health"; echo
   sha256sum serving/current.json | cut -c1-16; cat serving/current.json
   docker compose run --rm -T --no-deps project python -m highrev.registry status | grep -v Container
   ```
   `/health` shows your champion (`model_version`, `registry_version`); the 16 characters identify the
   pointer file; `registry status` lists the registry versions, which one holds the alias `champion`,
   and the model the pointer names. The status command is the long form of the Lab 10 and 11 helper
   `J status`; use it every time this exercise says `registry status`.

3. **Prediction, then run D.** Variant D is `nearest neighbours` in `lab07/lab07/variants.json`.
   Before you apply anything, write in `notes/session-12.md`: *D: approved or rejected? If rejected,
   which gate reason?* Your own gate decides: its limits are in `conf/base/parameters_registry.yml`,
   and the champion's score is in the registry or in the MLflow UI. Then check that the first
   container of `k8s/job-train.yaml` reads
   ```yaml
   - {name: VARIANT, value: D}
   - {name: CANDIDATE, value: lab12-D-1}
   ```
   (the file is supplied that way) and run it. A Job name cannot be applied twice, so delete the old
   Job first; this is the order of **every** run:
   ```bash
   kubectl -n highrev delete job train --ignore-not-found
   kubectl apply -f k8s/job-train.yaml
   kubectl -n highrev wait --for=condition=complete job/train --timeout=180s
   kubectl -n highrev logs job/train -c promote
   ```
   `condition met` only says that the Job is `Complete`. Read the log of the main container to the end:
   the last line is the answer, and the line `champion before:` near the top is the state before.

4. Check what the run did and did not change, and compare with step 2:
   ```bash
   kubectl -n highrev logs job/train -c train | tail -5          # the training log of the init container
   curl -s "$kapi/health"; echo
   sha256sum serving/current.json | cut -c1-16
   docker compose run --rm -T --no-deps project python -m highrev.registry status | grep -v Container
   ls -t data/08_reporting/registry/decisions | head -1          # the newest decision file; open it
   ```
   Compare the `OUTCOME` line with your prediction in the notes, and write in one line why it matched
   or did not.

5. **Prediction, then run C.** Variant C is `shallow random forest`. Write the prediction for C in the
   notes first (approved or rejected, and why), then change the **two lines** of step 3 to
   `value: C` and `value: lab12-C-1`. **Every run needs a new `CANDIDATE`**: the old name is refused.
   ```bash
   kubectl -n highrev delete job train
   kubectl apply -f k8s/job-train.yaml
   kubectl -n highrev wait --for=condition=complete job/train --timeout=180s
   kubectl -n highrev logs job/train -c promote
   ```

6. Check what the run changed (the same five commands as step 4, now after an approval):
   ```bash
   kubectl -n highrev logs job/train -c train | tail -5
   curl -s "$kapi/health"; echo
   sha256sum serving/current.json | cut -c1-16; cat serving/current.json
   docker compose run --rm -T --no-deps project python -m highrev.registry status | grep -v Container
   ls -t data/08_reporting/registry/decisions | head -1
   ```
   Open the MLflow UI, <http://127.0.0.1:5000>, section Models, model `highrev-autogluon`: the
   registry versions and their tags (`gate.status`, `gate.reasons`) are the picture of the table below.

7. Fill the evidence table in `notes/session-12.md`, then commit:
   ```bash
   git add k8s/job-train.yaml notes/session-12.md
   git commit -m "Lab 12 E4: training-and-promotion runs"
   ```

| Evidence | Run D (`lab12-D-1`) | Run C (`lab12-C-1`) | Done when |
|---|---|---|---|
| Prediction and result | what you wrote; what the `OUTCOME` line says | the same | both predictions were written **before** the run, and each has one line on why it matched or not |
| Job status and the `OUTCOME` line | | | the status is `Complete` (`kubectl -n highrev get job train`) and the last log line is copied |
| New registry version | | | the log says `registered as registry version N`; `registry status` lists N with its `gate` tag |
| Gate decision and reasons | | | the reasons come from the log or the decision file, not from memory |
| Champion before and after | | | taken from `champion before:` in the log and the `OUTCOME` line, and confirmed by `registry status` |
| `serving/current.json` | first 16 characters, `model_version` before and after | the same | you can say if the pointer moved, from two hashes |
| `/health`: `model_version`, `registry_version`, `loaded_at` | before and after | before and after | after D all three are as before; after C `model_version` is the candidate and the pod was not restarted |

**Expected result:** each run takes about 14 seconds from `apply` to `Complete` in the instructor's
run (training 2 to 4 seconds). The instructor's numbers are an **example**: yours may differ, because
your Lab 06 run and your gate settings are your own. Judge the reasoning, not the digits. In the
instructor's project, run D ended (shortened):

```text
champion before: lab07-v2 (registry version 2)
registered as registry version 3
gate reasons:
  - validation AUC below minimum …
  - validation AUC regression exceeds limit …
OUTCOME rejected lab12-D-1 champion_before=lab07-v2 champion_after=lab07-v2 champion keeps serving
```

with a ROC AUC of 0.6958 against the champion's 0.7254; the pointer, `/health` and the champion were
as before, and the registry had a new version 3 with `gate.status` `rejected` and a decision file.
Run C ended (shortened):

```text
registered as registry version 4
approved: the alias champion now names registry version 4
pointer: {"model_version": "lab12-C-1", … "registry_version": "4"} | model folder: reused
reload ok: lab07-v2 -> lab12-C-1
/health: lab12-C-1; pointer: lab12-C-1
OUTCOME approved lab12-C-1 champion_before=lab07-v2 champion_after=lab12-C-1
```

with a ROC AUC of 0.7633: the alias moved to the new registry version, the pointer file changed, and
`/health` showed `lab12-C-1` with a new `loaded_at` while the pod kept running. The default `logs`
of a pod with init containers needs `-c`: the training log is `-c train`, the promotion log is
`-c promote`.

**Questions (answer aloud in the check together):** Why is a rejection a `Complete` Job, and what
would a `Failed` Job tell you, and where? After D, three things did not change and one did: which, and
why keep a rejected version in the registry? After C nobody restarted the API pod: what made it serve
the new model? Why does the script check `/health` against the pointer at the end? If the reload had
been refused, what would the script have restored, and what would still need a person (the registry
alias had already moved)? What does an approval **not** prove: the gate compared validation numbers
from Lab 06, and the monitoring of E3 looks at served traffic. How could the Job `loop` of E3 watch
the new champion?

**Failure and recovery:** the Job is `Failed`, or `wait` ends with `timed out` (a failed Job never
becomes `Complete`; use `--for=condition=failed` when you expect one): `kubectl -n highrev get job
train`, then the log of the container that failed, the training one first: `kubectl -n highrev logs
job/train -c train`, then `-c promote`.

| You see | Reason | Do |
|---|---|---|
| `Init:Error`, exit 2 in the `train` log | a variant name that `variants.json` does not list | fix `VARIANT`, new `CANDIDATE` |
| `error: registry register failed (exit 1)`, `refused: …`; the `train` log says `skipped training` | the name was used before: the folder exists, so training was skipped, and the registry refuses a second version of the same name | new `CANDIDATE` |
| `exit 3`, `unreachable` | MLflow is down | `docker compose ps` (`mlflow` must be `(healthy)`), then a new `CANDIDATE` |
| `reload refused by the API`, `the API did not take …`, `cannot reach the API` | the pod is not ready, scaled to 0 (E3 step 7), or would not load the model | the script has put the old pointer back and the old model keeps serving; **the alias has already moved**: the log prints the `registry rollback` command; run it through the Compose job `project`, then check `registry status` and `/health`; ask the teacher |
| `job.batch/train unchanged`, and nothing runs | the Job is still there | `kubectl -n highrev delete job train`, then apply again |

After any failure: `kubectl -n highrev delete job train`, a **new** `CANDIDATE` (for example
`lab12-D-2`), and never delete or edit a folder in `serving/models/`. A name that failed is spent.
Retrying the same Job is exactly what `backoffLimit: 0` avoids.

*Optional, not in the class route.* After run C the monitoring Job of E3 can watch the new champion:
give it a new `LOOP_TAG` (both places) and a `START_DATE` that is not yet logged
(`ls serving/predictions | tail -3`), delete the Job `loop`, apply and wait as in E3 step 4. The
log should say `500 sent, 500 logged, model lab12-C-1`, and the `Trip:` line should name the
new registry version.

**Checkpoint CP4 (end of the lab):** two runs finished (`Complete`), each with its `OUTCOME` line
copied; both predictions and the evidence table are in `notes/session-12.md`; the
registry has a new version for each run; `/health` and `serving/current.json` name the same model;
`k8s/job-train.yaml` and the notes are committed. Resume: variable block; `kubectl -n highrev get job
train`; `ls serving/models`; `registry status` (step 2). **Do not apply the Job again with a name that
is already in `serving/models`.** If the class runs short, the teacher may ask you to run only one of
the two runs and shows the other.

## Close — the schedule, the open gaps, the reset, the API back

**The scheduling piece.** The teacher shows a CronJob: your Job's pod, created by a **suspended**
CronJob, so the clock never starts it (the file is the teacher's; the teacher decides whether to
publish it after class). One run is started by hand with
`kubectl -n highrev create job manual-1 --from=cronjob/loop-nightly`. The CronJob derives a new tag
and new dates from the day's date, because dates may be used once; a second run on the same day is
stopped by the guard, as yours was. You do not run this step. A CronJob is how the monitoring Job
could start without a person.

**What is still not automated.** Look again at the dashed arrow of the lifecycle picture, and write
your own answer in the notes before the teacher gives theirs. Two gaps remain:

1. **Nothing acts on the retrain signal.** The monitoring Job writes `retrain_signal.json` with
   `"action": "retrain"`, and a person reads it and decides to apply the Job `train`. No object
   starts `train` when the signal says so; the CronJob only starts the monitoring loop.
2. **Nothing turns served traffic into new training data.** The Job `train` trains on the Lab 06
   partitions you already have. No step takes the served predictions and their later labels and
   makes new partitions, so a retraining today can try another variant on the same data, not learn
   from what the model saw in service.

**Take the cluster down and bring the Compose API back.** The new champion stays: the reset
deletes the namespace and the volumes, and it does **not** undo a promotion. The registry alias and
`serving/current.json` still name the model that run C approved, and the Compose API starts on
whatever the pointer names. (To go back to `lab07-v2` you would use the Lab 10 `registry rollback`
and `registry deploy`; the lab does not ask for it.)

```bash
bash scripts/l12_reset.sh
docker compose up -d api && wait_api
curl -s "$api/health"; echo               # the model of the pointer: your new champion if run C was approved
```

`l12_reset.sh` deletes the namespace `highrev` and the three PersistentVolumes (they only forget
your folders: the files stay). It touches no other namespace and refuses another context.
`up -d api` works whether the container is stopped or was removed by `docker compose down`. Stop the port-forward in the second terminal. You may turn Kubernetes off to get your memory back.

## Expected results and troubleshooting

| Check | You should see | It does not prove |
|---|---|---|
| E1 | three `Bound` claims; the smoke pod prints `SMOKE-OK`; MLflow answers `200` | that the Job can write to your folders |
| E2 | `successfully rolled out`; `/health` shows your champion; a replacement pod is ready alone | that the model is good, or that a repaired pointer reloads |
| E3 runs | first `Complete`, one new run, `"action": "retrain"`; second `Failed` at `replay`, no new run | that a retrained model would be better, or that a failure at `track` is handled |
| E4 | the Job `train` `Complete` twice; each log ends in an `OUTCOME` line that matches the registry; after a rejection the champion, `serving/current.json` and `/health` are as before; after an approval the alias, the pointer and `/health` name the new model | that the approved model is better on served traffic (the gate compared validation numbers), or that a failed reload is undone automatically (it is not: the script restores the pointer and prints the rollback command) |

| Message or symptom | First action |
|---|---|
| `kubectl` cannot connect to the server | Kubernetes is starting or off: Docker Desktop, Settings, Kubernetes; wait for `Ready` |
| `ErrImageNeverPull` | The tag is not in `docker image ls "highrev-*"`; none of Lab 12's own steps builds: ask the teacher |
| a pod stays `ContainerCreating`; `FailedMount` in `kubectl -n highrev describe pod …` | Wrong folder path: `bash scripts/k8s_volumes.sh "$PWD" "$run" --apply` again; or copy the project to a plain path such as `D:\asi` |
| the API pod is `0/1` for long, or `CrashLoopBackOff` | `kubectl -n highrev logs deploy/api`; the pointer or the model folder is wrong; after the repair, delete the pod |
| `curl` on 8008 gives nothing after a pod was replaced or scaled | Start the port-forward again |
| `error: already logged in serving/predictions/: …` | Intended on a repeated run. A first run with fresh data must not meet it: another Job already used these dates; use a new tag and new dates ("Rerun with a new tag" below) |
| `error: the API is not ready, nothing was sent` | `kubectl -n highrev get pods`; scale the API back to 1, wait for `1/1` |
| `identity check failed: …` | API and pointer disagree: delete the API pod, wait for `1/1`, new tag and dates |
| the log stops at `track`, MLflow unreachable | `docker compose ps` (`mlflow` must be `(healthy)`); run the MLflow check below |
| `kubectl wait --for=condition=complete` runs until its timeout | The Job failed: `kubectl -n highrev get job loop`; use `condition=failed` for a failing run |
| `kubectl wait --for=condition=complete job/train` runs until its timeout | The Job failed: `kubectl -n highrev get job train`, then `kubectl -n highrev logs job/train -c train` and `-c promote` (E4, "Failure and recovery") |
| `job.batch/train unchanged` and nothing runs | The finished Job is still there: `kubectl -n highrev delete job train`, a new `CANDIDATE`, then apply |
| `error: registry register failed (exit 1): refused: …` | The `CANDIDATE` was used before (training was skipped): a new `CANDIDATE`, delete the Job first |
| `Complete`, but `OUTCOME rejected …` | Not an error: the gate said no and the champion keeps serving; read the reasons in the log |
| `docker compose up -d api` does not become ready after E4 | `docker compose logs api`; the pointer names the new champion, whose folder is in `serving/models`; the instructor did not run this exact step after a promotion: tell the teacher |
| `l12_reset.sh` ends with `error: namespace highrev was not deleted in time` (exit 2), or `kubectl get ns` shows `highrev` `Terminating` | Wait a minute or two, then run the script again (it is safe to repeat). Still `Terminating`: restart Docker Desktop, then run it again; ask the teacher before you reset the Kubernetes cluster in its settings. Exit 2 can also mean the context is not `docker-desktop` (nothing was changed): `kubectl config use-context docker-desktop`. Exit 1 is a typo in an argument |
| a pod shows `OOMKilled` in `kubectl -n highrev describe pod …` | The container hit its memory limit (the loop peaks at about 230 MiB, the training Job at about 140 MiB, the limits in the Jobs are 1Gi) or Docker Desktop is out of memory. Raise `limits: {memory: …}` in the Job (for example `2Gi`) and rerun with a new tag or a new `CANDIDATE`; stop other Compose projects; give Docker Desktop more memory |
| Your numbers differ from the samples | Normal for another model or Lab 06 run: write down your own |

### Check MLflow from the cluster

A one-off pod from your project image asks MLflow for `/health` and is deleted at the end. The pod
is started without attaching to it, so the commands cannot hang:

```bash
kubectl -n highrev run mlflow-check --restart=Never --image=highrev-project:local \
  --image-pull-policy=Never --command -- python -c \
  "import urllib.request as u; print(u.urlopen('http://mlflow:5000/health', timeout=5).status)"
kubectl -n highrev wait --for=jsonpath='{.status.phase}'=Succeeded pod/mlflow-check --timeout=60s
kubectl -n highrev logs mlflow-check
kubectl -n highrev delete pod mlflow-check
```

Expect `condition met`, then `200`, then `pod "mlflow-check" deleted from highrev namespace`. If `wait` ends with `timed out`
(after 60 s), run `kubectl -n highrev logs mlflow-check` to read the reason, and delete the pod
before you try again. If a command shows nothing for about 30 seconds, press Ctrl+C, read the log
(expect `200`), and delete the pod.

### Rerun with a new tag

A first Job that failed after `replay` (MLflow down at `track`, an identity check at `score`) has
used its tag and its dates, and `replay` refuses dates already logged. A rerun needs a **new**
`LOOP_TAG` and a **new** `START_DATE`, both set in the Job's `env`: the tag in two places (the init
container and the container `loop`), the date once. Choose a tag and a ten-day block never used in
your project (the lab used `l12` with 2026-11-01, and `l12b` with 2026-12-01 in the optional step):

```bash
tag=l12c; start=2027-01-01
kubectl -n highrev delete job loop --ignore-not-found
sed -e "s/value: l12}/value: $tag}/" -e "s/\"2026-11-01\"/\"$start\"/" k8s/job-loop.yaml | kubectl apply -f -
kubectl -n highrev wait --for=condition=complete job/loop --timeout=300s
```

Your file stays as it is. Afterwards the paths carry the new tag: `…/served/$tag-concept`, and the
MLflow `window` tag ends with it. The folders of the failed run stay; leave them unless you free the tag again.
To free the tag and its dates again (for example to repeat the recipe with the same tag), use the same
`l12_reset.sh` as at the end of the lab, with `--data` your tag and `--dates` your ten dates; for `l12c` and 2027-01-01 that is:

```bash
dates=$(printf '2027-01-%02d,' {1..10}); dates=${dates%,}
bash scripts/l12_reset.sh --data l12c --dates "$dates"
```

If the namespace is gone (after `l12_reset.sh`), repeat E1 steps 1 and 2 and E2 step 1 first. Use
`--for=condition=failed` when you expect a refusal.

## Exit self-check and next step

Tick the [exit checklist](12_k8s/exit-checklist.md). At the end `git status --short` prints
nothing, the namespace `highrev` is gone, `/health` on 8007 shows the model your pointer names (the
new champion after an approved run C), and the branch `lab12-k8s` holds the manifests, your TODO 1,
the `k8s/job-train.yaml` of your last run and your notes.
**Keep:** that branch, `serving/` (with the folders of your candidates), `data/05_serving/`,
`data/08_reporting/` (with the registry decisions) and the MLflow volume;
stop the stack with `docker compose down`, never with `-v`.

**What Lab 12 did not run:** the Kedro data preparation and the Lab 06 datasets, and MLflow itself.
**What is still not automated:** the trigger that starts the Job `train` when the monitoring signal
says `retrain`, and the step that turns served predictions and their labels into new training data.
The CronJob you saw is the scheduling piece for the monitoring Job.

**The final project** has no next lab. Bring this lab's manifests (the API, the monitoring Job and
the training-and-promotion Job) into your team's project, and read the orchestration criterion of the
[rubric](../FINAL_PROJECT_RUBRIC.md), which also lists a second, alternative path that this lab does
not prepare; ask the teacher before you choose a path. The final demonstration is not prepared in class.

## Homework (bonus)

[Optional bonus](12_k8s/homework.md): Kubeflow Pipelines is another orchestrator that describes steps
like the ones of this lab as a pipeline. The bonus is optional and not graded; it says what it needs
and how to run it. The teacher may announce an activity reward in class, and the rubric is the only
authority on grading. It uses your own exercise repository, on a branch.
