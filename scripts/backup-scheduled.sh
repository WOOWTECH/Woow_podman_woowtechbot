#!/usr/bin/env bash
# Scheduled same-host cold backup. Exit 75 means skipped: nothing was stopped and nothing needs attention.
# The service is stopped only after the application has agreed to hold its maintenance gate for this job
# (POST /api/workspace-backup/hold on its loopback API, reached with podman exec): new work is refused, none
# is running, and the hold outlasts the stop. An image without that API is never stopped by this job.
# Exit status: 0 verified backup (or --check-only found nothing in the way), 75 skipped, 1 failed, 2 usage.
# The third night in a row that the bot is too busy fails instead of skipping, so that somebody hears of it.
# shellcheck source-path=SCRIPTDIR
set -euo pipefail
REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
# shellcheck source=lib/quadlet-lib.sh
. "$REPO/scripts/lib/quadlet-lib.sh"
# shellcheck source=common.sh
. "$REPO/scripts/common.sh"
export QL_LOG_PREFIX=scheduled-backup
check_only=0
if [[ ${1:-} == --check-only && $# == 1 ]]; then check_only=1
elif (($#)); then printf 'usage: %s [--check-only]\n' "$0" >&2; exit 2
fi
ql_require_rootless
ql_require_user_systemd
ql_lock "$APP"

# A busy night needs nobody. A bot that is busy every night does: it would have no backups and nobody would know.
MAX_SKIPS=3
skips_file=$(app_state_dir)/scheduled-skips
skip_busy() {
  local n=0
  ql_info "skipped: $1"
  ((check_only == 0)) || exit 75
  if [[ -f $skips_file ]]; then read -r n <"$skips_file" || true; fi
  [[ $n =~ ^[0-9]{1,6}$ ]] || n=0
  n=$((10#$n + 1))
  printf '%s\n' "$n" >"$skips_file" || { ql_warn "cannot count the skipped backups in $skips_file"; exit 1; }
  ((n >= MAX_SKIPS)) || exit 75
  ql_warn "the last $n scheduled backups were all skipped, so there is no recent one; run scripts/backup.sh when the bot can stop"
  exit 1
}

# A scheduled job must not start an intentionally stopped bot.
systemctl --user is-active --quiet woowtechbot.service || { ql_info 'skipped: service is not active'; exit 75; }
# Nor record this checkout's version for the data of another image. That does not pass by itself, so it is a failure.
# Images are compared by ID: install.sh starts the image it verified by its ID, and podman then shows no tag for it.
running=$(podman inspect --format '{{.Image}}' woowtechbot) || { ql_warn 'cannot inspect the running bot'; exit 1; }
wanted=$(podman image inspect --format '{{.Id}}' "$WTB_IMAGE") \
  || { ql_warn "the image of this checkout ($WTB_IMAGE) is not on this host; run scripts/install.sh. Backup not started"; exit 1; }
[[ -n $running && ${running#sha256:} == "${wanted#sha256:}" ]] \
  || { ql_warn 'the running image is not the one of this checkout; run scripts/install.sh. Backup not started'; exit 1; }

# Failure, timeout, an unexpected response or a working/waiting bot must never be treated as idle.
set +e
timeout 20 podman exec -i woowtechbot node --input-type=module <<'NODE'
try {
  const response = await fetch('http://127.0.0.1:8799/api/bots?messages=0', {signal: AbortSignal.timeout(10000)});
  if (!response.ok) process.exit(1);
  const body = await response.json();
  if (!Array.isArray(body.bots)) process.exit(1);
  // Work is on a bot's tasks (one per thread); a top-level busy is honoured where a server sends one.
  for (const bot of body.bots) {
    if (typeof bot.waitingForTeammates !== 'boolean' || !Array.isArray(bot.tasks)) process.exit(1);
    if (bot.tasks.some(task => typeof task?.busy !== 'boolean') || ('busy' in bot && typeof bot.busy !== 'boolean')) process.exit(1);
  }
  if (body.bots.some(bot => bot.busy === true || bot.waitingForTeammates || bot.tasks.some(task => task.busy))) process.exit(75);
} catch { process.exit(1); }
NODE
state=$?
set -e
if ((state == 75)); then skip_busy 'a bot is working or waiting'; fi
if ((state != 0)); then ql_warn "idle check failed ($state); backup not started"; exit 1; fi
if ((check_only)); then ql_info 'service is idle and image matches; backup not started'; exit 0; fi

# Scheduled backups live apart from manual and pre-restore backups. Retention never touches those, and this
# job never runs it: deleting backups stays off (see backup-retention.py).
schedule_root=$BACKUP_ROOT/scheduled
[[ ! -L $schedule_root ]] || { ql_warn 'scheduled backup directory is a symlink'; exit 1; }
(umask 077; mkdir -p -- "$schedule_root")
chmod 700 -- "$schedule_root"
dest=$schedule_root/backup-$(date -u +%Y%m%d-%H%M%S)
n=2
while [[ -e $dest || -L $dest ]]; do dest=$schedule_root/backup-$(date -u +%Y%m%d-%H%M%S)-$n; n=$((n + 1)); done

# The idle check above is only a look. What keeps work from arriving later is the application's own
# maintenance gate, held for this job. Its lease id lets whoever has it release the hold: it stays in this
# shell, never in an environment, argument, URL or log line (podman exec gets it on stdin).
HOLD_SECONDS=300 # asked for (the application accepts 5 to 600): backup.sh's checks, then the stop
HOLD_MARGIN=60   # what must be left of it when the stop begins: systemd's stop timeout
hold_id=''
read -r -d '' HOLD_TAKE_JS <<'NODE' || true
const fail = (code, why) => { process.stderr.write(`${why}\n`); process.exit(code); };
try {
  const response = await fetch('http://127.0.0.1:8799/api/workspace-backup/hold', {
    method: 'POST', headers: {'content-type': 'application/json'},
    body: JSON.stringify({ttlSeconds: Number(process.argv[1])}), signal: AbortSignal.timeout(20000),
  });
  let body = {};
  try { const parsed = JSON.parse(await response.text()); if (parsed && typeof parsed === 'object') body = parsed; } catch {}
  const why = String(body.error ?? '').replace(/[^\x20-\x7e]/g, ' ').slice(0, 200);
  if (response.status === 409) fail(75, why);
  if (response.status === 404) fail(64, 'this image has no maintenance hold');
  if (response.status !== 200) fail(1, `the application answered ${response.status}: ${why}`);
  if (body.held !== true || typeof body.leaseId !== 'string' || !Number.isInteger(body.ttlSeconds)) fail(1, 'the answer is not a maintenance hold');
  process.stdout.write(`${body.leaseId}\n${body.ttlSeconds}\n`);
} catch { fail(1, 'no usable answer'); }
NODE
read -r -d '' HOLD_RELEASE_JS <<'NODE' || true
let id = '';
for await (const chunk of process.stdin) id += chunk;
try {
  const response = await fetch('http://127.0.0.1:8799/api/workspace-backup/hold', {
    method: 'DELETE', headers: {'content-type': 'application/json'},
    body: JSON.stringify({leaseId: id.trim()}), signal: AbortSignal.timeout(20000),
  });
  process.exit(response.status === 200 ? 0 : response.status === 404 ? 64 : 1);
} catch { process.exit(1); }
NODE

# Give the application back. A hold that is already over (the service was restarted, or the time ran out)
# is not a problem; one that cannot be released ends by itself within HOLD_SECONDS.
release_hold() {
  local id=$hold_id status=0
  [[ -n $id ]] || return 0
  hold_id=''
  printf '%s' "$id" | timeout 30 podman exec -i woowtechbot node --input-type=module -e "$HOLD_RELEASE_JS" || status=$?
  case $status in
    0) ql_info 'maintenance hold released' ;;
    64) ql_info 'maintenance hold had already ended' ;;
    *) ql_warn "could not release the maintenance hold ($status); it ends by itself within $HOLD_SECONDS s" ;;
  esac
  return 0
}
# backup.sh starts again what it stopped, even when it fails; this covers it being killed in between.
ensure_service_up() {
  systemctl --user is-active --quiet woowtechbot.service && return 0
  ql_warn 'woowtechbot.service is not running after the backup job; starting it'
  systemctl --user start woowtechbot.service || ql_warn 'could not start woowtechbot.service; start it by hand'
  return 0
}
ql_cleanup hold release_hold

# The wait for the answer counts against the hold. Seconds since boot, as setting the host's clock moves neither
# them nor the application's timer.
read -r asked_at _ </proc/uptime
set +e
answer=$(timeout 30 podman exec -i woowtechbot node --input-type=module -e "$HOLD_TAKE_JS" -- "$HOLD_SECONDS" </dev/null)
state=$?
set -e
case $state in
  0) ;;
  75) skip_busy 'the application is busy or already held' ;;
  64) ql_warn 'the running image has no maintenance hold; it is never stopped without one. Use an image that has it'; exit 1 ;;
  *) ql_warn "maintenance hold not taken ($state); nothing was stopped"; exit 1 ;;
esac
granted=''
{ IFS= read -r hold_id; IFS= read -r granted; } <<<"$answer" || true
if [[ ! $hold_id =~ ^[A-Za-z0-9-]{8,128}$ || ! $granted =~ ^[0-9]{1,4}$ ]]; then
  hold_id=''
  ql_warn 'the application gave no usable hold; nothing was stopped (a hold it may have taken ends by itself)'
  exit 1
fi
ql_info "maintenance hold taken for $granted s"
deadline=$((${asked_at%%.*} + granted - HOLD_MARGIN))

# ql_lock is inherited by the child scripts. backup.sh prints only the backup path on stdout; it stops the
# service, copies, starts it and waits until it is healthy, and refuses to stop it after the deadline.
ql_cleanup service ensure_service_up
backup=$(WTB_HOLD_STOP_DEADLINE=$deadline bash "$REPO/scripts/backup.sh" --dest "$dest")
[[ -d $backup && $backup == "$dest" && ! -L $backup ]] || { ql_warn 'backup returned an unexpected path'; exit 1; }
bash "$REPO/scripts/restore.sh" "$backup" --verify-only
rm -f -- "$skips_file"
ql_info "scheduled backup verified: $backup"
