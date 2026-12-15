#!/usr/bin/env bash
set -euo pipefail

repo=$(cd "$(dirname "$0")/.." && pwd)
image=${1:-localhost/woowtechbot-file-delivery:test}
container="woow-file-attachments-test-$$"
cleanup() { podman rm -f "$container" >/dev/null 2>&1 || true; }
trap cleanup EXIT

podman run -d --name "$container" --network none \
  --tmpfs /data:rw,size=512m --tmpfs /run/woowtechbot:rw,mode=0700,size=1m \
  -e OMB_TEST_INTERNAL_CAPABILITY_KEY=isolated-test-only "$image" >/dev/null
podman exec -i "$container" python3 - < "$repo/tests/file-attachments-image.py"
