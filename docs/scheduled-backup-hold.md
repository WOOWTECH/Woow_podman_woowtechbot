# Scheduled cold backup and the application's maintenance hold

`scripts/backup-scheduled.sh` stops the service for a cold backup only while the application holds its own
maintenance gate for the job. This page says how, what each answer leads to, and what has and has not been tested.

The daily timer stays uninstallable: `scripts/backup-schedule-install.sh install` refuses until an image that has the
hold is running and the owner turns the schedule on. Deleting old backups stays off: the job never runs
`backup-retention.py`, and `--apply` is still refused there.

## The sequence

1. **Looks only.** The service is active, the running image is this checkout's, and
   `GET /api/bots?messages=0` shows every task idle (`bots[].tasks[].busy`) and nobody waiting for teammates
   (`bots[].waitingForTeammates`). A working or waiting bot exits 75; an answer that cannot be read exits 1.
   `--check-only` ends here.
2. **The hold.** `POST /api/workspace-backup/hold {"ttlSeconds":300}` on the application's loopback API, reached
   with `podman exec` (the API is not published; only someone who can run podman as this account can call it, as
   with `scripts/pair.sh`). The application takes its maintenance gate only if no counted request is running and
   no bot is working, refuses new work while the hold lasts (bot messages and lists answer 503; health, status and
   events keep answering), pauses its schedulers, flushes, and answers at once with a lease id. The hold exists
   only in the application's memory.
3. **The backup.** `scripts/backup.sh --dest <backups>/scheduled/backup-<time>` runs as before: it takes the same
   per-app lock (inherited from this script, see `ql_lock`), stops the service, exports the volume and settings,
   starts the service and waits until it is healthy. New: this script passes `WTB_HOLD_STOP_DEADLINE`, the
   second (since boot, so setting the host's clock does not move it) at which the hold's time, counted from when it
   was asked for, less 60 s, runs out, and `backup.sh` refuses to stop the service after it (`nothing was stopped`).
   Past that moment the application would accept work again, and the stop could cut it.
4. **The check.** `scripts/restore.sh <backup> --verify-only`.
5. **Whatever happens.** On every way out, including SIGTERM/SIGINT/SIGHUP: a service that is not active is
   started again (for a `backup.sh` that was killed after it stopped the service), and the hold is released.
   A hold that is already over (the stop ended the application process, or its time ran out) answers 404 to the
   release; that is not an error.

## What each answer leads to

| The application answers | The job |
| --- | --- |
| 200 with a lease id and the length | goes on |
| 409: a bot is working, a request is running, another hold is active, an export or restore is running | exit 75, nothing stopped |
| 404: this image has no maintenance hold | exit 1, nothing stopped: an image without it is never stopped by this job |
| any other status, no answer, a malformed answer, a lease id of an unexpected form | exit 1, nothing stopped |
| `podman exec` fails or times out (30 s) | exit 1, nothing stopped |

Exit 75 is configured as a success status of `woowtechbot-backup.service`, so a skipped day sends no failure email;
exit 1 does (once the notification service is set up, see `docs/backup-email-paas.md`).

## Lengths

The job asks for 300 s (`HOLD_SECONDS`); the application accepts 5 to 600 s and refuses other values. The hold must
last through `backup.sh`'s own checks (free space, `du` of the volume) and the stop (`TimeoutStopSec` is 60 s, which is
`HOLD_MARGIN`), so about 240 s are left for the checks. A hold that is not given back (the job was killed with
SIGKILL, or the answer never arrived) ends by itself after its time and the application then accepts work again.

## What the hold does not do

* It is not a snapshot or an online export. A few timers keep running during the hold (an engine update check was
  seen writing a small file in one longer run). The copy is taken after the stop, and the stop is what makes it consistent; the hold
  only keeps a bot's turn from being cut by that stop.
* It does not survive a restart of the application, on purpose. After `backup.sh` restarts the service there is no
  hold, which is why releasing it afterwards answers 404.
* A job killed with SIGKILL (for example by the kernel's out-of-memory killer) cannot clean up. The hold ends by
  itself within 300 s. When systemd runs the job, the unit's `ExecStopPost` starts the bot again after such a kill;
  when the script was started by hand, do that yourself (`systemctl --user start woowtechbot.service`).
* The lease id is the right to release the hold. It lives in this script's memory, travels on the standard input of
  `podman exec`, and is never in an argument, environment, URL, log line or status. Anything that can reach the
  loopback API (the bots' own shells included) can also take, and with the id release, a hold; that is not a new
  privilege, since the same callers can already export or restore a backup there.

## What has been tested

* `python3 tests/test_scheduled_backup.py -v`: the real script with the real `quadlet-lib.sh` (lock and cleanup
  hooks), with doubles for `podman`, `systemctl` and the application's API: the order (hold, backup while held,
  release), each answer above, a failed backup, a failed check, a service left stopped, a SIGTERM during the backup,
  that no lease id reaches an output, an argument or a log, that retention is never run, that the real
  `backup.sh` refuses to stop the service after the deadline, and that the unit's `ExecStopPost` starts the bot for a
  killed job only (its command is run with each `SERVICE_RESULT`; systemd itself is not).
* The same script against a real application server started from source (isolated data directory, loopback port):
  hold taken and released, the server refusing new work and answering health while `backup.sh` ran, a busy
  server answering 409 (exit 75), and a server without the hold answering 404 (exit 1). This found that the idle
  look cannot rely on a top-level `busy`: the application sends it only for a bot that has already run a turn, so the
  first version of that look exited 1 as soon as one bot was new. It reads `bots[].tasks[].busy` now.
* Not tested: a real image (none has the hold yet), real podman and systemd, a real stop of the service under a hold
  (done against the application alone: it exits with status 0 inside its shutdown budget and records no
  interruption), a full-size volume.

## Trying it by hand, once an image has the hold

```bash
scripts/backup-scheduled.sh --check-only   # looks only
scripts/backup-scheduled.sh                # holds, stops, backs up, starts, verifies; backups/scheduled/backup-*
```

Expected lines, in order: `maintenance hold taken for 300 s`, the lines of `backup.sh`, `scheduled backup verified: …`,
`maintenance hold had already ended` (the new process has no hold). On an image without the hold:
`the running image has no maintenance hold; it is never stopped without one`, exit 1.
