#!/usr/bin/env bash
# tests/scheduled-backup.sh: the daily backup job with real rootless podman and this account's real systemd. The
# units, the scripts and the failure mail are this checkout's, installed the way a host gets them (the container's
# unit starts the image by its ID, as install.sh writes it). Only the application is a small stand-in
# (tests/scheduled-backup/) instead of the 7 GB image, so this says nothing about the application itself.
#
# It needs the bot's real names (service, container, volume, settings), so it is for a throwaway account only:
#   WTB_TEST_THROWAWAY_ACCOUNT=1 tests/scheduled-backup.sh
# It refuses an account that has any of them, and removes what it made. CI: .github/workflows/scheduled-backup.yml
# shellcheck source-path=SCRIPTDIR
set -euo pipefail
REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
# shellcheck source=../scripts/lib/quadlet-lib.sh
. "$REPO/scripts/lib/quadlet-lib.sh"
# shellcheck source=../scripts/common.sh
. "$REPO/scripts/common.sh"
# shellcheck source=../scripts/render-args.sh
. "$REPO/scripts/render-args.sh"
export QL_LOG_PREFIX=trial
LAB=$REPO/tests/scheduled-backup
JOB=woowtechbot-backup.service
TIMER=woowtechbot-backup.timer
MAIL=woowtechbot-backup-email.service
BOT=woowtechbot.service
UNITS=$HOME/.config/systemd/user
SCHEDULED=$BACKUP_ROOT/scheduled
OTHER_IMAGE=localhost/woowtechbot-trial-other

[[ ${WTB_TEST_THROWAWAY_ACCOUNT:-} == 1 ]] \
  || ql_die "this takes over the account's woowtechbot; on a throwaway account set WTB_TEST_THROWAWAY_ACCOUNT=1"
for path in "${ENV_FILE%/*}" "$BACKUP_ROOT" "$(app_state_dir)" "$UNITS/$JOB" "$UNITS/$TIMER" "$UNITS/$MAIL" \
  "$HOME/.config/containers/systemd/woowtechbot.container"; do
  [[ ! -e $path && ! -L $path ]] || ql_die "$path exists, so this account has a bot; nothing was done"
done
ql_preflight "$PODMAN_MIN"
if podman container exists woowtechbot || podman volume exists woowtechbot-data || podman image exists "$WTB_IMAGE"; then
  ql_die "podman already has something of woowtechbot; nothing was done"
fi

WORK=$(mktemp -d "${TMPDIR:-/tmp}/wtb-trial.XXXXXX")
mail_pid=''
clean() {
  systemctl --user stop "$TIMER" "$JOB" "$MAIL" >/dev/null 2>&1
  (ql_uninstall_units "$APP" --purge) >/dev/null 2>&1
  rm -rf -- "$UNITS"/woowtechbot-backup* "${ENV_FILE%/*}" "$BACKUP_ROOT"
  systemctl --user unset-environment SSL_CERT_FILE
  systemctl --user daemon-reload
  systemctl --user reset-failed >/dev/null 2>&1
  podman image rm --force --ignore "$WTB_IMAGE" "$OTHER_IMAGE" >/dev/null 2>&1
  [[ -z $mail_pid ]] || kill "$mail_pid" 2>/dev/null
  rm -rf -- "$WORK" "$(app_state_dir)"
}
ql_cleanup clean clean

