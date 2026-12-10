# Lab 11 homework (bonus) — The missing column

"Since 2026-10-26 one upstream team sends customers without the column `browser`. Nobody told us.
The monitoring run is green."

Find out what happens to these customers, and what your monitoring says about them. You write **no
code**. You hand in one Markdown report with commands, real output lines and short answers.

This is individual and optional. It can give activity points, announced by the teacher; see the
[rubric](../../FINAL_PROJECT_RUBRIC.md). Tested on Windows only (Git Bash, Docker Desktop).

## Start

You need your exercise project at CP3 of the [Lab 11 brief](../11-monitoring-served-traffic.md): both
TODOs done and committed. CP4 is not needed. Open Git Bash, run the brief's
[variable block](../11-monitoring-served-traffic.md#the-variable-block), then:

```bash
git switch lab11-served && git status --short            # no changed files
docker compose up -d mlflow api && wait_api
curl -s "$api/health"; echo                              # your champion, as in Lab 11
grep -c 'raise NotImplementedError' src/highrev/monitoring/served.py                           # 0
ls -d data/05_serving/{lab09,served}/schema serving/predictions/2026-10-{21..30}.jsonl 2>/dev/null | wc -l   # 0
```

If the last number is not 0, read "If something goes wrong" first. The homework uses its own dates,
2026-10-21 to 2026-10-30, so your Lab 11 logs and reports do not change. Delete nothing, and never
run `docker compose down -v`.

Copy the report template (end of this page) into a new file `notes/session-11-homework.md`. Fill it in
while you work.

## Step 1 — Send the traffic

```bash
mon simulate --comparison /run/comparison --incident schema --start-date 2026-10-21 --out data/05_serving/lab09
head -1 data/05_serving/lab09/schema/2026-10-25/serving.csv
head -1 data/05_serving/lab09/schema/2026-10-26/serving.csv
replay --stream data/05_serving/lab09/schema; echo "exit $?"
wc -l serving/predictions/2026-10-2[1-9].jsonl
curl -s "$api/metrics" | grep 'requests_total.*predict/batch'
```

**Expected:** the replay logs five dates, then it stops with `HTTP 422` and `exit 1`. This is the
incident, not a mistake of yours. Do not repair the data. The last command shows how many batches the
API answered with each HTTP code since it started.

Now run the `replay` line once more. It is refused, and nothing is sent.

## Step 2 — Run the monitoring

The labels arrive for **all ten** dates. First run the served cycle, then look at what it used:

```bash
bash scripts/cycle.sh --source served schema; echo "exit $?"
cat data/05_serving/served/schema/collect.json
served join --labels data/05_serving/lab09/schema
mon decide --reports data/08_reporting/monitoring/served/schema | grep -E '"(action|reason)"'
```

Open <http://127.0.0.1:5000>, experiment `lab09-monitoring` (**Model training** view), newest run. Read the metrics
`days_scored` and `days_skipped`.

Then check the simulated **files** directly, as in Lab 08, without the API:

```bash
mon validate --comparison /run/comparison --stream data/05_serving/lab09/schema; echo "exit $?"
```

**Expected:** the cycle ends with `exit 0`. Compare its dates with the dates of the last command.

## Step 3 — Explain and hand in

Answer the questions in the template. Two to five sentences each are enough. Use your own output as
evidence. Then commit **only the report** and push the branch:

```bash
git status --short                       # only notes/session-11-homework.md
git add notes/session-11-homework.md
git commit -m "Lab 11 homework: the missing column"
git push -u origin lab11-served
git rev-parse HEAD
```

Send the teacher the commit SHA (last line). Do not open a pull request for it, and do not push to
`main` or merge into it: the course workflows start on a pull request and on a push to `main`, not on a
push of this branch. Logs, data and monitoring results stay on your machine; Git ignores them.

## If something goes wrong

| You see | Do this |
|---|---|
| `data/05_serving/lab09/schema already exists` | `ls data/05_serving/lab09/schema`. Dates from 2026-10-21: step 1 is simulated, continue with `replay`. Other dates: `mv data/05_serving/lab09/schema data/05_serving/lab09-schema-old`, then simulate again |
| `already logged in serving/predictions/: …` | The replay ran before. With five files of 500 lines, go to step 2 |
| The replay stopped **before** 2026-10-26 | Solve the problem in the message. Then `mkdir serving/predictions-homework && mv serving/predictions/2026-10-2[1-5].jsonl serving/predictions-homework/` and replay again. If the folder exists, use a new name |
| The cycle says `not collected again` | Normal when you repeat it. It scores the same rows and adds one more MLflow run |
| Another message | The troubleshooting table of the brief |

## Report template

````markdown
# Lab 11 homework: the missing column

Model and registry version (`/health`):

## Evidence (command and the real output lines that matter)

1. Replay: the last good date, the error, the exit code:
2. Second replay: the message:
3. Cycle: the `Collect` lines, the score table, the last line, the exit code:
4. `collect.json`:
5. `days_scored`, `days_skipped`, and `action` from `decide`:
6. `validate` on the files: one good date and one bad date:

## Answers

1. Why do days 1 to 5 pass, and why does day 6 stop? What happened to days 7 to 10?
2. Where does the break show up now, and where did it show up in Lab 08? Who sees it first?
3. Which dates have labels but no traffic? What does the monitoring show about them, and what does it
   not show? Is "exit 0" the right summary of these ten days?
4. A batch is all or nothing. Is this the right rule for the caller? One argument for, one against, and
   your decision:
5. One alert I would add: the signal, the condition, and who gets it:
````
