# Session 10 observation checklist

Copy this file to `notes/session-10.md` in your exercise project (B0 in the brief).
Record what you observed, with the command that showed it. These notes are for you:
they are not graded and they are not project evidence. The
[exit checklist](exit-checklist.md) points back to them.

## Starting point

- Lab 09 exit commit (`git log --oneline -1` before the Lab 10 replacements):
- Replacements commit and preflight commit:
- Your two Lab 09 model folders (`ls serving/models`):
- Pointer at the start (`cat serving/current.json`):
- Runner name and the preflight run link:
- B0, one line: "Today, who decided which model serves?"

## L10-E1 Is MLflow on the serving path?

Write your prediction for each probe **before** you stop MLflow: works, fails, or
"works until …".

| # | Probe | Your prediction | Observed (command output, HTTP code, exit code) | Control or data plane? |
|---|---|---|---|---|
| 1 | `docker compose ps` state of `api` | | | |
| 2 | `/ready` and `/predict` | | | |
| 3 | `reload` with the pointer unchanged | | | |
| 4 | Restart the API (`docker compose restart api`), then `/ready` | | | |
| 5 | A new line in `serving/predictions/<today>.jsonl` | | | |
| 6 | `bash scripts/cycle.sh none`: last `==>` stage and exit code | | | |
| 7 | MLflow UI at <http://127.0.0.1:5000> | | | |

- After `docker compose start mlflow`: are the Lab 09 runs still there? Which run did
  the repeated cycle add, and is it the outage window's missing run?
- What an MLflow outage costs this system, and what it does not cost:

## L10-E2 Register v1 and v2

| Registry version | `model_version` tag | Run id (first 8 characters) | Source (`mlflow-artifacts:/…`) | `git_commit` tag (which commit is it?) |
|---|---|---|---|---|
| | | | | |
| | | | | |

- `J status` after both registrations (gate column, alias column):
- What a registry version proves that the folder name in `serving/models/` does not:
- Why `register` does not move the alias:

## L10-E3 Gate and promote

| Command | `status` | `reasons` | `champion_before` → `champion_after` | `decision_file` | Exit |
|---|---|---|---|---|---|
| `J promote --version 1` | | | | | |
| `J promote --version 2` | | | | | |

- Your gate-limit sentence: which limit in `conf/base/parameters_registry.yml` would
  reject a candidate, and why you would not change it in class:
- The teacher's rejected candidate: its version, `status`, reasons, exit code; did the
  alias move? Where is the rejection recorded?

| | Promotion rejection (registry gate) | Release rejection (`release-gate`, E5) |
|---|---|---|
| Question it answers | | |
| Where it runs | | |
| What it compares | | |
| What happens when it says no | | |
| What it catches | | |

## L10-E4 Deploy, roll back, restore, deploy with MLflow down

| Step | Command | Pointer (`model_version`, `registry_version`) | `/health` (`model_version`, `registry_version`) | Decision file written |
|---|---|---|---|---|
| Deploy the champion | `J deploy`, `reload` | | | |
| Roll back | `J rollback …`, `J deploy && reload` | | | |
| Restore | `J promote --version 2 && J deploy && reload` | | | |
| MLflow stopped | `J deploy` (exit code), `/predict` (HTTP code), `J status` | | | |

- Your rollback reason:
- What the alias rollback left behind that `point lab07-v1` in Lab 09 did not:
- With MLflow stopped: can you deploy? can you serve? why?

## L10-E5 CI asks the registry

| Item | Value |
|---|---|
| Local `check-release` before `export` (first line, exit code) | |
| `export` output (`model`, `registry_version`, `model_version`) | |
| Local `check-release` after `export` (`status`, exit code) | |
| Release pull request link | |
| `validate` result on the release PR | |
| `release-gate` result on the release PR | |
| Incident pull request link (closed, not merged) | |
| `validate` result on the incident PR | |
| `release-gate` result and its `refused:` line on the incident PR | |

Teacher demonstration on the teacher's repository (observe and write down):

| Step | What the teacher changed | `release-gate` result | The line that explains it |
|---|---|---|---|
| T1 | rolled the alias back, no new commit | | |
| T2 | restored the alias | | |
| T3 | stopped MLflow | | |
| T4 | stopped the runner, then started it | | |

- Why is `validate` green on the hand-copied model?
- Live-registry gate versus artifact-only gate: what does each check, and what does the
  live gate cost?

## L10-E6 The full trip

- `Trip:` line:
- Release PR checks on the TODO 4 commit (`validate`, `release-gate`):

Start from the new run in experiment `lab09-monitoring` and use only MLflow, GitHub and
the files in Git:

| Stop | Where you found it | Value |
| --- | --- | --- |
| Monitoring run | experiment `lab09-monitoring` | run id |
| Served and scored model | params `served_model_version`, `scored_model_version` | |
| Registry version and gate result | params `registry.registry_version`, `registry.gate_status` | |
| Champion when the window was tracked | param `registry.champion_version` (equal to the served version?) | |
| Approval | the version's tag `promote.decision_file` (MLflow, model `highrev-autogluon`) → that file in `data/08_reporting/registry/decisions/`; the `gate.reasons` tag | file name, status |
| Release | params `release.registry_version`, `release.decision_file` and the `release.json` artifact; the `release-gate` run itself only in GitHub Actions | run link |
| Registration run | `registry.registry_run_id` → run `candidate-<model_version>` in `lab10-registry` (logged at registration, not at training) | |
| Data and partitions | `registry.protocol_id`; `data_hash` (from `scores.csv`) and `served_data_hash` (from the pointer) | equal? |
| Two commits | `registry.git_commit` (the Lab 06 run the model was trained on) vs `git_commit` (the code that scored this window) | |
| Environments | `registry.training_lock_sha256`; `registry.project_lock_sha256_registered` vs `registry.project_lock_sha256_now`; the AutoGluon lock is the version tag `autogluon_lock_sha256` | unchanged? |

- Which stop could you not reach in Lab 09, and why?
- If the alias moved after `release-gate` passed, which param of the monitoring run
  shows it, which decision files and tags explain it, and which re-run would close the
  gap?

## Acceptance

- Decision (approve or reject this system as the base for Lab 11), the rows above that
  support it, and one risk that remains:
