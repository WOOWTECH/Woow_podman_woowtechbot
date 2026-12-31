#!/usr/bin/env bash
# scripts/uninstall.sh: remove the woowtechbot Quadlet units. Keeps all data by default.
#
#   scripts/uninstall.sh                  stop and remove the units; keep the data volume (bots,
#                                         sessions, Claude Code / Codex logins, published apps),
#                                         the network, the secrets, the images and the settings
#   scripts/uninstall.sh --purge [--yes]  also delete the data volume, the network, the secrets and
#                                         ~/.config/woowtechbot, after a final backup of the volume
#   scripts/uninstall.sh --purge-images   also remove localhost/woowtechbot-podman:* (the HA base
#                                         image is left: it is large and an HA test may share it)
#   scripts/uninstall.sh --dry-run        report what would be removed
#
# --purge is the only way this repo deletes data. Backups are never deleted.
# shellcheck source-path=SCRIPTDIR
set -euo pipefail
REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
# shellcheck source=lib/quadlet-lib.sh
. "$REPO/scripts/lib/quadlet-lib.sh"
# shellcheck source=common.sh
. "$REPO/scripts/common.sh"

purge=0 yes=0 purge_images=0
while (($#)); do
  case $1 in
    --purge) purge=1 ;;
    --yes) yes=1 ;;
    --purge-images) purge_images=1 ;;
    --dry-run) export QL_DRY_RUN=1 ;;
    -h | --help) sed -n '2,13p' "$0"; exit 0 ;;
    *) ql_die "unknown option $1 (see --help)" ;;
  esac
  shift
done
ql_require_rootless
ql_lock "$APP"
if ((purge)); then
  app_confirm "$APP" "$yes" "--purge deletes the woowtechbot data (bots, sessions, model logins), network, secrets and settings"
  if [[ ${QL_DRY_RUN:-0} != 1 ]]; then
    final=$(app_new_backup_dir final)
    systemctl --user stop woowtechbot.service >/dev/null 2>&1 || true
    if podman volume exists woowtechbot-data; then ql_backup_volume woowtechbot-data "$final" >/dev/null; fi
    if [[ -f $ENV_FILE ]]; then install -m 600 -- "$ENV_FILE" "$final/${ENV_FILE##*/}"; fi
    app_checksums "$final"
    ql_info "final backup: $final"
  fi
  ql_uninstall_units "$APP" --purge
  if [[ ${QL_DRY_RUN:-0} == 1 ]]; then
    ql_info "[dry-run] --purge would also remove the podman secrets ${WTB_RETIRED_SECRETS[*]} ${WTB_TUNNEL_SECRETS[*]} and $HOME/.config/$APP"
  else
    for s in "${WTB_RETIRED_SECRETS[@]}" "${WTB_TUNNEL_SECRETS[@]}"; do podman secret rm "$s" >/dev/null 2>&1 || true; done
    rm -rf -- "$HOME/.config/$APP"
    ql_info "removed the secrets and $HOME/.config/$APP (a copy of the env file is in the final backup)"
  fi
else
  ql_uninstall_units "$APP"
  # The settings stay, but the Cockpit settings page must not offer them (and re-run install.sh from
  # them) for an app that is no longer installed; install.sh records the checkout again.
  if [[ ${QL_DRY_RUN:-0} != 1 ]]; then rm -f -- "$HOME/.config/$APP/package-dir"; fi
fi

if ((purge_images)); then
  if [[ ${QL_DRY_RUN:-0} == 1 ]]; then
    ql_info "[dry-run] would remove the localhost/woowtechbot-podman images"
  else
    mapfile -t imgs < <(podman images --filter reference='localhost/woowtechbot-podman' --format '{{.ID}}' | sort -u)
    ((${#imgs[@]} == 0)) || podman rmi -f "${imgs[@]}" >/dev/null 2>&1 || ql_warn "could not remove every local image"
    ql_info "removed ${#imgs[@]} local woowtechbot image(s); the base image $WTB_BASE_TAG is left"
  fi
fi
