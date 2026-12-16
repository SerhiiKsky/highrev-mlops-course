#!/usr/bin/env bash
# Lab 12 entry check: is everything from Lab 11 in place? Read-only: it prints one line per
# check and changes no file, container or cluster object.
#
#   bash scripts/l12_entry_check.sh "$run"        # $run = your Lab 06 run folder
#
# "ok: ..." passes, "MISSING: ..." must be fixed, "WARN: ..." is advice. Exit 0 only when no
# line says MISSING. Run it from the project folder in Git Bash.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 2
run=${1:-${RUN_DIR:-}}

missing=0
ok()   { echo "ok: $*"; }
miss() { echo "MISSING: $*"; missing=1; }
warn() { echo "WARN: $*"; }

# 1. Images (built in Labs 07 and 09-11; Lab 12 never builds)
for img in highrev-project:local highrev-autogluon:local; do
    if timeout 30 docker image inspect "$img" > /dev/null 2>&1; then ok "image $img"
    else miss "image $img (docker image ls highrev-*; build it as in Lab 09/10)"; fi
done

# 1b. The API image is a Lab 11 build: its lab07 live_api.py has the /predict/batch route.
# Compose reads the same variable; a stale :local means "rebuild as in Lab 11".
api_img=${AUTOGLUON_IMAGE:-highrev-autogluon:local}
if timeout 60 docker run --rm --entrypoint python "$api_img" -c \
    'import inspect, lab07.live_api as m; import sys; sys.exit(0 if "predict/batch" in open(inspect.getsourcefile(m), encoding="utf-8").read() else 1)' > /dev/null 2>&1; then
    ok "image $api_img has /predict/batch (Lab 11 build)"
else miss "$api_img is older than Lab 11 (no /predict/batch). Rebuild it in your project: docker compose build api"; fi

# 2. The cluster
ctx=$(timeout 20 kubectl config current-context 2>/dev/null || true)
if [[ $ctx == docker-desktop ]]; then ok "kubectl context docker-desktop"
else miss "kubectl context is '${ctx:-none}', not docker-desktop (Docker Desktop: Settings, Kubernetes, enable; then kubectl config use-context docker-desktop)"; fi
nodes=$(timeout 30 kubectl --request-timeout=20s get nodes --no-headers 2>/dev/null || true)
if [[ $nodes == *" Ready"* ]]; then ok "cluster node Ready"
else miss "no Ready node (kubectl get nodes; wait for Kubernetes to start)"; fi

# 3. Compose: MLflow up, the Compose API stopped while the pod serves
ml=$(timeout 30 docker compose ps mlflow --format '{{.State}}/{{.Health}}' 2>/dev/null | head -n 1)
if [[ $ml == running/healthy ]]; then ok "Compose mlflow healthy"
else miss "Compose mlflow is '${ml:-not created}', want running/healthy (docker compose up -d mlflow)"; fi
if timeout 30 docker compose ps --status running --services 2>/dev/null | grep -qx api; then
    miss "Compose api is still running (docker compose stop api; two writers on one log break replay)"
else ok "Compose api stopped"; fi

# 4. Lab 11 outputs
if [[ -f serving/current.json ]] && grep -Eq '"model_version"[[:space:]]*:[[:space:]]*"[^"]+"' serving/current.json; then
    ok "serving/current.json names $(sed -n 's/.*"model_version"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' serving/current.json | head -n 1)"
else miss "serving/current.json does not name a model_version"; fi
if [[ -z $run ]]; then miss "Lab 06 run folder not given (bash scripts/l12_entry_check.sh \"\$run\")"
elif [[ -d $run/comparison ]]; then ok "$run/comparison exists"
else miss "$run/comparison does not exist"; fi

# 5. Lab 11 code: served.py works (TODO 1 and 2 of Lab 11)
if [[ -f tests/unit/test_served.py ]] && timeout 300 uv run --locked pytest -p no:cacheprovider tests/unit/test_served.py -q > /tmp/l12_entry_pytest.$$ 2>&1; then
    ok "tests/unit/test_served.py passes"
else
    miss "tests/unit/test_served.py does not pass (Lab 11 TODO 1/2 not done; ask the instructor for todo1.txt/todo2.txt)"
    tail -n 5 /tmp/l12_entry_pytest.$$ 2>/dev/null | sed 's/^/      /'
fi
rm -f /tmp/l12_entry_pytest.$$

# 6. Lab 12 E4: supplied training files (from the Lab 10 bonus starter) and the training input of the comparison run
for f in lab07/lab07/train_candidate.py lab07/lab07/variants.json; do
    if [[ -f $f ]]; then ok "$f present"
    else miss "$f missing (copy it as in the Lab 12 brief, 'Copy the Lab 12 files')"; fi
done
if [[ -n $run && -d $run/comparison/training-input ]]; then ok "$run/comparison/training-input exists"
else miss "$run/comparison/training-input does not exist (the training of E4 reads it; your Lab 06 comparison run must have written it)"; fi

# 7. The registry champion and the serving pointer name the same model (read-only: `status` changes nothing)
if [[ $ml == running/healthy ]]; then
    names=$(timeout 120 docker compose run --rm -T --no-deps project sh -c \
        'python -m highrev.registry status 2>/dev/null | python -c "
import json, sys
s = sys.stdin.read()
d = json.JSONDecoder().raw_decode(s[s.index(\"{\"):])[0]
c = next((r[\"model_version\"] for r in d[\"versions\"] if r[\"alias\"]), \"none\")
p = (d.get(\"serving_pointer\") or {}).get(\"model_version\", \"none\")
print(\"champion=\" + str(c) + \" pointer=\" + str(p))
"' 2>/dev/null | grep '^champion=' | tail -n 1)
    champ=${names#champion=}; champ=${champ%% pointer=*}; ptr=${names##*pointer=}
    if [[ -z $names ]]; then miss "could not read the registry status (docker compose run --rm -T --no-deps project python -m highrev.registry status)"
    elif [[ $champ == none ]]; then miss "the registry has no champion (Lab 10: promote and deploy a model first)"
    elif [[ $champ == "$ptr" ]]; then ok "registry champion and serving/current.json both name $champ"
    else miss "registry champion is '$champ' but serving/current.json names '$ptr' (Lab 10: docker compose run --rm project python -m highrev.registry deploy)"; fi
else warn "registry champion not compared with serving/current.json: Compose mlflow is not healthy"; fi

# 8. Docker's VM memory (advice only)
mem=$(timeout 30 docker info --format '{{.MemTotal}}' 2>/dev/null || echo 0)
if (( ${mem:-0} >= 7500000000 )); then ok "Docker memory $((mem / 1000000000)) GB"
else warn "Docker memory is $((${mem:-0} / 1000000000)) GB; 8 GB or more is comfortable (Docker Desktop: Settings, Resources, or .wslconfig)"; fi

if (( missing )); then echo "RESULT: not ready (fix the MISSING lines)"; exit 1; fi
echo "RESULT: ready for Lab 12"; exit 0
