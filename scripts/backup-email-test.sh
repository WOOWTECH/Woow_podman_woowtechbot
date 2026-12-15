#!/usr/bin/env bash
# Send the explicitly labelled test notice using the same systemd credential as the failure unit.
set -euo pipefail
REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
secret=$HOME/.config/woowtechbot/backup-smtp-password
[[ $# == 0 ]] || { echo "usage: $0" >&2; exit 2; }
[[ -f $secret && ! -L $secret && -r $secret ]] || { echo 'SMTP credential file is missing or invalid' >&2; exit 1; }
[[ $(stat -c %u "$secret") == "$UID" ]] || { echo 'SMTP credential must belong to this user' >&2; exit 1; }
mode=$(stat -c %a "$secret")
(( (8#$mode & 077) == 0 )) || { echo 'SMTP credential must not be accessible by group or others' >&2; exit 1; }
exec systemd-run --user --wait --pipe --collect \
  --unit "woowtechbot-backup-email-test-$$" \
  --property "LoadCredential=backup-smtp-password:$secret" \
  /usr/bin/python3 "$REPO/scripts/backup-notify.py" --test
