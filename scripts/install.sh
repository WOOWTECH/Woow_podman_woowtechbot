#!/usr/bin/env bash
# scripts/install.sh: install or update woowtechbot as a rootless Quadlet unit (podman >= 4.9,
# systemd --user, linger). Idempotent: a re-run with nothing changed restarts nothing.
#
#   scripts/install.sh [options]
#
#   --set KEY=VALUE    store a per-host setting in ~/.config/woowtechbot/woowtechbot.env first
#                      (repeatable), e.g. --set WTB_PUBLIC_URL=https://bot.example.com.
#                      Only keys of the example file; never credentials (use scripts/secret.sh).
#   --gh-auth          pull a private prebuilt image with the gh CLI's token (kept in a tmpfs file
#                      for the pull only, never in argv or on disk); otherwise `podman login ghcr.io`
#   --rebuild          rebuild localhost/woowtechbot-podman:<VERSION> even when it exists
#   --adopt-image REF  use a prebuilt image instead of pulling the base and building one: an image ID,
#                      a localhost/ name (podman load) or a registry reference, best name@sha256:DIGEST
#                      (private: --gh-auth or podman login). It is checked on this host first, without
#                      running anything from it: labels, base layers, the two Google files (size and
#                      SHA-256) and the Podman files; then the offline ACP check. Excludes --rebuild.
#   --review-first     on the first run, create the settings file and stop so it can be edited
#                      first (every setting is optional, so by default the first run goes on)
#   --accept-defaults  accepted for older scripts; continuing is the default now
#   --no-start         install the files and daemon-reload only
#   --restart          restart woowtechbot even when its units and settings look unchanged: a podman
#                      secret replaced with a new value changes neither (the Cockpit settings page passes it)
#   --dry-run          render and validate, report what would change, touch nothing
#
# Order: preflight -> settings -> guards -> render -> dry-run -> base image -> build (with
# --adopt-image: pull and check instead) -> settings check in a throwaway container -> install ->
# apply -> health.
# shellcheck source-path=SCRIPTDIR
set -euo pipefail
REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
# shellcheck source=lib/quadlet-lib.sh
. "$REPO/scripts/lib/quadlet-lib.sh"
# shellcheck source=common.sh
. "$REPO/scripts/common.sh"
# shellcheck source=render-args.sh
. "$REPO/scripts/render-args.sh"

sets=() gh_auth=0 rebuild=0 review=0 no_start=0 force_restart=0 adopt=0 adopt_ref=''
while (($#)); do
  case $1 in
    --set) (($# >= 2)) || ql_die "--set needs KEY=VALUE"; sets+=("$2"); shift ;;
    --set=*) sets+=("${1#--set=}") ;;
    --gh-auth) gh_auth=1 ;;
    --rebuild) rebuild=1 ;;
    --adopt-image) (($# >= 2)) || ql_die "--adopt-image needs an image reference"; adopt=1; adopt_ref=$2; shift ;;
    --adopt-image=*) adopt=1; adopt_ref=${1#--adopt-image=} ;;
    --review-first) review=1 ;;
    --accept-defaults) review=0 ;;
    --no-start) no_start=1 ;;
    --restart) force_restart=1 ;;
    --dry-run) export QL_DRY_RUN=1 ;;
    -h | --help) sed -n '2,28p' "$0"; exit 0 ;;
    *) ql_die "unknown option $1 (see --help)" ;;
  esac
  shift
done
dry=${QL_DRY_RUN:-0}

