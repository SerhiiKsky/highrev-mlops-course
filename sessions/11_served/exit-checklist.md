# Session 11 exit checklist

An ungraded self-check for the end of the lab. For each item, find the line in your
`notes/session-11.md` (started from the [observation checklist](observation-checklist.md))
that shows it. Leave an item open when nothing shows it. The
[final project rubric](../../FINAL_PROJECT_RUBRIC.md) governs project grading.

Traffic through the API (E1)

- [ ] The log has the dates 2026-10-01 to 2026-10-10, with the request ids of the stream.
- [ ] I can say what a log line contains and which fact is missing in it.
- [ ] I can explain why a second replay of the same dates is refused.

Join (E2)

- [ ] `join_labels` (TODO 1) passes its tests and is committed.
- [ ] On 2026-10-10 I found my two own requests in the counts.
- [ ] I can explain why the join key is the serving date and the request id together.
- [ ] I can explain why a missing label is not a 0.

Served cycle (E3), CP3

- [ ] `window_model` (TODO 2) passes its tests and is committed.
- [ ] `cycle.sh --source served none` ended with exit 0, and MLflow has its run.
- [ ] I compared the served ROC AUC with the Lab 10 scores on all ten dates.
- [ ] I can explain why a date with two models is refused.

Concept incident (E4), CP4: done by me, or shown by the teacher

- [ ] I can say what service health, drift and ROC AUC showed during the incident.
- [ ] I compared the three decisions and can explain which tests fired on each day.

Handoff

- [ ] `notes/session-11.md` is committed on `lab11-served`, and `git status --short` prints nothing.
- [ ] `/health` shows the champion with `registry_version` `"2"`.
- [ ] I kept `serving/`, `data/05_serving/`, `data/08_reporting/` and the MLflow volume.
