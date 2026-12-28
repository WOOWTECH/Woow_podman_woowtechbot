#!/usr/bin/env bash
# tests/derivative-file-smokes.sh IMAGE HA_CHECKOUT: the file generation and file delivery smokes of
# the HA release this package adopts, run against the Podman image built from it.
#
# IMAGE is the locally built localhost/woowtechbot-podman:<VERSION>. HA_CHECKOUT is a checkout of the
# HA add-on repository at the release commit in config/ha-base.json: its scripts/file-generation-smoke.py
# and scripts/file-delivery-smoke.mjs are the same smokes the HA image passed before it was published.
# Only a disposable container is used: no network, no host port, no credentials and a fresh volume,
# started with the package's own entry point, the example settings and the Odoo MCP fixture settings
# of the HA verification. The model is the smoke's scripted loopback stand-in. Never point this at
# an installed bot. For a trial of an unpublished HA build, set WTB_TRIAL_BASE (its local config ID)
# and WTB_TRIAL_HA_COMMIT (the HA commit it was built from) instead.
# shellcheck source-path=SCRIPTDIR
set -euo pipefail
REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
image=${1:?supply the locally built Podman image}
ha=${2:?supply the HA checkout at the commit in config/ha-base.json}
[[ $# == 2 ]] || { echo 'usage: tests/derivative-file-smokes.sh IMAGE HA_CHECKOUT' >&2; exit 2; }
# shellcheck source=../scripts/common.sh
. "$REPO/scripts/common.sh"
commit=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["commit"])' "$REPO/config/ha-base.json")
base=$WTB_BASE_IMAGE
# A disposable trial of an unpublished HA build (see scripts/test-local-core.py) names its own local
# base config ID and HA commit; both must be given together.
if [[ -n ${WTB_TRIAL_BASE:-}${WTB_TRIAL_HA_COMMIT:-} ]]; then
  [[ ${WTB_TRIAL_BASE:-} =~ ^sha256:[0-9a-f]{64}$ && ${WTB_TRIAL_HA_COMMIT:-} =~ ^[0-9a-f]{40}$ ]] \
    || { echo 'WTB_TRIAL_BASE and WTB_TRIAL_HA_COMMIT must both be set' >&2; exit 2; }
  base=$WTB_TRIAL_BASE commit=$WTB_TRIAL_HA_COMMIT
fi
[[ $(git -C "$ha" rev-parse HEAD) == "$commit" ]] || { echo 'HA checkout is not the adopted release commit' >&2; exit 1; }
generate=$ha/scripts/file-generation-smoke.py
deliver=$ha/scripts/file-delivery-smoke.mjs
for f in "$generate" "$deliver"; do
  [[ -f $f && ! -L $f ]] || { echo "missing HA smoke ${f##*/}" >&2; exit 1; }
done
label() { podman image inspect --format "{{index .Config.Labels \"$1\"}}" "$image"; }
[[ $(label io.woowtech.app) == woowtechbot && $(label io.woowtech.base-image) == "$base" ]] \
  || { echo 'expected the Podman image built on the pinned (or trial) HA base' >&2; exit 1; }
name="wtb-derivative-smoke-$(python3 -c 'import uuid; print(uuid.uuid4().hex[:12])')"
cleanup() {
  local status=$?
  # On failure show the end of the disposable container's log: synthetic data and the scripted model only.
  if ((status != 0)); then podman logs --tail 80 "$name" >&2 2>&1 || :; fi
  podman rm -f "$name" >/dev/null 2>&1 || :
  podman volume rm -f "$name" >/dev/null 2>&1 || :
  rm -rf -- "$secrets"
}
secrets=$(mktemp -d)
trap cleanup EXIT
# A fresh, empty volume of its own stands in for woowtechbot-data; it is removed again on exit.
podman volume create "$name" >/dev/null
# The HA image verification starts the add-on with fixture URLs for the two allow-listed Odoo MCP
# servers (unreachable here: there is no network). Give the Podman entry point the same settings the
# Podman way, as root-only secret files. The hosts are read from the module inside the image, so no
# host name is repeated here.
podman run --rm --network none --entrypoint node "$image" -e '
const { DEFINITIONS } = require("/opt/omb-addon/odoo-mcp-settings.cjs");
for (const [i, d] of DEFINITIONS.entries())
  console.log(`woowtechbot-${d.option.replaceAll("_", "-")} https://${d.host}/private_fixture_${"ab"[i]}/mcp`);
' | while read -r secret url; do
  [[ $secret =~ ^woowtechbot-[a-z-]+-odoo-mcp-url$ ]] || { echo "unexpected secret name $secret" >&2; exit 1; }
  (umask 077; printf '%s' "$url" >"$secrets/$secret")
done
fixtures=("$secrets"/woowtechbot-*)
[[ ${#fixtures[@]} == 2 && -f ${fixtures[0]} && -f ${fixtures[1]} ]] \
  || { echo 'expected two Odoo MCP fixture settings' >&2; exit 1; }
mounts=()
for f in "${fixtures[@]}"; do mounts+=(--mount "type=bind,src=$f,dst=/run/secrets/${f##*/},ro"); done
# Start the image the way the Quadlet unit does: entry.cjs checks the example settings, writes the
# options to the tmpfs and runs the add-on's own supervisor, which starts the server on 8799.
podman run -d --name "$name" --network none \
  --pids-limit 4096 --cpus 2 --memory 4g --memory-swap 4g --shm-size 512m \
  --volume "$name:/data" --tmpfs /run/woowtechbot:rw,mode=0700,size=1m \
  --env-file "$REPO/config/woowtechbot.env.example" "${mounts[@]}" -e OMB_CONTROL_PLANE_URL= \
  -e OMB_DISABLE_MODEL_MANIFEST_FETCH=1 -e OMB_DISABLE_MODEL_CATALOG_FETCH=1 "$image" >/dev/null
podman exec "$name" node -e "(async()=>{for(let i=0;i<480;i++){try{if((await fetch('http://127.0.0.1:8799/api/health')).ok)return;}catch{} await new Promise(r=>setTimeout(r,250));}process.exit(1)})()" \
  || { podman logs --tail 60 "$name" >&2 || :; echo 'server did not become healthy' >&2; exit 1; }
# The same four calls, users and environment as the HA image verification.
as_app=(podman exec -i --user 1001:1001)
data=(-e HOME=/data -e OMB_DATA_DIR=/data/.openmausbot)
timeout 90 "${as_app[@]}" "$name" /bin/bash -lc 'python3 -' <"$generate"
timeout 10 "${as_app[@]}" "$name" /bin/bash -c 'umask 077; cat > /tmp/generate.py' <"$generate"
timeout 250 "${as_app[@]}" "${data[@]}" "$name" node --input-type=module <"$deliver"
timeout 510 "${as_app[@]}" "${data[@]}" -e FILE_DELIVERY_CREATE=1 -e FILE_DELIVERY_RICH=1 "$name" \
  node --input-type=module <"$deliver"
state=$(podman inspect --format '{{.State.Status}} oom={{.State.OOMKilled}}' "$name")
[[ $state == 'running oom=false' ]] || { echo "container state after the smokes: $state" >&2; exit 1; }
echo "file generation and delivery smokes of HA ${commit:0:12} passed on the Podman image; scripted model only"
