#!/usr/bin/env bash
# Install or inspect an optional user timer. Never deletes existing backups.
set -euo pipefail
case ${1:-} in
  install)
    (($# == 1)) || exit 2
    echo 'Installation disabled: the daily backup stays off until the running image has the application maintenance hold and the owner turns it on (docs/scheduled-backup-hold.md).' >&2
    exit 1
    ;;
  status)
    (($# == 1)) || exit 2
    systemctl --user status woowtechbot-backup.timer --no-pager
    ;;
  *) echo "usage: $0 install|status" >&2; exit 2 ;;
esac
