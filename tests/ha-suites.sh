#!/usr/bin/env bash
# tests/ha-suites.sh: run the HA add-on's own acceptance suites on the Podman image, so "same as the
# HA edition" is checked with the HA edition's tests and not with a copy of them. The add-on repo is
# private; give the path of a checkout of the release this repo is pinned to. Not for CI.
#
#   tests/ha-suites.sh <ha-addon-checkout> [toolchain|published|model-output ...] (default: all three)
#
#   toolchain   toolchain/tests: smoke, portability, sandbox-verify-tools
#   published   scripts/test-candidate-published-apps.mjs in both modes: one address (legacy) and a
#               separate WTB_PUBLISHED_URL (isolated), before and after a restart
#   model-output  direct model connections keep the built-in output ceiling 32000, and the settings
#               removed in 0.1.14-1 (the model output gateway among them) change nothing
#
# The signin and llm-gw suites went with the sign-in mail relay and model gateway settings in 0.1.14-1.
# Differences from the add-on's own runners, all on the Podman side: the settings go in as WTB_*
# through entry.cjs (no Supervisor writes options.json), podman replaces
# docker, and there is no HA Ingress edge (8099), so that edge is only checked to refuse.
# Throwaway containers, data and networks; the installed bot is not touched.
# shellcheck source-path=SCRIPTDIR
# shellcheck disable=SC2016 # the single-quoted scripts run inside the container, not here
set -euo pipefail
REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
# shellcheck source=../scripts/lib/quadlet-lib.sh
. "$REPO/scripts/lib/quadlet-lib.sh"
# shellcheck source=../scripts/common.sh
. "$REPO/scripts/common.sh"
export QL_LOG_PREFIX=ha-suites
MEMORY=${WTB_TEST_MEMORY:-2g}

