# Bonus: see your service and your model on one Grafana dashboard

This bonus is optional and not graded. Nothing is handed in. It adds no package, changes no
lock file, needs no new project variable and uses no repository of its own.

In Lab 11 you learned that a healthy service can serve a wrong model. Here you see it on a
screen. The dashboard has two rows:

- **Service health (top).** The API already answers `GET /metrics` with request counts,
  durations and the loaded model. **Prometheus** reads that page every 2 seconds. This row
  stays green while the model goes wrong.
- **Model quality (bottom).** The API never sees a label, so it cannot know whether its answers
  were right. The numbers exist only after the labels arrived and a monitoring cycle scored the
  window. The command `push_quality` sends them, one group per serving date, to the
  **Pushgateway**; Prometheus reads them from there. This row is empty until you push.

**Grafana** draws both rows. It asks only Prometheus.

```text
  api ------------------ GET /metrics (every 2 s) ----------+
                                                            v
  scores.csv --> push_quality --PUT--> Pushgateway --> Prometheus --> Grafana
                                       (read every 2 s)   :9090        :3000
```

You can run the stack in two places. Choose one route, or do both one after the other:

| Route | Where it runs | You need |
|---|---|---|
| A: Compose | three containers beside your `mlflow` and `api` | Lab 11 finished |
| B: Kubernetes | three Deployments in namespace `highrev`, beside your API pod | Lab 12 finished |

## Before you start

| Check | Route A | Route B |
|---|---|---|
| Lab state | Lab 11 up to CP3 at least: `data/08_reporting/monitoring/served/<scenario>/scores.csv` exists; `mlflow` and `api` healthy | Lab 12 up to CP2 at least (API pod `1/1`); the Lab 12 loop Job exists or you will run it below |
| API has `/metrics` | `curl -s http://127.0.0.1:8007/metrics \| head -3` prints `# HELP` lines | the same through the port-forward of Lab 12 (E2), port 8008 |
| Other stack | not running | the Compose `api` is stopped (Lab 12 rule); the Route A containers are removed |
| Images | first start downloads about 0.65 GB; later starts need no internet | the same images; the first rollout pulls them if you never did Route A |
| Memory | about 400 MiB for the three services (limits 512, 64 and 768 MiB) | the same, on top of what Lab 12 needs |
| Free ports | 127.0.0.1:9090, 3000 and 9091 | 127.0.0.1:3000 (and 9090 if you open Prometheus) |

Check the ports in Git Bash. No output means free:

```bash
netstat -ano | grep -E ':(9090|3000|9091) .*LISTENING'
```

## Install the files into your project

The pack uses the same paths as your project: `monitoring/prometheus.yml` here goes to
`monitoring/prometheus.yml` there. Work in your own exercise project, never in the course
checkout. Nine files are new; none replaces a file of an earlier lab.

| File | Purpose |
|---|---|
| `compose.monitoring.yaml` | Route A: the three services, added to your `compose.yaml` |
| `monitoring/prometheus.yml` | what Prometheus reads: the API and the Pushgateway |
| `monitoring/grafana/` | data source, dashboard provider and the dashboard itself |
| `src/highrev/monitoring/push_quality.py` | sends a served window's quality to the Pushgateway |
| `tests/unit/test_push_quality.py` | tests of the push and of the dashboard queries |
| `k8s/monitoring.yaml` | Route B: three Deployments and three Services |
| `k8s/push-quality-job.yaml` | Route B: the push as a Job |

Run this block in **every new terminal**, with your own three absolute paths. The helpers have
the names and meaning they have in Lab 11 (`P`, `send`, `mon`, `replay`, `wait_api`), plus two for
this pack:

