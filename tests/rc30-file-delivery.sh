#!/usr/bin/env bash
# Only isolated candidate images: no host ports, credentials, persistent data or network.
set -euo pipefail
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
image=${1:?supply the locally built candidate image ID}
[[ $image =~ ^sha256:[0-9a-f]{64}$ ]] || { echo 'expected immutable local image ID' >&2; exit 1; }
actual_id=$(podman image inspect --format '{{.Id}}' "$image")
[[ ${actual_id#sha256:} == "${image#sha256:}" ]] || exit 1
[[ $(podman image inspect --format '{{index .Config.Labels "io.woowtech.candidate"}}' "$image") == isolated-rc30 ]] || { echo 'expected isolated rc.30 candidate image' >&2; exit 1; }
name="wtb-file-candidate-$(python3 -c 'import uuid; print(uuid.uuid4().hex[:12])')"
cleanup() { podman rm -f "$name" >/dev/null 2>&1 || :; }
trap cleanup EXIT
start_clean() {
  cleanup
  podman run -d --name "$name" --network none --read-only --cap-drop ALL \
    --security-opt no-new-privileges --pids-limit 256 --cpus 2 --memory 2g \
    --user 1001:1001 --mount type=tmpfs,destination=/data,tmpfs-mode=1777,tmpfs-size=268435456 \
    --mount type=tmpfs,destination=/tmp,tmpfs-mode=1777,tmpfs-size=268435456 \
    -e HOME=/data -e OMB_DATA_DIR=/data/.openmausbot -e OMB_PORT=8799 \
    -e OMB_CONTROL_PLANE_URL= -e OMB_DISABLE_MODEL_MANIFEST_FETCH=1 \
    -e OMB_DISABLE_MODEL_CATALOG_FETCH=1 --entrypoint node "$image" \
    /app/dist-server/index.js >/dev/null
  podman exec "$name" node -e "(async()=>{for(let i=0;i<120;i++){try{if((await fetch('http://127.0.0.1:8799/api/health')).ok)return;}catch{} await new Promise(r=>setTimeout(r,250));}process.exit(1)})()"
}
start_clean
podman exec -i "$name" /bin/sh -c 'umask 077; cat > /tmp/generate.py' < "$root/tests/file-generation-candidate.py"
timeout 250 podman exec -i -e FILE_DELIVERY_GENERATOR=/tmp/generate.py "$name" node --input-type=module < "$root/tests/file-delivery-candidate.mjs"
start_clean
timeout 250 podman exec -i -e FILE_DELIVERY_CREATE=1 "$name" node --input-type=module < "$root/tests/file-delivery-candidate.mjs"
echo 'isolated Podman file generation and attachment checks passed'
