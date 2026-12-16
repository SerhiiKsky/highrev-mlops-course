# Session 12 exit checklist

An ungraded self-check for the end of the lab. For each item, find the line in your
`notes/session-12.md` (started from the [observation checklist](observation-checklist.md))
that shows it; the items that say "I can explain" need no line, you say it aloud in the check. Leave an item open when nothing shows it. The
[final project rubric](../../FINAL_PROJECT_RUBRIC.md) governs project grading, including the
orchestration criterion; this checklist only helps you find your evidence.

Cluster and API (E1, E2), CP1 and CP2

- [ ] `kubectl config current-context` shows `docker-desktop` and the node is Ready.
- [ ] The namespace `highrev`, the ConfigMap, three bound claims and the Service `mlflow` exist.
- [ ] The API pod answers `/health` with my champion and `registry_version` `"2"` through a port-forward.
- [ ] I deleted the API pod and saw a new one become ready without any command of mine.
- [ ] I can explain why readiness uses `/ready` and why the Deployment has one replica.

The Job (E3), CP3

- [ ] The tests of TODO 1 pass and `k8s/job-loop.yaml` is committed.
- [ ] The Job ran the six stages, ended `Complete`, and added one MLflow run.
- [ ] `retrain_signal.json` for `l12-concept` says `retrain`, and I can say why the Job still ended with exit 0.
- [ ] I applied the Job again and it was refused at `replay`, with no new MLflow run.
- [ ] I can explain what `restartPolicy` and the retry limit do in this loop, and what would happen with a retry.

Training and promotion (E4), CP4

- [ ] I wrote a prediction before each run, and `notes/session-12.md` says whether it was right.
- [ ] Run D (`lab12-D-1`) ended `Complete` with an `OUTCOME rejected` line, and the champion, `serving/current.json` and `/health` were as before.
- [ ] Run C (`lab12-C-1`) ended `Complete` with an `OUTCOME approved` line, and `/health` and `serving/current.json` name the same new model.
- [ ] My evidence table has, for each run, the registry version, its `gate` value and the decision file.
- [ ] I can explain why a rejection is a finished run and not an error, and what a `Failed` Job would tell me.
- [ ] I can explain how the running pod took the new model without a restart, and what the script restores (and what a person must still do) if the reload is refused.
- [ ] `k8s/job-train.yaml` (last run) and the notes are committed.

Handoff

- [ ] `bash scripts/l12_reset.sh` ran, and `docker compose up -d api` brought back the Compose `api`; `/health` on 8007 shows the model my pointer names.
- [ ] `notes/session-12.md` is committed on `lab12-k8s`, and `git status --short` prints nothing.
- [ ] I kept `serving/` (with the folders of my candidates), `data/05_serving/`, `data/08_reporting/` and the MLflow volume.
- [ ] I can name the two things Lab 12 still does not automate (nothing acts on `retrain_signal.json`; nothing turns served predictions and labels into new training data), and I have read the orchestration criterion in the rubric. Which evidence my team shows may stay open until your team decides with the teacher.