```bash
course='/path/to/highrev-mlops-course'
project='/path/to/your-exercise-project'
run='/path/to/your-lab06-run'
export MSYS_NO_PATHCONV=1 COMPOSE_IGNORE_ORPHANS=1 run   # the second one only hides "Found orphan containers"
cd "$project"
pack="$course/bonus_tasks/monitoring_grafana_prometheus"
api=http://127.0.0.1:8007
kapi=http://127.0.0.1:8008               # Route B: the API pod, through the Lab 12 port-forward
row='{"pages_visited":3,"age_first_order":30,"gender":"F","campaign":true,"ip_address_country":"Poland","browser":"Chrome","os":"Windows"}'
wait_api() {
  for attempt in {1..30}; do curl -s -m 2 "$api/ready" > /dev/null && return 0; sleep 1; done
  echo "STOP: API did not answer; inspect docker compose ps -a and docker compose logs api"; return 1
}
send() { curl -s -w ' [HTTP %{http_code}]\n' -H 'Content-Type: application/json' "$@"; }
P() { docker compose run --rm -T --no-deps -v "$run:/run:ro" project "$@" < /dev/null; }
mon()    { P python -m highrev.monitoring "$@"; }
replay() { P python -m highrev.monitoring.replay "$@"; }
stack()      { docker compose -f compose.yaml -f compose.monitoring.yaml "$@"; }   # Route A
stack_stop() { stack rm -sfv prometheus grafana pushgateway; }                      # Route A
git branch --show-current
```

Make a branch for the bonus. Start from the branch with your newest finished lab: `lab12-k8s`,
or `lab11-served` if you stop at Lab 11, or `main` if you merged it. The new branch stays on your
machine: do not push it.

```bash
start=lab12-k8s                          # or: start=lab11-served, or: start=main
git status --short                       # must print nothing
git switch "$start" && git switch -c bonus-monitoring
```

If Git says that `bonus-monitoring` already exists, you did this step before: `git switch
bonus-monitoring`.

Copy the files. The block copies and commits nothing if one of the nine files already exists, if
you are not on `bonus-monitoring`, or if `git status` shows changes:

```bash
new=(compose.monitoring.yaml
  monitoring/prometheus.yml monitoring/grafana/datasource.yml monitoring/grafana/provider.yml
  monitoring/grafana/dashboard.json
  src/highrev/monitoring/push_quality.py tests/unit/test_push_quality.py
  k8s/monitoring.yaml k8s/push-quality-job.yaml)
clash=0
stop() { echo "STOP: $1"; clash=1; }
[ -d "$pack/monitoring" ] || stop "no pack in $pack; check course="
[ "$(git branch --show-current)" = bonus-monitoring ] || stop "not on branch bonus-monitoring"
[ -z "$(git status --short)" ] || stop "uncommitted changes; commit or stash them first"
for f in "${new[@]}"; do [ ! -e "$f" ] || stop "$f exists; inspect it before copying"; done
if [ "$clash" = 0 ]; then
  mkdir -p monitoring/grafana src/highrev/monitoring tests/unit k8s
  for f in "${new[@]}"; do cp "$pack/$f" "$f" || stop "$f was not copied"; done
fi
[ "$clash" = 0 ] && git add "${new[@]}" && git commit -m "Bonus: monitoring pack (Prometheus, Pushgateway, Grafana)"
```

Expected: `9 files changed`. If all nine "exist", you ran the block before: do not copy them again.

Run the tests of the pack. They need no container. One of them reads your Lab 11 `live_api.py`
(the dashboard may use only metrics that the API exports), another reads the ROC AUC floor in
`conf/base/parameters.yml` (the red limit of the dashboard):

```bash
uv run --locked pytest tests/unit/test_push_quality.py -q
```

Expected: `16 passed`. A `FileNotFoundError` for `live_api.py` or
`parameters.yml` means that a Lab 11 or Lab 08 file is missing in this branch.

## Route A: Compose, beside `mlflow` and `api`

Run the variable block first. `mlflow` and `api` must be healthy:

```bash
docker compose ps
```

### A1. Start only the three new services

Name them, so that nothing else is touched. The first start downloads the images.

```bash
stack up -d --wait prometheus grafana pushgateway
stack ps
```

`stack ps` lists five containers, all running. The three new ones have their ports on
127.0.0.1 only. Docker may print `Found orphan containers`: do not follow its advice
(`--remove-orphans`), because that removes the new services.

### A2. Open Grafana and check the targets

Open <http://127.0.0.1:3000>. There is no login: everyone on your computer may look, nobody can
change. You see `0` requests, two grey `no traffic` tiles, your model name in the tile "Model
served", and `no labels yet` in the bottom row.

Open <http://127.0.0.1:9090/targets>. The targets `api` and `pushgateway` must both be `UP`.

### A3. Fill the top row

