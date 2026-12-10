# Lab 11 student assets

Start with the [student brief](../11-monitoring-served-traffic.md). Work in your own
exercise project at the end of Lab 10, on the branch `lab11-served`. Never work in the
course checkout. One block in the brief ("Copy the Lab 11 files") copies all nine code files
before class. It copies nothing if one of the new files already exists or if a file to
replace has uncommitted changes.

Paths in this folder are the paths in your project: `src/highrev/monitoring/served.py` here
goes to `src/highrev/monitoring/served.py` there.

## What you implement

| TODO | Function in `src/highrev/monitoring/served.py` | Exercise | Your work |
|---|---|---|---|
| TODO 1 | `join_labels` | L11-E2 | join one date's logged predictions to its labels; count what has no partner |
| TODO 2 | `window_model` | L11-E3 | return the one model of a serving date, or refuse the date |

The docstrings are the contracts. The [API cards](api-cards.md) show the pandas calls.
Everything else is supplied.

## Asset map

| Course asset | In your project | Purpose | Your work |
|---|---|---|---|
| [lab07/lab07/live_api.py](lab07/lab07/live_api.py) | replaces the Lab 09 file | adds `POST /predict/batch`, a date check before the prediction, `registry_version` in the log, and `GET /metrics` (service health only) | rebuild `api`; run |
| [lab07/lab07/contracts.py](lab07/lab07/contracts.py) | replaces the Lab 07 file | adds the batch limit, 256 rows | read |
| [scripts/cycle.sh](scripts/cycle.sh) | replaces the Lab 10 file | adds `--source served`; without it the script works as in Lab 10 | run (E3, E4) |
| [src/highrev/monitoring/\_\_main\_\_.py](src/highrev/monitoring/__main__.py) | replaces the Lab 08 file | adds `simulate --start-date` | run (E4) |
| [src/highrev/monitoring/replay.py](src/highrev/monitoring/replay.py) | new | sends a simulated stream through the API | run (E1, E4) |
| [src/highrev/monitoring/served.py](src/highrev/monitoring/served.py) | new | commands `join`, `collect` and `score` for the API's log | **implement** TODO 1 and TODO 2 |
| [tests/unit/test_served.py](tests/unit/test_served.py) | new | tests of both TODOs and the commands | run |
| [tests/unit/test_replay.py](tests/unit/test_replay.py) | new | tests of the replay client and `--start-date` | run |
| [lab07/tests/test_live_api_batch.py](lab07/tests/test_live_api_batch.py) | new | tests of the API, without a real model | run in `lab07/` |
| [api-cards.md](api-cards.md) | read only | pandas calls for both TODOs | read |
| [observation-checklist.md](observation-checklist.md) | `notes/session-11.md` | your observations | fill in |
| [exit-checklist.md](exit-checklist.md) | read only | ungraded self-check | tick |
| [homework.md](homework.md) | template to `notes/session-11-homework.md` | optional bonus homework after CP3 | run, explain, hand in a report |

## Test results to expect

| Test file | Before your work | After TODO 1 | After both TODOs |
|---|---|---|---|
| `tests/unit/test_served.py` | 24 failed, 28 passed | 12 failed, 40 passed | 52 passed |
| `tests/unit/test_replay.py` | 30 passed | 30 passed | 30 passed |
| `lab07/tests/test_live_api_batch.py` | 44 passed | 44 passed | 44 passed |

Every failure before your work names `TODO 1: join_labels` or `TODO 2: window_model`. Warnings
from installed packages are normal.

Run the first two files in the project root with `uv run --locked pytest …`. Run the third
one in `lab07/` with `uv run --locked python -m pytest tests/test_live_api_batch.py -q`.

## Where Lab 11 state lives

| State | Location | In Git? |
|---|---|---|
| What the API answered, one file per serving date | `serving/predictions/<date>.jsonl` | no |
| Simulated traffic (`serving.csv`) and labels (`reality.csv`) | `data/05_serving/lab09/<incident>/<date>/` | no |
| Served stream: a fixed copy of the log, with labels | `data/05_serving/served/<incident>/<date>/` | no |
| Schema and drift results, `scores.csv`, `retrain_signal.json` | `data/08_reporting/monitoring/served/<incident>/` | no |
| Monitoring runs | experiment `lab09-monitoring` in MLflow; the tag `window` names the reports folder | no |
| Your two functions and your notes | `src/highrev/monitoring/served.py`, `notes/session-11.md` | yes |

One line of the log (a sample; the id is shortened):

```json
{"ts": "2026-12-09T23:50:19+00:00", "request_id": "customers:d49d…:6459", "model_version": "lab07-v2", "registry_version": "2", "pages_visited": 8.166666666666666, "age_first_order": 62.1945205479452, "gender": "M", "campaign": true, "ip_address_country": "China", "browser": "Chrome", "os": "Windows", "probability_high_revenue": 0.47999998927116394}
```
