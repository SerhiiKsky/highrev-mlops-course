# Lab 12 homework (bonus) — Map the training steps

"The final project must show how its steps are orchestrated. Your service, your monitoring loop and your
promotion now run as Kubernetes Jobs. Your training pipeline does not."

In Lab 12 you described three parts of the lifecycle as Kubernetes objects. The
[final project rubric](../../FINAL_PROJECT_RUBRIC.md) names the **training pipeline** for the mapping of an
orchestration artifact, and it lists a second path besides applied manifests: a pipeline description for
**Kubeflow Pipelines** (KFP). Take the Kedro pipelines of [Lab 04](../04-pipelines-with-kedro.md) and design
their Kubeflow form **on paper**. You write **no pipeline code that you hand in and need no cluster**. You
hand in one Markdown report with a table, a sketch and short answers. A small throwaway compile of a few
lines (Step 2) is optional.

This is individual and optional. The teacher may announce an activity reward in class. The
[rubric](../../FINAL_PROJECT_RUBRIC.md) is the only authority on grading and on what
the project must show. The work is ungraded preparation: it is not project evidence and it does not
belong in your team's repository. It is checked on Windows only (Git Bash, Docker Desktop), and
nothing here needs Docker. Kubeflow Pipelines was **not** part of the class: the card below is all the
SDK you need, and the Job `train` of E4 is your model for how one training run looks as containers.

## Start

You need your exercise project at CP4 of the [Lab 12 brief](../12-kubernetes-and-kubeflow.md), or at least
E4 read: you must know `k8s/job-train.yaml` and `scripts/promote.sh`. Open Git Bash, run the
brief's [variable block](../12-kubernetes-and-kubeflow.md#the-variable-block), then:

```bash
git status --short                                       # no changed files
git switch -c lab12-homework
export KEDRO_DISABLE_TELEMETRY=1                         # no consent question, no change to pyproject.toml
test ! -e notes/session-12-homework.md && touch notes/session-12-homework.md \
  && echo "empty report created" || echo "STOP: the report exists; inspect it"
uv run --locked kedro registry list                      # data_processing and modeling, among others
git status --short                                       # only ?? notes/session-12-homework.md
```

