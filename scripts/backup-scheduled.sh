#!/usr/bin/env bash
# Scheduled same-host backup. Exit 75 means skipped: no running work is intentionally stopped.
# The idle check cannot prevent a request arriving between the check and service stop.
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

# A scheduled job must not start an intentionally stopped bot or use an image from a different checkout.
systemctl --user is-active --quiet woowtechbot.service || { ql_info 'skipped: service is not active'; exit 75; }
image=$(podman inspect --format '{{.ImageName}}' woowtechbot) || { ql_warn 'cannot inspect the running bot'; exit 1; }
[[ $image == "$WTB_IMAGE" ]] || { ql_warn 'running image differs from this checkout; skipped'; exit 75; }

# Failure, timeout, an unexpected response or a working/waiting bot must never be treated as idle.
set +e
timeout 20 podman exec -i woowtechbot node --input-type=module <<'NODE'
try {
  const response = await fetch('http://127.0.0.1:8799/api/bots?messages=0', {signal: AbortSignal.timeout(10000)});
  if (!response.ok) process.exit(1);
  const body = await response.json();
  if (!Array.isArray(body.bots)) process.exit(1);
  for (const bot of body.bots) {
    if (typeof bot.busy !== 'boolean' || typeof bot.waitingForTeammates !== 'boolean') process.exit(1);
    if (bot.busy || bot.waitingForTeammates) process.exit(75);
  }
} catch { process.exit(1); }
NODE
state=$?
set -e
if ((state == 75)); then ql_info 'skipped: a bot is working or waiting'; exit 75; fi
if ((state != 0)); then ql_warn "idle check failed ($state); backup not started"; exit 1; fi
if ((check_only)); then ql_info 'service is idle and image matches; backup not started'; exit 0; fi

# Scheduled backups live apart from manual and pre-restore backups. Retention never touches those.
schedule_root=$BACKUP_ROOT/scheduled
[[ ! -L $schedule_root ]] || { ql_warn 'scheduled backup directory is a symlink'; exit 1; }
(umask 077; mkdir -p -- "$schedule_root")
chmod 700 -- "$schedule_root"
dest=$schedule_root/backup-$(date -u +%Y%m%d-%H%M%S)
n=2
while [[ -e $dest || -L $dest ]]; do dest=$schedule_root/backup-$(date -u +%Y%m%d-%H%M%S)-$n; n=$((n + 1)); done
# ql_lock is inherited by the two child scripts. Each only prints the backup path on stdout.
backup=$(bash "$REPO/scripts/backup.sh" --dest "$dest")
[[ -d $backup && $backup == "$dest" && ! -L $backup ]] || { ql_warn 'backup returned an unexpected path'; exit 1; }
bash "$REPO/scripts/restore.sh" "$backup" --verify-only
ql_info "scheduled backup verified: $backup"
python3 "$REPO/scripts/backup-retention.py" "$schedule_root" --apply
