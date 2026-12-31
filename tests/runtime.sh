#!/usr/bin/env bash
# tests/runtime.sh: the HA add-on's runtime verification (scripts/verify-image.sh in the add-on
# repo), run on the Podman path. Not for CI: it needs the built image. It touches nothing of the
# installed bot: a throwaway container without network and its own disposable /data. From 0.1.14-1 the
# Odoo MCP settings are gone: no read-only Odoo gateway may start and no podman secret is mounted.
#
#   tests/runtime.sh [image]     default: localhost/woowtechbot-podman:<VERSION>
# shellcheck source-path=SCRIPTDIR
# shellcheck disable=SC2016 # the single-quoted scripts run inside the container, not here
set -euo pipefail
REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
# shellcheck source=../scripts/lib/quadlet-lib.sh
. "$REPO/scripts/lib/quadlet-lib.sh"
# shellcheck source=../scripts/common.sh
. "$REPO/scripts/common.sh"
export QL_LOG_PREFIX=runtime
image=${1:-$WTB_IMAGE}
podman image exists "$image" || ql_die "$image is not built (run scripts/install.sh first)"

run=$(mktemp -d "${XDG_RUNTIME_DIR:-/tmp}/wtb-runtime.XXXXXX")
name="woowtechbot-runtime-${run##*.}"
volume="${name}-data"
cleanup() { podman rm -f "$name" >/dev/null 2>&1 || :; podman volume rm "$volume" >/dev/null 2>&1 || :; rm -rf "$run"; }
trap cleanup EXIT

podman volume create "$volume" >/dev/null
podman run -d --name "$name" --network none --cpus 2 --memory 3g --memory-swap 3g \
  --mount "type=volume,source=$volume,destination=/data" \
  --tmpfs /run/woowtechbot:rw,mode=0700,size=1m \
  -e OMB_CONTROL_PLANE_URL= -e OMB_DISABLE_MODEL_MANIFEST_FETCH=1 -e OMB_DISABLE_MODEL_CATALOG_FETCH=1 \
  "$image" >/dev/null

podman exec -i "$name" node --input-type=module <<'NODE'
import assert from 'node:assert/strict';
import { setTimeout } from 'node:timers/promises';
const base = 'http://127.0.0.1:8799';
let healthy = false;
for (let n = 0; n < 480; n++) {
  try { healthy = (await fetch(base + '/api/health')).ok; } catch {}
  if (healthy) break;
  await setTimeout(250);
}
assert(healthy, 'server did not become healthy');
// the Odoo MCP settings went in 0.1.14-1: neither read-only gateway listens, no managed entry is on
for (const port of [8093, 8094]) {
  let listening = true;
  try { await fetch(`http://127.0.0.1:${port}/healthz`, { signal: AbortSignal.timeout(2000) }); } catch { listening = false; }
  assert.equal(listening, false, `an Odoo MCP gateway listens on ${port}`);
}
const managed = await (await fetch(base + '/api/mcp/servers')).json();
for (const server of managed.servers.filter(item => /^ha_.*_odoo_ro$/.test(item.name))) {
  assert.equal(server.enabled, false, `${server.name} is enabled`);
}
const edition = await (await fetch(base + '/api/edition')).json();
assert.equal(edition.edition, 'oss');
const unpaired = await fetch('http://127.0.0.1:8080/api/config');
assert([401, 403].includes(unpaired.status), 'public edge admitted an unpaired request');
const forged = await fetch('http://127.0.0.1:8099/api/config', { headers: {
  'x-ingress-path': '/api/hassio_ingress/fake', origin: 'http://127.0.0.1',
} });
assert.equal(forged.status, 403, 'ingress edge admitted a non-Supervisor source');
const { execFileSync } = await import('node:child_process');
const versions = {};
for (const command of ['claude', 'codex']) versions[command] = execFileSync(command, ['--version'], { encoding: 'utf8', timeout: 15000 }).trim();
console.log(JSON.stringify({ healthy, gateways: [], edition: edition.edition, unpaired: unpaired.status, forgedIngress: forged.status, engines: versions }));
NODE

if podman exec "$name" sh -c 'ls -A /run/secrets 2>/dev/null | grep -q woowtechbot-'; then
  ql_die "a woowtechbot podman secret is mounted into the container"
fi
podman inspect --format 'runtime: state={{.State.Status}} oom={{.State.OOMKilled}}' "$name"
podman restart --time 30 "$name" >/dev/null
podman exec -i "$name" node --input-type=module <<'NODE'
import assert from 'node:assert/strict';
import { setTimeout as sleep } from 'node:timers/promises';
const base = 'http://127.0.0.1:8799';
let healthy = false;
for (let n = 0; n < 480; n++) {
  try { healthy = (await fetch(base + '/api/health')).ok; } catch {}
  if (healthy) break;
  await sleep(250);
}
assert(healthy, 'server did not become healthy after restart');
await sleep(2500);
const { servers } = await (await fetch(base + '/api/mcp/servers')).json();
for (const server of servers.filter(item => /^ha_.*_odoo_ro$/.test(item.name))) {
  assert.equal(server.enabled, false, `${server.name} was enabled on restart`);
}
console.log(JSON.stringify({ restartHealthy: true, odooMcpOff: true }));
NODE
ql_info "runtime checks passed"
