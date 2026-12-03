#!/usr/bin/env bash
# Integration test: disposable age key, synthetic data, and rclone local backend only.
# shellcheck source-path=SCRIPTDIR
set -euo pipefail
repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
REPO=$repo
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
mkdir -m 700 "$tmp/backup" "$tmp/source" "$tmp/remote"
mkdir -m 700 "$tmp/bin" "$tmp/run"
# Only the user-manager availability check is stubbed; no real service is touched.
printf '#!/usr/bin/env bash\n[[ "$*" == "--user show-environment" ]]\n' >"$tmp/bin/systemctl"
chmod 700 "$tmp/bin/systemctl"
export PATH="$tmp/bin:$PATH" QL_STATE_ROOT="$tmp/state" XDG_RUNTIME_DIR="$tmp/run"
printf 'synthetic test data\n' >"$tmp/source/sample"
age-keygen -o "$tmp/key" >/dev/null 2>&1
recipient=$(age-keygen -y "$tmp/key")
tar -C "$tmp/source" -cf - . | age -r "$recipient" >"$tmp/backup/data.tar.age"
age -r "$recipient" "$repo/config/woowtechbot.env.example" >"$tmp/backup/woowtechbot.env.age"
mkdir -m 700 "$tmp/backup/secrets"
printf 'synthetic secret\n' | age -r "$recipient" >"$tmp/backup/secrets/woowtechbot-signin-relay-token.age"
# shellcheck source=../scripts/common.sh
. "$repo/scripts/common.sh"
printf 'format=woowtechbot-cold-v1\nversion=%s\nbase_image=%s\nmode=age\nrecipient=%s\nsecrets=woowtechbot-signin-relay-token\n' \
  "$WTB_VERSION" "$WTB_BASE_IMAGE" "$recipient" >"$tmp/backup/manifest.txt"
(cd "$tmp/backup" && sha256sum data.tar.age manifest.txt woowtechbot.env.age secrets/woowtechbot-signin-relay-token.age > SHA256SUMS)
find "$tmp/backup" -type f -exec chmod 600 {} +
export RCLONE_CONFIG_WTBTEST_TYPE=local
destination=$(bash "$repo/scripts/backup-offsite.sh" "$tmp/backup" --identity "$tmp/key" --remote "wtbtest:$tmp/remote")
[[ $destination == wtbtest:* ]]
directory=${destination#wtbtest:}
[[ -f $directory/OFFSITE-COMPLETE ]]
cmp "$tmp/backup/data.tar.age" "$directory/data.tar.age"
cmp "$tmp/backup/woowtechbot.env.age" "$directory/woowtechbot.env.age"
mkdir -m 700 "$tmp/downloaded"
rclone copy "$destination" "$tmp/downloaded" --exclude /OFFSITE-COMPLETE
find "$tmp/downloaded" -type d -exec chmod 700 {} +
find "$tmp/downloaded" -type f -exec chmod 600 {} +
bash "$repo/scripts/restore.sh" "$tmp/downloaded" --identity "$tmp/key" --verify-only
[[ $(age -d -i "$tmp/key" "$tmp/downloaded/data.tar.age" | tar -xOf - ./sample) == 'synthetic test data' ]]
[[ $(age -d -i "$tmp/key" "$tmp/downloaded/secrets/woowtechbot-signin-relay-token.age") == 'synthetic secret' ]]
mkdir -m 700 "$tmp/plain"
tar -C "$tmp/source" -cf "$tmp/plain/data.tar" .
cp "$repo/config/woowtechbot.env.example" "$tmp/plain/woowtechbot.env"
printf 'format=woowtechbot-cold-v1\nversion=%s\nbase_image=%s\nmode=plain\nrecipient=\nsecrets=\n' \
  "$WTB_VERSION" "$WTB_BASE_IMAGE" >"$tmp/plain/manifest.txt"
(cd "$tmp/plain" && sha256sum data.tar manifest.txt woowtechbot.env > SHA256SUMS)
chmod 600 "$tmp/plain"/*
if bash "$repo/scripts/backup-offsite.sh" "$tmp/plain" --identity "$tmp/key" --remote "wtbtest:$tmp/remote" >/dev/null 2>&1; then
  echo 'FAIL: plaintext backup was uploaded' >&2; exit 1
fi
age-keygen -o "$tmp/wrong-key" >/dev/null 2>&1
if bash "$repo/scripts/backup-offsite.sh" "$tmp/backup" --identity "$tmp/wrong-key" --remote "wtbtest:$tmp/remote" >/dev/null 2>&1; then
  echo 'FAIL: wrong key was accepted' >&2; exit 1
fi
real_rclone=$(command -v rclone)
cat >"$tmp/bin/rclone" <<'WRAPPER'
#!/usr/bin/env bash
[[ $1 != check ]] || exit 42
exec "$REAL_RCLONE" "$@"
WRAPPER
chmod 700 "$tmp/bin/rclone"
if PATH="$tmp/bin:$PATH" REAL_RCLONE="$real_rclone" bash "$repo/scripts/backup-offsite.sh" "$tmp/backup" --identity "$tmp/key" --remote "wtbtest:$tmp/remote" >/dev/null 2>&1; then
  echo 'FAIL: download comparison failure was accepted' >&2; exit 1
fi
[[ $(find "$tmp/remote" -name OFFSITE-COMPLETE | wc -l) -eq 1 ]]
printf 'corruption' >>"$tmp/backup/data.tar.age"
if bash "$repo/scripts/backup-offsite.sh" "$tmp/backup" --identity "$tmp/key" --remote "wtbtest:$tmp/remote" >/dev/null 2>&1; then
  echo 'FAIL: corrupt backup was uploaded' >&2; exit 1
fi
[[ $(find "$tmp/remote" -name OFFSITE-COMPLETE | wc -l) -eq 1 ]]
printf 'ok: encrypted upload and recovery, completion marker, plaintext, wrong-key and corruption refusal, comparison failure\n'