# ---- what the checks are made of -----------------------------------------------------------------
set -o errtrace
trap 'printf "FAIL line %s: %s\n" "$LINENO" "$BASH_COMMAND"' ERR
checks=0
log_of() { journalctl --user --quiet --output=cat "_SYSTEMD_INVOCATION_ID=$1" 2>/dev/null; }
unit_value() { systemctl --user show --property="$2" --value "$1"; }
ok() { checks=$((checks + 1)); printf 'ok   %s\n' "$1"; }
bad() {
  trap - ERR
  printf 'FAIL %s\n' "$1"
  { echo '-- the job:'; log_of "$(unit_value "$JOB" InvocationID)"; echo '-- the stand-in:'; happened; echo '-- units:'
    systemctl --user status --no-pager --lines=15 "$JOB" "$BOT" || :; } 2>&1 | tail -n 90
  exit 1
}
is() { if [[ $2 == "$3" ]]; then ok "$1"; else bad "$1: '$2' instead of '$3'"; fi; }
has() { if grep -qF -- "$2" <<<"$3"; then ok "$1"; else bad "$1: no '$2'"; fi; }
# until_true <seconds> <what> <command...>
until_true() {
  local end=$((SECONDS + $1)) what=$2
  shift 2
  until "$@"; do ((SECONDS < end)) || bad "$what, waited until $SECONDS s"; sleep 0.1; done
}
app_mode() { podman exec woowtechbot sh -c 'printf %s "$1" >/data/mode' sh "$1"; }
happened() { podman unshare cat "$data/events.log"; }
bot_is() { [[ $(unit_value "$BOT" ActiveState) == "$1" ]]; }
started_at() { podman inspect --format '{{.State.StartedAt}}' woowtechbot; }
backups() { if [[ -d $SCHEDULED ]]; then find "$SCHEDULED" -mindepth 1 -maxdepth 1 -name 'backup-*' | LC_ALL=C sort; fi; }
mails() { find "$WORK/mail" -type f | wc -l; }
skips() { cat "$(app_state_dir)/scheduled-skips" 2>/dev/null || echo none; }

# run_job <what it is about> <Result> <exit status>: start the job the way its timer does, and wait for its end.
# Sets $said to what it logged.
run_job() {
  local about=$1 want="$2 $3"
  systemctl --user reset-failed "$JOB" 2>/dev/null || :   # nor count these runs as too many in a short time
  systemctl --user start "$JOB" 2>/dev/null || :
  said=$(log_of "$(unit_value "$JOB" InvocationID)")
  is "$about: the job ends as it should" "$(unit_value "$JOB" Result) $(unit_value "$JOB" ExecMainStatus)" "$want"
}
# refused <what it is about> <Result> <exit status> <what it must say>: run the job, and the bot must not notice.
refused() {
  local before after mails_before
  before="$(started_at) $(backups | wc -l)"
  mails_before=$(mails)
  run_job "$1" "$2" "$3"
  has "$1: it says why" "$4" "$said"
  after="$(started_at) $(backups | wc -l)"
  is "$1: the bot was not stopped and no backup was made" "$after" "$before"
  if [[ $2 == success ]]; then
    is "$1: nobody gets a mail" "$(mails)" "$mails_before"
  else
    until_true 20 "$1: no mail about the failure" mail_after "$mails_before"
    ok "$1: the failure mail arrives"
  fi
}
mail_after() { (($(mails) > $1)); }
bot_is_back() { bot_is active && podman healthcheck run woowtechbot >/dev/null 2>&1; }

# ---- install -------------------------------------------------------------------------------------
podman build --quiet --file "$LAB/Containerfile" --tag "$WTB_IMAGE" "$REPO" >/dev/null
image_id=$(podman image inspect --format '{{.Id}}' "$WTB_IMAGE")
mkdir "$WORK/src" "$WORK/out" "$WORK/mail"
ql_env_ensure "$ENV_EXAMPLE" "$ENV_FILE"
app_env_load
cp -p "$REPO"/quadlet/*.container "$REPO"/quadlet/*.volume "$REPO"/quadlet/*.network "$WORK/src/"
RENDER_ARGS=()
render_args "$RENDER_ENV" "$image_id"
ql_render "$WORK/src" "$RENDER_ENV" "$REPO/quadlet/render-vars" "$WORK/out" "${RENDER_ARGS[@]}"
ql_dryrun "$WORK/out" --verify
ql_install_files "$WORK/out" "$APP" >/dev/null
ql_apply_units "$APP" "$BOT"
app_wait_healthy woowtechbot 120 "$BOT"
data=$(podman volume inspect --format '{{.Mountpoint}}' woowtechbot-data)

mkdir -p "$UNITS"
for unit in "$REPO"/backup-schedule/*; do sed "s|@REPO@|$REPO|g" "$unit" >"$UNITS/${unit##*/}"; done
systemctl --user daemon-reload
systemd-analyze --user verify "$UNITS/$JOB" "$UNITS/$TIMER" "$UNITS/$MAIL"
ok "systemd accepts the job, its timer and the failure mail"
# From here on the timer waits, as on a host. It also keeps the job's unit loaded: systemd forgets how a unit ended
# as soon as nothing refers to it.
systemctl --user start "$TIMER"
next=$(TZ=UTC systemctl --user show --property=NextElapseUSecRealtime --value "$TIMER")
is 'the timer waits for 01:20 in Taipei' "$(TZ=Asia/Taipei date -d "$next" +%H:%M)" 01:20

