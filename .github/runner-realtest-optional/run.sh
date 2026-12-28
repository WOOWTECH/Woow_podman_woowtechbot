#!/usr/bin/env bash
# .github/runner-realtest-optional/run.sh: 0.1.9 "every setting optional" on a disposable GitHub runner.
# Test branch only. As the runner user (rootless Podman, systemd user manager, linger):
#   env file with every value empty -> install.sh -> healthy -> no feature reported -> Cockpit root helper:
#   state, a browser one-time code redeemed once for an administrator session -> check-public.sh without
#   WTB_PUBLIC_URL -> two switches on without their settings -> install.sh still succeeds, the bot restarts,
#   both features are reported off (log line, status file, Cockpit helper state) and the rest keeps working.
# Never prints a pairing code, cookie or credential. Results: $OUT/result.txt and $OUT/logs/.
set -uo pipefail
REPO=${REPO:?checkout of this branch}
OUT=${OUT:-$HOME/optional-test-out}
mkdir -p "$OUT/logs"
chmod 700 "$OUT"
export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
export DBUS_SESSION_BUS_ADDRESS=${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}
ENV_FILE=$HOME/.config/woowtechbot/woowtechbot.env
HELPER=/usr/local/libexec/woowtech-cockpit-woowtechbot
BASE=http://127.0.0.1:18799
SECRET_DIR=$(mktemp -d "${TMPDIR:-/tmp}/wtb-opt.XXXXXX")
chmod 700 "$SECRET_DIR"
trap 'rm -rf "$SECRET_DIR"' EXIT
pass=0 fail=0 stop=0
: >"$OUT/result.txt"

# step <name> <function>: runs the function with its output in logs/<name>.log; a failure stops the rest
step() {
  local name=$1 start rc
  shift
  if ((stop)); then printf 'skip %s\n' "$name" | tee -a "$OUT/result.txt"; return; fi
  start=$(date +%s)
  # a subshell per step: the steps use set -e and cd, neither may leak into this driver
  ("$@") >"$OUT/logs/$name.log" 2>&1
  rc=$?
  if ((rc == 0)); then
    pass=$((pass + 1)); printf 'ok   %-24s %4ss %s\n' "$name" "$(($(date +%s) - start))" "$(tail -1 "$OUT/logs/$name.log")" | tee -a "$OUT/result.txt"
  else
    fail=$((fail + 1)); stop=1
    printf 'FAIL %-24s %4ss rc=%s\n' "$name" "$(($(date +%s) - start))" "$rc" | tee -a "$OUT/result.txt"
    tail -40 "$OUT/logs/$name.log"
  fi
}

