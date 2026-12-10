# Session 11 observation checklist

Copy this file to `notes/session-11.md` in your exercise project (Opening in the brief).
Write what you observed, with the command that showed it. These notes are for you. They are
not graded and they are not project evidence.

## Starting point

- Branch I started from, and its last commit:
- Commit "Lab 11: supplied files":
- `/health` before class (`model_version`, `registry_version`):
- My two model names (`ls serving/models`):

## Opening

- What the dashboard cannot show at this moment, and what is missing to show it:

## L11-E1 Send traffic through the API

| Check | Observed |
|---|---|
| Batch with two ids: HTTP code, lines in `2026-09-30.jsonl` | |
| Batch with one id twice: HTTP code, reason, lines after it | |
| Replay of `none`: dates, rows per date, model, exit code | |
| Null ids in the ten files | |
| Second replay: message, exit code | |

- Fields of one log line:
- What the log line does not have, and where it is:
- Why a half-logged batch would be a problem:

## L11-E2 Join predictions to their labels

| Serving date | logged | matched | null_request_id | unlabelled | unmatched |
|---|---|---|---|---|---|
| 2026-10-01 | | | | | |
| 2026-10-10 | | | | | |

- Check both sums from the docstring for 2026-10-10:
- If an unlabelled row counted as 0: positive rate, ROC AUC:
- A possible reason for 40 `unmatched` labels on one date:

## L11-E3 One model per date, and the served cycle

| | Lab 10 way (`lab09/none`) | Served (`served/none`) |
|---|---|---|
| Where the probabilities come from | | |
| ROC AUC on 2026-10-01 | | |
| ROC AUC on 2026-10-10 | | |
| `window` tag in MLflow | | |

- Largest difference in ROC AUC over the ten dates:
- A case in which the two ways would differ:
- Teacher's date with two models (if shown): where the cycle stopped, and is there an MLflow run?

## L11-E4 A model that became wrong

- Was the service healthy during the replay? Which command showed it?

| Decision for | ROC AUC | Tests that fired | Limit of each test (hard, parametric, iqr) | Drifted columns | `action` |
|---|---|---|---|---|---|
| 2026-10-15 | | | | | |
| 2026-10-16 | | | | | |
| 2026-10-20 | | | | | |

- Why fewer tests fire on the last day than on the first bad day:
- Which signal noticed the incident, and when at the earliest:
- Which signal should start a retraining without a human, and one risk of that:

## End

- Checkpoint I reached (CP3 or CP4):
- My answer to the question of the lab: how is the deployed model performing on the traffic
  it really served?
- One thing this monitoring still cannot see:
