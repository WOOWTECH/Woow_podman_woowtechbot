#!/usr/bin/env bash
# Copy one already-encrypted, locally verified cold backup to an explicitly chosen rclone remote.
# usage: backup-offsite.sh BACKUP_DIR --identity AGE_KEY --remote REMOTE:PATH
# shellcheck source-path=SCRIPTDIR
set -euo pipefail
REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
# shellcheck source=lib/quadlet-lib.sh
. "$REPO/scripts/lib/quadlet-lib.sh"
# shellcheck source=common.sh
. "$REPO/scripts/common.sh"
# shellcheck source=backup-lib.sh
. "$REPO/scripts/backup-lib.sh"
export QL_LOG_PREFIX=offsite-backup

source_dir='' identity='' remote=''
while (($#)); do
  case $1 in
    --identity) (($# >= 2)) || ql_die '--identity requires a private key file'; identity=$2; shift ;;
    --remote) (($# >= 2)) || ql_die '--remote requires REMOTE:PATH'; remote=$2; shift ;;
    -*) ql_die "unknown option $1" ;;
    *) [[ -z $source_dir ]] || ql_die 'only one backup directory is accepted'; source_dir=$1 ;;
  esac
  shift
done
[[ -n $source_dir && -n $identity && $remote =~ ^[A-Za-z][A-Za-z0-9_-]*:.+ ]] \
  || ql_die 'usage: backup-offsite.sh BACKUP_DIR --identity AGE_KEY --remote REMOTE:PATH'
command -v age >/dev/null || ql_die 'age is required'
command -v rclone >/dev/null || ql_die 'rclone is required'
command -v uuidgen >/dev/null || ql_die 'uuidgen is required'
source_dir=$(realpath -e -- "$source_dir") || ql_die 'backup directory not found'
[[ -f $identity ]] || ql_die 'private key file not found'
ql_require_rootless
ql_require_user_systemd
ql_lock "$APP"
wtb_manifest_load "$source_dir"
[[ $WTB_B_MODE == age ]] || ql_die 'offsite upload requires an age-encrypted backup'
bash "$REPO/scripts/restore.sh" "$source_dir" --identity "$identity" --verify-only
for secret in "$source_dir"/secrets/*.age; do
  [[ -e $secret ]] || continue
  age -d -i "$identity" "$secret" >/dev/null || ql_die 'cannot decrypt a backup secret'
done

# A fresh random destination avoids touching earlier backups. No marker is published
# until a full download comparison and a second local verification have succeeded.
destination=${remote%/}/backup-$(date -u +%Y%m%d-%H%M%S)-$(uuidgen)
rclone copy --immutable "$source_dir" "$destination"
rclone check --download "$source_dir" "$destination"
bash "$REPO/scripts/restore.sh" "$source_dir" --identity "$identity" --verify-only
marker=$(mktemp "${XDG_RUNTIME_DIR:-/tmp}/wtb-offsite-marker.XXXXXX")
ql_cleanup marker rm -f -- "$marker"
chmod 600 "$marker"
printf 'sha256sums_sha256=%s\n' "$(sha256sum "$source_dir/SHA256SUMS" | cut -d' ' -f1)" >"$marker"
rclone copyto --immutable "$marker" "$destination/OFFSITE-COMPLETE"
ql_info 'offsite copy verified; completion marker published'
printf '%s\n' "$destination"
