#!/usr/bin/env bash
# Take Lab 12 down: for a re-run, or the end of class.
#
#   bash scripts/l12_reset.sh [--restart-api] [--data <tag> [--dates D1,D2,...]]
#
# Always: delete namespace highrev (its Deployment, Jobs, CronJob, claims, Services) and the three
# PersistentVolumes highrev-project, highrev-serving, highrev-run (the names k8s_volumes.sh uses).
# No other namespace is touched, and the PersistentVolumes only forget your folders: the files stay.
# --restart-api   docker compose up -d api (the pod served while Lab 12 ran; Compose served before;
#                 `up -d` also works when the container was removed by `docker compose down`).
# --data <tag>    ALSO delete the folders of one finished or failed run, nothing else:
#                   data/05_serving/<tag>   data/05_serving/served/<tag>-*
#                   data/08_reporting/monitoring/served/<tag>-*
#                 plus, with --dates, the serving logs serving/predictions/<date>.jsonl you name.
# Re-running the loop needs none of the data options: a new LOOP_TAG and new dates never meet
# the old folders or the replay guard, and the old logs stay as the record. Use --data only to
# tidy up, with a tag that is not your Lab 11 one.
set -euo pipefail
export MSYS_NO_PATHCONV=1
cd "$(dirname "${BASH_SOURCE[0]}")/.."

NS=highrev
restart=0; tag=""; dates=""
while [[ $# -gt 0 ]]; do
    case $1 in
        --restart-api) restart=1 ;;
        --data)  tag=${2:-}; shift ;;
        --dates) dates=${2:-}; shift ;;
        *) echo "error: unknown argument '$1'; usage: l12_reset.sh [--restart-api] [--data <tag> [--dates D1,D2]]" >&2; exit 1 ;;
    esac
    shift
done
if [[ -n $tag || -n $dates ]]; then
    [[ $tag =~ ^[A-Za-z0-9_-]+$ ]] || { echo "error: --data needs a tag of letters, digits, - and _ (got '$tag')" >&2; exit 1; }
    for d in ${dates//,/ }; do
        [[ $d =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]] || { echo "error: --dates wants YYYY-MM-DD,... (got '$d')" >&2; exit 1; }
    done
fi
[[ $(kubectl config current-context 2>/dev/null) == docker-desktop ]] \
    || { echo "error: kubectl context is not docker-desktop; nothing was changed" >&2; exit 2; }

if kubectl get namespace "$NS" > /dev/null 2>&1; then
    timeout 180 kubectl delete namespace "$NS" --timeout=150s > /dev/null || { echo "error: namespace $NS was not deleted in time" >&2; exit 2; }
    echo "removed namespace $NS"
else echo "namespace $NS: not there"; fi
for pv in highrev-project highrev-serving highrev-run; do
    if kubectl get pv "$pv" > /dev/null 2>&1; then
        timeout 60 kubectl delete pv "$pv" --timeout=50s > /dev/null && echo "removed PersistentVolume $pv"
    else echo "PersistentVolume $pv: not there"; fi
done

if [[ -n $tag ]]; then
    shopt -s nullglob
    for p in "data/05_serving/$tag" data/05_serving/served/"$tag"-* data/08_reporting/monitoring/served/"$tag"-*; do
        [[ -d $p ]] && rm -rf -- "$p" && echo "deleted $p"
    done
    for d in ${dates//,/ }; do
        f=serving/predictions/$d.jsonl
        [[ -f $f ]] && rm -f -- "$f" && echo "deleted $f"
    done
fi

if (( restart )); then
    timeout 120 docker compose up -d api > /dev/null && echo "started Compose api"
fi
echo "done"