Open `notes/session-12-homework.md` and paste into it **only the block** under
[Report template](#report-template) (the text between the two lines of backticks), not this whole
page. The project image already sets `KEDRO_DISABLE_TELEMETRY=1` for its Compose jobs; on the host
you set it yourself, as above. If `git status --short` shows ` M pyproject.toml` anyway (Kedro added a
telemetry id), undo it with `git checkout pyproject.toml`.

Your project has **no** `kfp` dependency and must not get one. If you try a compile, name the package on the
command line only, as in Step 2: `uv run --locked --with "kfp==2.18.3" python ...`. Then `pyproject.toml` and
`uv.lock` stay as they are; check with `git status --short`.

Use your **existing exercise repository** and this new branch only. Create no repository, send no
invitation, and push no data. Delete nothing, and never run `docker compose down -v`.

## Step 1 — List the steps

Read the two pipeline files of Lab 04, `src/highrev/pipelines/data_processing/pipeline.py` and
`src/highrev/pipelines/modeling/pipeline.py`, and your catalog `conf/base/catalog.yml`. In the
report, write one row per node: the node name, its inputs, its outputs, and for each input or output
whether it lives in memory or is a file in the catalog. Keep what your project really has; do not
invent nodes.

## Step 2 — Draw the pipeline

Decide, on paper, how these nodes become KFP tasks. One task per node is not the only answer: you
may group nodes that share files. For each task write a name, the image it would run, and the
command. Then, for each pair of tasks, decide how the second one gets what the first one made: an
artifact passed between the two tasks, a shared volume, or a file in storage that both read. Use
the card below and your own `k8s/job-train.yaml` as models: that Job runs two containers one after the
other, the init container `train` and the main container `promote`, and they share the folder
`/serving` through a volume. Write the sketch as a short list or a few lines of pseudo-code in the report.

**KFP card.** The Kubeflow Pipelines SDK (`kfp`) describes a pipeline in Python and compiles it to a YAML
file. Compiling needs no Kubeflow server. A component that runs one container looks like this (other names
than your project, on purpose):

```python
from kfp import compiler, dsl

@dsl.container_component
def clean(source: str):
    return dsl.ContainerSpec(image="python:3.12-slim", command=["python", "-c"],
                             args=["import sys; print('cleaning', sys.argv[1])", source])

@dsl.pipeline(name="demo")
def demo(source: str = "raw"):
    a = clean(source=source)                       # a task; every parameter by name
    b = clean(source="again").after(a)             # starts only after a; the task is named clean-2
    b.set_memory_request("256Mi").set_memory_limit("512Mi")

compiler.Compiler().compile(demo, "demo.yaml")     # the pipeline function, not its call
```

`dsl.ContainerSpec` has no working directory field, so use absolute paths. `.after()` is needed when
two tasks share no input or output. A task passes values to the next one through parameters and
artifacts, **not** through a folder: a shared folder needs a volume, which is a different mechanism from
the card. In the YAML, look for `root.dag.tasks.<name>.dependentTasks` and
`deploymentSpec.executors.exec-<name>.container.image`.

*Optional try (needs internet the first time).* Save the card's two code blocks in
a file **outside your repository**, for example `/tmp/kfp_try.py`, and run it from a scratch folder:

```bash
mkdir -p /tmp/kfp-try && cd /tmp/kfp-try
uv run --with "kfp==2.18.3" python /tmp/kfp_try.py       # writes demo.yaml here; prints nothing else
grep -n "dependentTasks" -A2 demo.yaml
cd "$project"; git status --short                        # still only ?? notes/session-12-homework.md
```

(From inside the project folder add `--locked` after `uv run`; it does not change the lock.) If the try
fails, write the error in the report and go on: the paper design does not need it.

## Step 3 — Place the gate and the registry

Lab 06 and Lab 10 decide whether a model may become `champion`. In E4 you saw one run of this:
`promote.sh` registers the candidate, the gate decides, and only an approved run deploys. Mark in your
sketch where the gate would sit, what its input is, and what a failure of it should do to the pipeline (in
E4 a rejection ended the Job with exit 0 and a refusal or an outage ended it with an error: which would you
want in a pipeline?). Mark where MLflow is reached and from which task.

## Step 4 — Explain and hand in

Answer the questions in the template. Two to five sentences each are enough. Then commit **only the
report** and push the branch:

```bash
git status --short                       # only notes/session-12-homework.md
git add notes/session-12-homework.md
git commit -m "Lab 12 homework: map the training steps"
git push -u origin lab12-homework
git rev-parse HEAD
```

Send the teacher the commit SHA (last line). Do not open a pull request for it, and do not push to
`main`. If your exercise repository has no `origin`, hand in the file in the way the teacher
announces.

## What the instructor tried

The instructor followed this homework twice, on copies of an exercise project (not with a real student), on
Windows with Git Bash: on 2026-12-15 the Kedro part, and on 2026-12-16 the KFP command. What was seen:

- `kedro registry list` works in the project, and inside the image `highrev-project:local` (it
  lists `__default__`, `comparison`, `data_processing` and `modeling`).
- `kedro run --nodes prepare_orders` inside the image fails with `Pipeline input(s)
  {'validated_orders'} not found`: that dataset lives in memory, not in a file, so a task that runs
  one node alone has no input. Use this in answers 3 and 5; do not assume your own nodes behave the
  same without looking at the catalog.
- `uv run --locked --with "kfp==2.18.3" python -c "import kfp; print(kfp.__version__)"` printed `2.18.3`, and
  `uv.lock` had the same SHA-256 before and after. Without `--with`, `import kfp` fails in the project
  environment, as intended. The teacher's six-stage pipeline of the Lab 11 served loop compiled with the same
  `--with` command (without `--locked`) and wrote its YAML. The two code blocks of the card, saved as one file outside the project, compiled
  with `uv run --with "kfp==2.18.3" python` and wrote `demo.yaml` with `dependentTasks: [clean]` and a 256Mi memory request. (The copy used for this had a `kfp` extra in `pyproject.toml`
  from the earlier version of this lab; yours has none, which only removes a reason for the lock to change.)

Still open: nobody has compiled the real Kedro pipeline into Kubeflow tasks, and the final `git push` was not run (the copy had no `origin`). If you
try a compile of a small part, do it in a throwaway file outside your repository, say in the report that
it is a try, and mark what you did not try as an assumption.

## If something goes wrong

| You see | Do this |
|---|---|
| `kedro registry list` fails | Run it from the project root with `uv run --locked`; if it still fails, read the pipeline files without it |
| `notes/session-12-homework.md` exists | `ls notes`; compare it with the template, do not overwrite your own text |
| `git push` is refused or has no remote | Keep the commit; tell the teacher the SHA and the message |
| `uv run --with` cannot download `kfp` | The try needs internet; skip it and say so in the report |
| Another message | The troubleshooting table of the brief |

## Report template

````markdown
# Lab 12 homework: map the training steps

Branch and last commit:

## Evidence

1. Pipelines from `kedro registry list`:
2. Nodes of the pipelines, as a table (node, inputs, outputs, in memory or a catalog file):

| Node | Inputs | Outputs | Memory or file |
|---|---|---|---|
| | | | |

3. My KFP sketch (tasks, image and command of each, how each task gets its input):
4. Where the gate and the MLflow calls sit in the sketch:

## Answers

1. Which nodes did I put in one task, and which in separate tasks? Why?
2. Which pairs of tasks need an artifact or a volume, and which could use the same file in storage?
3. What does my sketch need that the supplied Job `train` of E4 did not have to solve (a second image,
   passing files between tasks without a shared volume, a secret, a bigger memory)? Mark each as an assumption you did not try.
4. What should a failed gate do to the pipeline, and who should be told?
5. One thing in my Kedro pipeline that would be hard to run on a server, and what I would change.
````
