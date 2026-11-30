#!/usr/bin/env bash
# Install or inspect an optional user timer. Never deletes existing backups.
set -euo pipefail
REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
unit_dir=${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user
case ${1:-} in
  install)
    (($# == 1)) || exit 2
    [[ $REPO =~ ^/[a-zA-Z0-9_./-]+$ ]] || { echo 'unsupported checkout path for systemd unit' >&2; exit 1; }
    for file in woowtechbot-backup.service woowtechbot-backup.timer; do
      [[ ! -e $unit_dir/$file ]] || { echo "$unit_dir/$file already exists; inspect before replacing" >&2; exit 1; }
    done
    mkdir -p "$unit_dir"
    sed "s|@REPO@|$REPO|g" "$REPO/backup-schedule/woowtechbot-backup.service" >"$unit_dir/woowtechbot-backup.service"
    cp "$REPO/backup-schedule/woowtechbot-backup.timer" "$unit_dir/woowtechbot-backup.timer"
    systemctl --user daemon-reload
    systemctl --user enable --now woowtechbot-backup.timer
    systemctl --user status woowtechbot-backup.timer --no-pager
    ;;
  status)
    (($# == 1)) || exit 2
    systemctl --user status woowtechbot-backup.timer --no-pager
    ;;
  *) echo "usage: $0 install|status" >&2; exit 2 ;;
esac