The three middle tiles count the last 10 minutes of traffic. Wait until the dashboard shows 0
requests, then send traffic. Choose by what you did in Lab 11:

- **You have not yet done L11-E4.** Do its steps 1 and 2 now, with the dashboard open. The
  commands are those of the Lab 11 brief:

  ```bash
  mon simulate --comparison /run/comparison --incident concept --start-date 2026-10-11 --out data/05_serving/lab09
  replay --stream data/05_serving/lab09/concept; echo "exit $?"
  ```

- **You did L11-E4 already.** Its dates are logged and `replay` refuses them ("already logged"),
  which is right. Send 20 single requests instead. They are logged in
  `serving/predictions/2026-09-30.jsonl`, the file your hand-sent requests of L11-E1 already use;
  no stream reads it:

  ```bash
  for i in {1..20}; do send -H 'X-Serving-Date: 2026-09-30' -d "$row" "$api/predict" > /dev/null; done
  ```

Within a few seconds the top row shows 20 requests, 0% failed, a green p95 latency and your
model name. The tile counts HTTP requests, not rows: the replay sends its 5,000 rows as 20
batch requests, the `for` loop above sends 20 single ones. If you do both, you see 40.
The bottom row still says `no labels yet`. Ask yourself: is this model right today?
Nothing on the screen can tell you.

### A4. Fill the bottom row

The bottom row needs a scored window of served traffic. List what you have:

```bash
ls data/08_reporting/monitoring/served
```

If `concept` is missing (you did the replay of A3 just now), run the cycle of L11-E4 step 3 and
wait for `exit 0`:

```bash
bash scripts/cycle.sh --source served concept; echo "exit $?"
```

Then push the window. Use `none` instead of `concept` if that is the window you have. Use a
window of `served/`, never one of `lab09/`: the push needs the counts that only the served cycle
writes.

```bash
P python -m highrev.monitoring.push_quality --reports data/08_reporting/monitoring/served/concept
```

It prints one line per serving date, for example `2026-10-11: ROC AUC 0.803, drift share 0.00`,
and then `10 serving dates pushed to http://pushgateway:9091`. Pushing the same window again
replaces the same dates and never adds. A date without a ROC AUC (no labels yet) sends none, not 0.

### A5. What you should see

The numbers below are from the window `concept` of the author's run. Treat them as a guide: yours
differ with your model and your Lab 06 run.

| Where | You see |
|---|---|
| Top row | 20 requests, 0% failed, p95 latency green, your model name. Green stays green |
| ROC AUC, 2026-10-11 to 10-15 | green, about 0.70 to 0.80 |
| ROC AUC, 2026-10-16 to 10-20 | red, about 0.57 to 0.62; the floor is 0.65 (`roc_auc_floor` in your parameters) |
| Drift share | 0% on every day: drift did not see this incident either |
| Predictions with / without a label / without a request id | the counts of `scores.csv` for each date |

The service is healthy and the model is wrong from day 6, and only the bottom row shows it.

If you pushed two windows, the bottom row shows both: every date is its own group in the
Pushgateway.

### A6. Stop and remove

```bash
stack_stop
docker compose ps
```

This removes the three containers and their data. `mlflow` and `api` keep running. **Never use
`docker compose down` or `--remove-orphans` while the three services run**: `down` removes your
`api` and `mlflow` and leaves the three new containers running without their network;
`--remove-orphans` removes the three new services. When you end your Lab 11 work, run
`stack_stop` first, then `docker compose down` as the Lab 11 brief says, never with `-v`.

Nothing is kept in a volume. Every start is an empty dashboard.

## Route B: Kubernetes, in namespace `highrev`

The same images and the same configuration files run as three Deployments beside your API pod.
Grafana shows the dashboard without a login, so it is reachable **only** through a port-forward
to 127.0.0.1. Never give the Service `grafana` the type `LoadBalancer`: Docker Desktop would
bind it on all your network interfaces, and everyone on your network could see the dashboard.

Run the variable block (above) in this terminal. The context must be `docker-desktop`:

```bash
kubectl config current-context
kubectl -n highrev get pods              # the pod api is 1/1
```

If the Compose route still runs, stop it first with `stack_stop`; if the Compose `api` runs,
stop it as Lab 12 requires.

