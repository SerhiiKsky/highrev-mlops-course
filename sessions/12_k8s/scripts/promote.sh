#!/usr/bin/env bash
# Lab 12 E4: register, gate and (if approved) deploy one trained candidate, for a container.
#
#   bash scripts/promote.sh <model_version>
#
# Main container of Job `train` (project image, /workspace). The init container trained the model
# into $SERVING_DIR/models/<model_version>. Steps (plain `python -m ...`, no curl):
#   status (champion before) -> register -> promote (your Lab 06 gate against the champion)
#   -> only if approved: save current.json -> deploy -> POST /admin/reload -> GET /health
#   -> status (champion after) -> the last line, `OUTCOME ...`.
# A rejection is a finished run, not an error: exit 0, the gate reasons, `OUTCOME rejected ...`;
# the champion and current.json stay as they were. A refusal, an MLflow outage or a file error stops
# with one `error:` line and the registry's exit code (1, 3 or 4). If the reload fails, the saved
# current.json is put back and the old model keeps serving; the registry alias has moved already, and
# the message says how to move it back. Nothing is retried or deleted.
# Environment: MLFLOW_TRACKING_URI, SERVING_DIR, API_URL (ConfigMap), ADMIN_TOKEN (Secret), RUN_DIR [/lab06-run].
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."   # the project root (/workspace in the pod)
exec < /dev/null

API_URL=${API_URL:-http://api:10000}; API_URL=${API_URL%/}
SERVING_DIR=${SERVING_DIR:-/serving}
RUN_DIR=${RUN_DIR:-/lab06-run}
ERR=$(mktemp); SAVED=$(mktemp); OUT=""

die() { local code=$1; shift; echo "error: $*" >&2; exit "$code"; }
[[ $# -eq 1 && $1 =~ ^[A-Za-z0-9._-]+$ ]] || die 2 "usage: promote.sh <model_version>   (letters, digits, . _ -)"
v=$1; folder=$SERVING_DIR/models/$v; pointer=$SERVING_DIR/current.json

# Plain-Python helpers (stdlib only). The registry prints JSON on stdout; MLflow's chatter is skipped.
reg() {   # reg <registry args>: stdout -> $OUT, stderr -> $ERR; returns the registry's exit code
    local rc=0; OUT=$(python -m highrev.registry "$@" 2> "$ERR") || rc=$?; return $rc
}
bail() {  # bail <stage> <exit code>: one line from the registry's stderr, then stop with its code
    die "$2" "registry $1 failed (exit $2): $(grep -E '^(refused|unreachable|error):' "$ERR" | tail -n 1 || true)"
}
js() { python -c 'import json,sys; s=sys.stdin.read(); d=json.JSONDecoder().raw_decode(s[s.index("{"):])[0]; '"$1" <<< "$OUT"; }
champion() {   # "<model_version> <registry version>" of the alias, from `status`
    js 'print(next((r["model_version"]+" "+r["version"] for r in d["versions"] if r["alias"]), "none -"))'
}
field() { python -c 'import json,sys; print(json.load(open(sys.argv[1])).get(sys.argv[2],""))' "$1" "$2"; }
finish() {     # finish <outcome> [words]: champion after, then the OUTCOME line (always last)
    reg status || bail status $?
    read -r after _ < <(champion)
    echo "OUTCOME $1 $v champion_before=$before champion_after=$after${2:+ $2}"
}
reload() {     # POST /admin/reload; 409 means the new model would not load (the old one keeps serving)
    python - "$API_URL/admin/reload" "${ADMIN_TOKEN:-}" <<'PY'
import json, sys, urllib.error, urllib.request as u
req = u.Request(sys.argv[1], data=b"", method="POST", headers={"X-Admin-Token": sys.argv[2]})
try:
    d = json.load(u.urlopen(req, timeout=120))
    print(f"reload ok: {d.get('before')} -> {d.get('after')}")
except u.HTTPError as e:
    sys.exit(f"reload refused by the API: HTTP {e.code} {e.read().decode()[:300]}")
except Exception as e:
    sys.exit(f"cannot reach the API at {sys.argv[1]}: {e}")
PY
}
undo_deploy() {   # put the saved pointer back, then say what is left to do
    cp "$SAVED" "$SERVING_DIR/.current.json.restore" && mv -f "$SERVING_DIR/.current.json.restore" "$pointer"
    echo "restored $pointer (the old model keeps serving). The registry alias is on registry version $num:" >&2
    echo "  to move it back run: python -m highrev.registry rollback --version $before_num --reason '<why>'" >&2
}

[[ -f $folder/lab07-model.json ]] || die 1 "no model in $folder: did the init container 'train' finish for $v?"
[[ $(field "$folder/lab07-model.json" model_version) == "$v" ]] || die 1 "$folder/lab07-model.json names another model_version than '$v'"
[[ -f $pointer ]] || die 1 "no $pointer: nothing is deployed, so there is nothing to protect or restore"

echo "==> status: champion before"
reg status || bail status $?
read -r before before_num < <(champion); echo "champion before: $before (registry version $before_num)"
echo "==> register $folder"
reg register --model "$folder" --run "$RUN_DIR" || bail register $?
num=$(js 'print(d["version"])'); echo "registered as registry version $num"
echo "==> promote registry version $num (the Lab 06 gate against the champion)"
rc=0; reg promote --version "$num" || rc=$?   # a rejection exits 1 too: read "status" from the JSON
decision=$(js 'print(d.get("status",""))' 2> /dev/null || true)
if [[ $decision == rejected ]]; then
    js 'print("gate reasons:"); [print("  - " + r) for r in d["reasons"]]; print("decision file:", d["decision_file"])'
    finish rejected "champion keeps serving"; exit 0
fi
[[ $rc -eq 0 && $decision == approved ]] || bail promote $((rc ? rc : 1))
echo "approved: the alias champion now names registry version $num"

echo "==> deploy"
cp -p "$pointer" "$SAVED"    # the old pointer, byte for byte
reg deploy || { rc=$?; undo_deploy; bail deploy "$rc"; }
js 'print("pointer:", json.dumps(d["pointer"]), "| model folder:", d["folder"])'
echo "==> reload the API"
reload || { undo_deploy; die 1 "the API did not take $v"; }
echo "==> verify: /health must show the pointer's model"
want=$(field "$pointer" model_version)
got=$(python -c 'import json,sys,urllib.request as u; print(json.load(u.urlopen(sys.argv[1]+"/health",timeout=10)).get("model_version",""))' "$API_URL") \
    || die 1 "cannot read $API_URL/health"
echo "/health: $got; pointer: $want"
[[ $got == "$want" ]] || die 1 "the API serves '$got' but the pointer names '$want'; reload the API"
finish approved