status_file() { podman exec woowtechbot cat /data/.woowtechbot-feature-status.json; }
features() { status_file | python3 -I -c 'import json,sys; d=json.load(sys.stdin); assert d["schema"]=="woowtechbot-feature-status-v1"; print(" ".join(sorted("%s:%s" % (f["name"], f["reason"]) for f in d["features"])))'; }
wait_healthy() {
  local i
  for i in $(seq 1 120); do
    if [[ $(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$BASE/api/health") == 200 ]] &&
      [[ $(podman inspect --format '{{.State.Health.Status}}' woowtechbot 2>/dev/null) == healthy ]]; then return 0; fi
    sleep 5
  done
  return 1
}

s_preflight() {
  set -e
  sudo DEBIAN_FRONTEND=noninteractive apt-get update -q
  sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -q podman uidmap slirp4netns passt dbus-user-session
  if ! grep -q "^$(id -un):" /etc/subuid || ! grep -q "^$(id -un):" /etc/subgid; then
    sudo usermod --add-subuids 100000-165535 --add-subgids 100000-165535 "$(id -un)"
  fi
  sudo loginctl enable-linger "$(id -un)"
  for _ in $(seq 30); do [[ -S $XDG_RUNTIME_DIR/bus ]] && break; sleep 1; done
  systemctl --user is-system-running || true
  podman --version
  . /etc/os-release; echo "$PRETTY_NAME, $(nproc) cpu, $(free -g | awk '/Mem:/ {print $2}') GiB"
}

s_empty_env() {
  set -e
  mkdir -p "${ENV_FILE%/*}"
  chmod 700 "${ENV_FILE%/*}"
  sed -E 's/^([A-Z][A-Z0-9_]*)=.*/\1=/' "$REPO/config/woowtechbot.env.example" >"$ENV_FILE"
  chmod 600 "$ENV_FILE"
  # every KEY= line is empty
  ! grep -E '^[A-Z][A-Z0-9_]*=.+' "$ENV_FILE"
  echo "env file: $(grep -cE '^[A-Z][A-Z0-9_]*=$' "$ENV_FILE") settings, all empty"
}

s_install_empty() {
  set -e
  cd "$REPO"
  timeout 3600 scripts/install.sh
  echo "install.sh with every setting empty: exit 0"
}

s_healthy_empty() {
  set -e
  systemctl --user is-active woowtechbot.service
  wait_healthy
  [[ -z $(features) ]]
  # the defaults reached the add-on: Asia/Taipei and 3 turns in supervisor.cjs's environment (only these keys are read)
  # the process whose first argument is the add-on's supervisor.cjs (not this shell, whose script names it too)
  podman exec woowtechbot sh -c 'for p in /proc/[0-9]*; do [ "$(tr "\0" "\n" <$p/cmdline 2>/dev/null | sed -n 2p)" = /opt/omb-addon/supervisor.cjs ] || continue; tr "\0" "\n" <$p/environ | grep -E "^(TZ|OMB_TURNS_MAX_RUNNING)="; break; done' | sort >"$SECRET_DIR/env"
  cat "$SECRET_DIR/env"
  [[ $(tr '\n' ' ' <"$SECRET_DIR/env") == 'OMB_TURNS_MAX_RUNNING=3 TZ=Asia/Taipei ' ]]
  podman port woowtechbot | grep -q '127.0.0.1:18799'
  echo "healthy on 127.0.0.1:18799, no feature reported, TZ=Asia/Taipei, 3 turns"
}

s_cockpit_helper() {
  set -e
  sudo install -D -m 0755 -o root -g root "$REPO/cockpit/woowtech-cockpit-woowtechbot" "$HELPER"
  sudo install -d -m 0755 -o root -g root /etc/woowtech-cockpit/woowtechbot
  printf '{"owner": "%s"}\n' "$(id -un)" | sudo tee /etc/woowtech-cockpit/woowtechbot/config.json >/dev/null
  sudo chmod 0644 /etc/woowtech-cockpit/woowtechbot/config.json
  sudo "$HELPER" state >"$SECRET_DIR/state.json"
  python3 -I - "$SECRET_DIR/state.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
app = d['app']
assert d['container']['status'] == 'running', d['container']
assert app, d.get('appError')
assert app['publicUrl'] == '' and app['adminEmailConfigured'] is False and app['emailReady'] is False, app
assert app['features'] == [], app['features']
print('helper state: running, no public URL, no first admin email, no mail, features []')
PY
}

s_cockpit_pair() {
  set -e
  sudo "$HELPER" pair browser >"$SECRET_DIR/pair.json"
  python3 -I - "$SECRET_DIR/pair.json" "$SECRET_DIR/body.json" <<'PY'
import json, sys
p = json.load(open(sys.argv[1]))['pairing']
assert p['kind'] == 'browser' and isinstance(p['code'], str) and p['code'], 'no browser code'
assert p['url'].startswith('http://127.0.0.1:18799/pair#code='), 'the link does not use the local entrance'
open(sys.argv[2], 'w').write(json.dumps({'code': p['code'], 'cookie': True, 'label': 'optional-settings-test'}))
print('browser code minted by the Cockpit helper (not shown)')
PY
  local first second session
  first=$(curl -s -o /dev/null -w '%{http_code}' --max-time 15 -c "$SECRET_DIR/jar" -H 'content-type: application/json' \
    --data @"$SECRET_DIR/body.json" "$BASE/api/auth/pair")
  [[ $first == 200 ]] || { echo "redeem answered $first"; return 1; }
  [[ $(curl -s -o /dev/null -w '%{http_code}' --max-time 15 -b "$SECRET_DIR/jar" "$BASE/api/auth/session") == 200 ]]
  # the signed-in devices, as the Cockpit page lists them (labels and scopes, never a token)
  sudo "$HELPER" state >"$SECRET_DIR/state.json"
  python3 -I - "$SECRET_DIR/state.json" <<'PY'
import json, sys
devices = json.load(open(sys.argv[1]))['app']['devices']
mine = [d for d in devices if d.get('label') == 'optional-settings-test']
assert len(mine) == 1, [d.get('label') for d in devices]
assert 'admin' in (mine[0].get('scopes') or []), mine[0].get('scopes')
print('signed-in device optional-settings-test scopes:', sorted(mine[0]['scopes']))
PY
  second=$(curl -s -o /dev/null -w '%{http_code}' --max-time 15 -H 'content-type: application/json' \
    --data @"$SECRET_DIR/body.json" "$BASE/api/auth/pair")
  [[ $second == 401 ]] || { echo "the code worked twice ($second)"; return 1; }
  session=$(curl -s -o /dev/null -w '%{http_code}' --max-time 15 -b "$SECRET_DIR/jar" -H 'content-type: application/json' --data '{}' "$BASE/api/auth/logout")
  [[ $session == 200 ]] || { echo "logout answered $session"; return 1; }
  rm -f "$SECRET_DIR/pair.json" "$SECRET_DIR/body.json" "$SECRET_DIR/jar" "$SECRET_DIR/session.json"
  echo "Cockpit browser code: admin session once, refused the second time (401), signed out"
}

s_check_public_empty() {
  set -e
  cd "$REPO"
  scripts/check-public.sh | tee "$SECRET_DIR/public.txt"
  grep -q 'WTB_PUBLIC_URL is not set' "$SECRET_DIR/public.txt"
  echo "check-public.sh without WTB_PUBLIC_URL: explains browser + Cockpit pairing, exit 0"
}

s_half_filled() {
  set -e
  cd "$REPO"
  local started_before started_after
  started_before=$(podman inspect --format '{{.State.StartedAt}}' woowtechbot)
  timeout 1800 scripts/install.sh --set WTB_ANDROID_PUSH_ENABLED=true --set WTB_LLM_GW_ENABLED=true
  wait_healthy
  started_after=$(podman inspect --format '{{.State.StartedAt}}' woowtechbot)
  [[ $started_before != "$started_after" ]] || { echo 'the bot was not restarted'; return 1; }
  [[ $(features) == 'android_push:missing_relay_url llm_gw:missing_upstream' ]] || { echo "status file: $(features)"; return 1; }
  podman logs woowtechbot >"$SECRET_DIR/logs.txt" 2>&1
  grep -F 'android_push: missing_relay_url' "$SECRET_DIR/logs.txt"
  grep -F 'llm_gw: missing_upstream' "$SECRET_DIR/logs.txt"
  [[ $(systemctl --user show -p NRestarts --value woowtechbot.service) == 0 ]]
  sudo "$HELPER" state >"$SECRET_DIR/state.json"
  python3 -I - "$SECRET_DIR/state.json" <<'PY'
import json, sys
app = json.load(open(sys.argv[1]))['app']
got = sorted((f['name'], f['enabled'], f['reason']) for f in app['features'])
assert got == [('android_push', False, 'missing_relay_url'), ('llm_gw', False, 'missing_upstream')], got
print('helper state lists:', got)
PY
  echo "two switches on without their settings: installed, restarted, healthy, both reported off, NRestarts 0"
}

s_back_to_empty() {
  set -e
  cd "$REPO"
  timeout 1800 scripts/install.sh --set WTB_ANDROID_PUSH_ENABLED= --set WTB_LLM_GW_ENABLED=
  wait_healthy
  [[ -z $(features) ]] || { echo "status file: $(features)"; return 1; }
  echo "switches cleared again (empty): nothing reported"
}

step preflight s_preflight
step empty-env s_empty_env
step install-empty s_install_empty
step healthy-empty s_healthy_empty
step cockpit-helper-state s_cockpit_helper
step cockpit-browser-code s_cockpit_pair
step check-public-empty s_check_public_empty
step half-filled s_half_filled
step back-to-empty s_back_to_empty
# the container log has no credential (none is set in this test) and no pairing code (never printed)
podman logs woowtechbot 2>&1 | grep -E '^woowtechbot: |settings|managed MCP' >"$OUT/logs/container-woowtechbot-lines.log" || true
printf '%d passed, %d failed\n' "$pass" "$fail" | tee -a "$OUT/result.txt"
((fail == 0))
