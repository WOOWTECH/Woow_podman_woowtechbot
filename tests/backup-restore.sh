#!/usr/bin/env bash
# Real Podman volume round trips for the repo's cold backup format; never touches woowtechbot-data.
# Tests plaintext and age-encrypted data, settings and a synthetic secret, plus bad archive paths.
# shellcheck source-path=SCRIPTDIR
# shellcheck disable=SC2034 # These arrays are read by the sourced backup-lib.sh.
set -euo pipefail
REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
# shellcheck source=../scripts/lib/quadlet-lib.sh
. "$REPO/scripts/lib/quadlet-lib.sh"
# shellcheck source=../scripts/common.sh
. "$REPO/scripts/common.sh"
# shellcheck source=../scripts/render-args.sh
. "$REPO/scripts/render-args.sh"
# shellcheck source=../scripts/backup-lib.sh
. "$REPO/scripts/backup-lib.sh"

tmp=$(mktemp -d "${TMPDIR:-/tmp}/wtb-backup-test.XXXXXX")
name=wtb-backup-test-${tmp##*.}
secret=$name-secret
placeholder=$name-placeholder
clean() {
  podman volume rm "$name" >/dev/null 2>&1 || :
  podman secret rm "$secret" "$placeholder" >/dev/null 2>&1 || :
  rm -rf -- "$tmp"
}
ql_cleanup clean clean
podman volume create --label io.woowtech.app=woowtechbot-test "$name" >/dev/null
mount=$(podman volume inspect --format '{{.Mountpoint}}' "$name")
podman unshare python3 -I - "$mount" <<'PY'
from pathlib import Path
import sqlite3, sys
root = Path(sys.argv[1]); (root / 'nested').mkdir()
(root / 'nested' / 'sentinel.txt').write_bytes(b'synthetic woowtechbot backup round trip\n')
(root / 'options.json').symlink_to('/run/woowtechbot/options.json')
db = sqlite3.connect(root / 'nested' / 'state.sqlite')
db.execute('create table items (value text)'); db.execute('insert into items values (?)', ('retained',))
db.commit(); db.close()
PY
expected=$(podman unshare sha256sum "$mount/nested/sentinel.txt" | cut -d' ' -f1)

mkdir -m 700 "$tmp/plain"
wtb_export_volume "$name" "$tmp/plain" ''
install -m 600 "$REPO/config/woowtechbot.env.example" "$tmp/plain/woowtechbot.env"
printf 'format=woowtechbot-cold-v1\nversion=%s\nbase_image=%s\nmode=plain\nrecipient=\nsecrets=\n' \
  "$WTB_VERSION" "$WTB_BASE_IMAGE" >"$tmp/plain/manifest.txt"
chmod 600 "$tmp/plain/manifest.txt"
app_checksums "$tmp/plain"
wtb_manifest_load "$tmp/plain"
wtb_validate_archive "$tmp/plain"
# The imported config pin and legacy registry pin must both remain restorable;
# an unpinned image tag is never accepted as backup provenance.
cp "$tmp/plain/manifest.txt" "$tmp/manifest-original"
for pin in \
  sha256:d4bd5e29832ea6b140bbf73ef970021bc7a65c585004780f8f0d0f9839fa903c \
  ghcr.io/woowtech/amd64-woowtechbot@sha256:6d31d890f2a253687f3b32537174c2c6e87e408d11cdefad9da6368d94bffb1f; do
  sed "s|^base_image=.*|base_image=$pin|" "$tmp/manifest-original" >"$tmp/plain/manifest.txt"
  app_checksums "$tmp/plain"
  wtb_manifest_load "$tmp/plain"
done
sed 's|^base_image=.*|base_image=ghcr.io/woowtech/amd64-woowtechbot:latest|' \
  "$tmp/manifest-original" >"$tmp/plain/manifest.txt"
app_checksums "$tmp/plain"
if (wtb_manifest_load "$tmp/plain" >/dev/null 2>&1); then
  echo 'FAIL unpinned backup base was accepted' >&2; exit 1
fi
install -m 600 "$tmp/manifest-original" "$tmp/plain/manifest.txt"
app_checksums "$tmp/plain"
wtb_manifest_load "$tmp/plain"
wtb_empty_volume "$name"
wtb_import_volume "$name" "$tmp/plain"
[[ $(podman unshare sha256sum "$mount/nested/sentinel.txt" | cut -d' ' -f1) == "$expected" ]]
[[ $(podman unshare readlink "$mount/options.json") == /run/woowtechbot/options.json ]]
[[ $(podman unshare python3 -I - "$mount/nested/state.sqlite" <<'PY'
import sqlite3, sys
db=sqlite3.connect(sys.argv[1]); print(db.execute('select value from items').fetchone()[0]); db.close()
PY
) == retained ]]
printf 'ok   plaintext backup and restore: files, symlink, SQLite row\n'

age-keygen -o "$tmp/identity" >/dev/null 2>&1
chmod 600 "$tmp/identity"
recipient=$(age-keygen -y "$tmp/identity")
mkdir -m 700 "$tmp/encrypted"
wtb_export_volume "$name" "$tmp/encrypted" "$recipient"
age -r "$recipient" "$REPO/config/woowtechbot.env.example" >"$tmp/encrypted/woowtechbot.env.age"
chmod 600 "$tmp/encrypted/woowtechbot.env.age"
printf 'synthetic-secret\n\n' | podman secret create "$secret" - >/dev/null
# The bot's own credentials are those of settings removed in 0.1.14-1: a backup made by an older version
# carries them, and they must still verify and restore unchanged.
WTB_RETIRED_SECRETS=("$secret")
WTB_TUNNEL_SECRETS=()
wtb_export_secrets "$tmp/encrypted" "$recipient"
age -d -i "$tmp/identity" "$tmp/encrypted/secrets/$secret.age" \
  | python3 -I -c 'import sys; assert sys.stdin.buffer.read() == b"synthetic-secret\n\n"'
printf changed | podman secret create --replace "$secret" - >/dev/null
wtb_restore_secret_set "$tmp/encrypted" "$secret" "$tmp/identity"
podman secret inspect --showsecret --format '{{json .SecretData}}' "$secret" \
  | python3 -I -c 'import json,sys; assert json.load(sys.stdin) == "synthetic-secret\n\n"'
# The secret was cleared before the restore (secret.sh clear of a removed setting's secret, or a new host):
# it is created again (podman 4.9 refuses "secret create --replace" for a name that does not exist).
podman secret rm "$secret" >/dev/null
wtb_restore_secret_set "$tmp/encrypted" "$secret" "$tmp/identity"
podman secret inspect --showsecret --format '{{json .SecretData}}' "$secret" \
  | python3 -I -c 'import json,sys; assert json.load(sys.stdin) == "synthetic-secret\n\n"'
printf 'ok   an encrypted backup restores a secret that was cleared before the restore\n'
# What the Cockpit settings page leaves when it clears a credential is a labelled placeholder: it is no
# credential, so an encrypted backup leaves it out (and keeps the real secret next to it).
printf 'random-placeholder\n' | podman secret create --label io.woowtech.placeholder=true "$placeholder" - >/dev/null
[[ $(wtb_secret_state "$secret") == set && $(wtb_secret_state "$placeholder") == placeholder \
  && $(wtb_secret_state "$name-absent") == absent ]]
WTB_RETIRED_SECRETS=("$secret" "$placeholder")
mkdir -m 700 "$tmp/with-placeholder"
wtb_export_secrets "$tmp/with-placeholder" "$recipient"
[[ $WTB_EXPORTED_SECRETS == "$secret" && -f $tmp/with-placeholder/secrets/$secret.age \
  && ! -e $tmp/with-placeholder/secrets/$placeholder.age ]]
age -d -i "$tmp/identity" "$tmp/with-placeholder/secrets/$secret.age" \
  | python3 -I -c 'import sys; assert sys.stdin.buffer.read() == b"synthetic-secret\n\n"'
WTB_RETIRED_SECRETS=("$secret")
printf 'ok   an encrypted backup leaves a placeholder secret out and keeps the real one\n'
printf 'format=woowtechbot-cold-v1\nversion=%s\nbase_image=%s\nmode=age\nrecipient=%s\nsecrets=%s\n' \
  "$WTB_VERSION" "$WTB_BASE_IMAGE" "$recipient" "$secret" >"$tmp/encrypted/manifest.txt"
chmod 600 "$tmp/encrypted/manifest.txt"
app_checksums "$tmp/encrypted"
wtb_manifest_load "$tmp/encrypted"
wtb_validate_archive "$tmp/encrypted" "$tmp/identity"
wtb_empty_volume "$name"
wtb_import_volume "$name" "$tmp/encrypted" "$tmp/identity"
[[ $(podman unshare sha256sum "$mount/nested/sentinel.txt" | cut -d' ' -f1) == "$expected" ]]
printf 'ok   encrypted backup and restore: volume, settings, synthetic secret\n'

printf x >>"$tmp/encrypted/data.tar.age"
if (wtb_manifest_load "$tmp/encrypted" >/dev/null 2>&1); then
  echo 'FAIL encrypted archive tampering was accepted' >&2; exit 1
fi
printf 'outside the backup\n' >"$tmp/outside"
(cd "$tmp/plain" && sha256sum ../outside >>SHA256SUMS)
if (wtb_manifest_load "$tmp/plain" >/dev/null 2>&1); then
  echo 'FAIL checksum path outside the backup was accepted' >&2; exit 1
fi
python3 -I - "$tmp/plain" <<'PY'
import io, sys, tarfile
from pathlib import Path
root=Path(sys.argv[1])
for kind in ('parent', 'symlink'):
    with tarfile.open(root / f'bad-{kind}.tar', 'w') as archive:
        if kind == 'parent':
            data=b'x'; info=tarfile.TarInfo('../escape'); info.size=len(data)
            archive.addfile(info, io.BytesIO(data))
        else:
            link=tarfile.TarInfo('out'); link.type=tarfile.SYMTYPE; link.linkname='/tmp'
            archive.addfile(link)
            data=b'x'; info=tarfile.TarInfo('out/escape'); info.size=len(data)
            archive.addfile(info, io.BytesIO(data))
PY
for kind in parent symlink; do
  if python3 -I "$REPO/scripts/validate-backup-tar.py" "$tmp/plain/bad-$kind.tar" >/dev/null 2>&1; then
    echo "FAIL $kind archive path was accepted" >&2; exit 1
  fi
done
printf 'ok   checksum tampering and unsafe archive paths are refused\n'
