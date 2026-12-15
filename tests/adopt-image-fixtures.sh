#!/usr/bin/env bash
# tests/adopt-image-fixtures.sh: run the real checks of scripts/install.sh --adopt-image on a real image and
# on deliberately damaged copies of it. Not part of CI (CI has no image):
#
#   WTB_ADOPT_TEST_IMAGE=<64-hex ID of a local image this checkout would build> tests/adopt-image-fixtures.sh
#
# Only scratch names are used. The damaged copies and one extra tag are removed again, receipts go to a
# temporary state directory, and the installed unit, the tag it starts and this host's receipts are never
# touched. Every image gets one disposable container; the good one also runs the offline ACP check.
set -euo pipefail
REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
image=${WTB_ADOPT_TEST_IMAGE:-}
[[ $image =~ ^[0-9a-f]{64}$ ]] || { echo "set WTB_ADOPT_TEST_IMAGE to the 64-hex ID of a local image built by this checkout" >&2; exit 2; }
podman image exists "$image" || { echo "image $image is not in the local Podman store" >&2; exit 2; }

WORK=$(mktemp -d "${TMPDIR:-/tmp}/adopt-fixtures.XXXXXX")
export QL_STATE_ROOT=$WORK/state
scratch=localhost/woowtechbot-adopt-fixture
adopted_tag=$scratch:adopted # never the tag the installed unit uses
receipts=$QL_STATE_ROOT/woowtechbot/verified-images

cleanup_fixtures() {
  local tag id
  while read -r tag; do
    id=$(podman image inspect "$tag" --format '{{.Id}}' 2>/dev/null) || continue
    if [[ $id == "$image" ]]; then podman untag "$image" "$tag" >/dev/null 2>&1 || true; else podman rmi "$tag" >/dev/null 2>&1 || true; fi
  done < <(podman images --format '{{.Repository}}:{{.Tag}}' | grep -F "$scratch:" || true)
  rm -rf -- "$WORK"
}
trap cleanup_fixtures EXIT

failures=0
containers_before=$(podman ps -a --filter "ancestor=$image" -q | sort)
variant_ids=()
ok() { echo "ok   $1"; }
bad() { echo "FAIL $1"; failures=$((failures + 1)); }

# adopt <ref>: the real wtb_adopt_image in a shell of its own, as install.sh runs it (its cleanup hooks only
# run in the main shell). The functions are cut out of scripts/install.sh.
adopt() {
  REPO=$REPO ADOPT_TAG=$adopted_tag bash -c '
    set -euo pipefail
    . "$REPO/scripts/lib/quadlet-lib.sh"
    . "$REPO/scripts/common.sh"
    WTB_IMAGE=$ADOPT_TAG
    dry=0 gh_auth=0
    eval "$(sed -n "/^wtb_check_antigravity() {/,/^# ---- 1. host preflight/p" "$REPO/scripts/install.sh" | sed "\$d")"
    wtb_adopt_image "$1"
  ' adopt "$1" 2>&1
}

variant() { # variant <name> <Containerfile lines>: a copy of the image with one deliberate defect
  mkdir -p "$WORK/context"
  printf 'FROM %s\n%s\n' "$image" "$2" >"$WORK/context/$1.Containerfile"
  podman build --pull=never --network=none --layers=false -q -t "$scratch:$1" -f "$WORK/context/$1.Containerfile" "$WORK/context" >/dev/null
  variant_ids+=("$(podman image inspect "$scratch:$1" --format '{{.Id}}')")
}

adopted_image() { podman image inspect "$adopted_tag" --format '{{.Id}}' 2>/dev/null || true; }

# refuses <name> <message regex>: adopting the copy must fail with that message and change nothing
refuses() {
  local out status=0 id
  out=$(adopt "$scratch:$1") || status=$?
  id=$(podman image inspect "$scratch:$1" --format '{{.Id}}')
  if ((status != 0)) && grep -qE -- "$2" <<<"$out" && [[ ! -e $receipts/$id ]] && [[ $(adopted_image) == "$image" ]]; then
    ok "$1 is refused: $(grep -oE -- "$2" <<<"$out" | head -1)"
  else
    bad "$1 must be refused with /$2/ and change nothing (status $status)"
    printf '     %s\n' "${out//$'\n'/$'\n     '}"
  fi
}

status=0
out=$(adopt "$image") || status=$?
if ((status == 0)) && [[ -f $receipts/$image ]] && [[ $(adopted_image) == "$image" ]]; then
  ok "the image itself is adopted: $(grep -E 'config ok|runtime ok|wrapper ok' <<<"$out" | sed 's/^[^:]*: //' | tr '\n' ';')"
else
  bad "the image itself must be adopted (status $status)"
  printf '     %s\n' "${out//$'\n'/$'\n     '}"
fi

variant label 'LABEL org.opencontainers.image.version=0.0.0-1'
variant cmd 'CMD ["node", "/evil.cjs"]'
variant path 'ENV PATH=/usr/bin:/bin'
variant google-file 'RUN rm /opt/woowtechbot-antigravity/localharness_external && printf x > /opt/woowtechbot-antigravity/localharness_external && chmod 0755 /opt/woowtechbot-antigravity/localharness_external'
variant google-extra 'RUN printf x > /opt/woowtechbot-antigravity/extra && chmod 0755 /opt/woowtechbot-antigravity/extra'
variant google-symlink 'RUN rm /opt/woowtechbot-antigravity/localharness_external && ln -s /bin/true /opt/woowtechbot-antigravity/localharness_external'
variant wrapper-edit "RUN printf '//\\n' >> /opt/woowtechbot-podman/entry.cjs"
refuses label 'label org.opencontainers.image.version is'
refuses cmd 'Cmd is'
refuses path 'PATH must start with'
refuses google-file 'localharness_external: size 1 differs'
refuses google-extra 'extra: unexpected file'
refuses google-symlink 'not a regular file or directory'
refuses wrapper-edit 'entry.cjs: size'

leaked=$(podman ps -a --filter "ancestor=$image" -q | sort | comm -13 <(printf '%s\n' "$containers_before") - || true)
for id in "${variant_ids[@]}"; do leaked+=$(podman ps -a --filter "ancestor=$id" -q); done
left=$(find "$REPO/.build" -mindepth 1 -maxdepth 1 2>/dev/null | wc -l)
if [[ -z $leaked && $left == 0 ]]; then ok "no disposable container or temporary directory is left"; else bad "left behind: containers [$leaked], $left item(s) in .build"; fi
echo "$failures failure(s)"
((failures == 0))
