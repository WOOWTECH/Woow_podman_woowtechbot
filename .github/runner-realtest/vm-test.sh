#!/usr/bin/env bash
# vm-test.sh: woowtechbot Podman edition, real-host test of the published 0.1.8-1 (main 7df81bc, HA 0.1.8
# base from GHCR) -> the 0.1.11-1 draft (wtb/0530-podman-0.1.11-1, PR #38, plus the trial commit that takes HA main
# ede6c7bd's core.lock.json) on the UNPUBLISHED HA 0.1.11 candidate (HA main ede6c7bd built by the HA trial run,
# core OpenMausBot 0.1.219 + LINE patch 0039 revision 6), run INSIDE a disposable Ubuntu 24.04 VM or GitHub runner as
# an ordinary sudo user. Never run it on a real host: it installs, upgrades, restores, rolls back and finally purges
# the woowtechbot Podman install of this user.
#
# Inputs (environment; defaults in brackets):
#   WTB_HA_ARCHIVE   docker-archive of the HA 0.1.11 candidate, zstd  [~/ha-candidate/ha-candidate-amd64.tar.zst]
#   WTB_HA_META      its metadata json from the HA trial run          [~/ha-candidate/ha-candidate.json]
#                    keys: config_id, ha_commit, run_id, version, archive_sha256, podman_commit
#   WTB_TRIAL_REF    Podman commit to upgrade to (the trial branch)    [podman_commit from WTB_HA_META]
#   WTB_MAIN_REF     Podman 0.1.8-1 commit (main)                      [7df81bca9947e8fa94957fb5018282c34af9930f]
#   WTB_REPO_URL     [https://github.com/WOOWTECH/Woow_podman_woowtechbot.git]
#   WTB_HA_REPO_URL  [https://github.com/WOOWTECH/Woow_ha_woowtechbot_add_on.git]
#   WTB_OUT          results, logs, backups key                        [~/vm-test-out]
#   WTB_I_AM_TEST_VM 1 declares this machine a disposable test VM; without it the hostname must
#                    start with "wtb-podman", otherwise the script stops before doing anything
#
#   WTB_KEEP_ARCHIVE 1 keeps the archive after loading it              [0]
# The 0.1.11-1 checkout is the trial commit (pins still on 0.1.10, VERSION 0.1.10-1) plus the pins
# scripts/prepare-ha-upgrade.py --release 0.1.11 writes for the loaded candidate (the same release recipe the
# real 0.1.11-1 commit will use, fed with a receipt made from the local image instead of GHCR). It is committed
# only on this runner. The candidate is built from HA main, whose config.yaml already says 0.1.11, so unlike the
# 0.1.9 round no relabelled copy is needed.
# No step prints a pairing code, cookie or key. The age key is a test key made here.
set -uo pipefail
umask 022

# Hard guard, before anything else: only a disposable test VM may run this (it purges the install).
VM_HOST=$(uname -n 2>/dev/null)
if [[ ${WTB_I_AM_TEST_VM:-} != 1 && $VM_HOST != wtb-podman* ]]; then
  echo "vm-test: refusing to run on '${VM_HOST:-unknown}': not a test VM (hostname must start with" \
    "wtb-podman, or set WTB_I_AM_TEST_VM=1 inside the disposable VM)" >&2
  exit 3
fi

OUT=${WTB_OUT:-$HOME/vm-test-out}
HA_ARCHIVE=${WTB_HA_ARCHIVE:-$HOME/ha-candidate/ha-candidate-amd64.tar.zst}
HA_META=${WTB_HA_META:-$HOME/ha-candidate/ha-candidate.json}
MAIN_REF=${WTB_MAIN_REF:-7df81bca9947e8fa94957fb5018282c34af9930f}
REPO_URL=${WTB_REPO_URL:-https://github.com/WOOWTECH/Woow_podman_woowtechbot.git}
HA_REPO_URL=${WTB_HA_REPO_URL:-https://github.com/WOOWTECH/Woow_ha_woowtechbot_add_on.git}
PODMAN_REPO_WEB=https://github.com/WOOWTECH/Woow_podman_woowtechbot
SRC=$OUT/src VOLD=$OUT/src/podman-0.1.8-1 VNEW=$OUT/src/podman-0.1.11-1 HA=$OUT/src/ha
PRIV=$OUT/private B=$OUT/backups
STEPS=$OUT/steps.jsonl RESULT=$OUT/result.json
BACKUP_ROOT=$HOME/.local/share/woow-backups/woowtechbot

if [[ -e $OUT/steps.jsonl ]]; then
  echo "vm-test: $OUT already has a run; move it away first (one run per VM)" >&2
  exit 2
fi
mkdir -p "$OUT/logs" "$SRC" "$B"
mkdir -p "$PRIV"
chmod 700 "$PRIV"
chmod 700 "$B"
: >"$STEPS"
STARTED=$(date -u +%FT%TZ)
export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
export DBUS_SESSION_BUS_ADDRESS=${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}

# ---- bookkeeping ------------------------------------------------------------------------------
NEW_BASE='' UPG_EPOCH='' UPG_NRESTARTS='' UPG_MAINPID_TS='' UPG_CID=''
CONFIG_ID='' HA_COMMIT='' RUN_ID='' HA_VERSION='' TRIAL_REF=${WTB_TRIAL_REF:-}
MARKER='' BOT_FOUND='' BASE='' JAR=$PRIV/cookies VERSION_OLD='' ABOUT_DETAIL=''
DETAIL='' STOPPED=''
n=0

write_result() {
  python3 -I - "$STEPS" "$RESULT" "$1" "$STARTED" "$CONFIG_ID" "$HA_COMMIT" "$RUN_ID" "$MAIN_REF" "$TRIAL_REF" "$STOPPED" <<'PY'
import json, sys, platform, datetime
steps_file, out, state, started, config_id, ha_commit, run_id, main_ref, trial_ref, stopped = sys.argv[1:]
steps = [json.loads(l) for l in open(steps_file) if l.strip()]
count = {k: sum(1 for s in steps if s['status'] == k) for k in ('pass', 'fail', 'skip')}
doc = {
  'schema': 'woowtechbot-podman-vm-test-v1', 'state': state, 'started': started,
  'updated': datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
  'host': {'kernel': platform.release(), 'machine': platform.machine()},
  'inputs': {'ha_config_id': config_id, 'ha_commit': ha_commit, 'ha_run_id': run_id,
             'podman_main_ref': main_ref, 'podman_trial_ref': trial_ref},
  'summary': count, 'stopped_at': stopped or None,
  'overall': ('pass' if state == 'done' and count['fail'] == 0 and not stopped else
              'running' if state == 'running' else 'fail'),
  'steps': steps,
}
try:
    doc['host']['os'] = dict(l.rstrip('\n').split('=', 1) for l in open('/etc/os-release') if '=' in l).get('PRETTY_NAME', '').strip('"')
except OSError:
    pass
tmp = out + '.tmp'
json.dump(doc, open(tmp, 'w'), ensure_ascii=False, indent=1)
import os; os.replace(tmp, out)
PY
}

# step NAME CRITICAL FUNCTION: run FUNCTION, its output to logs/NN-NAME.log; DETAIL is its summary.
step() {
  local name=$1 critical=$2 fn=$3 log status t0 rc
  n=$((n + 1))
  log=$OUT/logs/$(printf '%02d' "$n")-$name.log
  if [[ -n $STOPPED ]]; then
    python3 -I -c 'import json,sys; print(json.dumps({"n": int(sys.argv[1]), "name": sys.argv[2], "status": "skip", "seconds": 0, "detail": "not run: stopped at " + sys.argv[3]}))' \
      "$n" "$name" "$STOPPED" >>"$STEPS"
    write_result running
    return 0
  fi
  DETAIL='' t0=$(date +%s)
  printf '[%s] %s ...\n' "$(date -u +%T)" "$name"
  "$fn" >"$log" 2>&1
  rc=$?
  if ((rc == 0)); then status=pass; else status=fail; fi
  printf '[%s] %s: %s %s\n' "$(date -u +%T)" "$name" "$status" "$DETAIL"
  python3 -I -c 'import json,sys; print(json.dumps({"n": int(sys.argv[1]), "name": sys.argv[2], "status": sys.argv[3], "seconds": int(sys.argv[4]), "detail": sys.argv[5], "log": sys.argv[6]}, ensure_ascii=False))' \
    "$n" "$name" "$status" "$(($(date +%s) - t0))" "$DETAIL" "$log" >>"$STEPS"
  if [[ $status == fail && $critical == 1 ]]; then STOPPED=$name; fi
  write_result running
  return 0
}

# ---- helpers ----------------------------------------------------------------------------------
say() { printf '%s\n' "$*"; }
fail() { DETAIL="${DETAIL:+$DETAIL; }$*"; say "FAIL: $*"; return 1; }
running_image() { podman inspect --format '{{.Image}}' woowtechbot 2>/dev/null; }
image_id() { podman image inspect --format '{{.Id}}' "$1" 2>/dev/null; }
http() { curl -s -o /dev/null -w '%{http_code}' --max-time 15 "$@"; }

set_base() {
  local env=$HOME/.config/woowtechbot/woowtechbot.env bind port
  bind=$(sed -n 's/^WOOW_WTB_BIND=//p' "$env" | tail -1)
  port=$(sed -n 's/^WOOW_WTB_PORT=//p' "$env" | tail -1)
  [[ $bind == 0.0.0.0 || -z $bind ]] && bind=127.0.0.1
  BASE=http://$bind:${port:-18799}
}

# smoke REPO: that version's tests/smoke.sh; passes only with no FAIL line and exit 0.
smoke() {
  local repo=$1 out rc okc failc
  out=$("$repo/tests/smoke.sh" 2>&1)
  rc=$?
  say "$out"
  okc=$(grep -c '^ok ' <<<"$out")
  failc=$(grep -c '^FAIL ' <<<"$out")
  DETAIL="smoke ok $okc, FAIL $failc, exit $rc"
  ((rc == 0 && failc == 0 && okc > 0))
}

# Pairs one browser session for this script (cookie jar in $PRIV), like tests/smoke.sh does.
api_login() {
  local repo=$1 code
  rm -f "$JAR"
  "$repo/scripts/pair.sh" browser --json >"$PRIV/code.json" || return 1
  python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); open(sys.argv[2],"w").write(json.dumps({"code": d["code"], "cookie": True, "label": "vm-test"}))' \
    "$PRIV/code.json" "$PRIV/body.json" || return 1
  code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 15 -c "$JAR" -b "$JAR" -H 'content-type: application/json' \
    --data @"$PRIV/body.json" "$BASE/api/auth/pair")
  rm -f "$PRIV/code.json" "$PRIV/body.json"
  [[ $code == 200 ]] || { say "pairing redeem answered $code"; return 1; }
}
api() { curl -s --max-time 30 -b "$JAR" -c "$JAR" -H "Origin: $BASE" -H 'content-type: application/json' "$@"; }
api_logout() {
  local repo=$1
  api -o /dev/null --data '{}' "$BASE/api/auth/logout" || :
  "$repo/scripts/pair.sh" cancel all >/dev/null 2>&1 || :
  rm -f "$JAR"
}

