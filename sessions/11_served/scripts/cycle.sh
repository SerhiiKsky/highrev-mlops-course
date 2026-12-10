#!/usr/bin/env bash
# One Lab 08 monitoring window, every stage in a container. Run from the project root in
# Bash (Git Bash on Windows) with MLflow and the API up and the API ready:
#
#   run=/path/to/your-lab06-run bash scripts/cycle.sh [--source simulate|served] [INCIDENT]
#
# INCIDENT is a Lab 08 simulator incident (default none). Stages with --source simulate
# (the default):
#   1 simulate + validate  project job   data/05_serving/lab09/<incident>,
#                                         data/08_reporting/monitoring/lab09/<incident>
#   2 identity check       this script   served (/health) == pointer (serving/current.json)
#   3 score                ag job        the model the pointer names
#   4 identity check       this script   scored (scores.csv) == served, before anything is logged
#   5 track                project job   MLflow run; stops here with a message if it fails
#
# --source served (Lab 11) monitors what the API really answered. Simulate and replay the
# stream first: its labels stay in data/05_serving/lab09/<incident>. Stages 2, 4 and 5 are
# the same; the other two are:
#   1 collect + validate   project job   data/05_serving/served/<incident>,
#                                         data/08_reporting/monitoring/served/<incident>
#   3 score from the log   project job   the logged probabilities; no model is loaded
#
# Lab 10 replacement of the Lab 09 script (fixes F6, F8):
# - A failing Track job stops the script at Track with its own message. Lab 09 ran it
#   inside `eval "$(...)"`, which hid the failure until `set -u` stopped at the identity
#   check with "MLFLOW_RUN_ID: unbound variable".
# - The identity checks run before Track, so a window scored by a model the API does not
#   serve is never logged as an MLflow run.
set -euo pipefail

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$root"
export MSYS_NO_PATHCONV=1   # Git Bash: keep /serving/... and /run/... as typed
exec < /dev/null            # a job must not read the lines pasted after this command

usage() { echo "Usage: bash scripts/cycle.sh [--source simulate|served] [INCIDENT]" >&2; exit 2; }
source=simulate
if [[ "${1:-}" == --source ]]; then
    source=${2:-}
    shift 2 || usage
