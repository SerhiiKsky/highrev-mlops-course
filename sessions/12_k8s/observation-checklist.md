# Session 12 observation checklist

Copy this file to `notes/session-12.md` in your exercise project (Opening in the brief).
Write the dozen observations below, each with the command that showed it: they are the ones you
cannot reconstruct after `l12_reset.sh`. The questions of the brief are answered aloud in the
checks together. These notes are for you. They are not graded and they are not project evidence.

## Start and Opening

- Last line of `bash scripts/l12_entry_check.sh "$run"` (and any `WARN`), and the Kubernetes version in `kubectl get nodes`:
- One thing in Lab 11 that still depends on a person, and the three rows of the component table that Kubernetes does not run:

## Observations

| Where | Check | Observed |
|---|---|---|
| E1 | Last line of `k8s_volumes.sh --apply`, and the status of the three claims | |
| E2 | `/health` through the port-forward: `model_version`, `registry_version`, `ready` | |
| E2 | Name of the API pod before and after you deleted it; what `curl` showed in between | |
| E3 | Tests of TODO 1: before and after | |
| E3 | Seconds of each of the six stages (the banners), and `kubectl get job loop`: status and duration | |
| E3 | MLflow: run name, tag `window`, metrics `days_scored`, `days_skipped` | |
| E3 | `retrain_signal.json`: `latest_date`, `latest_roc_auc`, `action` | |
| E3 | Second run: the stage that stopped, the message, the status of the Job, a new MLflow run? | |
| E4 | Prediction before each run (written first): approved or rejected, and the gate reason you expect | |
| E4 | Tests of `test_k8s_train_job.py` (supplied, no TODO): passed count | |

## E4 evidence table

One column per run. Copy each value from the command named in the first column, after the run (the champion before comes from the Job log; the pointer, `/health` and the registry from the commands of the brief). Your numbers may differ from the instructor's: write what you saw.

| Evidence | Run D (`lab12-D-1`) | Run C (`lab12-C-1`) |
|---|---|---|
| `kubectl get job train`: status and duration | | |
| Last line of `kubectl logs job/train -c promote` (`OUTCOME ...`) | | |
| Champion before and after (the `OUTCOME` line) | | |
| Gate reasons, or the line `approved: ...` | | |
| Candidate ROC AUC against the champion's (decision file in `data/08_reporting/registry/decisions/`) | | |
| `serving/current.json`: first 16 characters of `sha256sum`, before and after | | |
| `/health` (`model_version`, `registry_version`, `loaded_at`), before and after | | |
| `registry status`: new registry version, its `gate` value, which version holds the alias | | |
| My prediction was right / wrong, and the reason I misjudged it, if I did | | |

## End

- Checkpoint I reached (CP3 or CP4), and the two things still not automated after this lab (the retrain signal; new training data from served traffic):
- My answer to the question of the lab: how do serving, monitoring and promotion run without a person typing the commands, and how do they fail loudly?
