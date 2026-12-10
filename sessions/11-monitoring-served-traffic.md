# Lab 11 — Monitoring served traffic

## Incident and goal

"The service is healthy and serves the approved model, but no one can tell whether its predictions
are still right."

Your system has every piece of the answer, but the pieces are not connected. In
[Lab 08](08-drift-and-monitoring.md) you scored batches with **delayed labels**. Since
[Lab 09](09-operating-containers.md) the API writes every prediction to a **log**,
`serving/predictions/<date>.jsonl`, but nothing reads it. Since
[Lab 10](10-cicd-and-model-registry.md) you know which **registry version** serves and who
approved it. Today you connect the log to the labels.

The question behind every exercise: **how is the deployed model performing on the traffic it
really served?**

By the end you can:

1. send traffic through the API and find each prediction in the log;
2. join logged predictions to later labels, and count what cannot be joined (TODO 1);
3. refuse a metric that mixes two models (TODO 2);
4. run the monitoring cycle on served traffic and compare it with Lab 10;
5. explain how a healthy service can give bad predictions, and which signal shows it.

This lab is individual and ungraded. You write two Python functions, both in
`src/highrev/monitoring/served.py`. Keep your notes in `notes/session-11.md`, started from the
[observation checklist](11_served/observation-checklist.md). The
[final project rubric](../FINAL_PROJECT_RUBRIC.md) governs project grading; the
[exit checklist](11_served/exit-checklist.md) is not graded.

## Before class

Do this whole section before class: the image rebuild may download packages.

### Previous state