# Use the cached config ID when available. A public base must match both pinned digests.
wtb_pull_base() {
  local dir='' login graph free_kib
  if podman image exists "$WTB_BASE_IMAGE"; then
    if [[ $WTB_BASE_IMAGE == sha256:* && $dry != 1 ]]; then
      python3 -I "$REPO/scripts/fetch-ha-base.py" --verify-local || ql_die "cached HA base verification failed"
    fi
    return 0
  fi
  if [[ $WTB_BASE_IMAGE == sha256:* ]]; then
    [[ $dry == 1 ]] && { ql_info "[dry-run] requires verified local image $WTB_BASE_IMAGE"; return 0; }
    python3 "$REPO/scripts/fetch-ha-base.py" || ql_die "could not verify the HA base, see docs/rc33-base.md"
    podman image exists "$WTB_BASE_IMAGE" || ql_die "missing pinned config $WTB_BASE_IMAGE after pull"
    return 0
  fi
  if [[ $dry == 1 ]]; then ql_info "[dry-run] would pull $WTB_BASE_TAG ($WTB_BASE_IMAGE)"; return 0; fi
  graph=$(podman info --format '{{.Store.GraphRoot}}')
  free_kib=$(df -Pk -- "$graph" | awk 'NR == 2 { print $4 }')
  ((free_kib > 8 * 1024 * 1024)) || ql_die "less than 8 GiB free under $graph; the image needs about 6.6 GiB"
  local -a auth=()
  if ((gh_auth)); then
    command -v gh >/dev/null || ql_die "--gh-auth needs the gh CLI (gh auth login)"
    dir=$(mktemp -d "${XDG_RUNTIME_DIR:-/tmp}/$APP-pull.XXXXXX")
    chmod 700 "$dir"
    ql_cleanup pullauth rm -rf "$dir"
    login=$(gh api user --jq .login) || ql_die "gh is not logged in"
    gh auth token | podman login ghcr.io --authfile "$dir/auth.json" --username "$login" --password-stdin >/dev/null \
      || ql_die "podman login to ghcr.io with the gh token failed"
    auth=(--authfile "$dir/auth.json")
  fi
  ql_info "pulling $WTB_BASE_TAG (about 2.7 GB to download, 6.6 GiB on disk)"
  podman pull "${auth[@]}" "$WTB_BASE_IMAGE" >/dev/null \
    || ql_die "cannot pull $WTB_BASE_IMAGE: run 'podman login ghcr.io' with a read:packages token, or rerun with --gh-auth"
  [[ -z $dir ]] || rm -rf "$dir"
}

