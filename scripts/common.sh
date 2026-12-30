# shellcheck shell=bash disable=SC2034 # the settings are read by the scripts that source this file
# scripts/common.sh: settings and helpers shared by this repo's scripts. Sourced after
# scripts/lib/quadlet-lib.sh (which is vendored and must not be edited). This file is repo-owned;
# the helpers below the settings block are the same as in Woow_podman_opendesign, Woow_podman_emqx,
# Woow_podman_hermes and Woow_podman_odoo.

# ---- per-repo settings ------------------------------------------------------------------------
APP=woowtechbot
PODMAN_MIN=4.9
ENV_EXAMPLE=$REPO/config/$APP.env.example
ENV_FILE=$HOME/.config/$APP/$APP.env
BACKUP_ROOT=$HOME/.local/share/woow-backups/$APP
# container:unit pairs the units create (legacy-collision guard)
CONTAINERS=("woowtechbot:woowtechbot.service" "woowtechbot-tunnel:woowtechbot-tunnel.service"
  "woowtechbot-apps-tunnel:woowtechbot-apps-tunnel.service")
# env keys allowed to carry user-supplied credentials (ERE on the whole key; empty = none):
# every credential of this app is a podman secret (scripts/secret.sh).
ENV_CREDENTIAL_ALLOW=''
# Keep the local config ID separate from the GHCR manifest digest in config/ha-base.json.
# The offline build uses this immutable ID. See docs/rc33-base.md.
WTB_BASE_TAG=verified-ha-import:0.1.13
WTB_BASE_IMAGE=sha256:500733ded6faf345ec9a7278990ff97aef4d9c89184db6e51da467e3b7a3397b
# the local image: one tag per repo VERSION, so an upgrade keeps the previous image for rollback
WTB_VERSION=$(cat "$REPO/VERSION")
WTB_IMAGE=localhost/woowtechbot-podman:$WTB_VERSION
# Credentials of settings removed in 0.1.14-1 (the trim to seven settings): the sign-in mail relay
# token and its Cloudflare Access secret, the two Odoo MCP private URLs and the Android push
# credential. The container no longer mounts or reads them. They stay known so that a host's leftover
# secrets can be listed and cleared (scripts/secret.sh), a backup made by an older version still
# verifies and restores (scripts/backup-lib.sh keeps them as they are), and uninstall --purge removes
# them. Nothing deletes them on its own.
WTB_RETIRED_SECRETS=(woowtechbot-signin-relay-token woowtechbot-signin-access-client-secret
  woowtechbot-apporo-odoo-mcp-url woowtechbot-woow-prod-odoo-mcp-url
  woowtechbot-android-push-credential)
# Optional Cloudflare Tunnel connectors (quadlet/optional/<name>.container), each installed only when
# its token secret <name>-token exists. The bot's container never gets these secrets.
WTB_TUNNELS=(woowtechbot-tunnel woowtechbot-apps-tunnel)
WTB_TUNNEL_SECRETS=("${WTB_TUNNELS[@]/%/-token}")
# ------------------------------------------------------------------------------------------------
export QL_APP=$APP

app_state_dir() { printf '%s/%s' "${QL_STATE_ROOT:-$HOME/.local/state/woow-quadlet}" "$APP"; }

# app_env_keys <file>: the KEY names a KEY=VALUE file defines
app_env_keys() { sed -nE 's/^([A-Za-z_][A-Za-z0-9_]*)=.*/\1/p' "$1"; }

# app_is_credential_key <KEY>: names whose values are credentials
app_is_credential_key() { [[ $1 =~ (PASSWORD|PASSWD|SECRET|TOKEN|_KEY)$ ]]; }