### B1. Two ConfigMaps, then the manifests

The configuration files stay as they are; Kubernetes gets them as ConfigMaps. Run these in your
project root, in this order:

```bash
kubectl -n highrev create configmap prometheus-config --from-file=monitoring/prometheus.yml
kubectl -n highrev create configmap grafana-config --from-file=monitoring/grafana
kubectl apply -f k8s/monitoring.yaml
```

Wait for each Deployment (one per call is safe):

```bash
for d in prometheus pushgateway grafana; do kubectl -n highrev rollout status deploy/$d --timeout=120s; done
kubectl -n highrev get pods
```

Expected: `successfully rolled out` three times, and four pods, all `1/1` (the API and the three
new ones). The first time can take longer when the images are not on your computer yet; run the
`for` line again.

### B2. Open Grafana through a port-forward

Open a **second terminal**, run the variable block there, and run only this line. It does not
return; leave it running:

```bash
kubectl -n highrev port-forward svc/grafana 3000:3000    # terminal 2
```

In your first terminal:

```bash
curl -s http://127.0.0.1:3000/api/health
```

It reports `database` as `ok`. Open <http://127.0.0.1:3000>: `0` requests, grey tiles and
`no labels yet`, as in Route A.

To see Prometheus too, open a **third terminal** with the variable block and run:

```bash
kubectl -n highrev port-forward svc/prometheus 9090:9090    # terminal 3
```

Open <http://127.0.0.1:9090/targets>. The targets `api` (`api:10000`) and `pushgateway`
(`pushgateway:9091`) are `UP`. The Services are found by their names, as in Lab 12.

### B3. Break the API and watch Prometheus notice

Do this before the loop Job: after a pod is replaced, its counters start again at 0, and the
"Requests" tile drops.

```bash
kubectl -n highrev delete pod -l app=api
kubectl -n highrev get pods -w         # wait for 1/1, then stop watching with Ctrl+C
```

In the Prometheus window open the query box and run `up{job="api"}`. The value goes to 0 for a
few seconds (the target is `DOWN` on the Targets page) and comes back to 1 without anyone
touching anything. Your Lab 12 port-forward to the API (port 8008) does not follow the new pod:
start it again if you use it.

### B4. Fill the top row: run the loop Job

Fix the tag of the run in a variable. You use it again for the push.

- **You never ran the Lab 12 loop Job** (L12-E3): the tag is `l12`.

  ```bash
  tag=l12
  kubectl apply -f k8s/job-loop.yaml
  kubectl -n highrev wait --for=condition=complete job/loop --timeout=300s
  kubectl -n highrev logs job/loop
  ```

- **You ran it already.** Its dates are logged and `replay` would refuse them. Rerun with a new
  tag and new dates, as in the Lab 12 section "Rerun with a new tag". Choose a tag and a block of
  ten dates that you never used; your file stays as it is:

  ```bash
  tag=l12c; start=2027-01-01
  kubectl -n highrev delete job loop --ignore-not-found
  sed -e "s/value: l12}/value: $tag}/" -e "s/\"2026-11-01\"/\"$start\"/" k8s/job-loop.yaml | kubectl apply -f -
  kubectl -n highrev wait --for=condition=complete job/loop --timeout=300s
  ```

The Job also records one more MLflow run in the experiment `lab09-monitoring` and leaves logs and
reports for its tag on your disk. `bash scripts/l12_reset.sh --data <tag> --dates <dates>` frees
them again, as the Lab 12 brief describes.

The top row now shows 20 requests, 0% failed, a green p95 latency and your champion's name.

### B5. Fill the bottom row: run the push Job

The push Job runs `push_quality` in a pod over your project claim. It reads the reports of the
loop run, which `scripts/loop.sh` writes to

```text
data/08_reporting/monitoring/served/<LOOP_TAG>-<scenario>
```

For the Lab 12 Job that is `…/served/l12-concept`: `l12` is the tag, `concept` is the scenario.
The commands below use the variable `tag` of B4. In a new terminal it is empty (the folder would
be `served/-concept`): set it again first, for example `tag=l12`.
This is the one part of `k8s/push-quality-job.yaml` you may need to change: the folder in the
line `args: ["--reports", "data/08_reporting/monitoring/served/l12-concept"]`. Two ways:

