#!/bin/bash
# Runs as the bot owner, under the same lock as install.sh and secret.sh.
set -euo pipefail
DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
. "$DIR/quadlet-lib.sh"
export QL_APP=woowtechbot
ql_lock woowtechbot
case ${1:-} in
  read) python3 -I "$DIR/mail-settings.py" read ;;
  save)
    payload=$(cat)
    if ! validation=$(printf '%s' "$payload" | python3 -I "$DIR/mail-settings.py" validate); then
      printf '%s\n' "$validation"
      exit 1
    fi
    # Mark pending first: even an interrupted or partial update must not be silently applied.
    ql_mark_changed woowtechbot woowtechbot.service
    printf '%s' "$payload" | python3 -I "$DIR/mail-settings.py" save ;;
  *) exit 2 ;;
esac
