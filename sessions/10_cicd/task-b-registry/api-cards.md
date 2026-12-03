# MLflow API cards for TODO 1 and TODO 2

MLflow 3.16.1, project environment. The cards name the calls and their arguments;
composing them into the two functions is your work. `client` is an
`mlflow.tracking.MlflowClient`; `mlflow` is the module.

## Runs (TODO 1)

| Call | What it does |
|---|---|
| `mlflow.set_experiment(name)` | Make `name` the active experiment (creates it on the server if absent) |
| `with mlflow.start_run(run_name=...) as run:` | Open a run; it ends when the block ends. `run.info.run_id`, `run.info.artifact_uri` |
| `mlflow.set_tags(dict)` | Tags on the active run (strings) |
| `mlflow.log_metrics(dict)` | Numeric metrics on the active run |
| `mlflow.log_artifacts(local_dir, artifact_path)` | Upload every file below `local_dir` into the run's folder `artifact_path` |

`run.info.artifact_uri` is the run's artifact root. With the Compose server
(`--serve-artifacts`) it looks like `mlflow-artifacts:/<experiment>/<run>/artifacts`;
in the tests it is a `file:` URI. Either way, the folder you logged is
`<artifact_uri>/<artifact_path>`.

## Registry (TODO 1 and TODO 2)

| Call | What it does |
|---|---|
| `client.create_model_version(name, source, run_id, tags=dict)` | New immutable version of registered model `name`; `source` is the artifact folder; returns a `ModelVersion` (`.version`, `.run_id`, `.source`, `.tags`) |
| `client.set_registered_model_alias(name, alias, version)` | Move the alias to that version (creates it the first time) |
| `client.set_model_version_tag(name, version, key, value)` | A tag on a version (`value` is a string) |
| `json.dumps(list)` | A list as a string, for `gate.reasons` |

Supplied helpers you call: `refuse_duplicate`, `ensure_registered_model`, `champion`,
`write_decision`. Supplied helpers you do not need to call: `card`, `lineage`,
`read_model`.

## Not needed

`mlflow.register_model`, `mlflow.pyfunc`, `models:/` URIs, stages
(`transition_model_version_stage` is the retired mechanism; aliases replace it).
An AutoGluon predictor is a folder, not an MLflow flavor, so you register the folder.