- **Leave the file as it is** and let `sed` swap the tag while it applies (the same way Lab 12
  handles a new tag). With `tag=l12` nothing changes:

  ```bash
  ls data/08_reporting/monitoring/served          # your tag-concept folder is there
  kubectl -n highrev delete job push-quality --ignore-not-found
  sed -e "s|served/l12-concept|served/$tag-concept|" k8s/push-quality-job.yaml | kubectl apply -f -
  kubectl -n highrev wait --for=condition=complete job/push-quality --timeout=90s
  kubectl -n highrev logs job/push-quality
  ```

- **Edit the file**: replace `l12` in that line by your tag, save, commit, and run the same
  commands with `kubectl apply -f k8s/push-quality-job.yaml` instead of the `sed` line.

The log ends with `10 serving dates pushed to http://pushgateway:9091`. The gateway needs no
option: the name `pushgateway` is the Service you applied.

A finished Job stays in the cluster, and `apply` of an existing Job changes nothing
(`job.batch/push-quality unchanged`): that is why the commands delete it first. Pushing again
replaces the same dates.

The bottom row now shows the ten dates of your run. With the Lab 12 loop (the scenario `concept`,
dates from 2026-11-01) the first five dates are green and the last five red, as in A5.

### B6. Clean up

Remove only what this pack added. Do not delete the namespace and do not touch your Lab 12
objects (`api`, `loop`, `train`, the claims, `highrev-env`):

```bash
kubectl -n highrev delete job push-quality --ignore-not-found
kubectl -n highrev delete deploy prometheus pushgateway grafana
kubectl -n highrev delete svc prometheus pushgateway grafana
kubectl -n highrev delete configmap prometheus-config grafana-config
kubectl -n highrev get pods,svc,cm
```

The three pods may show `Terminating` for a few seconds.

Prometheus and the Pushgateway keep nothing on disk; with their pods the data is gone. The
`l12_reset.sh` script of Lab 12 deletes the whole namespace, so it removes the pack as well.

**Stop the port-forwards.** In the terminal where one runs, press Ctrl+C. If you lost that
terminal, the process still holds the port. In Git Bash, `$!` is not the Windows process id,
so find it by the port (here 3000; repeat for 9090):

```bash
netstat -ano | grep -E ':3000 .*LISTENING'      # the last column is the PID
tasklist /FI "PID eq 12345"                     # your PID; the name must be kubectl.exe
taskkill /PID 12345 /F
```

Check the name before you kill: Docker itself may listen on a port too. The `MSYS_NO_PATHCONV=1`
of the variable block keeps `/FI` and `/PID` as typed.

## Things to try

1. **Read the raw metrics.** This is what Prometheus reads from the API:

   ```bash
   curl -s "$api/metrics" | less           # Route B: "$kapi/metrics", with the Lab 12 port-forward on 8008
   curl -s "$api/metrics" | grep -E '^(http_requests_total|http_request_duration_seconds_count|model_info)'
   ```

   The first command shows the whole page (press `q` to leave); the second shows only the lines of
   `http_requests_total`, `http_request_duration_seconds` and `model_info`. They are the only three
   names the top row uses. `model_info` is the last line of the page.

2. **Run a query yourself.** Open Prometheus (<http://127.0.0.1:9090>, in Route B through the
   port-forward of B2) and type one query at a time:

   ```text
   sum(http_requests_total{endpoint=~"/predict.*"})
   highrev_quality_roc_auc
   up
   ```

   The first is the raw counter behind "Requests (10 min)"; the dashboard subtracts the oldest value of
   the last 10 minutes from it. The second has one series per serving date. The queries of every panel
   are the `expr` fields in `monitoring/grafana/dashboard.json`.

3. **Change how often Prometheus reads.** In `monitoring/prometheus.yml` change
   `scrape_interval: 2s` to `15s`, then make Prometheus read the file again and send some traffic.
   Compare how fast the top row reacts. Route A: `stack rm -sfv prometheus`, then
   `stack up -d --wait prometheus`. Route B: delete and create the ConfigMap `prometheus-config`
   again (B1), then `kubectl -n highrev delete pod -l app=prometheus`. Prometheus starts empty
   after this, and its port-forward ends with the old pod: start it again (B2). Change the value back when you are done.

