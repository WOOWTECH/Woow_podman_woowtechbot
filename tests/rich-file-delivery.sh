#!/usr/bin/env bash
# Final HA smoke input must be supplied explicitly with its delivered SHA-256.
# This runs only disposable, network-disabled candidates, never an installed bot.
set -euo pipefail
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
image=${1:?supply an immutable locally built rich candidate image ID}
smoke=${2:?supply the final HA file-delivery smoke script}
smoke_sha=${3:?supply its verified delivery SHA-256}
[[ $# == 3 && $image =~ ^sha256:[0-9a-f]{64}$ && $smoke_sha =~ ^[0-9a-f]{64}$ ]] || exit 1
[[ -f $smoke && ! -L $smoke ]] || exit 1
actual_sha=$(sha256sum -- "$smoke")
[[ ${actual_sha%% *} == "$smoke_sha" ]] || { echo 'HA smoke hash mismatch' >&2; exit 1; }
actual_id=$(podman image inspect --format '{{.Id}}' "$image")
[[ ${actual_id#sha256:} == "${image#sha256:}" ]] || exit 1
[[ $(podman image inspect --format '{{index .Config.Labels "io.woowtech.candidate"}}' "$image") == isolated-rich ]] \
  || { echo 'expected isolated rich candidate image' >&2; exit 1; }
name="wtb-rich-candidate-$(python3 -c 'import uuid; print(uuid.uuid4().hex[:12])')"
cleanup() { podman rm -f "$name" >/dev/null 2>&1 || :; }
trap cleanup EXIT
start_clean() {
  cleanup
  podman run -d --name "$name" --network none --read-only --cap-drop ALL \
    --security-opt no-new-privileges --pids-limit 256 --cpus 2 --memory 2g --memory-swap 2g \
    --user 1001:1001 --mount type=tmpfs,destination=/data,tmpfs-mode=1777,tmpfs-size=536870912 \
    --mount type=tmpfs,destination=/tmp,tmpfs-mode=1777,tmpfs-size=536870912 \
    -e HOME=/data -e OMB_DATA_DIR=/data/.openmausbot -e OMB_PORT=8799 \
    -e OMB_CONTROL_PLANE_URL= -e OMB_DISABLE_MODEL_MANIFEST_FETCH=1 \
    -e OMB_DISABLE_MODEL_CATALOG_FETCH=1 --entrypoint node "$image" \
    /app/dist-server/index.js >/dev/null
  podman exec "$name" node -e "(async()=>{for(let i=0;i<120;i++){try{if((await fetch('http://127.0.0.1:8799/api/health')).ok)return;}catch{} await new Promise(r=>setTimeout(r,250));}process.exit(1)})()"
}
# Independently check that the packaged speech executable, libraries and voice
# data work for both languages before the HTTP generation fixture runs.
start_clean
podman exec -i "$name" python3 - <<'PY'
import os, subprocess, tempfile, wave
with tempfile.TemporaryDirectory(prefix='wtb-voice-', dir='/tmp') as work:
    for voice, text in [('cmn', '你好，歡迎'), ('en', 'Hello and welcome')]:
        path = os.path.join(work, voice + '.wav')
        subprocess.run(['espeak-ng', '-v', voice, '-w', path, text], check=True, timeout=30)
        with wave.open(path, 'rb') as audio:
            assert audio.getnframes() > audio.getframerate() // 4
            assert any(audio.readframes(audio.getnframes()))
print('packaged Mandarin and English speech synthesis passed')
PY
podman exec -i "$name" /bin/sh -c 'umask 077; cat > /tmp/generate.py' < "$root/tests/file-generation-candidate.py"
timeout 250 podman exec -i -e FILE_DELIVERY_GENERATOR=/tmp/generate.py "$name" node --input-type=module < "$smoke"
start_clean
timeout 510 podman exec -i -e FILE_DELIVERY_CREATE=1 -e FILE_DELIVERY_RICH=1 "$name" node --input-type=module < "$smoke"
echo 'isolated rich generation, preview/copy and attachment fixture passed; scripted model only'