# The failure mail goes to a server of this test's own, with a certificate only this account's units are told of.
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=localhost -addext subjectAltName=DNS:localhost \
  -keyout "$WORK/key.pem" -out "$WORK/cert.pem" 2>/dev/null
python3 "$LAB/mailbox.py" "$WORK" &
mail_pid=$!
until_true 20 "the test's mail server did not start" test -s "$WORK/port"
systemctl --user set-environment "SSL_CERT_FILE=$WORK/cert.pem"
printf '[smtp]\nhost=localhost\nport=%s\nsecurity=starttls\nusername=bot@example.test\nfrom=bot@example.test\nto=owner@example.test\n' \
  "$(cat "$WORK/port")" | install -m 600 /dev/stdin "${ENV_FILE%/*}/backup-notify.ini"
printf 'a-password-of-the-test\n' | install -m 600 /dev/stdin "${ENV_FILE%/*}/backup-smtp-password"

printf 'image as podman names it for the running bot: %s\n' "$(podman inspect --format '{{.ImageName}}' woowtechbot)"

# ---- nothing is stopped unless the application agrees ---------------------------------------------
app_mode busy
refused 'a working bot' success 75 'skipped: a bot is working or waiting'
app_mode busy-late
refused 'work that arrives after the look' success 75 'skipped: the application is busy or already held'
app_mode busy
refused 'the third skip in a row' exit-code 1 'the last 3 scheduled backups were all skipped'
app_mode no-hold
refused 'an image without the hold' exit-code 1 'the running image has no maintenance hold'
app_mode short-hold
refused 'a hold that would end before the stop' exit-code 1 'nothing was stopped'
has 'a hold that would end before the stop: it is given back' 'hold released' "$(happened)"
app_mode ''
printf 'FROM %s\nLABEL other=image\n' "$WTB_IMAGE" | podman build --quiet --tag "$OTHER_IMAGE" - >/dev/null
podman tag "$OTHER_IMAGE" "$WTB_IMAGE"
refused 'another image than this checkout'\''s' exit-code 1 'the running image is not the one of this checkout'
podman tag "$image_id" "$WTB_IMAGE"

# ---- a night as it should be ----------------------------------------------------------------------
before=$(started_at) mails_before=$(mails)
run_job 'a quiet night' success 0
is 'a quiet night: one backup' "$(backups | wc -l)" 1
good=$(backups)
has 'a quiet night: restore.sh has checked the backup' "backup verified: $good (HA " "$said"
is 'a quiet night: the copy was taken after the bot stopped, and it stopped while it was held' \
  "$(tar -xOf "$good/data.tar" --wildcards '*events.log' | tail -n 3 | paste -sd,)" 'hold taken for 300 s,stopping,stopped while held'
is 'a quiet night: the bots'\'' private files are in it with their owner and mode' \
  "$(tar --numeric-owner -tvf "$good/data.tar" --wildcards '*private' | awk '{print $1, $2}')" '-rw------- 1000/1000'
is 'a quiet night: the backup is private' "$(stat -c %a "$good" "$good/data.tar" | paste -sd,)" 700,600
bot_is_back || bad 'a quiet night: the bot is not back'
[[ $(started_at) != "$before" ]] || bad 'a quiet night: the bot was never restarted'
ok 'a quiet night: the bot is running and healthy again'
has 'a quiet night: the new process has no hold to release' 'maintenance hold had already ended' "$said"
is 'a quiet night: nobody gets a mail' "$(mails)" "$mails_before"
is 'a quiet night: the count of skipped nights starts again' "$(skips)" none