You need your own exercise project at the end of Lab 10
([L10-E6](10-cicd-and-model-registry.md#l10-e6--the-full-trip-todo-4-and-acceptance)): `mlflow`
and `api` healthy, `champion` on registry version 2 and served by the API, TODO 4 in
`src/highrev/monitoring/track.py` done and committed, and the stream `data/05_serving/lab09/none`
with its `scores.csv`.

You do **not** need a merged Lab 10 pull request. Lab 11 uses no CI and no runner. If the pull
request is open, leave it open and merge it after class, as the Lab 10 brief says.

**Other model names.** This brief writes `lab07-v1` and `lab07-v2` for your two models. If
`ls serving/models` shows other names, read your own names in every expected result. No command
below contains a model name. Do not change the names inside the supplied tests.

### The variable block

Update your course checkout (`git pull` in it) and look at the [asset list](11_served/README.md).
Commands are Bash (Git Bash on Windows), in your project root. Run this block in **every new
terminal**, with your own three absolute paths:

```bash
course='/path/to/highrev-mlops-course'
project='/path/to/your-exercise-project'
run='/path/to/your-lab06-run'
export MSYS_NO_PATHCONV=1 run            # Git Bash: pass /run and /serving to Docker unchanged
cd "$project"
pack="$course/sessions/11_served"        # the Lab 11 files
api=http://127.0.0.1:8007
row='{"pages_visited":3,"age_first_order":30,"gender":"F","campaign":true,"ip_address_country":"Poland","browser":"Chrome","os":"Windows"}'
reload() { curl -s -w ' [HTTP %{http_code}]\n' -X POST -H 'X-Admin-Token: local-admin-token' "$api/admin/reload"; }
wait_api() {
  for attempt in {1..30}; do curl -s -m 2 "$api/ready" > /dev/null && return 0; sleep 1; done
  echo "STOP: API did not answer; inspect docker compose ps -a and docker compose logs api"; return 1
}
send() { curl -s -w ' [HTTP %{http_code}]\n' -H 'Content-Type: application/json' "$@"; }
one() { printf '{"request_id":"%s","customer":%s}' "$1" "$row"; }
P() { docker compose run --rm -T --no-deps -v "$run:/run:ro" project "$@" < /dev/null; }
J()      { P python -m highrev.registry "$@"; }            # Lab 10: registry commands
mon()    { P python -m highrev.monitoring "$@"; }          # Lab 08: simulate, validate, decide
replay() { P python -m highrev.monitoring.replay "$@"; }   # Lab 11: send a stream to the API
served() { P python -m highrev.monitoring.served "$@"; }   # Lab 11: read the API's log
git branch --show-current
```

`send` makes one JSON request and prints the HTTP code. `one ID` writes one batch row: the
customer in `$row` with that request id. The last five run commands in a project container.

### Readiness check

```bash
git status --short                                     # must print nothing
docker compose up -d mlflow api && wait_api
docker compose ps                                      # repeat until both are (healthy)
curl -s "$api/health"; echo                            # lab07-v2, "registry_version":"2"
J status                                               # champion on version 2
ls data/05_serving/lab09/none | wc -l                  # 10
test -f data/08_reporting/monitoring/lab09/none/scores.csv && echo "scores ok"
test -d "$run/comparison" && echo "run ok"
ls serving/predictions/2026-10-* 2>/dev/null | wc -l   # 0
test ! -e data/05_serving/lab09/concept && echo "concept free"
```

`scores ok`, `run ok` and `concept free` must all print. If something is different:

| Problem | Do this |
|---|---|
| `/health` shows another model or `"registry_version":null` | `J status`; if `champion` is on 2: `J deploy && reload` |
| No `lab09/none` stream or no `scores.csv` | `bash scripts/cycle.sh none` |
| Files `serving/predictions/2026-10-*` exist | `mkdir -p serving/predictions-old && mv serving/predictions/2026-10-* serving/predictions-old/` |
| `concept free` is missing | `mv data/05_serving/lab09/concept data/05_serving/lab09-concept-old` |

### Your Lab 11 branch

Start from the branch that holds your finished TODO 4: `release/champion`, or an up-to-date `main`
if your Lab 10 pull request is already merged.

```bash
start=release/champion                   # or: start=main
git switch "$start" && if grep -q 'raise NotImplementedError' src/highrev/monitoring/track.py; then
  echo "STOP: TODO 4 is not done on $start"
else
  git switch -c lab11-served
fi
```

After the `STOP`, find the branch with your TODO 4 (`git branch --all`) and change `start`. The
new branch stays on your machine: do not push it in class. If Git says that
`lab11-served` already exists, you did this step before: `git switch lab11-served`.

### Copy the Lab 11 files

Four files replace versions that earlier labs supplied. You had no TODO in them, and Git keeps the
old versions. Five files are new. The block copies and commits nothing if a replaced file has
uncommitted changes or if a new file already exists. If you changed one of the four files yourself
in an earlier lab, ask the teacher first.

```bash
replaced=(lab07/lab07/live_api.py lab07/lab07/contracts.py scripts/cycle.sh
  src/highrev/monitoring/__main__.py)
new=(src/highrev/monitoring/replay.py src/highrev/monitoring/served.py
  tests/unit/test_replay.py tests/unit/test_served.py lab07/tests/test_live_api_batch.py)
clash=0
stop() { echo "STOP: $1"; clash=1; }
[ -d "$pack/src" ] || stop "no Lab 11 files in $pack; check course="
[ "$(git branch --show-current)" = lab11-served ] || stop "not on branch lab11-served"
for f in "${replaced[@]}"; do git diff --quiet HEAD -- "$f" || stop "$f has uncommitted changes; inspect them"; done
for f in "${new[@]}"; do [ ! -e "$f" ] || stop "$f exists; inspect it before copying"; done
if [ "$clash" = 0 ]; then
  for f in "${replaced[@]}" "${new[@]}"; do cp "$pack/$f" "$f" || stop "$f was not copied"; done
fi
[ "$clash" = 0 ] && git add "${replaced[@]}" "${new[@]}" && git commit -m "Lab 11: supplied files"
```

Expected: `9 files changed`. After a `STOP`, solve the problem before you continue. If all five
new files "exist", you already ran this block. Do not copy them by hand: you would lose your
TODOs.

### Rebuild and restart the API

The API code is inside its image, so the new `live_api.py` needs a rebuild. The monitoring code is
read from your disk and needs none. Only `api` restarts:

```bash
docker compose build api
docker compose up -d api && wait_api
curl -s -w ' [HTTP %{http_code}]\n' "$api/ready"
send -H 'X-Serving-Date: 2026-09-30' -d "{\"rows\":[$(one ready-1)]}" "$api/predict/batch"
cat serving/predictions/2026-09-30.jsonl
uv run --locked pytest tests/unit/test_replay.py tests/unit/test_served.py -q --tb=line
(cd lab07 && uv run --locked python -m pytest tests/test_live_api_batch.py -q)
```

Expected: `/ready` answers `"ready":true` with `lab07-v2` and [HTTP 200]. The batch answers 200
with one prediction, and the log file has one line. `/health` shows `"source_revision":"local"`:
that is normal for an image you build by hand. The project tests show **24 failed, 58 passed**.
Every failure names `TODO 1` or `TODO 2`: these are your tasks. The `lab07` tests all pass.

## Concepts

**Two separate paths.** This is your system at the end of Lab 10:

```text
customer -> API -> answer
             \---> serving/predictions/<date>.jsonl      (nobody reads it)

simulate -> serving.csv -> second copy of the model --+
         -> reality.csv (labels) ---------------------+-> scores.csv -> MLflow
```

The lower path says how the model does on a file. It does not say what the API answered. Today the
same simulated customers go **through the API**, and monitoring reads the log.

**Request id and join key.** A prediction and its label arrive at different times, in different
files. The **request id** connects them. The caller sends it, the API logs it, and the label file
has the same value as `row_id`. The **serving date** is the day a request belongs to. The caller
gives it in the header `X-Serving-Date`, and each serving date has its own log file. In our data
the same `row_id` can appear again on another day. So the join key is the pair **(serving date,
request id)**.

**Delayed labels.** When the API answers, nobody knows yet if the customer will bring high
revenue. The label comes later (`reality.csv`). The API never sees it. For one serving date, each
logged row and each label belongs to one of these groups:

| Count | Meaning | Used in the metric? |
|---|---|---|
| `matched` | a logged prediction and its label | yes |
| `unlabelled` | a prediction with an id, but no label (yet) | no |
| `null_request_id` | a prediction logged without an id: it can never be joined | no |
| `unmatched` | a label without a logged prediction | no |

A missing label is not a 0. "We do not know" and "not high revenue" are different facts.

**One model per serving date.** A ROC AUC describes one model. If two models answered on the same
date, one number for that date describes neither of them. The date is refused.

**Service health and model quality.** *Service health*: does the API answer, fast, without errors,
with the right version? You can see this at once. *Model quality*: were the answers right? You can
see this only after the labels arrive.

## Resuming after a break

Run the variable block, then look before you change anything:

```bash
git switch lab11-served
git log --oneline -5; git status --short
docker compose ps                        # not running: docker compose up -d mlflow api && wait_api
ls serving/predictions data/05_serving/lab09 data/05_serving/served
grep -n 'raise NotImplementedError' src/highrev/monitoring/served.py
```

| You see | Continue with |
|---|---|
| no `2026-10-*` files in `serving/predictions` | L11-E1 step 2 |
| files `2026-10-01` to `2026-10-10`; `grep` prints TODO 1 | L11-E2 |
| `grep` prints only TODO 2 | L11-E2 step 4 if `2026-10-10.jsonl` has 500 lines, else L11-E3 |
| `grep` prints nothing; no `served/none` | L11-E3 step 3 |
| `served/none` exists | L11-E3 step 4, then L11-E4 |

An `ls` error for `data/05_serving/served` is normal before L11-E3. Never run
`docker compose down -v`: it deletes your MLflow runs and your registry.

## Opening — What can a dashboard show?

**Purpose:** see the difference between a healthy service and a good model.
**Start:** "Before class" is done. The teacher shows the dashboard; you run nothing for it.

1. Start your notes:
   ```bash
   test ! -e notes/session-11.md && cp "$pack/observation-checklist.md" notes/session-11.md \
     && echo "notes started" || echo "STOP: notes/session-11.md exists; inspect it before copying"
   ```

2. Watch the dashboard while traffic runs. Which panels have values? Which are empty? Write one
   line: what can it **not** show at this moment, and what is missing to show it?

## L11-E1 — Send traffic through the API

**Purpose:** make the API's own answers the input of monitoring.
**Start:** `/ready` answers 200; no `serving/predictions/2026-10-*` files. **Supplied:**
`POST /predict/batch` and the client `replay.py`. **Your work:** run, inspect, explain. No code.

`/predict/batch` takes up to 256 customers, each with its own `request_id`. A batch is all or
nothing: one invalid row refuses the whole batch. The replay client sends each day's `serving.csv`
with that day as `X-Serving-Date` and `row_id` as `request_id`. It does not send the labels.

1. Send a batch by hand. Then send a batch that uses one id twice:
   ```bash
   send -H 'X-Serving-Date: 2026-09-30' -d "{\"rows\":[$(one hand-1),$(one hand-2)]}" "$api/predict/batch"
   wc -l serving/predictions/2026-09-30.jsonl
   send -H 'X-Serving-Date: 2026-09-30' -d "{\"rows\":[$(one hand-3),$(one hand-3)]}" "$api/predict/batch"
   wc -l serving/predictions/2026-09-30.jsonl
   ```

2. Replay the ten days of the stream `none`. Wait until the command ends:
   ```bash
   replay --stream data/05_serving/lab09/none; echo "exit $?"
   ```

3. Inspect the log:
   ```bash
   wc -l serving/predictions/2026-10-*.jsonl
   head -1 serving/predictions/2026-10-01.jsonl
   grep -c '"request_id": null' serving/predictions/2026-10-*.jsonl
   head -2 data/05_serving/lab09/none/2026-10-01/reality.csv
   ```

4. Run the replay command from step 2 a second time. Read the message.

**Expected result:** the first batch answers 200 with two predictions, in the order you sent them.
The second answers 422 with `request_id must be unique within a batch`, and the number of lines
does not change. The replay prints one line per date, for example
`2026-10-01: 500 sent, 500 logged, model lab07-v2`, then `exit 0`. You have ten new files with 500
lines each and no null id. The first log line and the first label have the same id. The second
replay is **refused**, exit 1:
`error: already logged in serving/predictions/: … Nothing was sent.` This is intended: the API
only adds lines, so a second replay would count every customer twice.

**Questions:** Which fields does a log line have? Which fact about the customer is not in it, and
in which file is it? What would go wrong if the API had logged the first row of the refused batch?
Why send batches and not 5,000 single requests?

**Failure and recovery:** if the replay stops in the middle, its message names the files to move.
Move them, do not delete them, then replay again. For the stream `none`:
`mkdir -p serving/predictions-partial && mv serving/predictions/2026-10-*.jsonl serving/predictions-partial/`.
Use this only in E1: in E4 it would also move your good files.

**Checkpoint CP1:** ten files `2026-10-01.jsonl` to `2026-10-10.jsonl`, 500 lines each. Resume:
variable block; repeat step 3. Do not replay again if the files are complete.

## L11-E2 — Join predictions to their labels (TODO 1)

**Purpose:** a quality metric needs a prediction **and** its label for the same request. What
cannot be joined is counted and reported, never guessed.
**Start:** CP1. **Supplied:** the functions that read the files, the command `served join`, the
tests. **Your work:** `join_labels(log, reality)` in `src/highrev/monitoring/served.py`.

1. Read the docstring of `join_labels`: it is the contract. Then run its tests:
   ```bash
   uv run --locked pytest tests/unit/test_served.py -q -k join
   ```

   All 12 fail with `TODO 1: join_labels`. In a narrow terminal the last lines do not show the
   reason: look at the lines that start with `E`, higher up.

2. **TODO 1.** Implement the function. The input is **one** serving date: `log` holds what the API
   answered, `reality` holds the labels. Return the matched rows and the five counts. The
   [API cards](11_served/api-cards.md) show the pandas calls on other data. Before you write code,
   answer on paper: Which rows of `log` can never have a label? What must happen if one id appears
   twice, and which rows are *not* duplicates? Which two sums in the docstring can check your
   counts?

3. Run the tests again, and check the style:
   ```bash
   uv run --locked pytest tests/unit/test_served.py -q -k join
   uv run --locked ruff check src tests && uv run --locked ruff format --check src tests
   ```

4. Now make real traffic that cannot be joined: one request without an id, and one with an id that
   has no label. The block sends them only once:
   ```bash
   day=serving/predictions/2026-10-10.jsonl
   if [ "$(wc -l < "$day")" -eq 500 ]; then
     send -H 'X-Serving-Date: 2026-10-10' -d "$row" "$api/predict"
     send -H 'X-Serving-Date: 2026-10-10' -H 'X-Request-ID: manual-1' -d "$row" "$api/predict"
   else
     echo "STOP: $day does not have 500 lines; nothing was sent"
   fi
   ```

5. Run your function on the real log (the command writes no file), then commit:
   ```bash
   served join --labels data/05_serving/lab09/none
   git add src/highrev/monitoring/served.py notes/session-11.md
   git commit -m "Lab 11 E2: join logged predictions to labels"
   ```

**Expected result:** the 12 join tests pass and Ruff is clean. Both hand requests answer 200. Nine
dates show 500 logged and 500 matched. The last date shows your two requests:

```text
2026-10-10: logged 502, matched 500, null_request_id 1, unlabelled 1, unmatched 0
```

**Questions:** Suppose you count an unlabelled row as 0. What happens to the positive rate? What
can happen to the ROC AUC? What could be the reason if `unmatched` were 40 on one date? Who can
fix a null id: the API, the caller or you?

**Failure and recovery:** `error: TODO 1: join_labels`: the function is not written, or the file
is not saved. `STOP: … does not have 500 lines`: with 502 lines you already sent the two requests,
so go to step 5; with fewer than 500, the replay is incomplete (E1).

**Checkpoint CP2:** the join tests pass; 2026-10-10 shows 502, 500, 1, 1, 0; TODO 1 is committed.
Resume: variable block; repeat `served join` (it changes nothing).

## L11-E3 — One model per date, and the served cycle (TODO 2)

**Purpose:** a metric belongs to exactly one model. Then run the known monitoring cycle on what
the API really answered.
**Start:** CP2, and the replay has ended. **Supplied:** `served collect`, `served score`, and
`scripts/cycle.sh --source served`. **Your work:** `window_model(log)` in `served.py`.

1. **TODO 2.** Read the docstring and the [API cards](11_served/api-cards.md), then implement the
   function. It returns the one `model_version` of a serving date, or raises `ValueError`. Which
   facts in the message help a person who must find out what happened?

2. Run the tests of TODO 2, then all of them, and commit:
   ```bash
   uv run --locked pytest tests/unit/test_served.py -q -k window
   uv run --locked pytest tests/unit/test_replay.py tests/unit/test_served.py -q
   uv run --locked ruff check src tests && uv run --locked ruff format --check src tests
   git add src/highrev/monitoring/served.py
   git commit -m "Lab 11 E3: one model per serving date"
   ```

3. Run the cycle on served traffic:
   ```bash
   bash scripts/cycle.sh --source served none; echo "exit $?"
   ```

   `collect` copies the log into a fixed stream, `data/05_serving/served/none`. Then `validate`
   (Lab 08) runs on it, `served score` calls your two functions, and Track writes one MLflow run.
   No second model is loaded: the probabilities come from the log.

4. Compare with the Lab 10 way, where a second copy of the model scored the file:
   ```bash
   uv run --locked python - <<'PY'
   import pandas as pd
   reports = "data/08_reporting/monitoring"
   old = pd.read_csv(f"{reports}/lab09/none/scores.csv", index_col="date")
   new = pd.read_csv(f"{reports}/served/none/scores.csv", index_col="date")
   print(pd.DataFrame({"rescored": old["roc_auc"], "served": new["roc_auc"],
                       "difference": new["roc_auc"] - old["roc_auc"],
                       "n": new["n"], "logged": new["logged"]}))
   print("models:", set(old["model_version"]), set(new["model_version"]))
   PY
   ```

5. Open <http://127.0.0.1:5000>, experiment `lab09-monitoring`. If you see "Traces" and no runs,
   click **Model training** at the top left. Open the newest run and your Lab 10 run, and compare
   their tags. The runs have the same name. Which tag tells them apart?
6. The teacher may show a date on which two models answered. Write down where the cycle stops and
   whether MLflow has a run for it.
7. Commit your notes: `git add notes/session-11.md && git commit -m "Lab 11 E3: notes"`.

**Expected result:** 4 window tests pass, then all 82 tests. The cycle prints the stages Collect,
Validate, Identity check, Score from the log, Identity check, Track, then `exit 0`. Near the end
you see these two lines, with your own run id:

```text
Trip: registry version 2 (approved) -> served lab07-v2 -> scored lab07-v2 -> run <run id>
OK: served lab07-v2 = scored lab07-v2
```

In the comparison, `difference` is 0 or extremely small (below 0.000000001) on all ten dates. On
2026-10-10, `logged` is 502 and `n` is 500. The `window` tag ends with `lab09/none` for the Lab 10
run and with `served/none` for the new run.

**Questions:** The two ways give the same numbers. Why is the served way still the better answer
to today's question? Think of a case in which they would differ. Why is a date with 499 rows from
one model and 1 row from another refused, and not scored on the 499?

**Failure and recovery:** `STOP at Score`: read the `error:` line above it, fix the cause and run
the cycle again. If `difference` is not small and `models:` shows two names, your Lab 10 scores
come from the other model: run `bash scripts/cycle.sh none`, then step 4 again. You can repeat the
served cycle. It prints `not collected again`, scores again and adds one more MLflow run. Traffic
that you send after the first collect is **not** included.

**Checkpoint CP3:** both TODOs are committed; the cycle ended with exit 0; MLflow has a run with
the window `served/none`. Resume: variable block; step 4. **If the class runs short, CP3 is a
valid end of this lab.** The teacher then shows L11-E4, and you can do it yourself after class:
start from CP3 and use the same commands.

## L11-E4 — A model that became wrong

**Purpose:** find out which signal notices that the model is wrong when the service is healthy.
**Start:** CP3; no `data/05_serving/lab09/concept` folder. **Supplied:** `simulate --start-date`.
**Your work:** run, compare, explain. No code.

In the incident `concept` (Lab 08), the customers look the same, but from day 6 their features no
longer predict revenue as before. Each scenario needs its **own dates**, because the log has one
file per date. So this stream starts on 2026-10-11.

1. Simulate **first**, with the new start date. Check that its dates are not in the log:
   ```bash
   mon simulate --comparison /run/comparison --incident concept --start-date 2026-10-11 --out data/05_serving/lab09
   ls serving/predictions/
   ```

2. Send the traffic and wait until it ends. Is the service healthy?

   ```bash
   replay --stream data/05_serving/lab09/concept; echo "exit $?"
   curl -s "$api/health"; echo
   ```

3. The labels arrive. Run the cycle:
   ```bash
   bash scripts/cycle.sh --source served concept; echo "exit $?"
   ```

4. Ask for the retraining signal on the last good day, on the first bad day, and on the last day.
   `--until` ignores all later dates. In each answer read `tests`, `drifted_latest`, `action` and
   `reason`, and fill the table in your notes:
   ```bash
   mon decide --reports data/08_reporting/monitoring/served/concept --until 2026-10-15
   mon decide --reports data/08_reporting/monitoring/served/concept --until 2026-10-16
   mon decide --reports data/08_reporting/monitoring/served/concept
   ```

5. Commit: `git add notes/session-11.md && git commit -m "Lab 11 E4: concept incident"`.

**Expected result:** ten dates, 2026-10-11 to 2026-10-20, 500 rows each. The log files of E1 do
not change. `/health` is as before. `validate` prints `schema ok; drifted: none` on every date,
sometimes with new countries. The cycle ends with exit 0: it reports the bad quality, it does not
fail. These are the instructor's values, as a **sample**:

| Decision for | ROC AUC | Tests that fire | `action` |
|---|---|---|---|
| 2026-10-15 | 0.712 | none | `none` |
| 2026-10-16 | 0.604 | hard, parametric, iqr | `retrain` |
| 2026-10-20 (no `--until`) | 0.579 | hard | `retrain` |

**Questions:** On the last day the ROC AUC is still low, but fewer tests fire than on the first
bad day. Why? (Compare `limit` and `history` in the two answers.) Service health, drift, ROC AUC:
which of them noticed the incident, and when could it notice at the earliest? Which signal should
start a retraining without a human? What can go wrong then?

**Failure and recovery:** `data/05_serving/lab09/concept already exists`: look at its dates with
`ls`. If they start on 2026-10-11, step 1 is done. If they start on 2026-10-01, the stream was
made by `cycle.sh concept` without `--source served`. Move it and simulate again:
`mv data/05_serving/lab09/concept data/05_serving/lab09-concept-old`.

**Checkpoint CP4 (end of the lab):** log files for 2026-10-01 to 2026-10-20; an MLflow run with
the window `served/concept`; `retrain_signal.json` with `"action": "retrain"`. Resume: variable
block; `ls serving/predictions data/05_serving/served`; continue with the first step whose result
is missing. `decide` is always safe to repeat.

## Expected results and troubleshooting

| Check | You should see | It does not prove |
|---|---|---|
| Before class | `/ready` 200; one batch row in `2026-09-30.jsonl` | that the model is good |
| E1 replay | 10 files, 500 lines each, no null id | that the predictions are right |
| E2 join | 502 logged, 500 matched, 1 null, 1 unlabelled on 2026-10-10 | that customers without a label are like the others |
| E3 cycle | exit 0; same ROC AUC as the Lab 10 scores | that both ways agree on every future day |
| E4 signal | no drift, lower ROC AUC, `retrain` | that a retrained model would be better |

| Message or symptom | First action |
|---|---|
| `error: already logged in serving/predictions/: …` | Intended. Check with `wc -l`. Replay again only after a replay that stopped halfway (E1) |
| `error: the API is not ready, nothing was sent: …` | `docker compose ps`; `docker compose up -d api && wait_api` |
| `{"detail":"Not Found"} [HTTP 404]` for `/predict/batch` | The old image runs: `docker compose build api`, then `docker compose up -d api` |
| `No module named 'lab07'` | In `lab07/` use `uv run --locked python -m pytest …`, not plain `pytest` |
| `No module named highrev.monitoring.served` | The files are not copied, or you are on another branch: `git branch --show-current` |
| Your message about duplicated ids on 2026-10-10 | `manual-1` was sent twice: run the block below this table |
| `No labels stream data/05_serving/lab09/concept. …` | Do E4 steps 1 and 2 before the cycle |
| `No date of … is logged in …: replay it first.` | Replay the stream, then run the cycle again |
| Fewer than 500 rows on a date, or dates missing in `served/none` | The cycle started before the replay ended. Wait for the replay, then `mv data/05_serving/served/none data/05_serving/served-none-incomplete` and run the cycle |
| `STOP before Track: the batches were scored with …` | The model in the log is not the model the API serves now: `J status`, `J deploy && reload`, run the cycle again |
| `STOP at Track: …` | MLflow is down, or registry and pointer disagree: `docker compose up -d mlflow`, or `J deploy && reload`; run again |
| Your numbers differ from the samples | Normal if your model or your Lab 06 run is different. Write down your own values |

```bash
# manual-1 was sent twice: keep a copy, then keep the first 502 lines
cp serving/predictions/2026-10-10.jsonl serving/2026-10-10-copy.jsonl
head -n 502 serving/2026-10-10-copy.jsonl > serving/predictions/2026-10-10.jsonl
```

> **Not yet verified on Linux.** The instructor tested this lab on Windows only. On Linux
> the API writes the log files as another user, so moving or changing them can fail with
> `Permission denied`. Keep the message and ask the teacher.

## Exit self-check and next step

Tick the [exit checklist](11_served/exit-checklist.md). At the end `git status --short` prints
nothing, `ls data/05_serving/served` shows `concept` and `none` (only `none` if you stopped at
CP3), and `/health` shows your champion.

**Keep:** the branch `lab11-served`, `serving/` with all logs, `data/05_serving/`,
`data/08_reporting/` and the MLflow volume. Logs, streams and reports are not in Git. Stop the
stack with `docker compose down`, never with `-v`. If your Lab 10 pull request is open, merge it
first, as the Lab 10 brief describes. `lab11-served` contains that work and can follow later.

**Lab 12** builds on this state. Today you started every step by hand: traffic, collect, validate,
score, track, decide. Lab 12 makes these steps run without you. That is possible because each step
is a command with an exit code, each scenario has its own dates, and a repeated replay or collect
is refused and not counted twice.

## Homework (bonus)

[The missing column](11_served/homework.md): one upstream team drops `browser`, and the monitoring run
is still green. You need CP3. You write a short report and no code. It is optional; the teacher
announces the activity points. It uses its own dates, 2026-10-21 to 2026-10-30, and adds its own
`schema` folders next to your Lab 11 data.