ha=${1:-}
[[ -n $ha && -f $ha/source.lock.json ]] || ql_die "usage: tests/ha-suites.sh <ha-addon-checkout> [toolchain|published|model-output ...]"
ha=$(cd "$ha" && pwd -P)
shift
suites=("$@")
((${#suites[@]})) || suites=(toolchain published model-output)
want=$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["version"])' "$ha/source.lock.json")
[[ $WTB_BASE_TAG == *":$want" ]] || ql_die "the checkout is $want, this repo runs $WTB_BASE_TAG; check out the matching release"
podman image exists "$WTB_IMAGE" || ql_die "$WTB_IMAGE is not built (run scripts/install.sh first)"

work=$(mktemp -d "${TMPDIR:-/tmp}/wtb-ha.XXXXXX")
id=${work##*.}
box=woowtechbot-ha-$id
net=woowtechbot-ha-$id
cleanup() {
  podman rm -f "$box" >/dev/null 2>&1 || :
  podman network rm -f "$net" >/dev/null 2>&1 || :
  podman unshare rm -rf "$work"
}
trap cleanup EXIT
pass=0 fail=0
note() { if [[ $1 == 0 ]]; then printf 'ok   %s\n' "$2"; pass=$((pass + 1)); else printf 'FAIL %s\n' "$2"; fail=$((fail + 1)); fi; }

wait_ready() {
  local _
  for _ in $(seq 1 480); do
    if podman exec "$box" node -e "fetch('http://127.0.0.1:8799/api/health').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))" >/dev/null 2>&1; then return 0; fi
    [[ $(podman inspect --format '{{.State.Running}}' "$box" 2>/dev/null) == true ]] || { podman logs "$box" 2>&1 | tail -5 >&2; return 1; }
    sleep .25
  done
  return 1
}
# start_box <data-dir> <secrets-dir> <podman run args...>
start_box() {
  local data=$1 secrets=$2
  shift 2
  podman rm -f "$box" >/dev/null 2>&1 || :
  podman run -d --name "$box" --memory "$MEMORY" --memory-swap "$MEMORY" --cpus 2 \
    --mount "type=bind,src=$data,dst=/data" --tmpfs /run/woowtechbot:rw,mode=0700,size=1m \
    --mount "type=bind,src=$secrets,dst=/run/secrets,readonly" \
    --mount "type=bind,src=$ha/scripts,dst=/ha-scripts,readonly" \
    -e OMB_CONTROL_PLANE_URL= -e OMB_DISABLE_MODEL_MANIFEST_FETCH=1 -e OMB_DISABLE_MODEL_CATALOG_FETCH=1 \
    "$@" "$WTB_IMAGE" >/dev/null
  wait_ready
}

run_toolchain() {
  local s rc
  for s in smoke.sh portability.sh sandbox-verify-tools.sh; do
    rc=0
    podman run --rm --network none --cpus 2 --memory "$MEMORY" --memory-swap "$MEMORY" --user 1001 \
      --mount type=tmpfs,destination=/data,tmpfs-mode=0700,tmpfs-size=256m,U=true \
      --mount "type=bind,src=$ha/toolchain/tests,dst=/test,readonly" --entrypoint bash "$WTB_IMAGE" "/test/$s" \
      >"$work/tool-$s.log" 2>&1 || rc=$?
    note "$rc" "toolchain $s ($(grep -E 'RESULT:|passed' "$work/tool-$s.log" | tail -1 | cut -c1-60))"
  done
}

run_published() {
  local mode kind port rc ip after route key token
  local -a env
  local t=/ha-scripts/test-candidate-published-apps.mjs
  for mode in legacy isolated; do
    mkdir -p "$work/pub-$mode" "$work/nosecrets"
    env=(-e WTB_PUBLIC_URL=https://bot.example.test)
    [[ $mode == legacy ]] || env+=(-e WTB_PUBLISHED_URL=https://apps.example.test)
    podman network exists "$net" || podman network create --internal "$net" >/dev/null
    # SYS_PTRACE is for the white-box token check only (the test reads the relay's environment).
    if ! start_box "$work/pub-$mode" "$work/nosecrets" --network "$net" --cap-add SYS_PTRACE "${env[@]}"; then note 1 "published $mode: the container starts"; continue; fi
    rc=0; podman exec "$box" node "$t" publish >"$work/publish.json" 2>"$work/publish.err" || rc=$?
    note "$rc" "published $mode: publish_app stores the app, the one-time API token is not on /data"
    ((rc == 0)) || { tail -3 "$work/publish.err" >&2; continue; }
    route=$(python3 -I -c 'import json,sys; print(json.loads(open(sys.argv[1]).read().splitlines()[-1])["route"])' "$work/publish.json")
    key=$(python3 -I -c 'import json,sys; print(json.loads(open(sys.argv[1]).read().splitlines()[-1])["key"])' "$work/publish.json")
    token=$(python3 -I -c 'import json,sys; print(json.loads(open(sys.argv[1]).read().splitlines()[-1])["tokenSha256"])' "$work/publish.json")
    for after in before after; do
      if [[ $after == after ]]; then
        if ! { podman restart --time 30 "$box" >/dev/null && wait_ready; }; then note 1 "published $mode: restart"; break; fi
        rc=0; podman exec "$box" node "$t" restart "$token" "$key" >/dev/null 2>"$work/r.err" || rc=$?
        note "$rc" "published $mode: after a restart the app is kept and the token is new"
      fi
      ip=$(podman inspect --format "{{(index .NetworkSettings.Networks \"$net\").IPAddress}}" "$box")
      for kind in public published; do
        port=8080
        [[ $kind == public ]] || port=8081
        [[ $kind == public || $mode == isolated ]] || continue
        rc=0
        podman run --rm --network "$net" --memory 512m --mount "type=bind,src=$ha/scripts,dst=/ha-scripts,readonly" --entrypoint node "$WTB_IMAGE" \
          "$t" edge "http://$ip:$port" "$route" "$kind" "$mode" >"$work/edge.json" 2>"$work/edge.err" || rc=$?
        note "$rc" "published $mode: the $kind edge ($port) $after the restart"
        ((rc == 0)) || tail -2 "$work/edge.err" >&2
      done
      rc=0
      podman run --rm --network "$net" --memory 512m --entrypoint node "$WTB_IMAGE" -e \
        "fetch('http://$ip:8099/', {headers:{'x-ingress-path':'/api/hassio_ingress/x'}}).then(r=>process.exit(r.status===403?0:1)).catch(()=>process.exit(1))" || rc=$?
      note "$rc" "published $mode: port 8099 (HA Ingress) refuses $after the restart"
    done
  done
}

run_model_output() {
  local rc
  mkdir -p "$work/model-data" "$work/nosecrets"
  # The removed gateway settings, filled in the way a 0.1.13-1 or older env file may still have them.
  if ! start_box "$work/model-data" "$work/nosecrets" --network none \
    -e WTB_LLM_GW_ENABLED=true -e WTB_LLM_GW_UPSTREAM=http://127.0.0.1:18092/prefix -e WTB_LLM_GW_MAX_TOKENS=1234; then
    note 1 "model-output: the container starts with the removed gateway settings"; return
  fi
  rc=0
  timeout 30 podman exec -i --user maus "$box" node - >"$work/model-output.log" 2>&1 <<'NODE' || rc=$?
const assert = require('node:assert/strict');
const fs = require('node:fs');
const procs = script => fs.readdirSync('/proc').filter(p => /^\d+$/.test(p)).filter(p => {
  try { return fs.readFileSync(`/proc/${p}/cmdline`, 'utf8').split('\0').includes(script); } catch { return false; }
});
const apps = procs('/app/dist-server/server-launcher.js');
assert.equal(apps.length, 1);
const env = fs.readFileSync(`/proc/${apps[0]}/environ`, 'utf8').split('\0');
assert(env.includes('OMB_OPENAI_COMPAT_MAX_TOKENS=32000'), 'the direct model output ceiling is not 32000');
assert(!env.some(e => /^(WTB_|WOOW_WTB_)/.test(e)), 'a WTB_ setting reached the app');
assert.equal(procs('/opt/omb-addon/llm-gw.mjs').length, 0, 'the removed model output gateway runs');
const listening = ['/proc/net/tcp', '/proc/net/tcp6'].flatMap(file =>
  fs.readFileSync(file, 'utf8').trim().split('\n').slice(1).map(line => line.trim().split(/\s+/)))
  .filter(fields => fields[1].endsWith(':1F9C') && fields[3] === '0A');
assert.equal(listening.length, 0, 'something listens on 8092');
console.log('model-output: 32000 built in, no gateway, no WTB_ variable');
NODE
  note "$rc" "model-output: direct model connections keep 32000; the removed gateway settings change nothing"
  ((rc == 0)) || tail -5 "$work/model-output.log" >&2
}

for s in "${suites[@]}"; do
  case $s in
    toolchain) run_toolchain ;;
    published) run_published ;;
    model-output) run_model_output ;;
    *) ql_die "unknown suite $s" ;;
  esac
done
printf '%d passed, %d failed (HA add-on %s on %s)\n' "$pass" "$fail" "$want" "$WTB_IMAGE"
((fail == 0))
