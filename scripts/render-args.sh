# shellcheck shell=bash
# scripts/render-args.sh: values computed from ~/.config/woowtechbot/woowtechbot.env. Sourced by
# scripts/install.sh and tests/dryrun.sh, so CI renders exactly what a host gets.
#
# render_args <envfile> [image-id]: QL_ENV is already loaded from <envfile>; sets RENDER_ARGS=(KEY=VALUE...)
# and validates the values that are rendered straight from the env file. Without an image ID the unit
# starts the version tag (CI and dry runs). With the 64-hex ID of the image that install.sh has verified
# it starts exactly that image (Image=sha256:<id>), so a tag that is moved later cannot change it.
#
# Secret= lines are rendered for the optional credentials that are set as podman secrets on this
# host (mounted root-only: the bots run as the image's maus user and must not read them). The
# test-only knob WTB_RENDER_ASSUME_SECRETS=all renders every line without asking podman, so CI can
# check the syntax; on a host, a secret that does not exist would stop the container from starting.

# wtb_secret_present <name>: the podman secret exists and holds a value someone set. The Cockpit
# settings page (config/settings.json, scripts/lib/woow_app_settings.py) never deletes a credential:
# clearing one replaces it with a random placeholder labelled io.woowtech.placeholder=true. That
# counts as not set here, so neither a Secret= line, install.sh's settings check nor
# scripts/secret.sh list takes it for a credential. Reads the label only, never the value.
wtb_secret_present() {
  local placeholder
  placeholder=$(podman secret inspect --format '{{index .Spec.Labels "io.woowtech.placeholder"}}' "$1" 2>/dev/null) \
    || return 1
  [[ $placeholder != true ]]
}

# wtb_secret_state <name>: the same rule as wtb_secret_present, for a caller that must not take a
# podman failure for "not set" (the cold backup: a real secret left out by mistake would be missing
# from the backup, and scripts/restore.sh --with-secrets removes the secrets a backup does not list).
# Prints absent (no such secret), placeholder (see above) or set (a secret that holds a value someone
# set); prints nothing and returns 1 when podman cannot say. Reads the label only, never the value.
wtb_secret_state() {
  local rc=0 placeholder
  podman secret exists "$1" >/dev/null 2>&1 || rc=$?
  case $rc in
    0) ;;
    1) printf 'absent'; return 0 ;;
    *) return 1 ;;
  esac
  placeholder=$(podman secret inspect --format '{{index .Spec.Labels "io.woowtech.placeholder"}}' "$1" 2>/dev/null) \
    || return 1
  if [[ $placeholder == true ]]; then printf 'placeholder'; else printf 'set'; fi
}

# The installer knobs and their defaults: a knob that is missing or empty in the env file uses these,
# so an env file with every value empty still installs (config/woowtechbot.env.example shows the same).
declare -gA WTB_KNOB_DEFAULTS=([WOOW_WTB_BIND]=127.0.0.1 [WOOW_WTB_PORT]=18799 [WOOW_WTB_PUBLISHED_PORT]=18781
  [WOOW_WTB_MEMORY]=4g [WOOW_WTB_CPUS]=2 [WOOW_WTB_PIDS_LIMIT]=4096)

# wtb_knob <KEY>: the knob from QL_ENV, or its default when it is missing or empty.
wtb_knob() {
  local value
  value=$(ql_env_get "$1" "")
  printf '%s' "${value:-${WTB_KNOB_DEFAULTS[$1]}}"
}

render_args() {
  local bind port pport memory cpus pids prefix version image published secret lines='' image_id=${2:-}
  bind=$(wtb_knob WOOW_WTB_BIND)
  ql_assert_match WOOW_WTB_BIND "$bind" 'all|[0-9]{1,3}(\.[0-9]{1,3}){3}'
  port=$(wtb_knob WOOW_WTB_PORT)
  ql_assert_match WOOW_WTB_PORT "$port" '[1-9][0-9]{0,4}'
  ((port <= 65535)) || ql_die "WOOW_WTB_PORT: $port is not a TCP port"
  pport=$(wtb_knob WOOW_WTB_PUBLISHED_PORT)
  ql_assert_match WOOW_WTB_PUBLISHED_PORT "$pport" '[1-9][0-9]{0,4}'
  ((pport <= 65535)) || ql_die "WOOW_WTB_PUBLISHED_PORT: $pport is not a TCP port"
  ((pport != port)) || ql_die "WOOW_WTB_PUBLISHED_PORT must differ from WOOW_WTB_PORT"
  memory=$(wtb_knob WOOW_WTB_MEMORY)
  ql_assert_match WOOW_WTB_MEMORY "$memory" '[0-9]+[bkmgBKMG]?'
  cpus=$(wtb_knob WOOW_WTB_CPUS)
  ql_assert_match WOOW_WTB_CPUS "$cpus" '[0-9]+(\.[0-9]+)?'
  pids=$(wtb_knob WOOW_WTB_PIDS_LIMIT)
  ql_assert_match WOOW_WTB_PIDS_LIMIT "$pids" '[1-9][0-9]{2,5}'
  # "all" publishes on every address family (IPv4 and IPv6): omit the host IP.
  if [[ $bind == all ]]; then prefix=''; else prefix="$bind:"; fi
  version=$(<"$REPO/VERSION")
  image=localhost/woowtechbot-podman:$version
  if [[ -n $image_id ]]; then
    [[ $image_id =~ ^[0-9a-f]{64}$ ]] || ql_die "render_args: the image ID to pin is not 64 lowercase hex characters"
    image=sha256:$image_id
  fi
  published=''
  [[ -z $(ql_env_get WTB_PUBLISHED_URL "") ]] || published="PublishPort=$prefix$pport:8081"
  for secret in woowtechbot-signin-relay-token woowtechbot-signin-access-client-secret \
    woowtechbot-apporo-odoo-mcp-url woowtechbot-woow-prod-odoo-mcp-url \
    woowtechbot-android-push-credential; do
    if [[ $(ql_env_get WTB_RENDER_ASSUME_SECRETS "") == all ]] || wtb_secret_present "$secret"; then
      lines+="Secret=$secret,type=mount,uid=0,gid=0,mode=0400"$'\n'
    fi
  done
  # shellcheck disable=SC2034 # RENDER_ARGS is read by the caller
  RENDER_ARGS=("WTB_IMAGE=$image" "WTB_PUBLISH=$prefix$port" "WTB_PUBLISH_PUBLISHED=$published"
    "WTB_SECRET_LINES=${lines%$'\n'}" "WOOW_WTB_MEMORY=$memory" "WOOW_WTB_CPUS=$cpus" "WOOW_WTB_PIDS_LIMIT=$pids")
}
