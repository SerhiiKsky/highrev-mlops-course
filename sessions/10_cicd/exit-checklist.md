# Session 10 exit checklist

An ungraded self-check for the end of L10-E6. For each item, find the row of your
`notes/session-10.md` (started from the [observation checklist](observation-checklist.md))
that shows it; leave an item unticked when nothing shows it. The
[final project rubric](../../FINAL_PROJECT_RUBRIC.md) governs project grading.

Control plane and data plane (E1)

- [ ] I predicted, then observed, which of the seven probes need MLflow.
- [ ] I can explain why serving survives an MLflow outage and what the outage still costs.

Registry (E2–E3)

- [ ] `register_version` (TODO 1) passes its tests; versions 1 and 2 exist with lineage tags and no alias at registration.
- [ ] I can say which commit `git_commit` names and when each lock SHA-256 was taken.
- [ ] `promote` (TODO 2) passes its tests; `champion` moved only on approval; each decision is a file in `data/08_reporting/registry/decisions/` and a tag on the version.
- [ ] I can tell a promotion rejection (registry gate) from a release rejection (CI).

Deploy and roll back (E4)

- [ ] The pointer was written by `deploy` from the alias; `/health` shows the same `registry_version`.
- [ ] I rolled back with a recorded reason, then restored `champion` to version 2.
- [ ] With MLflow stopped, `deploy` stopped with `unreachable:` and exit 3, and `/predict` still answered.

CI asks the registry (E5)

- [ ] `check-release` on my machine said `releasable` before I pushed the release branch.
- [ ] `release-gate` runs on my self-hosted runner and `image` needs both `validate` and `release-gate` (TODO 3).
- [ ] The release PR has green `validate` and `release-gate`; the incident PR has a red `release-gate` with a `refused:` line and is closed, not merged.
- [ ] I can explain why the gate asks the live registry instead of reading `lab07/release.json`, and what a queued job means.

The full trip (E6)

- [ ] `registry_lineage` (TODO 4) passes its tests, is pushed, and the release PR's latest `validate` and `release-gate` are green on that commit.
- [ ] `cycle.sh none` ended with a `Trip:` line and `OK: served … = scored …`.
- [ ] I walked the trip table from one monitoring run without asking anyone.

Handoff

- [ ] `J status` shows `champion` on version 2 and `/health` serves it with `registry_version` `"2"`.
- [ ] `notes/session-10.md` is committed and pushed on `release/champion`; the release PR is open and not merged.
- [ ] `serving/`, the decision files and the MLflow volume are kept; nothing was removed with `docker compose down -v`.