fi
[[ "$source" == simulate || "$source" == served ]] || usage
[[ $# -le 1 && "${1:-}" != -* ]] || usage
incident=${1:-none}
: "${run:?set run=/path/to/your-lab06-run (the folder that holds comparison/)}"
[[ -d "$run/comparison" ]] || { echo "No $run/comparison: check run=" >&2; exit 1; }
labels="data/05_serving/lab09/$incident"
if [[ "$source" == served ]]; then window="served/$incident"; else window="lab09/$incident"; fi
stream="data/05_serving/$window"
reports="data/08_reporting/monitoring/$window"
api=http://127.0.0.1:8007

step() { printf '\n==> %s\n' "$*" >&2; }
# --no-deps: MLflow is already running; a job must never recreate a service.
P() { docker compose run --rm -T --no-deps -v "$run:/run:ro" project "$@"; }
AG() { docker compose run --rm -T --no-deps ag "$@"; }
# "model_version" of a JSON document on stdin (the pointer or /health).
model_of() { sed -n 's/.*"model_version": *"\([^"]*\)".*/\1/p'; }
# The one model_version in a scores.csv (several or none: prints them all, comma-separated).
scored_model() {
    awk -F, 'NR == 1 { for (i = 1; i <= NF; i++) if ($i == "model_version") c = i; next }
             c && $c != "" { seen[$c] = 1 }
             END { s = ""; for (m in seen) s = s (s ? "," : "") m; print s }' "$1"
}
mismatch() {
    echo "STOP before Track: $1. No MLflow run was recorded for this window." >&2
    echo "$2" >&2
    exit 1
}

curl -fsS -m 5 "$api/ready" >/dev/null \
    || { echo "The API is not ready (curl $api/ready): deploy a model first." >&2; exit 1; }
model_path=$(sed -n 's/.*"path": *"\([^"]*\)".*/\1/p' serving/current.json)
[[ -n "$model_path" ]] || { echo "serving/current.json names no model path" >&2; exit 1; }

if [[ "$source" == served && ! -d "$labels" ]]; then
    echo "No labels stream $labels. --source served never simulates or replays." \
        "Run these two commands in the project job first, with dates that are not yet in" \
        "serving/predictions/:" >&2
    echo "  python -m highrev.monitoring simulate --comparison /run/comparison" \
        "--incident $incident --start-date YYYY-MM-DD --out data/05_serving/lab09" >&2
    echo "  python -m highrev.monitoring.replay --stream $labels" >&2
    exit 1
elif [[ "$source" == served && -d "$stream" ]]; then
    step "Served stream $stream exists: not collected again." \
        "Traffic logged after that collect is not included."
elif [[ "$source" == served ]]; then
    step "Collect the served traffic from the API's log (incident $incident)"
    P python -m highrev.monitoring.served collect --labels "$labels" --out "$stream"
elif [[ -d "$stream" ]]; then
    step "Stream $stream exists: not simulated again"
else
    step "Simulate serving batches (incident $incident)"
    P python -m highrev.monitoring simulate --comparison /run/comparison \
        --incident "$incident" --out data/05_serving/lab09
fi
step "Validate: schema and drift"
P python -m highrev.monitoring validate --comparison /run/comparison --stream "$stream"

step "Identity check: served model = serving pointer"
served=$(curl -fsS -m 5 "$api/health" | model_of)
pointed=$(model_of < serving/current.json)
echo "served (/health): $served; pointer (serving/current.json): $pointed"
[[ -n "$served" && "$served" == "$pointed" ]] || mismatch \
    "the API serves '$served' but serving/current.json names '$pointed'" \
    "The pointer changed without a reload: reload the API (or deploy, then reload) and rerun."

if [[ "$source" == served ]]; then
    step "Score from the log (the probabilities the API answered)"
    # Stop here if it fails: an older scores.csv may still be there and must not be tracked.
    P python -m highrev.monitoring.served score --stream "$stream" || {
        echo "STOP at Score: the served traffic was not scored (the error is above)." \
            "No MLflow run was recorded for this window." >&2
        exit 1
    }
    hint="The logged traffic was answered by another model than the API serves now."
    hint+=" If one model answered, deploy it again, reload and rerun to record this window."
    hint+=" If several answered, on different dates, the window cannot be recorded as one run."
    rerun="A rerun does not collect the log again."
else
    step "Score with the model the pointer names ($model_path)"
    AG python -m lab07.score_batches --model "/serving/$model_path" \
        --stream "../$stream" --reports "../$reports"
    hint="Did the pointer or the API change during this run? Check /health and rerun."
    rerun="A rerun does not simulate the stream again."
fi

step "Identity check: scored model = served model"
scored=$(scored_model "$reports/scores.csv")
echo "scored ($reports/scores.csv): $scored; served: $served"
[[ "$scored" == "$served" ]] || mismatch \
    "the batches were scored with '$scored' but the API serves '$served'" \
    "$hint"

step "Track the window in MLflow"
if ! track_out=$(P python -m highrev.monitoring.track --reports "$reports"); then
    echo "STOP at Track: the tracking job failed (its error is above); no MLflow run was" \
        "recorded for this window. MLflow down: start it (docker compose ps) and rerun." \
        "Registry and pointer disagree (ValueError): deploy, then reload, and rerun." \
        "$rerun" >&2
    exit 1
fi
# Keep only NAME=value lines of the job (MLflow also prints run links to stdout).
eval "$(grep -E '^[A-Z_]+=' <<<"$track_out")"
echo "MLflow run $MLFLOW_RUN_ID: http://127.0.0.1:5000/#/experiments"
echo "OK: served $SERVED_MODEL = scored $SCORED_MODEL"