# wtb_build_image [--force]: build the local image; returns 0 when it built one.
wtb_build_image() {
  if [[ ${1:-} != --force ]] && podman image exists "$WTB_IMAGE"; then return 1; fi
  if [[ $dry == 1 ]]; then ql_info "[dry-run] would build $WTB_IMAGE"; return 1; fi
  local runtime_context graph image_id
  local -a archive_args=()
  mkdir -p "$REPO/.build" || ql_die 'cannot create the Antigravity build directory'
  runtime_context=$(mktemp -d "$REPO/.build/antigravity.XXXXXX") || ql_die 'cannot create the Antigravity temporary build context'
  ql_cleanup antigravity_context rm -rf -- "$runtime_context"
  ql_info 'downloading and verifying the official Antigravity runtime for the image'
  graph=$(podman info --format '{{.Store.GraphRoot}}') || ql_die 'cannot locate the Podman image store'
  if [[ -n ${WTB_ANTIGRAVITY_ARCHIVE:-} ]]; then archive_args=(--archive "$WTB_ANTIGRAVITY_ARCHIVE"); fi
  python3 "$REPO/scripts/prepare-antigravity.py" "$runtime_context" "$graph" "${archive_args[@]}" || ql_die 'Antigravity runtime preparation failed; image was not built'
  ql_info "building $WTB_IMAGE on $WTB_BASE_TAG"
  podman build --pull=never --network=none -f "$REPO/image/Containerfile" \
    --build-context "antigravity=$runtime_context" \
    --build-arg "BASE_IMAGE=$WTB_BASE_IMAGE" --build-arg "WTB_VERSION=$WTB_VERSION" \
    --iidfile "$runtime_context/image-id" "$REPO/image" >/dev/null || ql_die "building $WTB_IMAGE failed"
  image_id=$(cat "$runtime_context/image-id") || ql_die 'cannot read the built image ID'
  image_id=${image_id#sha256:}
  [[ $image_id =~ ^[0-9a-f]{64}$ ]] || ql_die 'the built image ID is invalid'
  wtb_check_antigravity "$image_id" "$runtime_context"
  wtb_record_verified_image "$image_id"
  podman tag "$image_id" "$WTB_IMAGE" || ql_die 'cannot tag the verified image'
  WTB_VERIFIED_IMAGE_ID=$image_id
  if ! rm -rf -- "$runtime_context"; then
    ql_warn 'could not remove the Antigravity temporary build context; cleanup will be retried at exit'
  fi
  return 0
}

# wtb_check_settings: the container's own check (the HA Supervisor schema and the add-on's
# validators) in a throwaway container without network, before any unit changes.
wtb_check_settings() {
  local s image=${1:-$WTB_IMAGE}
  # no podman secret: from 0.1.14-1 no setting of the bot's container is a credential
  local -a args=(--rm --network=none --env-file "$ENV_FILE" --tmpfs "/run/woowtechbot:rw,mode=0700,size=1m")
  # A dry run does not write the --set values to the env file; the check must see them all the same.
  if ((dry)); then
    for s in "${sets[@]}"; do args+=(-e "$s"); done
  fi
  podman run "${args[@]}" "$image" node /opt/woowtechbot-podman/entry.cjs --check >/dev/null \
    || ql_die "the settings were refused (see the lines above); nothing was installed"
}

# Verify the newly built image's actual runtime without network, credentials, or the data volume.
wtb_check_antigravity() {
  local image_id=$1 runtime_context=$2 container_id=''
  if ! timeout --signal=TERM --kill-after=10 120 podman run --rm --network=none --read-only --user maus \
    --memory=1g --cpus=1 --pids-limit=128 --cidfile "$runtime_context/probe.cid" \
    --tmpfs /tmp:rw,mode=1777,size=1g --entrypoint node "$image_id" \
    /opt/woowtechbot-podman/antigravity-check.cjs; then
    if [[ -f $runtime_context/probe.cid ]]; then
      container_id=$(cat "$runtime_context/probe.cid") || container_id=''
      if [[ $container_id =~ ^[0-9a-f]{64}$ ]]; then
        timeout 15 podman stop --time=5 "$container_id" >/dev/null 2>&1 \
          || ql_warn "could not stop disposable Antigravity probe $container_id; it may already have exited, check it"
        timeout 15 podman rm "$container_id" >/dev/null 2>&1 \
          || ql_warn "could not remove disposable Antigravity probe $container_id; it may already have been removed, check it"
      fi
    fi
    ql_die 'Antigravity runtime validation failed; the existing image tag was not changed'
  fi
}

# This local receipt prevents accidental use of unverified images. A process
# with the same host UID can alter the checkout, the receipt and Podman store.
wtb_record_verified_image() {
  local image_id=$1 dir receipt_tmp
  dir=$(app_state_dir)/verified-images
  mkdir -p "$dir" || ql_die 'cannot create the image verification directory'
  [[ -d $dir && ! -L $dir && -O $dir ]] || ql_die 'image verification directory is not owned by this user'
  chmod 700 "$dir" || ql_die 'cannot protect the image verification directory'
  receipt_tmp=$(mktemp "$dir/.receipt.XXXXXX") || ql_die 'cannot create the image verification receipt'
  ql_cleanup antigravity_receipt rm -f -- "$receipt_tmp"
  printf '%s\n' 'wtb-antigravity-image-v1' "$image_id" "$WTB_VERSION" "$WTB_BASE_IMAGE" > "$receipt_tmp" \
    || ql_die 'cannot write the image verification receipt'
  chmod 600 "$receipt_tmp" || ql_die 'cannot protect the image verification receipt'
  mv -f -- "$receipt_tmp" "$dir/$image_id" || ql_die 'cannot save the image verification receipt'
}

wtb_has_verified_image() {
  local image_id=$1 dir receipt expected mode
  dir=$(app_state_dir)/verified-images
  receipt=$dir/$image_id
  [[ -d $dir && ! -L $dir && -O $dir && -f $receipt && ! -L $receipt && -O $receipt ]] || return 1
  mode=$(stat -c '%a' "$receipt") || return 1
  [[ $mode == 600 ]] || return 1
  expected=$(printf '%s\n' 'wtb-antigravity-image-v1' "$image_id" "$WTB_VERSION" "$WTB_BASE_IMAGE")
  [[ $(cat "$receipt") == "$expected" ]]
}

# An existing tag may have been imported or built by another tool. Check its
# immutable ID before applying units rather than assuming the tag was vetted.
wtb_check_existing_antigravity() {
  local probe_context image_id current_id
  image_id=$(podman image inspect --format '{{.Id}}' "$WTB_IMAGE") || ql_die 'cannot inspect the existing image'
  image_id=${image_id#sha256:}
  [[ $image_id =~ ^[0-9a-f]{64}$ ]] || ql_die 'the existing image ID is invalid'
  wtb_has_verified_image "$image_id" || ql_die 'the existing image has no local verification receipt; run again with --rebuild, or with --adopt-image to check a prebuilt image'
  mkdir -p "$REPO/.build" || ql_die 'cannot create the Antigravity probe directory'
  probe_context=$(mktemp -d "$REPO/.build/antigravity-probe.XXXXXX") || ql_die 'cannot create the Antigravity probe directory'
  ql_cleanup antigravity_probe_context rm -rf -- "$probe_context"
  wtb_check_antigravity "$image_id" "$probe_context"
  current_id=$(podman image inspect --format '{{.Id}}' "$WTB_IMAGE") || ql_die 'cannot recheck the existing image'
  current_id=${current_id#sha256:}
  [[ $current_id == "$image_id" ]] || ql_die 'the image tag changed during validation; retry the installation'
  WTB_VERIFIED_IMAGE_ID=$image_id
  if ! rm -rf -- "$probe_context"; then
    ql_warn 'could not remove the Antigravity probe directory; cleanup will be retried at exit'
  fi
}

# wtb_pin_image <image-id>: render the units again so that they start the verified image by its ID.
# The version tag is only a name: anything that runs podman as this user can move it, and systemd
# resolves it again at every restart. The ID cannot move. Everything else is rendered from the same
# inputs as before; the pinned set must pass the same dry-run before it replaces the first render.
wtb_pin_image() {
  local image_id=$1 pinned=$WORK/out-pinned
  [[ $image_id =~ ^[0-9a-f]{64}$ ]] || ql_die 'cannot pin the units: the verified image ID is invalid'
  mkdir -- "$pinned" || ql_die 'cannot create the directory for the pinned units'
  render_args "$RENDER_ENV" "$image_id"
  ql_render "$WORK/src" "$RENDER_ENV" "$REPO/quadlet/render-vars" "$pinned" "${RENDER_ARGS[@]}"
  ql_dryrun "$pinned" --verify --ref-dir "$HOME/.config/containers/systemd" || {
    rm -rf -- "$pinned"
    ql_die 'the units pinned to the verified image failed the Quadlet dry-run; nothing was installed'
  }
  rm -rf -- "$WORK/out" || ql_die 'cannot replace the rendered units with the pinned ones'
  mv -- "$pinned" "$WORK/out" || ql_die 'cannot replace the rendered units with the pinned ones'
}

# wtb_image_ref_kind <ref>: prints how --adopt-image treats a reference and returns 0, or returns 1.
#   local     an image ID, or a localhost/ name (podman load): taken from the Podman store, never pulled
#   registry  <host>/<path>[:tag][@sha256:<digest>] on a registry host: pulled
# A bare name or a transport (docker://, oci-archive:, dir:) is refused, so that neither a
# registries.conf alias nor a file path decides which image gets installed.
wtb_image_ref_kind() {
  local ref=$1 domain path tag='(:[A-Za-z0-9_][A-Za-z0-9_.-]{0,127})?' digest='(@sha256:[0-9a-f]{64})?'
  domain='[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*(:[0-9]{1,5})?'
  path='[a-z0-9]+([._-]+[a-z0-9]+)*(/[a-z0-9]+([._-]+[a-z0-9]+)*)*'
  if [[ $ref =~ ^(sha256:)?[0-9a-f]{64}$ ]]; then printf 'local\n'; return 0; fi
  ((${#ref} <= 255)) || return 1
  [[ $ref =~ ^$domain/$path$tag$digest$ ]] || return 1
  case ${ref%%/*} in
    localhost) printf 'local\n' ;;
    *.* | *:*) printf 'registry\n' ;;
    *) return 1 ;;
  esac
}

wtb_bad_image_ref() {
  ql_die "--adopt-image: '$1' is not an image ID, a localhost/ name or a registry reference such as ghcr.io/ORG/NAME@sha256:DIGEST"
}

# wtb_pull_adopted <ref>: pull the image to adopt. A host with the pinned base already has most of its
# layers; one without needs room for all of it, and a full disk would stop the running bot too.
# With --gh-auth the token goes through stdin into a private file on the tmpfs, as in wtb_pull_base.
wtb_pull_adopted() {
  local ref=$1 dir='' login graph free_kib need
  local -a auth=()
  graph=$(podman info --format '{{.Store.GraphRoot}}') || ql_die 'cannot locate the Podman image store'
  free_kib=$(df -Pk -- "$graph" | awk 'NR == 2 { print $4 }')
  [[ $free_kib =~ ^[0-9]+$ ]] || ql_die "cannot read the free space under $graph"
  if podman image exists "$WTB_BASE_IMAGE"; then need=4; else need=12; fi
  ((free_kib > need * 1024 * 1024)) || ql_die "less than $need GiB free under $graph; free some space before adopting a prebuilt image"
  if ((gh_auth)); then
    command -v gh >/dev/null || ql_die "--gh-auth needs the gh CLI (gh auth login)"
    dir=$(mktemp -d "${XDG_RUNTIME_DIR:-/tmp}/$APP-adopt.XXXXXX") || ql_die 'cannot create the directory for the registry login'
    chmod 700 "$dir"
    ql_cleanup adopt_auth rm -rf -- "$dir"
    login=$(gh api user --jq .login) || ql_die "gh is not logged in"
    gh auth token | podman login ghcr.io --authfile "$dir/auth.json" --username "$login" --password-stdin >/dev/null \
      || ql_die "podman login to ghcr.io with the gh token failed"
    auth=(--authfile "$dir/auth.json")
  fi
  ql_info "pulling $ref"
  podman pull "${auth[@]}" "$ref" >/dev/null \
    || ql_die "cannot pull $ref: run 'podman login ghcr.io' with a read:packages token, or rerun with --gh-auth"
  [[ -z $dir ]] || rm -rf -- "$dir"
}

# wtb_remove_container <id>: remove a disposable container and its anonymous volumes; says nothing unless that fails.
wtb_remove_container() {
  podman rm --volumes --force --ignore "$1" >/dev/null || ql_warn "could not remove the disposable container $1; remove it with podman rm"
}

# wtb_adopt_image <ref>: take a prebuilt image instead of building one; returns 0 when it adopted one.
# The image is not trusted. On this host, and without running anything from it, scripts/verify-adopted-image.py
# compares its labels, platform, start command and base layers, its two Google files (size, SHA-256) and its
# Podman files (equal to this checkout's) with the pins of this checkout. Only then does the offline ACP
# check run, in the sandbox of a build. The receipt is written and the tag moved after all of it, so a failure
# leaves the tag, the receipts and the units as they were. A pulled image stays in the Podman store either way.
# Call it in the main shell, never inside $(...): the exit hooks that remove the disposable container and the
# temporary directory do not run in a subshell.
wtb_adopt_image() {
  local ref=$1 kind context image_id container_id report verify=$REPO/scripts/verify-adopted-image.py
  kind=$(wtb_image_ref_kind "$ref") || wtb_bad_image_ref "$ref"
  if [[ $dry == 1 ]]; then
    ql_info "[dry-run] would adopt $ref (check it on this host, then tag it $WTB_IMAGE)"
    return 1
  fi
  mkdir -p "$REPO/.build" || ql_die 'cannot create the Antigravity adoption directory'
  context=$(mktemp -d "$REPO/.build/antigravity-adopt.XXXXXX") || ql_die 'cannot create the Antigravity adoption directory'
  ql_cleanup antigravity_adopt_context rm -rf -- "$context"
  if [[ $kind == registry ]]; then
    [[ $ref == *@sha256:* ]] \
      || ql_warn "$ref is a tag, which whoever owns the registry can move to another image; adopt name@sha256:DIGEST from the release record to know which image this is"
    wtb_pull_adopted "$ref"
  else
    podman image exists "$ref" || ql_die "$ref is not in the local Podman store; load or pull it first"
  fi
  image_id=$(podman image inspect --format '{{.Id}}' "$ref") || ql_die "cannot inspect $ref"
  image_id=${image_id#sha256:}
  [[ $image_id =~ ^[0-9a-f]{64}$ ]] || ql_die 'the image ID is invalid'
  ql_info "checking sha256:$image_id against this checkout; nothing from the image runs until the files match"
  report=$(podman image inspect "$image_id" \
    | python3 -I "$verify" config --image-id "$image_id" --version "$WTB_VERSION" --base-image "$WTB_BASE_IMAGE") \
    || ql_die 'the image does not match this checkout (see the line above); it was not adopted'
  ql_info "$report"
  # The image declares VOLUME /data: a tmpfs there keeps podman from creating an anonymous volume.
  podman create --pull=never --network=none --tmpfs /data:rw,size=1m --cidfile "$context/inspect.cid" "$image_id" >/dev/null \
    || ql_die 'cannot create the disposable container used to read the image files'
  container_id=$(cat "$context/inspect.cid") || container_id=''
  [[ $container_id =~ ^[0-9a-f]{64}$ ]] || ql_die 'cannot read the ID of the disposable container'
  ql_cleanup antigravity_adopt_container wtb_remove_container "$container_id"
  report=$(timeout --signal=TERM --kill-after=10 600 podman cp "$container_id:/opt/woowtechbot-antigravity" - \
    | python3 -I "$verify" runtime) \
    || ql_die 'could not verify the Google runtime files in the image (see the line above); it was not adopted'
  ql_info "$report"
  report=$(timeout --signal=TERM --kill-after=10 120 podman cp "$container_id:/opt/woowtechbot-podman" - \
    | python3 -I "$verify" wrapper "$REPO/image/rootfs/opt/woowtechbot-podman") \
    || ql_die 'could not verify the Podman files in the image (see the line above); it was not adopted'
  ql_info "$report"
  wtb_remove_container "$container_id"
  ql_cleanup_clear antigravity_adopt_container
  wtb_check_antigravity "$image_id" "$context"
  wtb_record_verified_image "$image_id"
  podman tag "$image_id" "$WTB_IMAGE" || ql_die 'cannot tag the adopted image'
  WTB_VERIFIED_IMAGE_ID=$image_id
  if ! rm -rf -- "$context"; then
    ql_warn 'could not remove the Antigravity adoption directory; cleanup will be retried at exit'
  fi
  ql_info "adopted sha256:$image_id as $WTB_IMAGE"
  return 0
}

# ---- 1. host preflight ------------------------------------------------------------------------
if ((adopt)); then
  ((rebuild == 0)) || ql_die "--adopt-image and --rebuild exclude each other: adopting replaces the build"
  wtb_image_ref_kind "$adopt_ref" >/dev/null || wtb_bad_image_ref "$adopt_ref"
fi
ql_preflight "$PODMAN_MIN"
[[ $(uname -m) == x86_64 ]] || ql_die "the woowtechbot image exists for amd64 (x86_64) only"
ql_enable_linger
ql_lock "$APP"
# ---- 2. per-host settings ---------------------------------------------------------------------
sets_applied=0
if ((${#sets[@]})) && [[ -f $ENV_FILE && -O $ENV_FILE ]]; then
  app_apply_sets "${sets[@]}"
  sets_applied=1
fi
ql_env_ensure "$ENV_EXAMPLE" "$ENV_FILE"
app_record_package_dir
if [[ $QL_ENV_CREATED == 1 && $review == 1 && ${#sets[@]} == 0 ]]; then
  ql_info "review $ENV_FILE (every setting is optional), then run $0 again"
  exit 0
fi
[[ $QL_ENV_CREATED != 1 ]] || ql_info "created $ENV_FILE with the defaults; every setting is optional (the Cockpit settings page or the file can change them later)"
((${#sets[@]} == 0 || sets_applied)) || app_apply_sets "${sets[@]}"
app_env_load
app_env_overlay "${sets[@]}"
app_refuse_env_secrets
# Credentials of the settings removed in 0.1.14-1 are no longer mounted or read; say which are left.
# They are not deleted here (a backup or a rollback to an older version may still want them).
retired=()
for s in "${WTB_RETIRED_SECRETS[@]}"; do
  if wtb_secret_present "$s"; then retired+=("${s#woowtechbot-}"); fi
done
if ((${#retired[@]})); then
  ql_warn "podman secrets of settings removed in 0.1.14-1 are left on this host and no longer used: ${retired[*]} (scripts/secret.sh clear <name> removes one)"
fi
port=$(wtb_knob WOOW_WTB_PORT)
bind=$(wtb_knob WOOW_WTB_BIND)

# ---- 3. legacy guards -------------------------------------------------------------------------
app_guard_containers

# ---- 4. stage, render, validate -----------------------------------------------------------------
WORK=$(mktemp -d "${TMPDIR:-/tmp}/$APP-install.XXXXXX")
ql_cleanup work rm -rf "$WORK"
mkdir -p "$WORK/src" "$WORK/out"
cp -p "$REPO"/quadlet/*.container "$REPO"/quadlet/*.volume "$REPO"/quadlet/*.network "$WORK/src/"
tunnels=()
for t in "${WTB_TUNNELS[@]}"; do
  wtb_secret_present "$t-token" || continue
  cp -p "$REPO/quadlet/optional/$t.container" "$WORK/src/"
  tunnels+=("$t")
done
RENDER_ARGS=()
render_args "$RENDER_ENV"
ql_render "$WORK/src" "$RENDER_ENV" "$REPO/quadlet/render-vars" "$WORK/out" "${RENDER_ARGS[@]}"
ql_dryrun "$WORK/out" --verify --ref-dir "$HOME/.config/containers/systemd" \
  || ql_die "the rendered units failed the Quadlet dry-run; nothing was installed"
for f in "$WORK/out"/*; do
  u=$(ql_unit_for "$f")
  [[ -z $u ]] || ql_check_unit_shadow "$u" "$APP"
done

# ---- 5. images, then the settings check -------------------------------------------------------
image_rebuilt=0 image_adopted=0
if ((adopt)); then
  # a prebuilt image carries its own base layers: nothing to pull, nothing to build
  if wtb_adopt_image "$adopt_ref"; then image_adopted=1; fi
else
  wtb_pull_base
  if ((rebuild)); then
    if wtb_build_image --force; then image_rebuilt=1; fi
  elif wtb_build_image; then
    image_rebuilt=1
  fi
fi
if [[ $dry == 1 ]]; then
  ql_info "[dry-run] the settings check needs the built image and the env file; skipped"
  ql_info "[dry-run] a real run then pins the unit to the ID of the verified image (Image=sha256:<id>)"
elif podman image exists "$WTB_IMAGE" && [[ -f $ENV_FILE ]]; then
  if ((image_rebuilt == 0 && image_adopted == 0)); then wtb_check_existing_antigravity; fi
  wtb_check_settings "$WTB_VERIFIED_IMAGE_ID"
  wtb_pin_image "$WTB_VERIFIED_IMAGE_ID"
else
  ql_die "$WTB_IMAGE is missing after the build"
fi

if ((${#tunnels[@]})) && [[ $dry != 1 ]]; then ql_pull_images "$WORK/out"; fi

# ---- 6. install changed files, then start / restart only what changed --------------------------
changed=$(ql_install_files "$WORK/out" "$APP" --prune)
[[ -z $changed ]] || ql_info "changed: $(tr '\n' ' ' <<<"$changed")"
restart=0
app_env_changed && restart=1
((image_rebuilt == 0)) || restart=1
((force_restart == 0)) || restart=1
if [[ $dry == 1 ]]; then
  ((restart)) && ql_info "[dry-run] would restart woowtechbot.service (settings or image changed, or --restart)"
  ql_info "dry-run complete; nothing was changed"
  exit 0
fi
((restart == 0)) || ql_mark_changed "$APP" woowtechbot.service
if ((no_start)); then
  systemctl --user daemon-reload
  ql_info "installed; not started (--no-start). Start with: systemctl --user start woowtechbot.service"
  exit 0
fi
ql_apply_units "$APP" woowtechbot.service "${tunnels[@]/%/.service}"

# ---- 7. health --------------------------------------------------------------------------------
app_wait_healthy woowtechbot 300 woowtechbot.service
host=$(app_local_host "$bind")
ql_wait_http "http://$host:$port/api/health" '200' 120 || ql_die "the entrance does not answer on $host:$port"
app_env_record
for t in "${tunnels[@]}"; do
  # A wrong or revoked token is the tunnel's problem, not the bot's: report it, keep the bot running.
  ql_wait_container_healthy "$t" 90 \
    || ql_warn "$t has no Cloudflare connection yet (check the token with scripts/secret.sh; journalctl --user -u $t.service -n 30)"
done

public=$(ql_env_get WTB_PUBLIC_URL)
cat >&2 <<EOF
$APP $WTB_VERSION is installed and healthy (image $WTB_BASE_TAG).
  Entrance   http://$host:$port/ ${public:+(public: $public)}
  Pairing    scripts/pair.sh browser   one-time browser code for an administrator
             scripts/pair.sh phone     phone app QR and code (needs WTB_PUBLIC_URL; optional)
  Settings   $ENV_FILE (edit, then run scripts/install.sh again)
  Secrets    scripts/secret.sh list
EOF