# app_apply_sets KEY=VALUE...: store per-host settings (install.sh --set) in the env file. Only keys
# the example defines are accepted, and never credentials (they would end up in argv and history).
app_apply_sets() {
  local kv k
  for kv in "$@"; do
    [[ $kv == *=* ]] || ql_die "--set $kv: expected KEY=VALUE"
    k=${kv%%=*}
    [[ $k =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || ql_die "--set $kv: invalid key"
    app_env_keys "$ENV_EXAMPLE" | grep -qxF -- "$k" || ql_die "--set $k: not a setting in ${ENV_EXAMPLE##*/}"
    if app_is_credential_key "$k"; then
      ql_die "--set $k: put credentials into $ENV_FILE with an editor, not on the command line"
    fi
    if [[ ! -f $ENV_FILE && ${QL_DRY_RUN:-0} == 1 ]]; then
      ql_info "[dry-run] would set $k in $ENV_FILE"
      continue
    fi
    ql_env_set "$ENV_FILE" "$k" "${kv#*=}"
    # ql_env_set already says "[dry-run] would set" when nothing is written
    [[ ${QL_DRY_RUN:-0} == 1 ]] || ql_info "set $k in $ENV_FILE"
  done
}

# app_env_load: load the env file (the example when --dry-run runs before the file exists) into
# QL_ENV. Sets RENDER_ENV to the file that was loaded.
app_env_load() {
  if [[ -f $ENV_FILE ]]; then
    ql_env_load "$ENV_FILE"
    RENDER_ENV=$ENV_FILE
  else
    QL_ENV_MODE_CHECK=0 ql_env_load "$ENV_EXAMPLE"
    RENDER_ENV=$ENV_EXAMPLE
  fi
}

# app_env_overlay KEY=VALUE...: apply --set values to QL_ENV as well, so a --dry-run (which does not
# write the env file) renders what a real run would.
app_env_overlay() {
  local kv
  for kv in "$@"; do QL_ENV[${kv%%=*}]=${kv#*=}; done
}

# app_refuse_env_secrets: generated credentials live in podman secrets, never in the env file.
app_refuse_env_secrets() {
  local k
  for k in "${QL_ENV_KEYS[@]}"; do
    app_is_credential_key "$k" || continue
    [[ -n ${QL_ENV[$k]} ]] || continue
    if [[ -n $ENV_CREDENTIAL_ALLOW && $k =~ ^($ENV_CREDENTIAL_ALLOW)$ ]]; then continue; fi
    ql_die "$ENV_FILE sets $k. Generated credentials live in podman secrets (see README, Secrets); remove the line and run again"
  done
}

# The env file is not a unit, so Quadlet cannot see that it changed. Remember a hash of the lines
# the container reads (comments and the WOOW_* installer knobs are left out: their effect already
# shows up in the rendered units) and restart the container when it differs.
_app_env_sha_file() { printf '%s/applied-env.sha256' "$(app_state_dir)"; }
_app_env_sha() {
  local s
  s=$({ grep -vE '^(WOOW_|#|[[:space:]]*$)' "$ENV_FILE" || true; } | sha256sum) && printf '%s' "${s%% *}"
}
app_env_changed() {
  local want
  [[ -f $ENV_FILE ]] || return 1
  want=$(cat "$(_app_env_sha_file)" 2>/dev/null || true)
  [[ $(_app_env_sha) != "$want" ]]
}
app_env_record() {
  [[ ${QL_DRY_RUN:-0} == 1 || ! -f $ENV_FILE ]] && return 0
  mkdir -p "$(app_state_dir)" && printf '%s\n' "$(_app_env_sha)" >"$(_app_env_sha_file)"
}

# app_record_package_dir: the Cockpit settings page (Tools > Applications > woowtechbot > Settings)
# finds this checkout through ~/.config/woowtechbot/package-dir and runs its scripts/settings.py as
# this user (config/settings.json lists the settings). One line, the absolute path, mode 0600.
app_record_package_dir() {
  local file=${ENV_FILE%/*}/package-dir
  if [[ ${QL_DRY_RUN:-0} == 1 ]]; then
    ql_info "[dry-run] would record this checkout in $file"
    return 0
  fi
  [[ -d ${file%/*} ]] || return 0
  if ! { (umask 077 && printf '%s\n' "$REPO" >"$file.tmp") && mv -f -- "$file.tmp" "$file"; }; then
    rm -f -- "$file.tmp"
    ql_warn "cannot write $file; the Cockpit settings page will not find this checkout"
  fi
}

# app_secret_read <name>: print a podman secret's value on stdout. Capture it; never echo it.
app_secret_read() { podman secret inspect --showsecret --format '{{.SecretData}}' "$1" 2>/dev/null; }

# app_guard_containers: a same-named container that Quadlet does not manage would be deleted by
# `podman run --replace`; refuse, and print the rename command.
app_guard_containers() {
  local c
  for c in "${CONTAINERS[@]}"; do ql_check_container_collision "${c%%:*}" "${c#*:}"; done
}

# app_wait_healthy <container> <timeout_s> <unit>: health gate that points at the logs on failure
app_wait_healthy() {
  ql_wait_container_healthy "$1" "$2" || ql_die "$1 did not become healthy; see: journalctl --user -u $3 -n 100"
}

# app_local_host <bind>: the address this host uses to reach a port published on <bind>
app_local_host() {
  case $1 in all | 0.0.0.0 | '') printf '127.0.0.1' ;; *) printf '%s' "$1" ;; esac
}

# app_confirm <word> <yes 0|1> <what>: require typing <word> unless --yes (or --dry-run)
app_confirm() {
  local word=$1 yes=$2 what=$3 answer
  ((yes)) && return 0
  [[ ${QL_DRY_RUN:-0} == 1 ]] && return 0
  [[ -t 0 ]] || ql_die "$what; add --yes to confirm non-interactively"
  read -r -p "Type '$word' to confirm ($what): " answer
  [[ $answer == "$word" ]] || ql_die "aborted; nothing was changed"
}

# app_new_backup_dir <label>: create a private directory under $BACKUP_ROOT and print its path
app_new_backup_dir() {
  local d i=2
  (umask 077 && mkdir -p -- "$BACKUP_ROOT") || ql_die "cannot create $BACKUP_ROOT"
  chmod 700 "$BACKUP_ROOT"
  d=$BACKUP_ROOT/$1-$(date +%Y%m%d-%H%M%S)
  while [[ -e $d ]]; do d=$BACKUP_ROOT/$1-$(date +%Y%m%d-%H%M%S)-$i; i=$((i + 1)); done
  (umask 077 && mkdir -- "$d") || ql_die "cannot create $d"
  printf '%s' "$d"
}

# app_checksums <dir>: SHA256SUMS for every file in <dir> (relative paths)
app_checksums() {
  (cd -- "$1" && umask 077 && find . -type f ! -name 'SHA256SUMS*' -printf '%P\0' | LC_ALL=C sort -z \
    | xargs -0 -r sha256sum -- >SHA256SUMS.partial && mv -f SHA256SUMS.partial SHA256SUMS) \
    || ql_die "cannot write checksums in $1"
}

# app_snapshot <dir>: save every installed file of the app plus its manifest (upgrade rollback)
app_snapshot() {
  local dir=$1 mf
  mf="$(app_state_dir)/manifest"
  (umask 077 && mkdir -p -- "$dir") || ql_die "cannot create $dir"
  if [[ ! -f $mf ]]; then
    ql_warn "$APP has no installed files recorded; nothing to snapshot"
    return 0
  fi
  cp -p -- "$mf" "$dir/manifest"
  awk '{ sub(/^[^ ]+  /, ""); print }' "$mf" >"$dir/files.list"
  (umask 077 && tar -cPf "$dir/files.tar" -T "$dir/files.list") || ql_die "cannot snapshot the installed files"
  ql_info "saved the installed units in $dir"
}

# app_snapshot_restore <dir>: put the snapshot back (files and manifest), remove files that a failed
# run added, daemon-reload. Returns 1 when there is nothing to restore.
app_snapshot_restore() {
  local dir=$1 mf p u
  mf="$(app_state_dir)/manifest"
  [[ -f $dir/manifest && -f $dir/files.tar ]] || { ql_warn "no snapshot in $dir"; return 1; }
  if [[ -f $mf ]]; then
    while read -r _ p; do
      [[ -n $p ]] || continue
      grep -qxF -- "$p" "$dir/files.list" && continue
      # A unit the failed run added must stop while its file still exists: a sidecar left running in
      # the daemon's network namespace keeps the daemon's container from being replaced.
      u=$(ql_unit_for "$p")
      [[ -z $u ]] || systemctl --user stop "$u" >/dev/null 2>&1 || true
      rm -f -- "$p"
    done <"$mf"
  fi
  tar -xPf "$dir/files.tar" || return 1
  cp -p -- "$dir/manifest" "$mf" || return 1
  rm -f -- "$(app_state_dir)/pending-restart"
  systemctl --user daemon-reload
}