# ---- nights that go wrong half way ----------------------------------------------------------------
podman exec woowtechbot dd if=/dev/zero of=/data/large bs=1M count=2000 2>/dev/null   # so the copy takes a moment
copying() { compgen -G "$SCHEDULED/backup-*/data.tar.partial" >/dev/null; }
begin_job() { mails_before=$(mails); systemctl --user start --no-block "$JOB"; }
ended() { case $(unit_value "$JOB" ActiveState) in inactive | failed) return 0 ;; *) return 1 ;; esac; }

begin_job
until_true 90 'killed while it copies: the copy never began' copying
bot_is inactive || bad 'killed while it copies: the bot is not stopped during the copy'
systemctl --user kill --kill-whom=all --signal=KILL "$JOB"
until_true 60 'killed while it copies: the job did not end' ended
is 'killed while it copies: systemd sees it was killed' "$(unit_value "$JOB" Result)" signal
until_true 60 'killed while it copies: the bot was not started again' bot_is_back
ok 'killed while it copies: systemd starts the bot again'
until_true 20 'killed while it copies: no mail about the failure' mail_after "$mails_before"
ok 'killed while it copies: the failure mail arrives'
find "$SCHEDULED" -name '*.partial' -delete

app_mode slow-stop
begin_job
until_true 90 'killed while the bot stops: the stop never began' bot_is deactivating
systemctl --user kill --kill-whom=all --signal=KILL "$JOB"
until_true 60 'killed while the bot stops: the job did not end' ended
is 'killed while the bot stops: systemd sees it was killed' "$(unit_value "$JOB" Result)" signal
until_true 90 'killed while the bot stops: the bot was not started again' bot_is_back
ok 'killed while the bot stops: the stop ends and systemd starts the bot again'
app_mode ''

begin_job
until_true 90 'told to stop while it copies: the copy never began' copying
systemctl --user stop "$JOB" 2>/dev/null
until_true 60 'told to stop while it copies: the bot was not started again' bot_is_back
has 'told to stop while it copies: the job starts the bot again on its way out' \
  'starting woowtechbot after the cold backup' "$(log_of "$(unit_value "$JOB" InvocationID)")"
find "$SCHEDULED" -name '*.partial' -delete

podman exec woowtechbot rm /data/large
run_job 'the night after' success 0
has 'the night after: restore.sh has checked the backup' "backup verified: $(backups | tail -n 1) (HA " "$said"

# ---- the timer ------------------------------------------------------------------------------------
app_mode busy
last=$(unit_value "$JOB" InvocationID)
mkdir "$UNITS/$TIMER.d"
printf '[Timer]\nOnCalendar=\nOnActiveSec=1s\nAccuracySec=100ms\n' >"$UNITS/$TIMER.d/now.conf"
systemctl --user daemon-reload
systemctl --user restart "$TIMER"
ran_again() { [[ $(unit_value "$JOB" InvocationID) != "$last" ]] && ended; }
until_true 60 'the timer did not start the job' ran_again
is 'the timer starts the job' "$(unit_value "$JOB" Result) $(unit_value "$JOB" ExecMainStatus)" 'success 75'

# ---- what must never be seen ----------------------------------------------------------------------
leases=$(podman unshare cat "$data/leases")
journalctl --user --quiet --output=cat --since=-1h >"$WORK/journal"
is 'the journal has a line for every hold, and no lease id' \
  "$(grep -c 'maintenance hold taken' "$WORK/journal" || :) $(grep -cF -- "$leases" "$WORK/journal" || :)" "$(wc -l <<<"$leases") 0"
printf '%s checks passed (podman %s, systemd %s)\n' "$checks" "$(podman version --format '{{.Client.Version}}')" \
  "$(systemctl --version | awk 'NR == 1 {print $2}')"
