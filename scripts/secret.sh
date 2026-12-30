#!/usr/bin/env bash
# scripts/secret.sh: the optional Cloudflare Tunnel tokens, kept as podman secrets (never in the env
# file, argv, logs or the data volume). A token goes to its connector only, never to the bot.
#
#   scripts/secret.sh list           which secrets are set (never their values); a placeholder the
#                                    Cockpit settings page leaves when it clears one counts as unset
#   scripts/secret.sh set <name>     read the value from stdin (hidden when typed on a terminal)
#   scripts/secret.sh clear <name>   remove it
#
#   names: tunnel-token                  Cloudflare Tunnel token for the bot's own connector (optional)
#          apps-tunnel-token             the same for a separate published-site tunnel (optional)
#
#   left from settings removed in 0.1.14-1 (list and clear only; nothing reads them any more):
#          signin-relay-token signin-access-client-secret apporo-odoo-mcp-url woow-prod-odoo-mcp-url
#          android-push-credential
#
# Then run scripts/install.sh again: it starts the connector when its token is set and removes it when
# the token is cleared, without restarting the bot.
# shellcheck source-path=SCRIPTDIR
set -euo pipefail
REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
# shellcheck source=lib/quadlet-lib.sh
. "$REPO/scripts/lib/quadlet-lib.sh"
# shellcheck source=common.sh
. "$REPO/scripts/common.sh"
# shellcheck source=render-args.sh
. "$REPO/scripts/render-args.sh"

usage() { sed -n '2,18p' "$0"; }
command=${1:-}
name=${2:-}
case $command in
  list | set | clear) ;;
  -h | --help | '') usage; exit 0 ;;
  *) ql_die "unknown command $command (see --help)" ;;
esac
ql_require_rootless

if [[ $command == list ]]; then
  for s in "${WTB_TUNNEL_SECRETS[@]}"; do
    if wtb_secret_present "$s"; then printf 'set    %s\n' "${s#woowtechbot-}"; else printf 'unset  %s\n' "${s#woowtechbot-}"; fi
  done
  # a credential of a removed setting is listed only while it is still there, so it can be cleared
  for s in "${WTB_RETIRED_SECRETS[@]}"; do
    if podman secret exists "$s" >/dev/null 2>&1; then printf 'unused %s (setting removed in 0.1.14-1; clear it when no longer needed)\n' "${s#woowtechbot-}"; fi
  done
  exit 0
fi

secret=woowtechbot-$name
if printf '%s\n' "${WTB_RETIRED_SECRETS[@]}" | grep -qxF -- "$secret"; then
  [[ $command == clear ]] || ql_die "'$name' belongs to a setting removed in 0.1.14-1; it can only be cleared"
else
  printf '%s\n' "${WTB_TUNNEL_SECRETS[@]}" | grep -qxF -- "$secret" || ql_die "unknown secret name '$name' (see --help)"
fi
ql_lock "$APP"
if [[ $command == clear ]]; then
  if podman secret exists "$secret"; then
    podman secret rm "$secret" >/dev/null
    ql_info "removed $secret"
  else
    ql_info "$secret was not set"
  fi
else
  value=''
  if [[ -t 0 ]]; then
    read -r -s -p "value for $name (hidden): " value
    printf '\n' >&2
  else
    IFS= read -r value || [[ -n $value ]]
  fi
  [[ -n $value ]] || ql_die "empty value; nothing was changed"
  case $name in
    tunnel-token | apps-tunnel-token)
      # A pasted "cloudflared service install <token>" command is fine too: keep the token only.
      [[ $value =~ (eyJ[A-Za-z0-9+/_=-]{60,}) ]] || ql_die "that is not a Cloudflare Tunnel token; nothing was changed"
      value=${BASH_REMATCH[1]}
      printf '%s' "$value" | base64 -d 2>/dev/null | grep -qE '"t":"[0-9a-f-]{36}"' \
        || ql_die "that is not a Cloudflare Tunnel token; nothing was changed" ;;
  esac
  # shellcheck disable=SC2034 # read by ql_secret_ensure through env:WTB_SECRET_VALUE
  WTB_SECRET_VALUE=$value
  unset value
  ql_secret_ensure "$secret" env:WTB_SECRET_VALUE --update
  unset WTB_SECRET_VALUE
fi
# A leftover credential of a removed setting is read by nothing: clearing it needs no restart.
if printf '%s\n' "${WTB_RETIRED_SECRETS[@]}" | grep -qxF -- "$secret"; then exit 0; fi
# The unit may not change (the Secret= line can already be there), so ask for the restart of the
# connector, when it is installed.
unit=${secret%-token}.service
if [[ -f $(app_state_dir)/manifest && $command == set ]] && grep -q "/${unit%.service}.container$" "$(app_state_dir)/manifest"; then
  ql_mark_changed "$APP" "$unit"
fi
ql_info "run scripts/install.sh to apply it"