4. **Stop the API.** Route A: `docker compose stop api`, look at the Targets page and at `up`,
   then `docker compose up -d api && wait_api`. The request counters start again from 0.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Top row says `no API data` | Prometheus cannot read the API | Route A: `docker compose ps`; Route B: `kubectl -n highrev get pods`. Then open the Targets page: a `DOWN` target shows its error |
| Top tiles say `no traffic`, grey | They count only the last 10 minutes | Send traffic again (A3 or B4) |
| "Requests" is lower than before | The API restarted (or its pod was replaced): its counters start at 0 | Not an error; send traffic again |
| Target `api` is `DOWN` in Route A | The `api` container is not healthy, or it is an old image without `/metrics` | `curl -s "$api/metrics" \| head -3`. No `# HELP`: rebuild and restart as in the Lab 11 brief (`docker compose build api`, `docker compose up -d api && wait_api`) |
| Replay says `already logged` | Those dates were replayed before; this is the guard of Lab 11 | Route A: send the 20 single requests (A3). Route B: a new tag and new dates (B4) |
| Bottom row stays `no labels yet` | Nothing was pushed, or the Pushgateway restarted (it keeps its data only in memory) | Push again (A4 or B5); it replaces the same dates, it never adds |
| `error: No …/scores.csv: run cycle.sh --source served <incident> first` | The folder named in `--reports` does not exist | `ls data/08_reporting/monitoring/served`; use a folder that is listed |
| `error: … has no column logged` | The window is a Lab 10 one (`lab09/…`), scored without the log | Push a window of `served/` |
| `error: no answer from http://pushgateway:9091` | The Pushgateway is not running | Route A: `stack ps`; the push command must be run with `P`, which joins the Compose network. Route B: `kubectl -n highrev get pods`, then `logs job/push-quality` |
| `kubectl wait … job/push-quality` runs until its timeout | The Job failed | `kubectl -n highrev logs job/push-quality`; the last line says why. Fix, delete the Job, apply again |
| `job.batch/push-quality unchanged` and nothing runs | The finished Job is still there | `kubectl -n highrev delete job push-quality`, then apply |
| `configmaps "…" already exists` | You ran B1 twice | `kubectl -n highrev delete configmap prometheus-config grafana-config`, create both again, then delete the two pods (`-l app=prometheus`, `-l app=grafana`) so they read the new files. Their port-forwards end with the old pods: start them again (B2) |
| A new pod stays `ContainerCreating`; its events name a ConfigMap | The ConfigMap is missing in namespace `highrev` | Create both ConfigMaps (B1); the pod retries by itself |
| `ImagePullBackOff` | The images could not be downloaded | Check your internet connection, then delete the pod; it is created again |
| `rollout status` refuses several names | Some kubectl versions take one resource per call | Use the `for` line of B1 |
| Docker says that port 3000, 9090 or 9091 is in use | Another program or the other route holds it | `netstat -ano \| grep -E ':(9090\|3000\|9091) .*LISTENING'`; stop that program or the other route |
| `Unable to listen on port 3000` from `port-forward` | Something holds the port, often an old port-forward | Find it with `netstat` (B6) and stop it |
| Grafana does not answer in Route B | The port-forward ended (its pod was replaced) | Start the port-forward line of B2 again |
| `Found orphan containers` | Compose sees containers of the pack that its other file defines | Harmless. Do not use `--remove-orphans` |
| The dashboard test fails with `FileNotFoundError` | `live_api.py` or `parameters.yml` is not in this branch | Check that you started from your Lab 11 (or Lab 12) branch |

## Versions

Looked up 2026-12-10. The digests are in `compose.monitoring.yaml` and `k8s/monitoring.yaml`;
both pin the same images by tag and digest.

| Image | Released | Source |
|---|---|---|
| `prom/prometheus:v3.16.0` | 2026-11-05 | github.com/prometheus/prometheus/releases |
| `grafana/grafana:13.4.0` | 2026-12-08 | github.com/grafana/grafana/releases |
| `prom/pushgateway:v1.11.5` | 2026-10-21 | CHANGELOG.md and tag in github.com/prometheus/pushgateway; Docker Hub (`latest`). Its GitHub release page still ended at v1.11.4 |
