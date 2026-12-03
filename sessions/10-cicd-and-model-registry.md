# Lab 10 — CI/CD with a model registry

## Incident and goal

"Every check was green. The pull request passed linting, the unit tests, the pipeline
and the API tests, and the image was built. The model inside it was one nobody had
approved: someone had copied a folder into `lab07/model` by hand."

In Lab 09 you chose the served model by typing `point lab07-v2`. It worked, and it
left nothing behind: a pointer with `"registry_version": null` and a monitoring run
whose `served_model_version` is a folder name. Nobody recorded who decided that this
model should serve, by which rule, or whether the release that shipped it was checked
against that decision. Software tests cannot catch this: they check that the code
works, not which model was approved.

In this individual, ungraded lab MLflow becomes the **control plane** of your system.
Models become immutable registry versions with their lineage; your Lab 06 gate
approves or rejects them; an alias, `champion`, moves only on approval or rollback;
the serving pointer is written from the alias; CI asks the live registry before
anything is released; and a monitoring run can name the approval and the release of
the model it watched.

The question behind every exercise: **who decided this model should serve, by which
rule, and can the release prove it?** Keep one distinction in mind throughout:
**register ≠ approve ≠ deploy ≠ release.**

By the end you can:

1. sort the operations of your system into control plane (MLflow) and data plane
   (the API), and predict what an MLflow outage stops;
2. register a predictor folder as an MLflow model version with its lineage (TODO 1);
3. gate a version with your Lab 06 rule and move the `champion` alias only on
   approval, recording every decision (TODO 2);
4. deploy from the alias, roll back with a recorded reason, and restore the champion;
5. make CI ask the live registry whether the committed model is the approved champion
   (TODO 3), and explain a promotion rejection versus a release rejection;
6. walk from one monitoring run back to the data, training, approval and release of
   the model it watched (TODO 4).

You write Python in three places (TODO 1, 2 and 4) and one workflow change (TODO 3).
Keep your notes in `notes/session-10.md`, started from the
[observation checklist](10_cicd/observation-checklist.md). The
[final project rubric](../FINAL_PROJECT_RUBRIC.md) governs project grading; the
[exit checklist](10_cicd/exit-checklist.md) is not graded.

## Before class

### Previous state

