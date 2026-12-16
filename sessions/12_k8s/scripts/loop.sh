#!/usr/bin/env bash
# The Lab 11 served loop, stage by stage, for a container (Lab 12).
#
#   bash scripts/loop.sh <scenario> <stage>...
#
# The stages (a set, alphabetical here; the order is yours to decide):
#   collect  decide  replay  score  track  validate
# Stages run in the order you give them, directly as `python -m ...` (no docker, no curl:
# the project image has neither). The first stage that fails stops the run, with its name
# and exit code. Nothing is retried, moved or deleted. This is scripts/cycle.sh --source
# served, minus docker and curl, plus a timer per stage.
#
# Where things are (the Lab 12 paths; LOOP_TAG keeps a second run apart):
#   labels   data/05_serving/$LOOP_TAG/<scenario>            made by `simulate` (the Job's init container)
#   stream   data/05_serving/served/$LOOP_TAG-<scenario>     frozen by `collect`
#   reports  data/08_reporting/monitoring/served/$LOOP_TAG-<scenario>   scores.csv, retrain_signal.json
# Environment (defaults in brackets): API_URL [http://api:10000], SERVING_DIR [/serving],
# RUN_DIR [/lab06-run], LOOP_TAG [l12]. MLFLOW_TRACKING_URI comes from the Job's ConfigMap.
#
# The two identity checks of cycle.sh are kept: before `score` the API must serve the model the
# pointer names; before `track` the scores must come from the model the API serves.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."   # the project root (/workspace in the pod)
exec < /dev/null

API_URL=${API_URL:-http://api:10000}; API_URL=${API_URL%/}
SERVING_DIR=${SERVING_DIR:-/serving}
RUN_DIR=${RUN_DIR:-/lab06-run}
TAG=${LOOP_TAG:-l12}
STAGES="collect decide replay score track validate"   # a set of names, not the run order

die() { echo "error: $*" >&2; exit 1; }
[[ $# -ge 2 ]] || die "usage: loop.sh <scenario> <stage>...   stages: $STAGES"
scenario=$1; shift
for s in "$@"; do [[ " $STAGES " == *" $s "* ]] || die "unknown stage '$s'; stages: $STAGES"; done
labels=data/05_serving/$TAG/$scenario
stream=data/05_serving/served/$TAG-$scenario
reports=data/08_reporting/monitoring/served/$TAG-$scenario

# Plain-Python helpers (stdlib only).
served_model() {   # model_version the API reports on /health
    python -c 'import json,sys,urllib.request as u; print(json.load(u.urlopen(sys.argv[1]+"/health",timeout=5)).get("model_version",""))' "$API_URL" \
        || die "cannot reach the API at $API_URL/health"
}
pointer_model() { python -c 'import json,sys; print(json.load(open(sys.argv[1])).get("model_version",""))' "$SERVING_DIR/current.json"; }
scored_model() {   # the model_version(s) in scores.csv, comma-separated
    python -c 'import csv,sys; print(",".join(sorted({r["model_version"] for r in csv.DictReader(open(sys.argv[1])) if r.get("model_version")})))' "$1"
}
need() { [[ -e "$1" ]] || die "$2 (missing: $1)"; }   # one-line precondition
mismatch() { die "identity check failed: $1. No MLflow run was recorded."; }

# One function per stage; it runs in a subshell with `set -e`.
stage_replay()   { need "$labels" "replay needs the labels stream; simulate it first"; python -m highrev.monitoring.replay --stream "$labels"; }
stage_collect()  { need "$labels" "collect needs the labels stream"; python -m highrev.monitoring.served collect --labels "$labels" --out "$stream"; }
stage_validate() { need "$stream" "validate needs the collected stream; run collect first"
                   python -m highrev.monitoring validate --comparison "$RUN_DIR/comparison" --stream "$stream"; }
stage_score()    { need "$stream" "score needs the collected stream; run collect first"
                   local served pointed; served=$(served_model); pointed=$(pointer_model)
                   echo "served (/health): $served; pointer: $pointed"
                   [[ -n $served && $served == "$pointed" ]] || mismatch "the API serves '$served' but the pointer names '$pointed'; reload the API"
                   python -m highrev.monitoring.served score --stream "$stream"; }
stage_track()    { need "$reports/scores.csv" "track needs scores.csv; run score first"
                   local served scored; served=$(served_model); scored=$(scored_model "$reports/scores.csv")
                   echo "scored: $scored; served: $served"
                   [[ -n $scored && $scored == "$served" ]] || mismatch "scored by '$scored' but the API serves '$served'"
                   python -m highrev.monitoring.track --reports "$reports"; }
stage_decide()   { need "$reports/scores.csv" "decide needs scores.csv; run score first"
                   python -m highrev.monitoring decide --reports "$reports"
                   echo "signal: $reports/retrain_signal.json"; }

total=$SECONDS; n=0
for s in "$@"; do
    n=$((n + 1)); echo; echo "==> [$n/$#] $s (scenario $scenario, tag $TAG)"
    t=$SECONDS
    set +e; ( set -e; "stage_$s" ); rc=$?; set -e
    if [[ $rc -ne 0 ]]; then
        echo "<== STOP: stage '$s' failed with exit code $rc after $((SECONDS - t))s; later stages were not run." >&2
        exit "$rc"
    fi
    echo "<== $s ok in $((SECONDS - t))s"
done
echo; echo "DONE: $* in $((SECONDS - total))s"