# bot_listed REPO: 0 when GET /api/bots lists a bot named $MARKER.
bot_listed() {
  local repo=$1 rc
  api_login "$repo" || return 2
  api "$BASE/api/bots" >"$PRIV/bots.json"
  python3 -I - "$PRIV/bots.json" "$MARKER" <<'PY'
import json, sys
def walk(v):
    if isinstance(v, dict):
        if v.get('name') == sys.argv[2]: return True
        return any(walk(x) for x in v.values())
    if isinstance(v, list): return any(walk(x) for x in v)
    return False
try: doc = json.load(open(sys.argv[1]))
except Exception: sys.exit(3)
sys.exit(0 if walk(doc) else 1)
PY
  rc=$?
  rm -f "$PRIV/bots.json"
  api_logout "$repo"
  return $rc
}
marker_file() { podman exec woowtechbot cat /data/vm-test-marker.txt 2>/dev/null; }
json_key() { python3 -I -c 'import json,sys
try: print(json.loads(sys.argv[1]).get(sys.argv[2], ""))
except Exception: print("")' "$1" "$2"; }
# get_health_version REPO: sets HV to the core version from /api/health and HV_SRC to where it came from.
# The entrance may answer /api/health without a version to an unpaired caller (12-27 runner run: empty), so
# it asks again with a paired session through the entrance (what the About dialog sees), and last inside
# the container on the app port (like the HA trial's brand check).
get_health_version() {
  local repo=$1 body
  HV='' HV_SRC=''
  body=$(curl -s --max-time 10 "$BASE/api/health")
  say "entrance /api/health (unpaired): ${body:0:300}"
  HV=$(json_key "$body" version) HV_SRC='entrance unpaired'
  if [[ -z $HV ]] && api_login "$repo"; then
    body=$(api "$BASE/api/health")
    say "entrance /api/health (paired session): ${body:0:300}"
    HV=$(json_key "$body" version) HV_SRC='entrance paired session'
    api_logout "$repo"
  fi
  if [[ -z $HV ]]; then
    body=$(podman exec woowtechbot node -e 'fetch("http://127.0.0.1:8799/api/health").then(r => r.text()).then(t => console.log(t)).catch(() => process.exit(1))' 2>/dev/null)
    say "container 127.0.0.1:8799/api/health: ${body:0:300}"
    HV=$(json_key "$body" version) HV_SRC='inside the container'
  fi
  [[ -n $HV ]] || HV_SRC=none
}

# data_check WHAT: the marker bot (when it was made) and the marker file are there.
data_check() {
  local what=$1 bot file
  file=$(marker_file)
  [[ $file == "$MARKER" ]] || fail "$what: marker file is '${file:-missing}'" || return 1
  if [[ $BOT_FOUND == yes ]]; then
    bot_listed "$2"
    bot=$?
    ((bot == 0)) || fail "$what: marker bot not listed (rc $bot)" || return 1
  fi
  DETAIL="${DETAIL:+$DETAIL; }$what: marker file${BOT_FOUND:+ and bot} present"
}

# ---- steps ------------------------------------------------------------------------------------
s_preflight() {
  . /etc/os-release
  [[ $VERSION_ID == 24.04 ]] || fail "need Ubuntu 24.04, got $PRETTY_NAME" || return 1
  [[ $(uname -m) == x86_64 ]] || fail "need x86_64" || return 1
  sudo -n true || fail "need passwordless sudo" || return 1
  [[ -f $HA_ARCHIVE && -f $HA_META ]] || fail "HA candidate archive or metadata missing ($HA_ARCHIVE, $HA_META)" || return 1
  sudo DEBIAN_FRONTEND=noninteractive apt-get update -q || return 1
  sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -q podman uidmap slirp4netns passt dbus-user-session \
    age git python3 curl zstd ca-certificates || return 1
  if ! grep -q "^$(id -un):" /etc/subuid || ! grep -q "^$(id -un):" /etc/subgid; then
    sudo usermod --add-subuids 100000-165535 --add-subgids 100000-165535 "$(id -un)" || return 1
  fi
  sudo loginctl enable-linger "$(id -un)" || return 1
  for _ in $(seq 30); do [[ -S $XDG_RUNTIME_DIR/bus ]] && break; sleep 1; done
  systemctl --user show-environment >/dev/null || fail "no systemd user manager (log in over ssh as this user)" || return 1
  podman system migrate >/dev/null 2>&1 || :
  [[ $(podman info --format '{{.Host.Security.Rootless}}') == true ]] || fail "podman is not rootless" || return 1
  local free_gb mem_gb
  free_gb=$(df -BG --output=avail "$HOME" | tail -1 | tr -dc 0-9)
  mem_gb=$(awk '/MemTotal/ {printf "%d", $2/1024/1024}' /proc/meminfo)
  ((free_gb >= 25)) || fail "only ${free_gb} GiB free in $HOME, need 25" || return 1
  # The ghcr base of 0.1.8-1 (main) must be reachable anonymously (install.sh pulls it by digest).
  local tok
  tok=$(curl -s --max-time 20 'https://ghcr.io/token?scope=repository:woowtech/amd64-woowtechbot:pull' | python3 -I -c 'import json,sys; print(json.load(sys.stdin).get("token",""))')
  [[ -n $tok ]] || fail "ghcr.io anonymous pull token refused (is the HA package public?)" || return 1
  DETAIL="$PRETTY_NAME, podman $(podman --version | awk '{print $3}'), $(nproc) cpu, ${mem_gb} GiB RAM, ${free_gb} GiB free"
}

s_clone() {
  read -r CONFIG_ID HA_COMMIT RUN_ID HA_VERSION meta_podman < <(python3 -I -c '
import json,sys; d=json.load(open(sys.argv[1]))
print(d["config_id"], d["ha_commit"], d["run_id"], d["version"], d.get("podman_commit",""))' "$HA_META") || return 1
  [[ $CONFIG_ID =~ ^sha256:[0-9a-f]{64}$ && $HA_COMMIT =~ ^[0-9a-f]{40}$ && $RUN_ID =~ ^[0-9]+$ ]] \
    || fail "bad metadata" || return 1
  [[ $HA_VERSION == 0.1.11 ]] || fail "candidate version $HA_VERSION, want 0.1.11" || return 1
  TRIAL_REF=${TRIAL_REF:-$meta_podman}
  [[ $TRIAL_REF =~ ^[0-9a-f]{40}$ ]] || fail "no Podman trial commit (WTB_TRIAL_REF)" || return 1
  if [[ -n $meta_podman && $meta_podman != "$TRIAL_REF" ]]; then
    say "note: WTB_TRIAL_REF $TRIAL_REF differs from the commit the HA trial built ($meta_podman)"
  fi
  git clone -q "$REPO_URL" "$VOLD" && git -C "$VOLD" checkout -q --detach "$MAIN_REF" || return 1
  git clone -q "$REPO_URL" "$VNEW" || return 1
  git -C "$VNEW" fetch -q origin "$TRIAL_REF" 2>/dev/null || :
  git -C "$VNEW" checkout -q --detach "$TRIAL_REF" || return 1
  git clone -q --filter=blob:none --no-checkout "$HA_REPO_URL" "$HA" || return 1
  git -C "$HA" fetch -q origin "$HA_COMMIT" 2>/dev/null || :
  git -C "$HA" checkout -q --detach "$HA_COMMIT" || return 1
  [[ $(cat "$VOLD/VERSION") == 0.1.8-1 ]] || fail "main is not 0.1.8-1" || return 1
  [[ $(cat "$VNEW/VERSION") == 0.1.10-1 ]] || fail "the trial's VERSION is $(cat "$VNEW/VERSION"), want 0.1.10-1 before the pins" || return 1
  [[ $(sed -n 's/^version: *"\{0,1\}\([^"]*\)"\{0,1\} *$/\1/p' "$HA/config.yaml" | head -1) == 0.1.11 ]] || fail "HA $HA_COMMIT config.yaml is not 0.1.11" || return 1
  cmp -s "$VNEW/config/core.lock.json" "$HA/core.lock.json" || fail "Podman trial core lock differs from the HA candidate's" || return 1
  python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); sys.exit(0 if (d["port_commit"], d["port_tree"], d["port_listing_sha256"]) == ("ce86da969509ec6e837a8bac1638b8a1de1082c8", "ee1b75d7845a33282507e09cf918eff299869120", "49a6c19a852245910214d49f94affb287cf4aefa989633f1370e7641f191371d") else 1)' "$HA/core.lock.json" \
    || fail "HA core lock is not LINE v6 (port ce86da96)" || return 1
  DETAIL="main $(git -C "$VOLD" rev-parse --short HEAD), trial $(git -C "$VNEW" rev-parse --short HEAD), HA $(git -C "$HA" rev-parse --short HEAD) (0.1.11, core port ce86da96)"
}

s_ha_load() {
  local sum lock_sha
  sum=$(sha256sum "$HA_ARCHIVE" | cut -d' ' -f1)
  [[ $sum == "$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["archive_sha256"])' "$HA_META")" ]] \
    || fail "archive sha256 does not match the metadata" || return 1
  zstd -dc "$HA_ARCHIVE" | podman load || return 1
  [[ $(image_id "$CONFIG_ID") == "${CONFIG_ID#sha256:}" ]] || fail "loaded image ID differs from $CONFIG_ID" || return 1
  lock_sha=$(sha256sum "$VNEW/config/core.lock.json" | cut -d' ' -f1)
  l() { podman image inspect --format "{{index .Config.Labels \"$1\"}}" "$CONFIG_ID"; }
  [[ $(l io.hass.version) == 0.1.11 && $(l io.woowtech.core.version) == 0.1.219 \
    && $(l io.woowtech.core.sha256) == "$lock_sha" && $(l org.opencontainers.image.revision) == "$HA_COMMIT" ]] \
    || fail "candidate labels: hass $(l io.hass.version), core $(l io.woowtech.core.version), core sha $(l io.woowtech.core.sha256), revision $(l org.opencontainers.image.revision)" || return 1
  if [[ ${WTB_KEEP_ARCHIVE:-0} != 1 ]]; then rm -f -- "$HA_ARCHIVE"; fi
  DETAIL="loaded $CONFIG_ID (HA 0.1.11, core 0.1.219, core lock ${lock_sha:0:12}, $(podman image inspect --format '{{len .RootFS.Layers}}' "$CONFIG_ID") layers)"
}

# receipt_from DIR CONFIG RELEASE PREFIX: the release receipt, raw config and manifest of a docker-dir into $work.
receipt_from() {
  python3 -I - "$1" "$2" "$RUN_ID" "$HA_COMMIT" "$work" "$3" "$4" <<'PY2'
import hashlib, json, sys
from pathlib import Path
d, cid, run, commit, w, rel, pre = Path(sys.argv[1]), sys.argv[2], int(sys.argv[3]), sys.argv[4], Path(sys.argv[5]), sys.argv[6], sys.argv[7]
raw_m = (d / 'manifest.json').read_bytes(); m = json.loads(raw_m)
cfg = (d / cid[7:]).read_bytes()
assert 'sha256:' + hashlib.sha256(cfg).hexdigest() == cid, 'config blob digest'
assert m['config']['digest'] == cid and m['config']['size'] == len(cfg), 'manifest config descriptor'
labels = json.loads(cfg)['config']['Labels']
assert labels['org.opencontainers.image.revision'] == commit, 'revision label'
receipt = {'arch': 'amd64', 'release': rel, 'image': 'ghcr.io/woowtech/amd64-woowtechbot',
           'commit': commit, 'run': run, 'manifest': 'sha256:' + hashlib.sha256(raw_m).hexdigest(),
           'config': cid, 'layers': len(m['layers']),
           'compressed_bytes': sum(l['size'] for l in m['layers']), 'public_manifest_config': True}
(w / (pre + '-config.json')).write_bytes(cfg); (w / (pre + '-manifest.json')).write_bytes(raw_m)
(w / (pre + '-receipt.json')).write_text(json.dumps(receipt, indent=2) + '\n')
print(json.dumps(receipt))
PY2
}

# The 0.1.11-1 pins, made by the package's own release tool (--release 0.1.11) from the loaded candidate.
s_pins() {
  local dir=$OUT/ha-dir work=$OUT/pins
  rm -rf "$dir" "$work"
  mkdir -p "$work"
  podman save --format docker-dir -o "$dir" "$CONFIG_ID" || return 1
  receipt_from "$dir" "$CONFIG_ID" 0.1.11 amd64 || return 1
  rm -rf "$dir"
  (cd "$VNEW" && python3 -B scripts/prepare-ha-upgrade.py "$work/amd64-config.json" --manifest "$work/amd64-manifest.json" \
    --receipt "$work/amd64-receipt.json" --release 0.1.11 --expected-config "$CONFIG_ID") >"$work/pins.patch" || return 1
  git -C "$VNEW" apply "$work/pins.patch" || return 1
  [[ $(cat "$VNEW/VERSION") == 0.1.11-1 ]] || fail "VERSION after the pins is $(cat "$VNEW/VERSION")" || return 1
  git -C "$VNEW" -c user.name=vm-test -c user.email=vm-test@localhost commit -qam 'Runner only: 0.1.11-1 pins for the HA 0.1.11 candidate' || return 1
  (cd "$VNEW" && python3 -I scripts/fetch-ha-base.py --verify-local) || fail "fetch-ha-base --verify-local" || return 1
  NEW_BASE=$CONFIG_ID
  DETAIL="prepare-ha-upgrade.py --release 0.1.11 applied on candidate $CONFIG_ID ($(git -C "$VNEW" diff --stat HEAD~1 | tail -1 | sed 's/^ *//')), VERSION 0.1.11-1, --verify-local passes"
}

# LINE channel (patch 0039 revision 6, HA 0.1.11), no LINE account: through the local entrance an unknown 32-hex address answers
# 404 "Unknown LINE channel", GET 405, a short address never gets the LINE answer; the bundles carry the door and card.
s_line_door() {
  local addr out
  addr=$(python3 -I -c 'import secrets; print(secrets.token_hex(16))')
  out=$(python3 -I -c '
import json, sys, urllib.request, urllib.error
base, addr = sys.argv[1:]
def call(method, path, body=None):
    req = urllib.request.Request(base + path, method=method, data=body.encode() if body else None,
                                 headers={"content-type": "application/json"} if body else {})
    try:
        with urllib.request.urlopen(req, timeout=20) as r: status, text = r.status, r.read().decode()
    except urllib.error.HTTPError as e: status, text = e.code, e.read().decode()
    except Exception as e: return {"status": 0, "error": str(e)[:160]}
    try: err = json.loads(text).get("error")
    except Exception: err = None
    return {"status": status, "error": err}
u = call("POST", "/hooks/line/" + addr, "{\"destination\":\"Uvmtest\",\"events\":[]}")
g = call("GET", "/hooks/line/" + addr)
s = call("POST", "/hooks/line/abc", "{}")
ok = (u == {"status": 404, "error": "Unknown LINE channel"} and g == {"status": 405, "error": "LINE deliveries are POST requests"}
      and s["status"] != 0 and s["error"] != "Unknown LINE channel")
print(json.dumps({"ok": "yes" if ok else "no", "unknown": u, "get": g, "short": s}))' "$BASE" "$addr")
  say "LINE door: $out"
  [[ $(json_key "$out" ok) == yes ]] || fail "LINE door through the entrance: $out" || return 1
  podman exec woowtechbot sh -c 'grep -rqF "Unknown LINE channel" /app/dist-server && grep -rqF "x-line-signature" /app/dist-server && grep -rqF "botLine.title" /app/dist && grep -rqF "chat.viaLine" /app/dist' \
    || fail "server/app bundles lack the LINE door, card or v6 message caption" || return 1
  DETAIL="entrance: unknown address 404 Unknown LINE channel, GET 405, short address not LINE; bundles carry door, card and chat.viaLine (v6)"
}

s_pins_tests() {
  local out rc
  out=$(cd "$VNEW" && python3 -B -m unittest discover -s tests -p 'test_*.py' 2>&1)
  rc=$?
  say "$out"
  DETAIL="unit tests on the pinned checkout: $(tail -1 <<<"$out")"
  return $rc
}

s_install_old() {
  (cd "$VOLD" && scripts/install.sh --accept-defaults) || return 1
  set_base
  [[ $(running_image) == "$(image_id localhost/woowtechbot-podman:0.1.8-1)" ]] || fail "running image is not 0.1.8-1" || return 1
  get_health_version "$VOLD"
  VERSION_OLD=$HV
  [[ -n $VERSION_OLD ]] || fail "installed 0.1.8-1 but no core version from /api/health anywhere" || return 1
  DETAIL="installed 0.1.8-1, core $VERSION_OLD ($HV_SRC)"
}

s_smoke_old() { smoke "$VOLD"; }

s_marker() {
  MARKER=vmtest-$(python3 -I -c 'import secrets; print(secrets.token_hex(6))')
  podman exec woowtechbot sh -c 'umask 077; printf "%s" "$1" > /data/vm-test-marker.txt' sh "$MARKER" || return 1
  [[ $(marker_file) == "$MARKER" ]] || fail "marker file not written" || return 1
  api_login "$VOLD" || fail "could not pair a session for the marker bot" || return 1
  local resp code
  resp=$(api -w '\n%{http_code}' --data "{\"name\":\"$MARKER\"}" "$BASE/api/bots")
  code=${resp##*$'\n'}
  api_logout "$VOLD"
  say "POST /api/bots answered $code"
  if [[ $code == 200 || $code == 201 ]]; then
    bot_listed "$VOLD" && BOT_FOUND=yes
  fi
  [[ $BOT_FOUND == yes ]] || fail "marker bot not created (POST /api/bots $code); the marker file is still checked" || return 1
  DETAIL="marker $MARKER: bot and file in the data volume"
}

s_backup_old() {
  age-keygen -o "$PRIV/age-identity" >/dev/null 2>&1 || return 1
  chmod 600 "$PRIV/age-identity"
  local r
  r=$(age-keygen -y "$PRIV/age-identity")
  (cd "$VOLD" && scripts/backup.sh --dest "$B/plain-old") || fail "plain backup" || return 1
  (cd "$VOLD" && scripts/backup.sh --dest "$B/age-old" --age-recipient "$r") || fail "age backup" || return 1
  (cd "$VOLD" && scripts/restore.sh "$B/plain-old" --verify-only) || fail "plain --verify-only" || return 1
  (cd "$VOLD" && scripts/restore.sh "$B/age-old" --verify-only --identity "$PRIV/age-identity") || fail "age --verify-only" || return 1
  [[ $(stat -c %a "$B/plain-old") == 700 && $(stat -c %a "$B/age-old") == 700 ]] || fail "backup directories are not 0700" || return 1
  systemctl --user is-active --quiet woowtechbot.service || fail "bot not running again after the backups" || return 1
  DETAIL="plain and age backups made and verified (0700)"
}

s_upgrade() {
  local old
  old=$(image_id localhost/woowtechbot-podman:0.1.8-1)
  UPG_EPOCH=$(date +%s)
  UPG_NRESTARTS=$(systemctl --user show -p NRestarts --value woowtechbot.service 2>/dev/null)
  (cd "$VNEW" && scripts/install.sh) || return 1
  UPG_MAINPID_TS=$(systemctl --user show -p ExecMainStartTimestampMonotonic --value woowtechbot.service 2>/dev/null)
  UPG_CID=$(podman inspect --format '{{.Id}}' woowtechbot 2>/dev/null)
  [[ -n $(image_id localhost/woowtechbot-podman:0.1.11-1) ]] || fail "no 0.1.11-1 image" || return 1
  [[ $(image_id localhost/woowtechbot-podman:0.1.8-1) == "$old" ]] || fail "0.1.8-1 image was not kept" || return 1
  [[ $(running_image) == "$(image_id localhost/woowtechbot-podman:0.1.11-1)" ]] || fail "running image is not 0.1.11-1" || return 1
  [[ $(podman image inspect --format '{{index .Config.Labels "io.woowtech.base-image"}}' localhost/woowtechbot-podman:0.1.11-1) == "$NEW_BASE" ]] \
    || fail "0.1.11-1 is not built on the HA 0.1.11 candidate" || return 1
  DETAIL="upgraded to 0.1.11-1 on $NEW_BASE (HA 0.1.11 candidate); 0.1.8-1 image kept"
}

s_smoke_new() { smoke "$VNEW"; }

s_checks_new() {
  local v repo title phone edition
  get_health_version "$VNEW"
  v=$HV
  [[ $v == 0.1.219 ]] || fail "/api/health version '$v' ($HV_SRC), want 0.1.219" || return 1
  repo=$(curl -s --max-time 10 "$BASE/api/brand" | python3 -I -c 'import json,sys; print(json.load(sys.stdin).get("repository",""))')
  [[ $repo == "$PODMAN_REPO_WEB" ]] || fail "/api/brand repository '$repo'" || return 1
  edition=$(curl -s --max-time 10 "$BASE/api/brand" | python3 -I -c 'import json,sys; print(json.load(sys.stdin).get("editionVersion",""))')
  [[ $edition == 0.1.11-1 ]] || fail "/api/brand editionVersion '$edition', want 0.1.11-1" || return 1
  # The account page title (settings.scope.account); upstream's own account service strings keep MausBot.
  title=$(podman exec woowtechbot sh -c 'grep -rhoF -e "\"settings.scope.account\":\"你的 {app} 帳號\"" -e "\"settings.scope.account\":\"你的 woowtechbot 帳號\"" -e "\"settings.scope.account\":\"你的 MausBot 帳號\"" /app/dist' | sort -u)
  say "zh-TW account title: $title"
  [[ -n $title ]] || fail "the zh-TW account title (settings.scope.account) is not in /app/dist" || return 1
  [[ $title != *MausBot* ]] || fail "account title still says MausBot: $title" || return 1
  # Core rev2: the Add a device phone card names upstream's MausBot phone app (en and zh-TW), never this product.
  phone=$(podman exec woowtechbot sh -c 'grep -rhoE "\"devicesPage\.(add\.phoneLine|addFlow\.phoneLede)\":\"[^\"]*\"" /app/dist' | sort -u)
  say "phone card:"
  say "$phone"
  grep -qF 'Scan a code with the MausBot phone app' <<<"$phone" || fail "en phone card does not name the MausBot phone app" || return 1
  grep -qF '用 MausBot 手機 App 掃描 QR 碼' <<<"$phone" || fail "zh-TW phone card does not name the MausBot 手機 App" || return 1
  if grep -qiE 'woowtechbot|\{app\}' <<<"$phone"; then fail "phone card names this product or keeps {app}" || return 1; fi
  about_check "$VNEW" || return 1
  podman exec -u maus woowtechbot node /opt/woowtechbot-podman/antigravity-check.cjs || fail "antigravity-check" || return 1
  data_check "after upgrade" "$VNEW" || return 1
  DETAIL="core $v ($HV_SRC), $ABOUT_DETAIL, phone card en/zh-TW name MausBot, editionVersion $edition, releases/feedback -> $repo, no MausBot account title, antigravity-check ok; $DETAIL"
}

# HA e94a8a8 (managed MCP startup): with no protected Odoo connection turned on (install defaults leave both Odoo
# URLs empty), the 0.1.11-1 start logs that startup does not wait for the managed MCP sync, and the first start after
# the upgrade is the one still running well past the old 60 s window: no automatic systemd restart, same container,
# same main process start time, and no launcher exit in the log.
s_startup_new() {
  local want='no protected Odoo connection is turned on; startup does not wait' logs up n1 ts cid started i
  for i in $(seq 1 90); do
    started=$(podman inspect --format '{{.State.StartedAt}}' woowtechbot 2>/dev/null)
    up=$(( $(date +%s) - $(date -d "${started% *}" +%s 2>/dev/null || echo "$UPG_EPOCH") ))
    ((up >= 75)) && break
    sleep 1
  done
  say "container up ${up}s (started $started)"
  logs=$(podman logs woowtechbot 2>&1)
  grep -qF "$want" <<<"$logs" || logs="$logs"$'\n'"$(journalctl --user -u woowtechbot.service --since "@$UPG_EPOCH" --no-pager 2>&1)"
  say "managed MCP lines:"
  grep -F 'managed MCP' <<<"$logs" || say "(none)"
  grep -qF "$want" <<<"$logs" || fail "0.1.11-1 start did not log '$want'" || return 1
  if grep -qE 'managed MCP: (the server was not ready within|gave up|failed to apply)' <<<"$logs"; then
    fail "start log has a managed MCP timeout or failure" || return 1
  fi
  n1=$(systemctl --user show -p NRestarts --value woowtechbot.service 2>/dev/null)
  ts=$(systemctl --user show -p ExecMainStartTimestampMonotonic --value woowtechbot.service 2>/dev/null)
  cid=$(podman inspect --format '{{.Id}}' woowtechbot 2>/dev/null)
  say "NRestarts before upgrade ${UPG_NRESTARTS:-?}, now ${n1:-?}; main start ${UPG_MAINPID_TS:-?} -> ${ts:-?}; container ${UPG_CID:0:12} -> ${cid:0:12}"
  [[ -n $n1 && ( $n1 == 0 || $n1 == "${UPG_NRESTARTS:-x}" ) ]] || fail "systemd restarted woowtechbot.service after the upgrade (NRestarts ${UPG_NRESTARTS:-?} -> $n1)" || return 1
  [[ -n $ts && $ts == "$UPG_MAINPID_TS" ]] || fail "the service main process was started again after the upgrade" || return 1
  [[ -n $cid && $cid == "$UPG_CID" ]] || fail "the container was replaced after the upgrade" || return 1
  if journalctl --user -u woowtechbot.service --since "@$UPG_EPOCH" --no-pager 2>/dev/null | grep -F 'Scheduled restart job'; then
    fail "the user journal shows an automatic restart of woowtechbot.service after the upgrade" || return 1
  fi
  systemctl --user is-active --quiet woowtechbot.service || fail "service not active" || return 1
  [[ $(http "$BASE/api/health") == 200 ]] || fail "/api/health after ${up}s" || return 1
  DETAIL="log '$want'; first start up ${up}s, NRestarts ${n1}, same container and main process since the upgrade"
}

# about_check REPO: the About dialog's version line names core 0.1.219. With WTB_ABOUT_CHECK (about-check.cjs) and
# playwright on NODE_PATH it opens the page in headless Chromium, pairs, and opens About from the account menu, in
# English and zh-TW. Without them (a VM with no browser) it only looks for the version in the page bundle.
about_check() {
  local repo=$1 loc out want ok
  ABOUT_DETAIL=''
  EDITION=$(cat "$repo/VERSION")
  [[ $EDITION == 0.1.11-1 ]] || fail "About check: the checkout is $EDITION, want 0.1.11-1" || return 1
  if podman exec woowtechbot sh -c 'grep -rlF "\"0.1.219\"" /app/dist --include=*.js' | head -3 | grep -q .; then
    say "page bundle carries \"0.1.219\""
  else
    say "page bundle has no \"0.1.219\" literal"
  fi
  if [[ -z ${WTB_ABOUT_CHECK:-} || ! -f ${WTB_ABOUT_CHECK:-} ]]; then
    ABOUT_DETAIL='About: no browser on this host, bundle only'
    return 0
  fi
  for loc in en-US zh-TW; do
    "$repo/scripts/pair.sh" browser --json >"$PRIV/about-code.json" || fail "About ($loc): no pairing code" || return 1
    out=$(node "$WTB_ABOUT_CHECK" "$BASE" "$PRIV/about-code.json" "$OUT/logs/about-$loc.png" "$loc")
    rm -f "$PRIV/about-code.json"
    say "About ($loc): $out"
    # Core rev3: the first line names this package's version with the core's (OMB_EDITION_VERSION from the image).
    if [[ $loc == en-US ]]; then want="woowtechbot $EDITION (core OpenMausBot 0.1.219)"; else want="woowtechbot $EDITION（核心 OpenMausBot 0.1.219）"; fi
    ok=$(python3 -I -c 'import json,sys
try: d = json.loads(sys.argv[1])
except Exception: print("no result"); sys.exit()
t = d.get("text", "")
links = {l.get("text"): l.get("href") for l in d.get("links", [])}
lines = [x.strip() for x in t.split("\n") if x.strip()]
if not d.get("opened_by"): print("About did not open: " + str(d.get("error", "")) + " " + json.dumps(d.get("names", []), ensure_ascii=False)[:600])
elif d.get("title") != "woowtechbot": print("About title " + repr(d.get("title")))
elif sys.argv[2] not in lines: print("About version line is not " + repr(sys.argv[2]) + ": " + repr(t[:300]))
elif "OpenMausBot" not in t or "Apache License 2.0" not in t: print("About text lost the OpenMausBot / Apache notice: " + repr(t[:300]))
elif links.get("GitHub") != sys.argv[3]: print("About GitHub link " + repr(links.get("GitHub")) + ", want " + sys.argv[3])
elif links.get("OpenMausBot") != "https://github.com/milind-soni/OpenMausBot": print("About OpenMausBot link " + repr(links.get("OpenMausBot")))
else: print("ok " + d["opened_by"] + "; GitHub -> " + links["GitHub"] + ", OpenMausBot -> " + links["OpenMausBot"])' "$out" "$want" "$PODMAN_REPO_WEB")
    [[ $ok == ok* ]] || fail "About ($loc): $ok" || return 1
    ABOUT_DETAIL="${ABOUT_DETAIL:+$ABOUT_DETAIL, }About $loc '$want' (${ok#ok })"
  done
  "$repo/scripts/pair.sh" cancel all >/dev/null 2>&1 || :
}

s_derivative() {
  (cd "$VNEW" && tests/derivative-file-smokes.sh localhost/woowtechbot-podman:0.1.11-1 "$HA") || return 1
  DETAIL="HA $HA_COMMIT file generation, delivery and create+rich smokes on 0.1.11-1"
}

s_backup_new() {
  (cd "$VNEW" && scripts/backup.sh --dest "$B/plain-new") || fail "backup" || return 1
  (cd "$VNEW" && scripts/restore.sh "$B/plain-new" --verify-only) || fail "--verify-only" || return 1
  # A change after the backup must be gone after the restore; the marker must stay.
  podman exec woowtechbot sh -c 'printf after > /data/vm-test-after-backup.txt' || return 1
  (cd "$VNEW" && scripts/restore.sh "$B/plain-new" --yes) || fail "restore" || return 1
  podman healthcheck run woowtechbot >/dev/null || fail "not healthy after the restore" || return 1
  [[ $(http "$BASE/api/health") == 200 ]] || fail "/api/health after the restore" || return 1
  if podman exec woowtechbot test -e /data/vm-test-after-backup.txt; then fail "post-backup file survived the restore" || return 1; fi
  data_check "after 0.1.11-1 restore" "$VNEW" || return 1
  DETAIL="backup, verify-only and full restore on 0.1.11-1; post-backup change rolled back; $DETAIL"
}

s_rollback() {
  podman exec woowtechbot sh -c 'printf after > /data/vm-test-after-backup.txt' || return 1
  (cd "$VOLD" && scripts/install.sh) || fail "install.sh of 0.1.8-1" || return 1
  [[ $(running_image) == "$(image_id localhost/woowtechbot-podman:0.1.8-1)" ]] || fail "running image is not 0.1.8-1 after the rollback" || return 1
  if (cd "$VOLD" && scripts/restore.sh "$B/plain-new" --verify-only) >"$OUT/logs/rollback-refusal.txt" 2>&1; then
    fail "0.1.8-1 accepted a 0.1.11-1 backup" || return 1
  fi
  grep -q 'backup uses' "$OUT/logs/rollback-refusal.txt" || fail "refusal of the 0.1.11-1 backup had another reason" || return 1
  (cd "$VOLD" && scripts/restore.sh "$B/age-old" --identity "$PRIV/age-identity" --yes) || fail "restore of the pre-upgrade age backup" || return 1
  podman healthcheck run woowtechbot >/dev/null || fail "not healthy after the rollback restore" || return 1
  get_health_version "$VOLD"
  [[ -n $HV && $HV == "$VERSION_OLD" ]] || fail "core after rollback is '$HV' ($HV_SRC), want $VERSION_OLD" || return 1
  if podman exec woowtechbot test -e /data/vm-test-after-backup.txt; then fail "post-upgrade file survived the rollback restore" || return 1; fi
  data_check "after rollback" "$VOLD" || return 1
  DETAIL="0.1.8-1 reinstalled, 0.1.11-1 backup refused, pre-upgrade age backup restored, core $VERSION_OLD; $DETAIL"
}

s_smoke_rollback() { smoke "$VOLD"; }

s_uninstall() {
  local before after
  before=$(find "$BACKUP_ROOT" -mindepth 1 -maxdepth 1 -type d 2>/dev/null | wc -l)
  (cd "$VOLD" && scripts/uninstall.sh --purge --yes) || return 1
  after=$(find "$BACKUP_ROOT" -mindepth 1 -maxdepth 1 -type d 2>/dev/null | wc -l)
  ! podman volume exists woowtechbot-data || fail "data volume still there" || return 1
  ! podman container exists woowtechbot || fail "container still there" || return 1
  [[ ! -e $HOME/.config/woowtechbot ]] || fail "settings directory still there" || return 1
  ! systemctl --user cat woowtechbot.service >/dev/null 2>&1 || fail "unit still installed" || return 1
  ((after > before)) || fail "no final backup was written" || return 1
  DETAIL="purged: units, volume, network, secrets, settings gone; final backup kept ($after in $BACKUP_ROOT)"
}

# ---- HA PR #62 (0.1.9 candidate): managed MCP pending record, owner decisions, clean-up without connections ----
# A protected Odoo connection is turned on with a URL whose host the runner maps (host /etc/hosts, copied into the
# container by Podman) to the fake endpoint .github/runner-realtest/fake-odoo.py: a self-signed TLS listener the
# gateway can never finish a request with, so no real Odoo service is contacted. The owner API is the app's loopback
# port 8799, reached by podman exec (the same API the add-on's sync uses).
FAKE_HOST=woowtech-mcp-odoo.woowtech.io
FAKE_URL=https://$FAKE_HOST/private_vmtest/mcp
MANAGED_NAME=ha_woow_prod_odoo_ro
MANAGED_URL=http://127.0.0.1:8094/mcp
PENDING=/data/.woowtechbot-managed-mcp-pending.json
RS_EPOCH='' RS_NRESTARTS='' RS_TS='' RS_CID=''

resolve_in_container() {
  podman exec woowtechbot node -e 'require("dns").lookup(process.argv[1], { family: 4 }, (e, a) => console.log(a || ""))' "$1" 2>/dev/null
}
# mcp_entry: the managed entry as compact JSON ({} when there is none).
mcp_entry() {
  podman exec woowtechbot node -e '
fetch("http://127.0.0.1:8799/api/mcp/servers").then(r => r.json()).then(j => {
  const s = (j.servers || []).find(x => x.name === process.argv[1]);
  console.log(JSON.stringify(s ? { url: s.url, enabled: s.enabled } : {}));
}).catch(e => { console.log("error " + e.message); process.exit(1); })' "$MANAGED_NAME" 2>/dev/null
}
# mcp_call METHOD [BODY]: METHOD on the managed entry (POST goes to the collection); prints the HTTP status.
mcp_call() {
  podman exec woowtechbot node -e '
const [method, name, body] = process.argv.slice(1);
const path = method === "POST" ? "/api/mcp/servers" : "/api/mcp/servers/" + encodeURIComponent(name);
fetch("http://127.0.0.1:8799" + path, { method, headers: body ? { "content-type": "application/json" } : {}, body: body || undefined })
  .then(r => console.log(r.status)).catch(e => { console.log("error " + e.message); process.exit(1); })' "$1" "$MANAGED_NAME" "${2:-}" 2>/dev/null
}
pending_state() { podman exec woowtechbot sh -c 'stat -c "%U %G %a" "$1" && cat "$1"' sh "$PENDING" 2>/dev/null | tr '\n' ' '; }
fake_hits() { local c=0; [[ -f ${WTB_FAKE_ODOO_LOG:-/nonexistent} ]] && c=$(grep -vc '"event"' "$WTB_FAKE_ODOO_LOG"); echo "${c:-0}"; }

# wait_healthy SECONDS: /api/health through the entrance answers 200.
wait_healthy() {
  local i
  for i in $(seq 1 "$1"); do [[ $(http "$BASE/api/health") == 200 ]] && return 0; sleep 1; done
  return 1
}
# restart_bot: an owner's restart of the service (Quadlet recreates the container), then the start is watched.
restart_bot() {
  RS_EPOCH=$(date +%s)
  systemctl --user restart woowtechbot.service || return 1
  wait_healthy 300 || { say "not healthy 300 s after the restart"; return 1; }
  RS_NRESTARTS=$(systemctl --user show -p NRestarts --value woowtechbot.service)
  RS_TS=$(systemctl --user show -p ExecMainStartTimestampMonotonic --value woowtechbot.service)
  RS_CID=$(podman inspect --format '{{.Id}}' woowtechbot)
}
# start_kept WANT_LOG: the start watched by restart_bot (or install.sh) is still the same one 75 s after the container
# started (past the old 60 s window): no automatic restart, same main process and container, no launcher exit.
start_kept() {
  local started up n1 ts cid logs i
  for i in $(seq 1 120); do
    started=$(podman inspect --format '{{.State.StartedAt}}' woowtechbot 2>/dev/null)
    up=$(( $(date +%s) - $(date -d "${started% *}" +%s 2>/dev/null || echo "$RS_EPOCH") ))
    ((up >= 75)) && break
    sleep 1
  done
  logs=$(podman logs woowtechbot 2>&1)
  say "container up ${up}s; managed MCP lines:"
  grep -F 'managed MCP' <<<"$logs" || say "(none)"
  if [[ -n ${1:-} ]]; then grep -qF "$1" <<<"$logs" || fail "start did not log '$1'" || return 1; fi
  if grep -qE 'managed MCP: (the server was not ready within|failed to apply)|launcher (failed|exited)' <<<"$logs"; then
    fail "start log has a managed MCP failure or a launcher exit" || return 1
  fi
  n1=$(systemctl --user show -p NRestarts --value woowtechbot.service)
  ts=$(systemctl --user show -p ExecMainStartTimestampMonotonic --value woowtechbot.service)
  cid=$(podman inspect --format '{{.Id}}' woowtechbot 2>/dev/null)
  say "NRestarts ${RS_NRESTARTS} -> ${n1}; main start ${RS_TS} -> ${ts}; container ${RS_CID:0:12} -> ${cid:0:12}"
  [[ $n1 == "$RS_NRESTARTS" && $ts == "$RS_TS" && $cid == "$RS_CID" ]] || fail "the service was restarted after the start (NRestarts $RS_NRESTARTS -> $n1)" || return 1
  if journalctl --user -u woowtechbot.service --since "@$RS_EPOCH" --no-pager 2>/dev/null | grep -F 'Scheduled restart job'; then
    fail "automatic restart of woowtechbot.service in the user journal" || return 1
  fi
  systemctl --user is-active --quiet woowtechbot.service || fail "service not active" || return 1
  START_UP=$up
}
# wait_log TEXT SECONDS: TEXT appears in the current container's log.
wait_log() {
  local i
  for i in $(seq 1 "$2"); do podman logs woowtechbot 2>&1 | grep -qF "$1" && return 0; sleep 1; done
  return 1
}

# Turn the woow_prod connection on (fake URL) and check the pending record the add-on writes in the rootless /data.
s_mcp_on() {
  local ip entry st hostpath want_uid uid
  [[ -n ${WTB_FAKE_ODOO_IP:-} ]] || fail "no fake Odoo endpoint on this runner (WTB_FAKE_ODOO_IP)" || return 1
  ip=$(resolve_in_container "$FAKE_HOST")
  [[ $ip == "$WTB_FAKE_ODOO_IP" ]] || fail "$FAKE_HOST resolves to '${ip:-nothing}' in the container, not the fake endpoint; connection not turned on" || return 1
  [[ $(mcp_entry) == '{}' ]] || fail "managed entry already there before the connection: $(mcp_entry)" || return 1
  printf '%s' "$FAKE_URL" | (cd "$VNEW" && scripts/secret.sh set woow-prod-odoo-mcp-url) || fail "secret.sh set" || return 1
  RS_EPOCH=$(date +%s)
  (cd "$VNEW" && scripts/install.sh) || fail "install.sh with the connection on" || return 1
  wait_healthy 300 || fail "not healthy after install.sh" || return 1
  ip=$(resolve_in_container "$FAKE_HOST")
  if [[ $ip != "$WTB_FAKE_ODOO_IP" ]]; then
    (cd "$VNEW" && scripts/secret.sh clear woow-prod-odoo-mcp-url && scripts/install.sh) >/dev/null 2>&1
    fail "after install.sh $FAKE_HOST resolves to '${ip:-nothing}'; connection turned off again" || return 1
  fi
  wait_log "managed MCP: added $MANAGED_NAME" 240 || fail "no 'managed MCP: added $MANAGED_NAME' line" || return 1
  entry=$(mcp_entry)
  say "entry: $entry"
  [[ $entry == "{\"url\":\"$MANAGED_URL\",\"enabled\":true}" ]] || fail "entry after the add is $entry" || return 1
  st=$(pending_state)
  say "pending record: $st"
  [[ $st == 'maus maus 600 {"pending":[]} ' ]] || fail "pending record is '$st', want maus maus 600 {\"pending\":[]}" || return 1
  podman exec -u maus woowtechbot sh -c 'test -w "$1" && test -w /data && test ! -e "$1.tmp"' sh "$PENDING" || fail "maus cannot write the pending record or /data, or a .tmp is left" || return 1
  # The same file seen from the rootless host side: owned by maus's subordinate uid, not by the runner user or root.
  want_uid=$(podman exec woowtechbot id -u maus)
  hostpath=$(podman volume inspect --format '{{.Mountpoint}}' woowtechbot-data)/.woowtechbot-managed-mcp-pending.json
  uid=$(podman unshare stat -c %u "$hostpath")
  say "host side: $(stat -c '%u:%g %a' "$hostpath" 2>&1); inside the user namespace uid $uid (maus $want_uid)"
  [[ $uid == "$want_uid" && $(stat -c %u "$hostpath") != "$(id -u)" && $(stat -c %u "$hostpath") != 0 ]] || fail "host-side owner of the pending record is wrong" || return 1
  DETAIL="woow_prod on (fake endpoint $ip): entry added and enabled; $PENDING maus:maus 0600 {\"pending\":[]}, maus can write it and /data, host side subordinate uid (ns uid $uid); fake endpoint saw $(fake_hits) connection(s)"
}

# A half-added entry (created, never enabled) is finished on the next start, and the add-on clears its own record.
s_mcp_pending_finish() {
  local code entry st
  code=$(mcp_call PATCH '{"enabled":false}')
  [[ $code == 200 ]] || fail "owner API PATCH enabled:false answered $code" || return 1
  podman exec -u maus woowtechbot sh -c 'umask 077; printf "%s\n" "{\"pending\":[\"$2\"]}" > "$1"' sh "$PENDING" "$MANAGED_NAME" || fail "could not write the pending record as maus" || return 1
  say "before restart: entry $(mcp_entry); pending $(pending_state)"
  restart_bot || fail "restart" || return 1
  wait_log "managed MCP: enabled $MANAGED_NAME" 240 || fail "the next start did not enable the half-added entry" || return 1
  entry=$(mcp_entry)
  st=$(pending_state)
  say "after restart: entry $entry; pending $st"
  [[ $entry == "{\"url\":\"$MANAGED_URL\",\"enabled\":true}" ]] || fail "entry after the restart is $entry" || return 1
  [[ $st == 'maus maus 600 {"pending":[]} ' ]] || fail "pending record after the finish is '$st'" || return 1
  start_kept || return 1
  DETAIL="disabled entry + pending record (written as maus) -> next start logs 'enabled $MANAGED_NAME', entry on, record cleared (maus 0600 {\"pending\":[]}); start kept ${START_UP}s, no restart"
}

# An entry the owner turns off stays off across a container restart (the record is empty, so it is an owner decision).
s_mcp_owner_off() {
  local code entry st
  code=$(mcp_call PATCH '{"enabled":false}')
  [[ $code == 200 ]] || fail "owner API PATCH enabled:false answered $code" || return 1
  [[ $(mcp_entry) == "{\"url\":\"$MANAGED_URL\",\"enabled\":false}" ]] || fail "entry not off before the restart: $(mcp_entry)" || return 1
  restart_bot || fail "restart" || return 1
  start_kept || return 1
  entry=$(mcp_entry)
  st=$(pending_state)
  say "after restart: entry $entry; pending $st"
  [[ $entry == "{\"url\":\"$MANAGED_URL\",\"enabled\":false}" ]] || fail "the owner's off entry is now $entry" || return 1
  if podman logs woowtechbot 2>&1 | grep -E "managed MCP: .*(enabled|updated|added) $MANAGED_NAME"; then fail "the start changed the owner's off entry" || return 1; fi
  [[ $st == 'maus maus 600 {"pending":[]} ' ]] || fail "pending record is '$st'" || return 1
  DETAIL="owner turned the entry off -> restart (start kept ${START_UP}s, no restart) -> still off, no change logged, record empty"
}

# No connection turned on: the normal clean-up, then a same-name server the add-on does not manage. 0.1.8 exited 1 on
# it (restart loop); 0.1.9 only warns, keeps it and keeps running. Ends with the connection off and no entry.
s_mcp_cleanup_no_conn() {
  local code entry
  (cd "$VNEW" && scripts/secret.sh clear woow-prod-odoo-mcp-url) || fail "secret.sh clear" || return 1
  RS_EPOCH=$(date +%s)
  (cd "$VNEW" && scripts/install.sh) || fail "install.sh with the connection off" || return 1
  wait_healthy 300 || fail "not healthy after install.sh" || return 1
  RS_NRESTARTS=$(systemctl --user show -p NRestarts --value woowtechbot.service)
  RS_TS=$(systemctl --user show -p ExecMainStartTimestampMonotonic --value woowtechbot.service)
  RS_CID=$(podman inspect --format '{{.Id}}' woowtechbot)
  wait_log "managed MCP: removed $MANAGED_NAME" 240 || fail "the owner-off managed entry was not cleaned up with the connection off" || return 1
  [[ $(mcp_entry) == '{}' ]] || fail "entry still there after the clean-up: $(mcp_entry)" || return 1
  start_kept 'no protected Odoo connection is turned on; startup does not wait' || return 1
  local first="clean-up 'removed $MANAGED_NAME', start kept ${START_UP}s"
  code=$(mcp_call POST "{\"name\":\"$MANAGED_NAME\",\"type\":\"http\",\"url\":\"http://127.0.0.1:9/mcp\",\"headers\":{},\"enabled\":false,\"resultBudget\":16000,\"apps\":true}")
  [[ $code == 201 ]] || fail "owner API POST of the foreign same-name server answered $code" || return 1
  say "foreign entry: $(mcp_entry)"
  restart_bot || fail "restart with the foreign entry" || return 1
  wait_log 'could not remove a protected Odoo connection left from an earlier setting' 240 || fail "no clean-up deferred warning" || return 1
  start_kept 'the add-on keeps running, keeps that entry' || return 1
  entry=$(mcp_entry)
  [[ $entry == '{"url":"http://127.0.0.1:9/mcp","enabled":false}' ]] || fail "foreign entry after the start is $entry" || return 1
  code=$(mcp_call DELETE)
  [[ $code == 200 && $(mcp_entry) == '{}' ]] || fail "could not remove the foreign test entry ($code)" || return 1
  DETAIL="connection off: $first; foreign same-name server -> warning 'keeps running, keeps that entry', start kept ${START_UP}s, no restart, entry untouched (test entry removed after); fake endpoint saw $(fake_hits) connection(s) in all"
}

# ---- 0.1.9 (every setting optional): feature status file, start with every setting empty --------------------------
FEATURE_STATUS=/data/.woowtechbot-feature-status.json
ENV_FILE=$HOME/.config/woowtechbot/woowtechbot.env
# feature_status: "schema source features..." of the status file, or an error line.
feature_status() {
  podman exec woowtechbot cat "$FEATURE_STATUS" 2>/dev/null | python3 -I -c 'import json,sys
try: d = json.load(sys.stdin)
except Exception as e: print("unreadable " + type(e).__name__); sys.exit(1)
f = d.get("features")
if not isinstance(f, list): print("no features list"); sys.exit(1)
print(d.get("schema"), d.get("source"), " ".join(sorted("%s:%s:%s" % (x.get("name"), x.get("enabled"), x.get("reason")) for x in f)) or "(none)")'
}

# After the upgrade: the 0.1.9 entry wrote the status file (it did not exist under 0.1.8-1).
s_feature_status_new() {
  local st
  podman exec woowtechbot test -f "$FEATURE_STATUS" || fail "$FEATURE_STATUS missing after the upgrade" || return 1
  say "$(podman exec woowtechbot stat -c '%U:%G %a %s bytes' "$FEATURE_STATUS")"
  st=$(feature_status) || fail "status file: $st" || return 1
  say "status: $st"
  [[ ${st%% *} == woowtechbot-feature-status-v1 ]] || fail "status schema '${st%% *}', want woowtechbot-feature-status-v1" || return 1
  [[ $(cut -d' ' -f2 <<<"$st") == podman-entry ]] || fail "status source '$(cut -d' ' -f2 <<<"$st")', want podman-entry" || return 1
  if podman exec woowtechbot grep -qiE 'https?://|password|token|secret' "$FEATURE_STATUS"; then fail "status file carries a value" || return 1; fi
  DETAIL="$FEATURE_STATUS present after the upgrade: schema $(cut -d' ' -f1 <<<"$st"), source $(cut -d' ' -f2 <<<"$st"), features $(cut -d' ' -f3- <<<"$st"); no values"
}

# Every setting in the upgraded env file emptied (KEY=), install.sh of 0.1.11-1, and the bot still starts and stays up.
# The env file is put back afterwards for the rollback to 0.1.8-1 (which still needs its settings).
s_empty_settings_new() {
  local rc=0 n st
  cp -p "$ENV_FILE" "$PRIV/env-before-empty" || return 1
  sed -E 's/^([A-Z][A-Z0-9_]*)=.*/\1=/' "$PRIV/env-before-empty" >"$ENV_FILE" || return 1
  n=$(grep -cE '^[A-Z][A-Z0-9_]*=$' "$ENV_FILE")
  ! grep -qE '^[A-Z][A-Z0-9_]*=.+' "$ENV_FILE" || fail "env file still has a value" || rc=1
  say "env file: $n settings, all empty"
  if ((rc == 0)); then
    RS_EPOCH=$(date +%s)
    (cd "$VNEW" && timeout 3600 scripts/install.sh) || fail "install.sh of 0.1.11-1 with every setting empty" || rc=1
  fi
  if ((rc == 0)); then
    set_base
    wait_healthy 300 || fail "not healthy 300 s after install.sh with every setting empty" || rc=1
  fi
  if ((rc == 0)); then
    RS_NRESTARTS=$(systemctl --user show -p NRestarts --value woowtechbot.service)
    RS_TS=$(systemctl --user show -p ExecMainStartTimestampMonotonic --value woowtechbot.service)
    RS_CID=$(podman inspect --format '{{.Id}}' woowtechbot)
    [[ $(running_image) == "$(image_id localhost/woowtechbot-podman:0.1.11-1)" ]] || fail "running image is not 0.1.11-1" || rc=1
    start_kept || rc=1
    st=$(feature_status) || fail "status file after the empty start: $st" || rc=1
    say "status: $st"
    [[ ${st%% *} == woowtechbot-feature-status-v1 ]] || fail "status schema '${st%% *}' after the empty start" || rc=1
    data_check "after the empty-settings start" "$VNEW" || rc=1
  fi
  podman logs woowtechbot 2>&1 | grep -E '^woowtechbot: |未啟用|使用預設值|settings' | tail -20 || :
  # Put the settings back (the rollback uses them); 0.1.8-1's install.sh recreates the units from them.
  cp -p "$PRIV/env-before-empty" "$ENV_FILE" && rm -f "$PRIV/env-before-empty"
  set_base
  ((rc == 0)) || return 1
  DETAIL="$n settings all empty -> install.sh 0.1.11-1 exit 0, healthy, start kept ${START_UP}s (NRestarts $RS_NRESTARTS), status $st; $DETAIL; env file put back"
}

# ---- run --------------------------------------------------------------------------------------
write_result running
step preflight 1 s_preflight
step clone 1 s_clone
step ha-load 1 s_ha_load
step pins-0.1.11-1 1 s_pins
step pins-unit-tests 0 s_pins_tests
step install-0.1.8-1 1 s_install_old
step smoke-0.1.8-1 0 s_smoke_old
step marker 0 s_marker
step backup-0.1.8-1 1 s_backup_old
step upgrade-0.1.11-1 1 s_upgrade
step smoke-0.1.11-1 0 s_smoke_new
step checks-0.1.11-1 0 s_checks_new
step line-door-0.1.11-1 0 s_line_door
step startup-0.1.11-1 0 s_startup_new
step feature-status-0.1.11-1 0 s_feature_status_new
step derivative-file-smokes 0 s_derivative
step backup-restore-0.1.11-1 0 s_backup_new
step mcp-on-pending-file 0 s_mcp_on
step mcp-pending-finish 0 s_mcp_pending_finish
step mcp-owner-off-kept 0 s_mcp_owner_off
step mcp-cleanup-no-connection 0 s_mcp_cleanup_no_conn
step empty-settings-0.1.11-1 0 s_empty_settings_new
step rollback-0.1.8-1 0 s_rollback
step smoke-after-rollback 0 s_smoke_rollback
step uninstall-purge 0 s_uninstall
write_result "done"
printf 'vm-test: done, see %s\n' "$RESULT"
