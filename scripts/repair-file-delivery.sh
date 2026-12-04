#!/usr/bin/env bash
# Repair only the known obsolete Podman file-delivery skill on the running host.
set -euo pipefail
repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
podman exec -i --user maus woowtechbot node - < "$repo/scripts/repair-file-delivery.cjs"