You need your own exercise project at its **Lab 09 exit**
([L09-E6](09-operating-containers.md#l09-e6--acceptance)): the repaired
`compose.yaml` and `scripts/cycle.sh` committed, `notes/session-09.md` committed,
`mlflow` and `api` running and `(healthy)`, `serving/models/` holding your two Lab 09
versions (`lab07-v1` and `lab07-v2` unless you chose other names in L09-E5), the
pointer naming the version you served last, and the Docker volume `highrev_mlflow`
with your Lab 09 runs. You also need your Lab 06 gate `gate_reasons` in
`lab06/src/highrev/lab06/learning_tasks.py`, the Lab 06 run directory your models
were trained from, and the Lab 07 workflow `.github/workflows/lab07.yml` in your
**private** GitHub exercise repository (Lab 07), with your Lab 08 work pushed to
`main` (Lab 08).

This brief writes `lab07-v1` and `lab07-v2` for your two Lab 09 versions. If yours
have other names (`ls serving/models`), replace them **everywhere** below and write
both names in your notes.

### Tools and access

Docker Desktop (Windows, macOS) or Docker Engine with the Compose plugin (Linux),
Git, `gh` (logged in: `gh auth status`) and uv, as in Labs 07–09. New in this lab: a
**self-hosted GitHub Actions runner** on your own machine, set up below. Commands are
Bash (Git Bash on Windows) in your project root unless a block is marked
**PowerShell**.

### The variable block

Update your course checkout (`git pull --tags` in it) and read the
[asset list](10_cicd/README.md). Then run this block in **every new Git Bash
terminal**; replace the three paths with your own absolute paths:

```bash
course='/path/to/highrev-mlops-course'
project='/path/to/your-exercise-project'
run='/path/to/your-lab06-run'
export MSYS_NO_PATHCONV=1 run            # Git Bash: pass /serving, /run ... to Docker unchanged
cd "$project"
pack="$course/sessions/10_cicd"          # the Lab 10 assets
api=http://127.0.0.1:8007
token=local-admin-token
row='{"pages_visited":3,"age_first_order":30,"gender":"F","campaign":true,"ip_address_country":"PL","browser":"Chrome","os":"Windows"}'
data_hash=$(sed -n 's/.*md5: //p' data/01_raw.dvc)
# Lab 09 hand-written pointer, kept only for E1's recovery; from E4 on, `J deploy` writes it.
point() { printf '{"model_version": "%s", "path": "models/%s", "registry_version": null, "data_hash": "%s"}\n' \
  "$1" "$1" "$data_hash" > serving/.current.json.tmp && mv serving/.current.json.tmp serving/current.json \
  && cat serving/current.json; }
reload() { curl -s -w ' [HTTP %{http_code}]\n' -X POST -H "X-Admin-Token: $token" "$api/admin/reload"; }
wait_api() {
  local attempt
  for attempt in {1..30}; do
    if curl -s --connect-timeout 1 --max-time 2 "$api/ready" > /dev/null; then return 0; fi
    sleep 1
  done
  echo "STOP: API did not answer; inspect docker compose ps -a and docker compose logs api" >&2
  return 1
}
# Lab 10: one registry command, run as a project job (MLflow at http://mlflow:5000, /serving mounted)
J() { docker compose run --rm -T --no-deps -v "$run:/run:ro" project python -m highrev.registry "$@"; }
# Lab 10 E5: the release check exactly as CI runs it (your machine's environment, MLflow on 127.0.0.1)
check_release() { MLFLOW_TRACKING_URI=http://127.0.0.1:5000 MLFLOW_HTTP_REQUEST_MAX_RETRIES=0 \
  uv run --locked python -m highrev.registry check-release; }
git branch --show-current
```

`api`, `token`, `row`, `reload` and `wait_api` are the Lab 09 helpers. `J` runs
`python -m highrev.registry …` in a disposable `project` container: it reaches MLflow
by its Compose name, sees your project at `/workspace`, `serving/` at `/serving` and
your Lab 06 run at `/run`. `J` works only after E2 has copied the registry package.

This block deliberately has **no `v1` variable**. Lab 09 read `v1` from
`lab07/model/lab07-model.json`; in E5 you replace `lab07/model` with the champion, so
on your release branch that line would silently name `lab07-v2`. Lab 10 names model
folders explicitly and registry versions by the numbers `J status` prints.

### Readiness check

```bash
git status --short                         # must print nothing
git status -sb | head -1                   # "## main...origin/main" and maybe [ahead N], never "behind"
docker compose ps                          # mlflow and api (healthy)
curl -s "$api/health"; echo                # your v1 or v2, "ready":true, "registry_version":null
ls serving/models                          # lab07-v1  lab07-v2
test -f notes/session-09.md && echo "lab 09 notes ok"
test -f lab06/src/highrev/lab06/learning_tasks.py && echo "lab 06 gate ok"
test -f "$run/comparison/protocol.json" && echo "run ok"
test -f .github/workflows/lab07.yml && echo "lab 07 workflow ok"
test -f data/08_reporting/monitoring/lab09/none/2026-10-10/drift.html && echo "lab 09 drift report ok"
gh repo view --json visibility -q .visibility   # PRIVATE
```

`git branch --show-current` (last line of the variable block) must print `main`, the
branch your Lab 07 and Lab 08 work was pushed to; if it does not, stop and ask the
teacher before going on. Every `ok` line must print. If only the drift report is
missing (an earlier cycle deleted it), recreate it with the Lab 09 E4 command, then
check again:

```bash
docker compose run --rm -T --no-deps -v "$run:/run:ro" project python -m highrev.monitoring validate \
  --comparison /run/comparison --stream data/05_serving/lab09/none --html 2026-10-10
```

If the stack is not running, start it with `docker compose up -d mlflow api && wait_api`
and repeat `docker compose ps` until both are `(healthy)`. If `gh` prints `PUBLIC`,
make the repository private (Settings → General → Danger Zone → Change visibility)
before you attach a runner, or attach none and tell the teacher.

### Install the Lab 10 replacements of three Lab 09 files

Lab 10 supplies new versions of three files you already have. They are not your
work in Lab 09 (you read them or repaired configuration in them), so they are
replaced, not merged. Git keeps the old versions. The block refuses to copy if any of
the three has uncommitted changes:

```bash
cd "$project"
clash=0
for f in compose.yaml scripts/cycle.sh src/highrev/monitoring/validate.py; do
  git diff --quiet HEAD -- "$f" || { echo "STOP: $f has uncommitted changes; commit or inspect them first"; clash=1; }
done
[ "$clash" = 0 ] && cp "$pack/lab09-replacements/compose.yaml" compose.yaml \
  && cp "$pack/lab09-replacements/scripts/cycle.sh" scripts/cycle.sh \
  && cp "$pack/lab09-replacements/src/highrev/monitoring/validate.py" src/highrev/monitoring/validate.py \
  && echo "replacements copied"
git diff --stat                            # exactly these three files
git diff compose.yaml
```

If a `STOP` line prints, nothing was copied: commit or inspect that change first,
then run the block again. The same holds for every copy block in this lab: after a
`STOP`, do not run the commands that follow it.

What changes:

| File | Change |
|---|---|
| `scripts/cycle.sh` | checks served (`/health`) = pointer **before scoring** and scored = served **before Track**, so a mismatched window is never logged; a failing Track job stops the script at Track with its own `STOP at Track:` message |
| `src/highrev/monitoring/validate.py` | keeps `drift.html` reports it was not asked for (the Lab 09 version deleted your E4 report on every cycle) |
| `compose.yaml` | the `project` and `ag` jobs run as `${HOST_UID:-0}:${HOST_GID:-0}` with `HOME=/tmp`, so files the jobs write can belong to you |

Read the `compose.yaml` diff. You should see the `HOME: /tmp` line in the job
environment and a `user: "${HOST_UID:-0}:${HOST_GID:-0}"` line, with comments, on
`project` and on `ag` (replacing `ag`'s `user: "0:0"`). If the diff also touches the
`api` mount or health check, your Lab 09 repair was written differently from the
course's; the supplied file mounts `./serving:/serving` and checks `/ready`, which is
the repair Lab 10 relies on.

**Linux only.** Jobs write the pointer, decision files, downloaded models and
`lab07/model`. Without your ids they run as root and you cannot delete those files
without `sudo`. Add your ids once, in the project root:

```bash
printf 'HOST_UID=%s\nHOST_GID=%s\n' "$(id -u)" "$(id -g)" >> .env
docker compose --profile jobs config | grep 'user:'    # project and ag show your ids
```

> **Not yet verified on Linux.** The instructor checked the `HOST_UID`/`HOST_GID`
> route on Windows only, where the default `0:0` applies. If a job on Linux fails
> with `PermissionError` or leaves files you cannot remove, keep the output and tell
> the teacher. Windows and macOS: nothing to do.

Everyone: `.env` holds machine-specific settings and must never be committed. Check
that Git ignores it, and add the rule if it does not:

```bash
git check-ignore -q .env || printf '\n# Lab 10: local Compose settings, never committed\n.env\n' >> .gitignore
git check-ignore -v .env                   # names the .gitignore line that ignores .env
```

Commit the replacements before you run anything with them, then check the stack:

```bash
git add compose.yaml scripts/cycle.sh src/highrev/monitoring/validate.py .gitignore
git commit -m "Lab 10: supplied replacements of cycle.sh, validate.py, compose.yaml"
docker compose config --quiet && echo "compose ok"
docker compose up -d mlflow api && wait_api
docker compose ps                          # repeat until both are (healthy)
```

No image is rebuilt: the Dockerfiles did not change, and jobs use the code on your
disk. `up` prints `Running` for unchanged services; it recreates `api` only if your
Lab 09 `api` section differed from the supplied one.

### A self-hosted runner for your private repository

In E5 a CI job must ask *your* MLflow, which listens only on your machine
(`127.0.0.1:5000`). GitHub's own runners cannot reach it, so that one job runs on a
**self-hosted runner**: a GitHub program on your machine that polls GitHub for jobs
labelled `self-hosted`, runs them with your user rights and reports the result.
Attach it only to your **private** exercise repository: a self-hosted runner executes
whatever a workflow in that repository tells it to.

1. On GitHub: your exercise repository → Settings → Actions → Runners → New
   self-hosted runner. Choose your operating system. Under Settings → Actions →
   General, keep workflows from fork pull requests disabled.
2. Create the runner folder **outside** your project and outside synced folders (for
   example OneDrive): it will hold checkouts of your repository.
3. **Windows:** open a **new Windows PowerShell window** (not Git Bash, no virtual
   environment active): the runner inherits the `PATH` and `VIRTUAL_ENV` of the window
   that starts it. Follow the page's download commands in the runner folder. If the
   page's download list is empty, download the runner from the `actions/runner`
   releases page on GitHub and compare its SHA-256 with the one in the release notes.
   Then, **PowerShell**, in the runner folder:

   ```powershell
   .\config.cmd --url https://github.com/<you>/<your-exercise-repository> --token <token shown on the page>
   .\run.cmd
   ```

   Accept the defaults (`self-hosted` is always one of the labels). **macOS/Linux:**
   `./config.sh --url … --token …`, then `./run.sh`, in a new terminal with no virtual
   environment active.
4. Leave that window open: while `run.cmd` (or `run.sh`) runs and prints
   `Listening for Jobs`, GitHub lists the runner as **Idle**. Stop it with Ctrl+C. Do
   not install it as a service for this course.
5. In the same PowerShell window, both must answer (`MLflow` returns `OK`):

   ```powershell
   uv --version
   curl.exe -s http://127.0.0.1:5000/health
   ```

   Use `curl.exe`, not `curl`: in Windows PowerShell 5.1, the runner's default shell,
   `curl` is an alias of a different command. If `uv` is not found, fix your `PATH`
   in a new PowerShell window and start `run.cmd` from there.

Your runner may stay stopped outside class: a job that targets it waits in the queue
until the runner is back.

### Runner preflight

The supplied [preflight workflow](10_cicd/task-b-registry/ci/preflight.yml) checks
the runner from inside a job: shell, `VIRTUAL_ENV`, `uv`, MLflow, `uv sync --locked`
and the imports of your project package and MLflow. It needs only what your project
has at the Lab 09 exit: no registry code, no registered model. It starts on a pull
request (`pull_request`), so you run it from a branch of its own and nothing reaches
`main`. Your runner must be Idle and your Compose stack up.

```bash
cd "$project"
git switch main
git switch -c preflight
mkdir -p .github/workflows
test ! -e .github/workflows/preflight.yml && cp "$pack/task-b-registry/ci/preflight.yml" .github/workflows/preflight.yml \
  && echo "preflight copied" || echo "STOP: .github/workflows/preflight.yml exists; inspect it before copying"
git add .github/workflows/preflight.yml
git commit -m "Runner preflight (never merge)"
git log --oneline origin/main..preflight   # what the push sends: your unpushed Lab 09 commits, the replacements, this commit
git push -u origin preflight
gh pr create --title "Runner preflight (never merge)" --body "Lab 10 runner check before class."
gh pr checks                               # repeat until "Runner preflight" has finished, or watch the Checks tab
```

Open the "Runner preflight" run (the pull request's Checks tab → the run, or the
Actions tab) and read each step. **Expected before E2**, from the workflow file (not
run on GitHub in this form; the instructor's green run used an earlier version that
also needed the registry package and a registered model):

| Step | Expected now |
|---|---|
| Shell and environment | Windows: `PSVersion=5.1… PSEdition=Desktop`; `VIRTUAL_ENV=` empty |
| Is uv on PATH? | a path to `uv.exe`, the uv version, the uv cache folder |
| MLflow health | `OK [HTTP 200]` |
| uv sync --locked | installs the project environment (this also fills the runner's uv cache) |
| Imports | `imports ok, mlflow 3.16.1` (an MLflow `INFO` line may come first) |

Every step must be green. The same pull request also starts your other workflows, on
GitHub's own runners, not on yours: `lab07.yml` runs `validate`, and lists `image` and
`deploy` as skipped, because both run only for a push to `main`: no image is
published and Render is not called. `reproduce` runs too. Their results show the
state of your project at the Lab 09 exit; they do not change what the preflight tells
you about the runner.

Then close the pull request without merging and go back to `main`:

```bash
gh pr close preflight                      # not merged; the branch stays on GitHub for re-runs
git switch main
```

To check the runner again later (for example in E5), run the preflight from that
branch: `gh workflow run preflight.yml --ref preflight`, then `gh run list --workflow
preflight.yml --limit 1`. The "Run workflow" button in the Actions tab does not offer
it, because the file is not on `main`. Every step should be green.

The preflight is written for a Windows runner (`where.exe`,
`curl.exe`, `$PSVersionTable`); on macOS or Linux its first steps fail, so check the
same items in the runner's terminal instead (`which uv`, `curl -s
http://127.0.0.1:5000/health`). That route is not verified by the instructor.

## Concepts

**Control plane and data plane.** The *data plane* answers requests: the API loads
the model the pointer names from a local folder and predicts. The *control plane*
decides and records: which model should serve, who approved it, what happened to it.
Lab 09's `live_api.py` contains no MLflow client, so serving does not depend on
MLflow. From E2 on, deciding does.

**What makes this MLflow server a registry.** MLflow keeps two stores. The **backend
store** holds records: runs, metrics, tags, and also registered models, versions and
aliases. A registry is a set of records that change under rules: a version is
appended, a tag is set, an alias moves, and anyone may ask "who is champion?" at any
time. That is database work, and the Compose server keeps it in a SQLite database in
the `mlflow` volume. The **artifact store** holds files: here the predictor folders,
in the same volume, handed out over HTTP by the server itself so that no client needs
the volume path. Two flags of the `mlflow` service in `compose.yaml` set this up:

```text
      - --backend-store-uri=sqlite:////mlflow/mlflow.db
      - --artifacts-destination=/mlflow/artifacts
```

together with `--serve-artifacts`, which is why a registered version's source reads
`mlflow-artifacts:/…`. You have done this before: in
[Lab 06](06-automl-and-registry.md) you registered PyCaret
models in a local SQLite store, a classroom substitute for an MLflow server, and
forced a rejection by setting `max_artifact_bytes` to 0 for a moment. Today the
registry is the shared Compose server every job and CI talks to, and nobody edits a
limit to get a rejection.

**Registered model, version, tags, alias.** A *registered model* is a name,
`highrev-autogluon`. A *version* is an immutable, numbered entry under that name:
1, 2, 3, … Each points at a source (here the `predictor/` artifact folder of one run)
and carries *tags*, string key–value pairs. Lineage tags are set at registration
(`model_version`, `protocol_id`, `git_commit`, `data_hash`, `training_lock_sha256`,
`project_lock_sha256`, `autogluon_lock_sha256`); decision tags later (`gate.status`,
`gate.reasons`, `promote.decision_file`, `rollback.decision_file`). An *alias* is a
movable name for one version: `champion` points at the version that should serve. A
version never changes; the alias moves. An AutoGluon predictor is a folder, not an
MLflow model flavor, so you register the folder.

**Register, approve, deploy, release.** Four separate, recorded steps.
*Register* creates a version: evidence of exactly which files, from which run, data
and environment. *Approve* (`promote`) runs your Lab 06 gate and moves `champion` only
if the reason list is empty. *Deploy* writes `serving/current.json` from the alias;
the API serves it after `reload`. *Release* commits the champion into `lab07/model`,
the folder the Lab 07 image bakes, and CI checks that commit against the registry.

**Promotion rejection versus release rejection.**

| | Promotion rejection (registry gate) | Release rejection (`release-gate`, CI) |
|---|---|---|
| Question | May this version become champion? | Is what this commit would ship exactly the approved champion? |
| Where | `promote`, your Lab 06 `gate_reasons` | a CI job on your runner, asking the live MLflow |
| Input | the candidate's card against the champion's card and the policy | the files in `lab07/model` against the champion's registered files, plus `gate.status` and the absolute limits |
| When it says no | `"status": "rejected"`, exit 1; the alias does not move; a decision file and tags record it | the job is red, exit 1; `image` and `deploy` never run |
| Catches | a worse model | a model that bypassed the registry (copied by hand), or a release made stale by a later alias move |

**A live-registry gate versus an artifact-only gate.** `export` writes
`lab07/release.json`, a record of the version and its approving decision. A gate that
only read that file would check evidence the committer wrote: a stale or hand-edited
record passes, and it cannot see an alias that moved after the export. The supplied
`check-release` ignores `release.json` and asks the registry at release time who the
champion is, whether the gate approved it, and whether the SHA-256 of every committed
model file equals the registered artifacts. Its price: your runner and MLflow must be
up for a release.

**A self-hosted job in the queue.** A job with `runs-on: self-hosted` waits until a
runner with that label is online. If your laptop is off or `run.cmd` is stopped, the
job shows as queued, with no runner name and no log, until the runner comes back; then
it starts at once. A runner that is off delays releases. It never stops serving, and it
never lets a release through unchecked. Every self-hosted job starts with
`uv sync --locked`, because `actions/checkout` removes the previous `.venv`.

**Prefixes and exit codes.** Every registry command prints JSON on success and one
line on stderr otherwise. **0** done; **1** `refused:` (or a JSON
`"status": "rejected"`): a rule said no, so something was decided; **2** usage error;
**3** `unreachable: MLflow at … did not answer (…); is the Compose stack up?`: nothing
was decided, start the stack and rerun; **4** `error: local file operation failed
(…)`: a local file could not be written, so run `J status` before retrying. Exit 1 and
exit 3 need opposite reactions: read the reason, or restore the control plane.

**The full trip.** From one monitoring run you should be able to walk back: monitoring
run → served and scored model → registry version and gate result → approval decision →
release → registration run → the Lab 06 partitions and commit → the locked
environments. E6 makes the monitoring run record the stops it can reach.

## Resuming after a break

In a new terminal, run the variable block again, then look before changing anything:

```bash
git branch --show-current; git log --oneline -5; git status --short
docker compose ps
J status                                   # from E2 on: versions, gate, alias, serving pointer
cat serving/current.json; curl -s "$api/health"; echo
gh pr list                                 # from E5 on (or the repository's Pull requests tab)
```

Repeat inspection commands freely. Then continue from the checkpoint of the last
exercise whose observations are in your notes; each checkpoint below says how to get
back without repeating a mutation. Never register a version that `J status` already
lists, never overwrite a model folder in `serving/models/`, and never run
`docker compose down -v`: it deletes every MLflow run and, from E2, the registry.

## B0 — Opening

**Purpose:** see what Lab 09's hand-typed deploy left behind.
**Start:** readiness check passed; replacements committed. Project root.

The teacher shows a Lab 09 pointer and the Lab 09 monitoring run on the projector.
Look at yours, and start your notes:

```bash
test ! -e notes/session-10.md && cp "$pack/observation-checklist.md" notes/session-10.md \
  && echo "notes started" || echo "STOP: notes/session-10.md exists; inspect it before copying"
cat serving/current.json
curl -s "$api/health"; echo
```

Open <http://127.0.0.1:5000>, experiment `lab09-monitoring`, your Lab 09 run: params
`served_model_version` and `scored_model_version`. Fill the Starting point section and
write one line: "Today, who decided which model serves?"

**Expected result:** a pointer with `"registry_version": null`; a run that names a
folder, for example `served_model_version` `lab07-v1`. Nothing records who chose it or
by which rule.

## L10-E1 — Is MLflow on the serving path?

**Purpose:** Lab 09's `live_api.py` claims "the API keeps serving if MLflow is down".
Test that claim before MLflow becomes the registry, and learn the split you rely on for
the rest of the lab: control plane versus data plane.
**Start:** B0. `mlflow` and `api` healthy; the API serves your v1 or v2. Project root,
the variable block run in this terminal. Supplied: the probe table in your notes; no
new code.

1. **Predict first.** Before running anything, write in the E1 table what you expect
   for each probe with MLflow stopped: works, fails, or "works until …".
2. Stop the control plane and run the probes:

   ```bash
   docker compose stop mlflow
   docker compose ps -a
   curl -s -w ' [HTTP %{http_code}]\n' "$api/ready"
   curl -s -w ' [HTTP %{http_code}]\n' -H 'Content-Type: application/json' -d "$row" "$api/predict"
   reload
   docker compose restart api && wait_api && curl -s -w ' [HTTP %{http_code}]\n' "$api/ready"
   wc -l serving/predictions/*.jsonl
   bash scripts/cycle.sh none; echo "exit $?"
   ```

   Try the MLflow UI at <http://127.0.0.1:5000> (probe 7).
3. Restore the control plane and check that nothing was lost:

   ```bash
   docker compose start mlflow
   docker compose ps                        # repeat until mlflow is (healthy)
   bash scripts/cycle.sh none; echo "exit $?"
   ```

   Open the MLflow UI again: are your Lab 09 runs still there?

**Expected result:** probes 1–5 work. `api` stays `(healthy)` while `mlflow` shows
`Exited`; `/ready` and `/predict` answer 200; `reload` answers 200 with the same model
before and after; the API restarts and is ready again; the prediction log grew by one
line per `/predict`. The prediction file is named by the **UTC** date, which can differ
from your local date. Probe 6 fails **at Track**: the last `==>` line
is `==> Track the window in MLflow`. The script first prints `Stream … exists: not
simulated again`, and validation, the identity check and scoring run, because they
need no MLflow. Above the final message is the tracking job's traceback (long, several
chained tracebacks); its last line is an `MlflowException` whose cause is a
name-resolution error, `NameResolutionError … Failed to resolve 'mlflow'`, not
"connection refused": with the service stopped, the name `mlflow` no longer exists on
the Compose network. Then `STOP at Track: the tracking job failed (its error is
above); no MLflow run was recorded for this window …`, exit **1**. It fails quickly,
because the jobs set `MLFLOW_HTTP_REQUEST_MAX_RETRIES=0`. Probe 7: the browser cannot
connect. After `start`, your Lab 09 runs are still there (they live in the volume,
`highrev_mlflow` on your machine; `docker volume ls`), and the repeated cycle exits 0
with `OK: served … = scored …`. Its new run duplicates your Lab 09 run of the same
window; it is not "the missing run" of the outage, which recorded nothing.

**Check:** which of the seven need MLflow, and why? Sort them into control plane and
data plane in your table. The Lab 06 API loaded its model from a registry URI at
startup: what would probe 4 have shown with that design? Was the failed cycle in probe
6 harmless? Which record is missing for that window? What does an MLflow outage cost
this system, and what does it not cost?

**Failure and recovery:** `/ready` 503 after the restart: the pointer names a missing
folder (a Lab 09 E5 bad deploy left in place); `point lab07-v1 && reload`, then repeat
probe 4. `wait_api` prints `STOP`: the API did not come back; `docker compose ps -a`,
`docker compose logs api`. Probe 6 ends at `==> Identity check` with `MLFLOW_RUN_ID:
unbound variable`: you are still on the Lab 09 `cycle.sh`; install the replacements
(Before class) and rerun. `STOP before Track: the API serves … but
serving/current.json names …`: the pointer changed without a reload; `reload` and
rerun. MLflow does not become healthy after `start`: `docker compose logs mlflow`;
never `down -v`.
**Checkpoint CP1:** `mlflow` `(healthy)`; the seven rows hold predictions and
observations. Resume: variable block; `docker compose start mlflow`; `docker compose
ps` until healthy; continue the table from its first empty row (the probes are
repeatable; each successful cycle adds one MLflow run). **Handoff:** commit your notes:
`git add notes/session-10.md && git commit -m "Lab 10 E1: control and data plane"`.

## L10-E2 — Register v1 and v2 (TODO 1)

**Purpose:** turn your two Lab 09 model folders into registry versions: immutable
records of exactly which files, from which run, data and environment. Registration is
evidence, not approval.
**Start:** CP1. MLflow healthy; the registry is empty. Project root, Git Bash.

The teacher first shows the empty Models page of the MLflow UI and the two
`compose.yaml` flags from the Concepts, then registers one version on the projector.

1. Copy the registry starter. The block refuses to copy if any destination exists:

   ```bash
   cd "$project"
   clash=0
   for f in src/highrev/registry conf/base/parameters_registry.yml tests/unit/test_registry.py \
            tests/unit/test_release.py; do
     [ ! -e "$f" ] || { echo "STOP: $f exists; inspect it before copying"; clash=1; }
   done
   [ "$clash" = 0 ] && mkdir -p src/highrev/registry \
     && cp "$pack"/task-b-registry/src/highrev/registry/*.py src/highrev/registry/ \
     && cp "$pack/task-b-registry/conf/base/parameters_registry.yml" conf/base/ \
     && cp "$pack/task-b-registry/tests/unit/test_registry.py" \
           "$pack/task-b-registry/tests/unit/test_release.py" tests/unit/ \
     && echo "registry starter copied"
   git status --short                       # 4 + 1 + 2 new files
   grep -nE '^(mlflow|quality_gate):' conf/base/parameters.yml || echo "no clash with parameters.yml"
   ```

   Kedro also loads `parameters_registry.yml`, so the keys `mlflow` and `quality_gate`
   must not exist in `parameters.yml`; if `grep` prints a line, stop and ask the
   teacher. `release.py` is needed now: the command line imports it.
2. Commit the starter **locally** before running anything. Do not push `main` in this
   lab: CI runs every test, and these raise `NotImplementedError` until your TODOs are
   done. E5 pushes a release branch instead.

   ```bash
   git add src/highrev/registry conf/base/parameters_registry.yml tests/unit/test_registry.py \
     tests/unit/test_release.py
   git commit -m "Lab 10: registry starter"
   uv run --locked pytest tests/unit/test_registry.py tests/unit/test_release.py -q
   ```

3. **TODO 1.** Implement `register_version` in `src/highrev/registry/core.py`. Its
   docstring is the contract; [api-cards.md](10_cicd/task-b-registry/api-cards.md)
   names the MLflow calls. In short: refuse a duplicate first; log the predictor
   folder as one run `candidate-<model_version>` in the given experiment, with the
   tags as run tags, the metrics as metrics and the whole folder under `predictor/`;
   make sure the registered model exists; create one model version whose source is
   that run's `predictor/` folder, with the tags as version tags. Do not touch the
   alias. Then:

   ```bash
   uv run --locked pytest tests/unit/test_registry.py tests/unit/test_release.py -q
   uv run --locked ruff check src tests
   ```

4. Register your two Lab 09 folders and commit:

   ```bash
   J status                                 # before: no versions; the serving pointer
   J register --model /serving/models/lab07-v1 --run /run
   J register --model /serving/models/lab07-v2 --run /run
   J status
   git commit -qam "Lab 10 E2: register_version"
   ```

5. Open <http://127.0.0.1:5000>: Models → `highrev-autogluon` → each version, and the
   run it links to. Fill the E2 table.

**Expected result:** right after the copy, all failures stop at
`NotImplementedError: TODO 1: register_version` (23 failed, 4 passed: intended).
After TODO 1, the registration tests pass and the remaining failures stop at
`TODO 2: promote`. `J status` before registering prints no versions and your Lab 09
pointer (`registry_version` `null`); this output was not captured in the instructor's
rehearsal. Each `register` prints MLflow `INFO` lines, a `View run candidate-lab07-v1
at: http://mlflow:5000/#/…` link, then JSON with the version (`"1"`, then `"2"`), the
`model_version` and the run id. That link uses the Compose name and does not open on
your machine: use <http://127.0.0.1:5000>. In the UI (page names may differ slightly
with your MLflow version): experiment `lab10-registry` with runs
`candidate-lab07-v1` and `candidate-lab07-v2`, each with the predictor folder under
`predictor/`; model `highrev-autogluon` with versions 1 and 2, source
`mlflow-artifacts:/<experiment>/<run id>/artifacts/predictor`, the seven lineage tags
and **no alias**. `git_commit` is the commit of your **Lab 06 run** (from
`lab07-model.json`), not today's commit; `training_lock_sha256` is the project lock
recorded at training; `project_lock_sha256` and `autogluon_lock_sha256` are hashed **at
registration**. `J status` lists both versions as `not gated`.

**Check:** what does version 1 prove that the folder name `lab07-v1` does not? Why does
registering not move the alias, and who should be allowed to do each of the two? Why
are there two different commits in the lineage of one model?

**Failure and recovery:** `ImportError: cannot import name 'release'`: `release.py`
was not copied; copy it from `$pack/task-b-registry/src/highrev/registry/`.
`unreachable: … is the Compose stack up?`, exit 3: MLflow is stopped (E1 not
restored); `docker compose start mlflow`, wait for `(healthy)`, rerun.
`refused: lab07-v1 is already registered as version 1; train a new model version
instead of registering it again.`, exit 1: intended for a repeat; `J status`.
`refused: … holds N bytes but lab07-model.json records M`: the folder was changed
after training; do not register it, ask the teacher. `refused: … The model was not
trained on this run's partitions`: `run` points at another Lab 06 run than the one
your models were trained from. `error: MLFLOW_TRACKING_URI is not set`, exit 2: you ran
`python -m highrev.registry` on your machine; use `J`.
**Checkpoint CP2:** TODO 1 committed locally, not pushed; `J status` lists versions 1
and 2, `not gated`, no alias. Resume: variable block; `J status` first; register only a
folder that `status` does not list.

## L10-E3 — Gate and promote (TODO 2)

**Purpose:** approval is a separate, recorded decision by a rule. Your Lab 06 gate
decides whether `champion` may move.
**Start:** CP2. Project root, Git Bash.

1. **TODO 2.** Implement the decision at the end of `promote` in
   `src/highrev/registry/core.py`. The supplied lines already find the candidate and
   the current champion, build both cards and refuse candidates validated on other
   partitions. You: call your gate; move the alias only on an empty reason list; always
   tag the candidate `gate.status` (`approved` or `rejected`) and `gate.reasons` (a
   JSON list); fill `status`, `reasons` and `champion_after` in the record; write it
   with `write_decision` and return it. Read your Lab 06 `gate_reasons(candidate,
   champion, policy)` and `core.card` to see which keys the gate receives.
2. Test, then promote:

   ```bash
   uv run --locked pytest tests/unit/test_registry.py tests/unit/test_release.py -q
   uv run --locked ruff check src tests
   uv run --locked ruff format --check .
   J promote --version 1
   J status
   J promote --version 2; echo "exit $?"
   ls data/08_reporting/registry/decisions/
   git status --short                       # decision files are not listed: data/08_reporting/ is ignored
   git commit -qam "Lab 10 E3: promote decision"
   ```

3. **A decision about the policy.** Read `quality_gate` in
   `conf/base/parameters_registry.yml`. Your v1 and v2 were trained on the same
   partitions and record the **same** validation ROC AUC, so with them `max_auc_drop`
   changes nothing. Write one sentence in your notes: which limit would reject a
   candidate, and why you would not change a limit in class. Change a limit only with
   a written reason.
4. **Teacher demonstration: a rejected promotion.** The teacher registers a real
   candidate, a weaker model type trained before class on the same partitions, and
   promotes it on the projector, without changing any limit, tag or file. Write down its
   status, reasons, exit code and what `status` shows afterwards.

**Expected result:** all 27 tests pass (17 + 10). `promote --version 1` prints
`"status": "approved"`, `"reasons": []`, `"champion_before": null`,
`"champion_after": "1"` (the first champion meets only the absolute limits).
**Expect v2 to be approved too:** v1 and v2 record identical validation AUC, so no
regression limit can stop it: `"champion_before": "1"`, `"champion_after": "2"`, exit
0. Each promotion prints its record, including `"decision_file"`, the file's name in
`data/08_reporting/registry/decisions/`, and tags the version `gate.status`,
`gate.reasons` and `promote.decision_file`. `J status` shows v1 `approved`, v2
`approved` with alias `champion`. In the teacher's demonstration the candidate is
`rejected` with two reasons (its AUC is below the floor, and it dropped more than the
limit against the champion), exit **1**; `champion` stays on the previous version;
`/health` does not change. Nobody edited a limit, a tag or a file: the rule said no,
and the refusal is recorded twice, on the version and in a decision file.

**Check:** after a rejected promotion, which model serves, and where is the rejection
recorded? Fill the promotion-versus-release table in your notes. Exit 1 here meant a
decision; what would exit 3 have meant?

**Failure and recovery:** your v1 or v2 is rejected (for example on the p95 latency or
the AUC floor): read the reasons, do not loosen a limit, and ask the teacher; the
teacher has a reproducible approved pair as a fallback. `refused: Version 2 is
already champion.`, exit 1: a harmless repeat. `refused: Candidate and champion were
validated on different partitions …`: the versions came from different Lab 06 runs.
The tests pass but `promote` prints a traceback inside your gate: your Lab 06
`gate_reasons` reads other keys than `core.card` provides; compare them.
`error: local file operation failed (…)`, exit 4: a decision file could not be
written; run `J status` before retrying, because MLflow may already have changed.
**Checkpoint CP3:** TODO 2 committed locally; `J status`: v1 approved, v2 approved and
`champion`; one decision file per promotion. Resume: variable block; `J status`; if
`champion` is missing, `J promote --version 1`, then `J promote --version 2`.

## L10-E4 — Deploy from the alias, roll back, restore, deploy with MLflow down

**Purpose:** the serving pointer is now derived from the registry. Roll back as a
recorded decision, restore the champion, and find out what an MLflow outage stops now.
**Start:** CP3. MLflow healthy. Project root, Git Bash.

1. Deploy the champion and serve it:

   ```bash
   J deploy
   cat serving/current.json; echo
   reload
   curl -s "$api/health"; echo
   ```

2. Roll back through the registry, with a reason of your own:

   ```bash
   J rollback --version 1 --reason "<your reason>"
   J deploy && reload
   curl -s "$api/health"; echo
   ls data/08_reporting/registry/decisions/
   ```

3. Restore the champion. Version 2 is gated again and becomes `champion`:

   ```bash
   J promote --version 2
   J deploy && reload
   curl -s "$api/health"; echo
   ```

4. Close the loop with E1: stop MLflow and try to deploy.

   ```bash
   docker compose stop mlflow
   J deploy; echo "exit $?"
   curl -s -w ' [HTTP %{http_code}]\n' -H 'Content-Type: application/json' -d "$row" "$api/predict"
   J status; echo "exit $?"
   docker compose start mlflow
   docker compose ps                        # repeat until mlflow is (healthy)
   ```

**Expected result** (samples from the instructor's rehearsal; your data hash and file
names differ): `deploy` prints a `Downloading artifacts` progress bar on stderr (it
compares a SHA-256 of every file in `serving/models/lab07-v2` with the registered
artifacts), then `"folder": "reused"` and the pointer
`{"model_version": "lab07-v2", "path": "models/lab07-v2", "registry_version": "2", "data_hash": "…"}`:
the Lab 09 keys, with `registry_version` now filled as a JSON **string**. `reload`
answers `"after":"lab07-v2"` and `"registry_version":"2"` [HTTP 200]; `/health` shows
the same. `rollback` prints its record: `"champion_before": "2"`,
`"champion_after": "1"`, your reason and `"decision_file": "…-rollback-v1.json"`, and
tags v1 `rollback.decision_file`; after `deploy && reload`, `/health` shows `lab07-v1`
and `"registry_version": "1"`. The restore is approved again
(`"champion_before": "1"` → `"champion_after": "2"`, exit 0) and writes a **new**
`…-promote-v2.json`: every decision is a new file, and the version tag names the
newest. `/health` serves `lab07-v2` / `"2"` again. With MLflow stopped, `deploy` fails
with one line and no traceback, exit **3**:
`unreachable: MLflow at http://mlflow:5000 did not answer (… Failed to resolve 'mlflow' …); is the Compose stack up?`.
It fails quickly but not instantly (a job container starts first). The pointer is
unchanged and `/predict` still answers 200. `J status` prints the same `unreachable:`
line and still prints the local `serving_pointer` as JSON (on stdout, so it may
appear after the error line), exit 3.

**Check:** rollback by alias versus `point lab07-v1` in Lab 09: what does each leave
behind for an auditor? Why does `rollback` refuse a version that never passed the gate?
MLflow is down: can you deploy? Can you serve? Which identity field in `/health` would
you quote in an incident report now?

**Failure and recovery:** `/health` still shows the old model after `deploy`: you
forgot `reload` (the file changed, the API did not). `refused: A rollback needs a
recorded reason (--reason).`: give `--reason "…"`. `refused: Version N never passed
the gate; refuse to serve it.`: choose an approved version (`J status`).
`refused: /serving/models/<v> is not registry version N (changed […], extra […],
missing […]); inspect it, never overwrite a served model folder.`, or `… holds N bytes
but lab07-model.json records M`: the served folder differs from the registered files;
move it aside (`mv serving/models/<v> serving/models/<v>.inspect`), then `J deploy`
downloads the registered copy (`"folder": "downloaded"`), then `reload`.
`refused: … .partial is left from a failed download; remove it.`: an interrupted
download; delete that `.partial` folder and rerun `J deploy`. `unreachable: …`, exit 3,
when MLflow should be up: `docker compose ps`; `docker compose start mlflow`; wait for
`(healthy)`.
**Checkpoint CP4:** MLflow healthy; `J status`: `champion` on 2; the pointer written by
`deploy` (`registry_version` `"2"`); `/health` `lab07-v2` / `"2"`; a rollback and a
second promote decision file exist. Resume: variable block; `docker compose start
mlflow` if stopped; `J status`; if `champion` is on 1, `J promote --version 2`; then
`J deploy && reload` (both repeat-safe: `deploy` reuses the folder, `promote` writes
one more decision file). **Handoff:** commit your notes.

## L10-E5 — CI asks the registry (TODO 3)

**Purpose:** a release must be the approved champion, and CI must ask the registry,
not trust a file in the commit.
**Start:** CP4. Runner Idle on GitHub (`run.cmd` open); MLflow healthy; `champion` on
2. Project root, Git Bash; the runner in its own PowerShell window.

`export` (supplied, in `release.py`) deploys the champion, copies its verified files
into `lab07/model/` and writes `lab07/release.json`, an audit record naming the
approving decision file. Because it deploys, it also rewrites `serving/current.json`
(the same bytes when the champion is already deployed). `check-release` (supplied) is
what CI runs: it asks your live MLflow who the champion is, refuses a version the gate
did not approve, compares a SHA-256 of every file in `lab07/model/` with the registered
artifacts, and reruns the gate's absolute limits under the committed policy.

1. Release branch and a local check first. `check_release` (variable block) runs the
   same command as the CI job, on your machine:

   ```bash
   git switch -c release/champion
   check_release; echo "exit $?"            # before export: refused, lab07/model is still Lab 07's model
   J export --replace
   git status --short                       # lab07/model/* modified, lab07/release.json new
   check_release; echo "exit $?"            # releasable, exit 0
   ```

2. **TODO 3.** Read [ci/release-gate.yml](10_cicd/task-b-registry/ci/release-gate.yml).
   Paste its `release-gate` job under `jobs:` in `.github/workflows/lab07.yml`, at the
   same indentation as `validate:`, and change `image` so that it waits for both
   `validate` and `release-gate` (`deploy`, which needs `image`, then waits too).
   Check that the workflow still parses and what `image` needs, then review the change:

   ```bash
   uv run --locked python -c "import yaml; jobs = yaml.safe_load(open('.github/workflows/lab07.yml', encoding='utf-8-sig'))['jobs']; print(list(jobs), jobs['image']['needs'])"
   git diff -- .github/workflows
   ```

3. Commit, push the branch, open the release pull request:

   ```bash
   git add lab07/model lab07/release.json .github/workflows/lab07.yml
   git commit -m "Release the champion"
   git push -u origin release/champion
   gh pr create --fill
   gh pr checks                             # repeat, or watch the Checks tab of the pull request
   ```

4. **The incident.** Ship a model by hand, check it locally, then let CI judge it:

   ```bash
   git switch -c incident/v1-by-hand
   cp -r serving/models/lab07-v1/. lab07/model/
   check_release; echo "exit $?"            # the registry already says no
   git commit -qam "Hotfix: ship lab07-v1 by hand"
   git push -u origin incident/v1-by-hand
   gh pr create --fill
   gh pr checks                             # repeat until release-gate has finished
   ```

   Open the red `release-gate` log, copy its `refused:` line into your notes, then
   close the pull request without merging and return:

   ```bash
   gh pr close incident/v1-by-hand
   git switch release/champion
   ```

5. **Teacher demonstration: the registry decides, live.** On the teacher's repository,
   without any new commit, the teacher (T1) rolls the alias back and re-runs the
   release pull request's `release-gate`; (T2) restores the alias with
   `promote --version 2` and re-runs it; (T3) stops MLflow and re-runs it, then calls
   `/predict`; then starts MLflow again; (T4) stops the runner, re-runs, shows the
   queued job, and starts the runner. Write each result in your notes.

**Expected result** (samples; links and ids differ): before `export`, the local check
is refused, exit 1, with a line like `refused: lab07/model is not champion version 2
(lab07-v2): 4 files differ, changed ['lab07-model.json', 'learner.pkl',
'models/RandomForest/model.pkl', 'models/trainer.pkl'], extra [], missing []`.
`export` prints `"model": "replaced"`, `"registry_version": "2"`,
`"model_version": "lab07-v2"`; four of the seven model files change and
`lab07/release.json` is new. After it, the check prints an MLflow `INFO` line and a
`Downloading artifacts` bar, then `"status": "releasable"`, `"registry_version": "2"`,
`"model_version": "lab07-v2"`, `"files": 7`, exit 0. The YAML check prints
`['validate', 'release-gate', 'image', 'deploy']` and the jobs `image` needs; both
`validate` and `release-gate` must be among them. On the release pull request,
`validate` (a GitHub runner) and `release-gate` (your runner) are green; `image` and
`deploy` are skipped, because they run only on `main`. `release-gate` usually finishes
before `validate`; most of its time is `uv sync`. On the incident pull request the
local check is already refused, `validate` is **green**, and `release-gate` is
**red**: the log ends with the same kind of `refused: lab07/model is not champion
version 2 (lab07-v2): 4 files differ, …` line, then `Process completed with exit code
1`. The incident branch still carries a `release.json` describing v2; the gate ignores
it by design. In the teacher's demonstration: T1 red, `refused: lab07/model is not
champion version 1 (lab07-v1): …`, although no commit changed; T2 green again; T3 red
with `unreachable: MLflow at http://127.0.0.1:5000 did not answer (…); is the Compose
stack up?`, exit 3, while `/predict` still answers; after MLflow is back, one more
re-run makes the pull request's latest check green; T4 the job shows as queued, with
no runner name and no log, and starts as soon as the runner prints `Listening for
Jobs`. The `unreachable:` line inside a CI log comes from the current code; the
instructor's CI rehearsal predates that message.

**Check:** `validate` is green on the hand-copied model: why? Why does the gate ask the
live registry instead of reading `lab07/release.json` from the commit? What does that
cost (T3, T4)? In T1 the same commit went from releasable to refused: what changed?

**Failure and recovery:** `release-gate` stays queued: the runner is not running or is
registered on another repository; Settings → Actions → Runners; start `run.cmd`. If
you restart a runner right after killing it, GitHub may report `A session for this
runner already exists` for a short while; wait, and it reconnects by itself.
`release-gate` red at `uv sync` or `uv` "not recognized": the runner was started from
a window with another `PATH` or an active virtual environment; stop it and start
`run.cmd` from a new PowerShell where `uv --version` works; the preflight
(`gh workflow run preflight.yml --ref preflight`) shows which step fails. `release-gate` red with `unreachable:`: your
MLflow is stopped; start it, wait for `(healthy)`, re-run the job (Actions tab → the
run → Re-run jobs). Local check refused after `export`: the alias moved (`J status`),
or `export` ran on another branch; `J export --replace` again. `validate` red at
`pytest` with `NotImplementedError: TODO …`: an unfinished TODO was pushed; finish it,
commit, push. The `reproduce` check red at `ruff format --check`: your own files are
not formatted; `uv run --locked ruff format <files>`, commit, push. A PowerShell error
in a step that calls `curl` or `where`: use `curl.exe` and `where.exe`.
**Checkpoint CP5:** release pull request open with `validate` and `release-gate` green;
incident pull request closed unmerged, with a red `release-gate` and its `refused:`
line in your notes; current branch `release/champion`; `J status` `champion` on 2.
Resume: variable block; `git switch release/champion`; `gh pr list`, `gh pr checks`;
if `release-gate` is queued, start the runner; if red with `unreachable:`, start MLflow
and re-run the job; if red with `is not champion`, compare `J status` with
`registry_version` in `lab07/release.json` and restore with `J promote --version 2`
before re-running. **Handoff:** commit your notes on `release/champion` (pushed in E6).

## L10-E6 — The full trip (TODO 4) and acceptance

**Purpose:** in Lab 09 a monitoring run recorded a folder name. Now it can say which
registry version served, whether the gate approved it, who was champion when the window
was tracked, which release shipped it, and which locked environment was used. Can you
walk from one monitoring run back to the data, the training, the approval and the
release, without asking anyone?
**Start:** CP5, on branch `release/champion`. Project root, Git Bash.

1. Install the Lab 10 `track.py` (it replaces the Lab 09 file you only read; Git keeps
   it) and its test. The block refuses if the test exists or `track.py` has
   uncommitted changes:

   ```bash
   git switch release/champion
   clash=0
   [ ! -e tests/unit/test_track_lineage.py ] \
     || { echo "STOP: tests/unit/test_track_lineage.py exists; inspect it before copying"; clash=1; }
   git diff --quiet HEAD -- src/highrev/monitoring/track.py \
     || { echo "STOP: src/highrev/monitoring/track.py has uncommitted changes; commit or inspect them first"; clash=1; }
   [ "$clash" = 0 ] && cp "$pack/task-c-full-trip/src/highrev/monitoring/track.py" src/highrev/monitoring/ \
     && cp "$pack/task-c-full-trip/tests/unit/test_track_lineage.py" tests/unit/ \
     && echo "full-trip starter copied"
   git diff --stat src/highrev/monitoring/track.py
   git add src/highrev/monitoring/track.py tests/unit/test_track_lineage.py
   git commit -m "Lab 10: full-trip starter"
   uv run --locked pytest tests/unit/test_track_lineage.py -q
   ```

   Read the new module docstring and `git show HEAD -- src/highrev/monitoring/track.py`:
   what does the run record now? Until TODO 4 is done, a cycle stops at Track. Do not
   push yet.
2. **TODO 4.** Implement `registry_lineage` in `src/highrev/monitoring/track.py`. Its
   docstring is the contract. You need one MLflow call,
   `client.get_model_version(name, version)`; its `.tags`, `.run_id` and `.version`
   hold everything else. A hand-written pointer (`registry_version` `None`) returns
   only `registry_version` `"none"` and `gate_status` `"unregistered"`; a registry
   version whose `model_version` tag is not the served model raises `ValueError`; every
   returned value is a string.
3. Test, commit and push. **TODO 4 counts only when it is pushed and validated by
   CI:** the release pull request's checks run again on the new commit.

   ```bash
   uv run --locked pytest tests/unit/test_track_lineage.py -q
   uv run --locked ruff check src tests
   uv run --locked ruff format --check .
   git commit -qam "Lab 10 E6: track names its registry lineage"
   git push
   gh pr checks                             # repeat until validate and release-gate are green
   ```

4. Run one monitoring window with the registry deployment:

   ```bash
   J deploy && reload
   curl -s "$api/health"; echo              # "registry_version":"2"
   bash scripts/cycle.sh none; echo "exit $?"
   ```

5. In the MLflow UI, open the new run in `lab09-monitoring` next to a Lab 09 run. Walk
   the trip and fill the trip table in your notes, using only MLflow, GitHub and the
   files in Git.
6. **Acceptance.** Work through the [exit checklist](10_cicd/exit-checklist.md), write
   your acceptance decision at the end of your notes, then commit and push them:

   ```bash
   git add notes/session-10.md && git commit -m "Lab 10: notes and trip table" && git push
   git status --short
   J status
   curl -s "$api/health"; echo
   ```

**Expected result:** right after the copy, 6 tests fail at `NotImplementedError:
TODO 4: registry_lineage` and 1 passes (`trip_context`); after TODO 4, 7 pass. On the
release pull request, `validate` and `release-gate` are green on the TODO 4 commit. The
cycle passes both identity checks and exits 0; on stderr it prints a line like
`Trip: registry version 2 (approved) -> served lab07-v2 -> scored lab07-v2 -> run <run id>`,
then `OK: served lab07-v2 = scored lab07-v2`. The new run has tags `lab` `10`,
`registered_model` and `registry_version`, and params `served_model_version`,
`scored_model_version`, `data_hash`, `served_data_hash`, nine `registry.*` lineage
params (`registry.registry_run_id`, `registry.gate_status`,
`registry.project_lock_unchanged`, …) and `registry.champion_version`; the Lab 09 run
next to it has no `registry.*` params. `registry.champion_version` equals
`registry.registry_version` unless the alias moved after the last deploy.
`registry.project_lock_unchanged` is `true` unless you changed dependencies after
registering. Because your release branch holds `lab07/release.json`, the run should
also record `release.registry_version` `2`, `release.decision_file` and the file
itself as an artifact; the instructor has observed these params only on a branch
without `release.json` (`release.registry_version` `none`). The link to the
`release-gate` run lives in GitHub Actions, not in MLflow.

Nothing misleading is logged. `track` compares the registry with what the API serves
(`/health`), not with the pointer file, so `cycle.sh` checks the rest before Track:
after a `deploy` without `reload`, the cycle stops before scoring with `STOP before
Track: the API serves 'lab07-v2' but serving/current.json names 'lab07-v1'. No MLflow
run was recorded for this window.` If the pointer was edited by hand and reloaded, so
that its registry version names another model than the one served, your
`registry_lineage` raises its `ValueError`, and `cycle.sh` prints `STOP at Track: …`;
no run is recorded.

**Check:** which stop in the trip could you not reach in Lab 09, and why? Monitoring
asks MLflow and serving does not: which plane is `track` in? The trip has a gap if
`release-gate` passed for the model but the alias moved later: which param of the
monitoring run shows it, which decision files and tags explain it, and which
`release-gate` re-run would close it? Optional: put the API back on a hand-written Lab
09 pointer (`point lab07-v2 && reload`) and run another window. What does the run
record now, and why is that the honest answer? Restore with `J deploy && reload`.

**Failure and recovery:** `STOP before Track: the API serves … but
serving/current.json names …`: `deploy` ran without `reload`; `reload`, rerun the
window. A `ValueError` from your `registry_lineage`, then `STOP at Track`: the pointer
was edited by hand; `reload` alone would serve the same wrong pointer again; restore it
from the registry with `J deploy && reload`, rerun. `STOP at Track` after a
`NameResolutionError`: MLflow is down (E1); start it, rerun. `RESOURCE_DOES_NOT_EXIST`
for the version: the pointer comes from another registry, for example another Compose
project; `unset COMPOSE_PROJECT_NAME`, check which stack is up. `KeyError: 'mlflow'`:
`conf/base/parameters_registry.yml` is missing (E2). `validate` red on the TODO 4
commit: read which test failed, fix, commit, push; the pull request is not complete
until the latest checks are green.
**Checkpoint CP6 (class exit):** TODO 4 committed and pushed; the release pull
request's latest `validate` and `release-gate` green on that commit; `cycle.sh` exit 0
with a `Trip:` line; trip table filled; notes pushed; `J status` `champion` on 2;
`/health` `registry_version` `"2"`. Resume: variable block; `git switch
release/champion`; `git log --oneline -3`; if TODO 4 is not pushed, push; if `/health`
shows another version, `J deploy && reload`; the cycle is repeatable (each run adds one
MLflow run; no HTML report is deleted).

## Expected results and troubleshooting

| Check | Expected observation | What it does not prove |
|---|---|---|
| Before class | replacements committed; runner Idle; "Runner preflight" green on the closed `preflight` pull request | that `release-gate` can reach your MLflow from a pushed branch |
| E1 control/data plane | probes 1–5 work with MLflow stopped; the cycle stops at Track, exit 1; runs survive | that a restart without the model folders would serve |
| E2 register | versions 1 and 2 with lineage tags, no alias | that either model is good enough to serve |
| E3 promote | v1 and v2 approved, `champion` on 2; the teacher's candidate rejected, alias unmoved | that the gate's limits are the right ones |
| E4 deploy | pointer from the alias with `registry_version` `"2"`; rollback and restore recorded; deploy exit 3 with MLflow down, `/predict` 200 | that the API reloaded (check `/health`) |
| E5 CI | release PR green; incident PR `validate` green, `release-gate` red; live re-runs follow the alias | that a merge to `main` publishes the approved image (not rehearsed) |
| E6 trip | TODO 4 green in CI; `Trip:` line; `registry.*` params; trip table | the link from the run to the `release-gate` run (it lives in GitHub) |

| Symptom | First action |
| --- | --- |
| `unreachable: MLflow at … did not answer (…); is the Compose stack up?`, exit 3 | `docker compose ps`; `docker compose start mlflow`; wait for `(healthy)`; rerun. Nothing was decided |
| `refused: …`, exit 1 | read the reason: a rule said no. Do not retry unchanged |
| `error: local file operation failed (…)`, exit 4 | read the cause (for example `PermissionError`), then `J status` before retrying |
| `error: MLFLOW_TRACKING_URI is not set`, exit 2 | you ran the registry command line on your machine; use `J` (or `check_release` in E5) |
| `View run … http://mlflow:5000/…` does not open | that is the Compose name; open <http://127.0.0.1:5000> |
| `J`: `No such service: project` or a YAML error | you are not in the project root, or `compose.yaml` was edited; `cd "$project"`, `docker compose config --quiet` |
| `/health` shows the old model after `deploy` | `reload` was forgotten: `J deploy && reload` (repeat-safe) |
| A second `…-promote-v2.json` | intended after a restore: every decision is a new file |
| `release-gate` queued, no log | the runner is off or attached elsewhere: start `run.cmd`; the job starts once `Listening for Jobs` appears |
| `uv` not recognized in a runner job | restart `run.cmd` from a new PowerShell where `uv --version` works |
| `curl` in PowerShell prints a web response object or a parameter error | Windows PowerShell 5.1 aliases: use `curl.exe` and `where.exe` |
| Linux: `Permission denied` deleting decision files, `serving/models/<v>` or `lab07/model` files | jobs ran as root before your `.env` line: keep the message and ask the teacher (not yet verified on Linux) |
| `==> Identity check` and `MLFLOW_RUN_ID: unbound variable` | the Lab 09 `cycle.sh` is still in place: install the replacements |
| A rehearsal value (hash, run id, AUC) differs from yours | expected: samples are the instructor's; record your own |

## Exit checklist and next step

Your project now holds a registry package with your `register_version`, `promote` and
`registry_lineage`, a `release-gate` job that asks your live registry, and notes that
walk one monitoring run back to its approval and release. MLflow holds model
`highrev-autogluon` with versions 1 and 2, both approved, `champion` on 2, and Lab 10
monitoring runs with `registry.*` params. The API serves version 2 from a pointer
written by `deploy`. Tick the [exit checklist](10_cicd/exit-checklist.md).

**The class exit is CP6. Do not merge the release pull request in class.** On `main`,
`image` publishes to GHCR and `deploy` can call Render (Lab 07), and `release-gate`
runs again on the push, so a merge needs your runner and MLflow up and your Render
deployment under control.

**After class: the controlled merge.** These rules are **provisional**: the instructor
has not confirmed them yet, and no merge to `main` has been rehearsed. Merge only under
these conditions, in this order:

1. **Render under explicit control first.** Either the GitHub environment `render`
   requires your approval (Settings → Environments → `render` → Required reviewers;
   check that your plan offers this for a private repository), or the secret is absent
   (`gh secret list` shows no `RENDER_DEPLOY_HOOK`; `deploy` then prints
   `No deploy hook configured: image published; create the Render service first.` and
   exits 0, while `image` still publishes). Record which.
2. **Runner online** (GitHub shows Idle) and **MLflow up** (`docker compose ps`
   healthy).
3. **Champion equals the released version:** `J status` shows `champion` on the
   `registry_version` in `lab07/release.json`, and `/health` serves it. If not,
   `J promote --version <released>` (approved versions only) and `J deploy && reload`.
4. **A fresh green `release-gate`:** re-run `release-gate` on the pull request; its
   latest attempt must be green. An older green attempt does not certify today's alias.
5. **Merge** with a merge commit (no squash, so the reviewed commits stay
   identifiable). The push to `main` runs `validate`, `release-gate` (again on your
   runner: keep it and MLflow up until it finishes), `image` (needs both) and `deploy`
   (held by the environment, or a no-op without the hook). Then update your local
   branch: `git switch main && git pull --ff-only`.
6. **Record** in your notes: the pull request link, the merge commit, the `main` run
   link, the image tag, and whether Render deployed.

**Lab 10 exit and Lab 11 start (provisional, awaiting the instructor's
confirmation):** CP6, plus the release pull request merged into `main` by the steps
above with a green `main` run; the incident pull request closed unmerged; registry v1
and v2 approved and `champion` on the released version; the API serving that version
from a `deploy` pointer; at least one Lab 10 monitoring run with `registry.*` params;
the MLflow volume intact; the runner registered. Lab 11 starts from `main` at that
merge, with the stack up and the champion served. If you have not merged by Lab 11,
run the merge steps at the start of Lab 11, before any Lab 11 change. Lab 11 builds on
the served prediction log (`serving/predictions/`) and this registry.

Keep `serving/`, the decision files and the `highrev_mlflow` volume. Stop the stack
with `docker compose down` (never `-v`) when you do not need it; stop the runner with
Ctrl+C. Review every workflow change before pushing it (`git diff --
.github/workflows`): only `release-gate` and `preflight` may say `runs-on:
self-hosted`. At the end of the course, remove the runner (Settings → Actions →
Runners → the runner → Remove, which shows a `config.cmd remove --token …` command),
then delete its folder.

## Homework L10-HW — Who may move the alias?

Individual research outside your project repository; not graded.

1. In your Compose stack, who can move `champion`? Try it on paper: which commands,
   with which access, and what stops them (the gate, `rollback`'s refusal of
   unapproved versions, review of `parameters_registry.yml`, `release-gate`)? The
   Compose MLflow has no authentication: what would you add before sharing it?
2. Your `release-gate` needs your laptop. List two other places the registry and the
   runner could live, and what each would cost in access, secrets and availability.
3. Which of today's checks would a unit test have caught?

The teacher may announce an optional bonus task in class; its activity points follow
the [rubric](../FINAL_PROJECT_RUBRIC.md).

Reading: the model registry pages of the
[MLflow documentation](https://mlflow.org/docs/latest/) (registered models, versions,
aliases), and in the [GitHub Actions documentation](https://docs.github.com/en/actions)
the pages on self-hosted runners (including their security notes) and on skipping
workflow runs.
