#!/usr/bin/env python3
"""Exercise the scheduled backup's decisions with test doubles for podman, systemctl and the application.

backup-scheduled.sh runs here for real, with the real quadlet-lib (lock and cleanup hooks). Only what it
talks to is replaced: `podman exec` runs node with a stand-in for the application's loopback API, backup.sh
and restore.sh are recorders, and systemctl keeps a service state in a file.
"""
import os
import pathlib
import re
import shlex
import shutil
import signal
import subprocess
import tempfile
import time
import unittest

SCRIPTS = pathlib.Path(__file__).resolve().parents[1] / 'scripts'
SOURCE = SCRIPTS / 'backup-scheduled.sh'
# The shape /api/bots?messages=0 has on the application: work is on the tasks (one per thread), not on the bot
IDLE_BOTS = '{"bots":[{"id":"b1","waitingForTeammates":false,"tasks":[{"threadId":"t1","busy":false},{"threadId":"t2","busy":false}]}]}'
LEASE = 'c0ffee00-1234-4abc-8def-0123456789ab'  # what the stand-in application issues; must never be logged
SERVICE = 'systemctl --user is-active --quiet woowtechbot.service'
IMAGE_ID = 'ab' * 32  # the image this checkout's tag names, and the one the container runs unless a test says otherwise
ALLOWED = (SERVICE, 'systemctl --user show-environment', 'podman inspect --format {{.Image}} woowtechbot',
           'podman image inspect --format {{.Id}} expected-image', 'podman exec -i woowtechbot node --input-type=module')
# The container's image, as podman tells it for one started by its ID: the ID, and no tag anywhere.
INSPECT = '''case $1 in
  inspect) [[ $3 == '{{.Image}}' && -z ${NO_CONTAINER:-} ]] || exit 125; printf '%s\\n' "${IMAGE:-$IMAGE_ID}"; exit 0 ;;
  image) [[ $2 == inspect && $5 == expected-image && -z ${NO_IMAGE:-} ]] || exit 125; printf '%s\\n' "$IMAGE_ID"; exit 0 ;;
esac
'''


# What the fake podman writes for each call (a program given with -e spans lines: keep one line per call)
LOG_CALL = '''line="podman $*"; printf '%s\\n' "${line//$'\\n'/ }" >> "$TEST_ROOT/control-calls"
'''
# `podman exec -i NAME node ARGS`: run node here, with the stand-in application where fetch would reach it
RUN_IN_CONTAINER = '''shift; [[ $1 == -i ]] && shift; shift 2
NODE_OPTIONS="--require=$TEST_ROOT/application.cjs" exec node "$@"'''


def uptime():
    """Seconds since boot, which is what the stop deadline counts in."""
    return int(float(pathlib.Path('/proc/uptime').read_text().split()[0]))


def write_command(directory, name, body):
    path = directory / name
    path.write_text('#!/bin/bash\n' + body + '\n')
    path.chmod(0o755)


class Harness(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='wtb-schedule-test-')
        self.root = pathlib.Path(self.tmp.name)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.env = dict(os.environ, PATH=f'{self.bin}:{os.environ["PATH"]}', TEST_ROOT=str(self.root),
                        HOME=str(self.root / 'home'), QL_STATE_ROOT=str(self.root / 'state'),
                        XDG_RUNTIME_DIR=str(self.root), LEASE=LEASE, IMAGE_ID=IMAGE_ID,
                        BOTS_JSON=IDLE_BOTS)
        for name in ('QL_LOCK_HELD', 'WTB_HOLD_STOP_DEADLINE'):
            self.env.pop(name, None)
        write_command(self.bin, 'id', '[[ $1 == -u ]] && { echo 1000; exit 0; }; exec /usr/bin/id "$@"')
        write_command(self.bin, 'systemctl', '''
printf 'systemctl %s\\n' "$*" >> "$TEST_ROOT/control-calls"
state=$(cat "$TEST_ROOT/service-state" 2>/dev/null || echo active)
case "$*" in
  *is-active*) [[ -n ${SERVICE_EXIT:-} ]] && exit "$SERVICE_EXIT"; [[ $state == active ]]; exit $? ;;
  *" start "*) echo active > "$TEST_ROOT/service-state" ;;
esac
exit 0
''')
        write_command(self.bin, 'podman', LOG_CALL + INSPECT + '''
[[ $1 == exec ]] || exit 2
''' + RUN_IN_CONTAINER)
        (self.root / 'application.cjs').write_text(APPLICATION)

    def tearDown(self):
        self.tmp.cleanup()

    def read(self, name):
        path = self.root / name
        return path.read_text().splitlines() if path.exists() else []

    def mutations(self):
        """Commands that would stop, start, remove or kill something; none may come from a skipped run."""
        return [c for c in self.read('control-calls') if not c.startswith(ALLOWED)]

    def no_lease_anywhere(self, result):
        """The lease id reaches the release request's body and nothing else this run can show."""
        shown = '\n'.join([result.stdout, result.stderr, *self.read('control-calls'), *self.read('http-calls'),
                           *self.read('events')])
        self.assertNotIn(LEASE, shown)


APPLICATION = '''
const fs = require('node:fs');
const root = process.env.TEST_ROOT;
const note = (file, line) => fs.appendFileSync(`${root}/${file}`, `${line}\\n`);
const answer = (status, body) => ({ ok: status >= 200 && status < 300, status,
  text: async () => typeof body === 'string' ? body : JSON.stringify(body),
  json: async () => typeof body === 'string' ? JSON.parse(body) : body });
global.fetch = async (url, init = {}) => {
  const target = new URL(url);
  const method = init.method || 'GET';
  note('http-calls', `${method} ${target.pathname}${target.search}`);
  if (target.pathname === '/api/bots') {
    if (process.env.FETCH_FAIL) throw Error('offline');
    return answer(process.env.HTTP_FAIL ? 500 : 200, process.env.BOTS_JSON);
  }
  if (target.pathname !== '/api/workspace-backup/hold') throw Error(`unexpected request ${method} ${target.pathname}`);
  if (method === 'POST') {
    if (process.env.HOLD_FETCH_FAIL) throw Error('offline');
    const asked = JSON.parse(init.body).ttlSeconds;
    note('hold-asked', String(asked));
    const status = Number(process.env.HOLD_STATUS || 200);
    if (status !== 200) return answer(status, process.env.HOLD_BODY ?? { error: 'refused' });
    if (process.env.HOLD_BODY) return answer(200, process.env.HOLD_BODY);
    fs.writeFileSync(`${root}/hold-state`, 'held');
    note('events', 'hold taken');
    return answer(200, { held: true, leaseId: process.env.LEASE, expiresAt: '2026-12-15T09:00:00.000Z', ttlSeconds: asked });
  }
  if (method === 'DELETE') {
    fs.writeFileSync(`${root}/release-body`, init.body);
    note('events', 'release attempted');
    const status = Number(process.env.RELEASE_STATUS || 200);
    if (status === 200) fs.writeFileSync(`${root}/hold-state`, 'released');
    return answer(status, { released: status === 200 });
  }
  throw Error(`unexpected method ${method}`);
};
'''


class ScheduledBackup(Harness):
    def setUp(self):
        super().setUp()
        scripts = self.root / 'scripts'
        (scripts / 'lib').mkdir(parents=True)
        shutil.copyfile(SOURCE, scripts / 'backup-scheduled.sh')
        shutil.copyfile(SCRIPTS / 'lib' / 'quadlet-lib.sh', scripts / 'lib' / 'quadlet-lib.sh')
        # Retention never runs from here: a call to it would leave this marker.
        write_command(scripts, 'backup-retention.py', 'echo retention >> "$TEST_ROOT/calls"')
        (scripts / 'common.sh').write_text('APP=woowtechbot\nWTB_IMAGE=expected-image\nBACKUP_ROOT="$TEST_ROOT/backups"\n'
                                           'app_state_dir() { printf %s "$QL_STATE_ROOT/$APP"; }\n')
        write_command(scripts, 'backup.sh', '''
echo backup >> "$TEST_ROOT/calls"
echo "backup ran while the hold is $(cat "$TEST_ROOT/hold-state" 2>/dev/null || echo absent)" >> "$TEST_ROOT/events"
printf '%s\\n' "${WTB_HOLD_STOP_DEADLINE:-}" > "$TEST_ROOT/deadline"
[[ -z ${BACKUP_STOPS:-} ]] || echo stopped > "$TEST_ROOT/service-state"
[[ -z ${BACKUP_SLEEP:-} ]] || { touch "$TEST_ROOT/backup-started"; sleep "$BACKUP_SLEEP"; }
[[ ${BACKUP_EXIT:-0} == 0 ]] || exit "$BACKUP_EXIT"
[[ $1 == --dest ]] || exit 9
mkdir -p "$2"
[[ -z ${BACKUP_STOPS:-} ]] || echo active > "$TEST_ROOT/service-state"
printf '%s\\n' "${BACKUP_PATH:-$2}"
''')
        write_command(scripts, 'restore.sh', '''
echo verify >> "$TEST_ROOT/calls"
[[ "$2" == --verify-only ]] || exit 9
exit "${VERIFY_EXIT:-0}"
''')

    def run_job(self, *args, **env):
        return subprocess.run(['bash', str(self.root / 'scripts' / 'backup-scheduled.sh'), *args],
                              env={**self.env, **env}, capture_output=True, text=True, timeout=120)

    def calls(self):
        return self.read('calls')

    def http_calls(self):
        return self.read('http-calls')

    def posts(self):
        return [c for c in self.read('http-calls') if c.startswith('POST ')]

    def skips(self):
        """How many runs in a row have been skipped, as the job counts them."""
        return self.read('state/woowtechbot/scheduled-skips')

    def assert_never_stopped(self, result):
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.mutations(), [])
        self.assertEqual(self.read('release-body'), [], 'no hold was taken, so none is released')
        self.no_lease_anywhere(result)

    # The hold is taken before backup.sh runs, and held while it does.

    def test_idle_service_is_held_then_backed_up_and_verified(self):
        result = self.run_job()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls(), ['backup', 'verify'])
        self.assertEqual(self.read('hold-asked'), ['300'])
        self.assertEqual(self.read('events'), ['hold taken', 'backup ran while the hold is held', 'release attempted'])
        self.assertEqual(self.read('http-calls'),
                         ['GET /api/bots?messages=0', 'POST /api/workspace-backup/hold', 'DELETE /api/workspace-backup/hold'])
        self.assertEqual(self.mutations(), [])
        self.assertIn('maintenance hold taken for 300 s', result.stderr)
        self.assertIn('scheduled backup verified', result.stderr)
        self.assertTrue((self.root / 'backups' / 'scheduled').is_dir())

    def test_backup_is_told_when_the_hold_will_have_ended(self):
        before = uptime()
        result = self.run_job(HOLD_BODY='{"held":true,"leaseId":"%s","ttlSeconds":100}' % LEASE)
        after = uptime()
        self.assertEqual(result.returncode, 0, result.stderr)
        deadline = int(self.read('deadline')[0])
        self.assertTrue(before + 100 - 60 <= deadline <= after + 100 - 60, (before, deadline, after))

    def test_release_sends_the_lease_in_the_body_only(self):
        result = self.run_job()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.read('release-body'), ['{"leaseId":"%s"}' % LEASE])
        self.no_lease_anywhere(result)
        for command in self.read('control-calls'):
            self.assertNotIn(LEASE, command)

    def test_retention_is_not_run_and_older_backups_stay(self):
        older = self.root / 'backups' / 'scheduled' / 'backup-20200101-000000'
        older.mkdir(parents=True)
        (older / 'data.tar').write_text('old')
        result = self.run_job()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('retention', self.calls())
        self.assertTrue((older / 'data.tar').exists())
        self.assertNotIn('--apply', SOURCE.read_text())

    # Nothing is stopped unless the hold was granted.

    def test_busy_and_waiting_skip_before_asking_for_a_hold(self):
        for bots in ('{"bots":[{"waitingForTeammates":false,"tasks":[{"busy":false},{"busy":true}]}]}',
                     '{"bots":[{"waitingForTeammates":true,"tasks":[{"busy":false}]}]}',
                     '{"bots":[{"waitingForTeammates":false,"tasks":[{"busy":false}]},'
                     '{"waitingForTeammates":false,"tasks":[{"busy":true}]}]}',
                     '{"bots":[{"busy":true,"waitingForTeammates":false,"tasks":[]}]}'):
            with self.subTest(bots=bots):
                (self.root / 'state' / 'woowtechbot' / 'scheduled-skips').unlink(missing_ok=True)
                result = self.run_job(BOTS_JSON=bots)
                self.assertEqual(result.returncode, 75)
                self.assertEqual(self.posts(), [])
                self.assert_never_stopped(result)

    def test_a_bot_that_has_run_before_and_one_that_has_not_are_both_read(self):
        # The application sends a top-level busy only for a bot that has run a turn; tasks[].busy is always there.
        bots = ('{"bots":[{"busy":false,"waitingForTeammates":false,"tasks":[{"busy":false}]},'
                '{"waitingForTeammates":false,"tasks":[{"busy":false}]}]}')
        result = self.run_job(BOTS_JSON=bots)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls(), ['backup', 'verify'])

    def test_a_refused_hold_skips_with_75_and_shows_the_reason(self):
        result = self.run_job(HOLD_STATUS='409', HOLD_BODY='{"error":"Wait for bot turns to finish before backing up."}')
        self.assertEqual(result.returncode, 75)
        self.assertIn('Wait for bot turns to finish', result.stderr)
        self.assertIn('skipped: the application is busy or already held', result.stderr)
        self.assertEqual(len(self.posts()), 1)
        self.assert_never_stopped(result)

    def test_an_image_without_the_hold_is_never_stopped(self):
        result = self.run_job(HOLD_STATUS='404', HOLD_BODY='{"error":"Unknown backup operation."}')
        self.assertEqual(result.returncode, 1)
        self.assertIn('no maintenance hold', result.stderr)
        self.assertIn('never stopped without one', result.stderr)
        self.assert_never_stopped(result)

    def test_every_other_answer_fails_closed(self):
        cases = {
            'bad request': dict(HOLD_STATUS='400'), 'not signed in': dict(HOLD_STATUS='401'),
            'not an administrator': dict(HOLD_STATUS='403'), 'server error': dict(HOLD_STATUS='500'),
            'restore waiting to restart': dict(HOLD_STATUS='503', HOLD_BODY='{"error":"restart first"}'),
            'answer is not json': dict(HOLD_BODY='<html>proxy error</html>'),
            'answer is null': dict(HOLD_BODY='null'),
            'not held': dict(HOLD_BODY='{"held":false,"leaseId":"%s","ttlSeconds":300}' % LEASE),
            'no lease id': dict(HOLD_BODY='{"held":true,"ttlSeconds":300}'),
            'lease id is a number': dict(HOLD_BODY='{"held":true,"leaseId":12345678,"ttlSeconds":300}'),
            'lease id with a space': dict(HOLD_BODY='{"held":true,"leaseId":"abcdefgh ijkl","ttlSeconds":300}'),
            'lease id with a quote': dict(HOLD_BODY='{"held":true,"leaseId":"abcdefgh\\"ijkl","ttlSeconds":300}'),
            'lease id too short': dict(HOLD_BODY='{"held":true,"leaseId":"abc","ttlSeconds":300}'),
            'no length': dict(HOLD_BODY='{"held":true,"leaseId":"%s"}' % LEASE),
            'length is a fraction': dict(HOLD_BODY='{"held":true,"leaseId":"%s","ttlSeconds":1.5}' % LEASE),
            'application unreachable': dict(HOLD_FETCH_FAIL='1'),
        }
        for name, env in cases.items():
            with self.subTest(name):
                for stale in ('calls', 'control-calls', 'http-calls', 'events', 'release-body'):
                    (self.root / stale).unlink(missing_ok=True)
                result = self.run_job(**env)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertEqual(self.calls(), [])
                self.assertEqual(self.mutations(), [])
                self.assertNotIn('backup verified', result.stderr)

    def test_podman_failing_to_reach_the_container_fails_closed(self):
        write_command(self.bin, 'podman', LOG_CALL + INSPECT + '''
[[ -f $TEST_ROOT/idle-seen ]] && exit 125
touch "$TEST_ROOT/idle-seen"
''' + RUN_IN_CONTAINER + '''
''')
        result = self.run_job()
        self.assertEqual(result.returncode, 1)
        self.assertIn('nothing was stopped', result.stderr)
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.mutations(), [])

    def test_an_exec_that_fails_after_printing_an_answer_is_not_a_hold(self):
        write_command(self.bin, 'podman', LOG_CALL + INSPECT + '''
if [[ -f $TEST_ROOT/idle-seen ]]; then printf '%s\\n300\\n' "$LEASE"; exit 125; fi
touch "$TEST_ROOT/idle-seen"
''' + RUN_IN_CONTAINER + '''
''')
        result = self.run_job()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.mutations(), [])
        self.assertIn('nothing was stopped', result.stderr)
        self.assertNotIn('maintenance hold taken', result.stderr)

    def test_waiting_for_the_answer_is_taken_off_the_hold(self):
        write_command(self.bin, 'podman', LOG_CALL + INSPECT + '''
if [[ -f $TEST_ROOT/idle-seen && ! -f $TEST_ROOT/asked ]]; then touch "$TEST_ROOT/asked"; sleep 3; fi
touch "$TEST_ROOT/idle-seen"
''' + RUN_IN_CONTAINER + '''
''')
        before = uptime()
        result = self.run_job()
        self.assertEqual(result.returncode, 0, result.stderr)
        took = (self.root / 'deadline').stat().st_mtime - (self.root / 'asked').stat().st_mtime
        self.assertGreaterEqual(took, 3)
        self.assertLessEqual(int(self.read('deadline')[0]), uptime() - 3 + 300 - 60)
        self.assertGreaterEqual(int(self.read('deadline')[0]), before + 300 - 60)

    def test_an_exec_that_never_returns_is_given_up_before_anything_is_stopped(self):
        write_command(self.bin, 'podman', LOG_CALL + INSPECT + '''
[[ -f $TEST_ROOT/idle-seen ]] && exec sleep 45
touch "$TEST_ROOT/idle-seen"
''' + RUN_IN_CONTAINER + '''
''')
        # The real timeout, with one second for the call that hangs
        write_command(self.bin, 'timeout', '[[ -f $TEST_ROOT/idle-seen ]] && set -- 1 "${@:2}"; exec /usr/bin/timeout "$@"')
        result = self.run_job()
        self.assertEqual(result.returncode, 1)
        self.assertIn('maintenance hold not taken (124); nothing was stopped', result.stderr)
        self.assert_never_stopped(result)

    # What happens when the backup does not go through.

    def test_a_failed_backup_releases_the_hold(self):
        result = self.run_job(BACKUP_EXIT='1')
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.calls(), ['backup'])
        self.assertEqual(self.read('release-body'), ['{"leaseId":"%s"}' % LEASE])
        self.assertEqual(self.read('events')[-1], 'release attempted')
        self.assertEqual(self.mutations(), [], 'backup.sh left the service running, so nothing starts it')
        self.assertIn('maintenance hold released', result.stderr)
        self.no_lease_anywhere(result)

    def test_a_failed_check_after_the_backup_still_releases(self):
        result = self.run_job(VERIFY_EXIT='1')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.calls(), ['backup', 'verify'])
        self.assertEqual(self.read('release-body'), ['{"leaseId":"%s"}' % LEASE])

    def test_a_path_other_than_the_one_asked_for_is_not_a_backup(self):
        result = self.run_job(BACKUP_PATH='/tmp')
        self.assertEqual(result.returncode, 1)
        self.assertIn('unexpected path', result.stderr)
        self.assertEqual(self.calls(), ['backup'])
        self.assertEqual(self.read('release-body'), ['{"leaseId":"%s"}' % LEASE])

    def test_a_hold_that_has_already_ended_is_not_a_failure(self):
        result = self.run_job(RELEASE_STATUS='404')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('had already ended', result.stderr)

    def test_a_hold_that_cannot_be_released_is_reported_and_left_to_expire(self):
        result = self.run_job(RELEASE_STATUS='500')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('could not release the maintenance hold', result.stderr)
        self.assertIn('ends by itself within 300 s', result.stderr)

    def test_a_service_left_stopped_is_started_again(self):
        result = self.run_job(BACKUP_STOPS='1', BACKUP_EXIT='137')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('systemctl --user start woowtechbot.service', self.read('control-calls'))
        self.assertEqual(self.read('service-state'), ['active'])
        self.assertEqual(self.read('release-body'), ['{"leaseId":"%s"}' % LEASE])
        self.assertIn('starting it', result.stderr)

    def test_a_finished_backup_does_not_start_a_running_service(self):
        result = self.run_job(BACKUP_STOPS='1')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('systemctl --user start woowtechbot.service', self.read('control-calls'))

    def test_a_signal_during_the_backup_releases_the_hold_and_starts_the_service(self):
        process = subprocess.Popen(['bash', str(self.root / 'scripts' / 'backup-scheduled.sh')],
                                   env={**self.env, 'BACKUP_STOPS': '1', 'BACKUP_SLEEP': '60'},
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
        try:
            marker = self.root / 'backup-started'
            for _ in range(200):
                if marker.exists() or process.poll() is not None:
                    break
                time.sleep(0.1)
            self.assertTrue(marker.exists(), 'the backup never started')
            os.killpg(process.pid, signal.SIGTERM)  # what systemd does to a job that runs out of time
            stdout, stderr = process.communicate(timeout=60)
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
        self.assertNotEqual(process.returncode, 0)
        self.assertIn('systemctl --user start woowtechbot.service', self.read('control-calls'))
        self.assertEqual(self.read('service-state'), ['active'])
        self.assertEqual(self.read('release-body'), ['{"leaseId":"%s"}' % LEASE])
        self.assertNotIn(LEASE, stdout + stderr)
        self.assertFalse((self.root / 'state' / 'woowtechbot' / 'lock.d').exists(), 'the lock was not given back')

    # The decisions that were already made before the hold existed.

    def test_systemd_starts_the_bot_again_when_the_job_was_killed_outright(self):
        unit = (SCRIPTS.parent / 'backup-schedule' / 'woowtechbot-backup.service').read_text()
        after = re.findall(r'^ExecStopPost=(.+)$', unit, re.M)
        self.assertEqual(len(after), 1)
        command = [word.replace('$$', '$') for word in shlex.split(after[0])]
        for result, started in {'signal': True, 'oom-kill': True, 'timeout': True, 'core-dump': True,
                                'success': False, 'exit-code': False, 'resources': False, '': False}.items():
            with self.subTest(result=result):
                (self.root / 'control-calls').unlink(missing_ok=True)
                done = subprocess.run(command, env={**self.env, 'SERVICE_RESULT': result}, timeout=20)
                self.assertEqual(done.returncode, 0)
                self.assertEqual(self.read('control-calls'),
                                 ['systemctl --user start woowtechbot.service'] if started else [])

    def test_unknown_or_unreachable_fails_closed(self):
        for args in ({'BOTS_JSON': '{"bots":[{}]}'}, {'BOTS_JSON': '{}'},
                     {'BOTS_JSON': '{"bots":[{"busy":false,"waitingForTeammates":false}]}'},  # no tasks: not known idle
                     {'BOTS_JSON': '{"bots":[{"waitingForTeammates":false,"tasks":[{}]}]}'},
                     {'BOTS_JSON': '{"bots":[{"waitingForTeammates":false,"tasks":[{"busy":"no"}]}]}'},
                     {'BOTS_JSON': '{"bots":[{"busy":"no","waitingForTeammates":false,"tasks":[]}]}'},
                     {'BOTS_JSON': '{"bots":[{"waitingForTeammates":"no","tasks":[]}]}'},
                     {'BOTS_JSON': '{"bots":[{"waitingForTeammates":false,"tasks":[{"busy":true}]},{}]}'},
                     {'BOTS_JSON': 'invalid'}, {'FETCH_FAIL': '1'}, {'HTTP_FAIL': '1'}):
            with self.subTest(args=args):
                result = self.run_job(**args)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(self.posts(), [])
                self.assert_never_stopped(result)

    def test_a_stopped_service_is_left_alone_however_often(self):
        for _ in range(4):
            result = self.run_job(SERVICE_EXIT='3')
            self.assertEqual(result.returncode, 75)
            self.assertEqual(self.http_calls(), [])
            self.assert_never_stopped(result)
        self.assertEqual(self.skips(), [])

    def test_another_image_than_this_checkouts_fails_and_is_not_a_skip(self):
        for env in ({'IMAGE': 'cd' * 32}, {'IMAGE': 'localhost/woowtechbot-podman:1'}, {'NO_IMAGE': '1'}):
            with self.subTest(env=env):
                result = self.run_job(**env)
                self.assertEqual(result.returncode, 1)
                self.assertIn('run scripts/install.sh. Backup not started', result.stderr)
                self.assertEqual(self.http_calls(), [])
                self.assert_never_stopped(result)
        self.assertEqual(self.skips(), [])

    def test_a_bot_that_cannot_be_inspected_fails_and_is_not_a_skip(self):
        result = self.run_job(NO_CONTAINER='1')
        self.assertEqual(result.returncode, 1)
        self.assertIn('cannot inspect the running bot', result.stderr)
        self.assertEqual((self.http_calls(), self.skips()), ([], []))
        self.assert_never_stopped(result)

    def test_the_same_image_is_recognised_with_or_without_the_digest_prefix(self):
        result = self.run_job('--check-only', IMAGE='sha256:' + IMAGE_ID)
        self.assertEqual(result.returncode, 0, result.stderr)

    # A bot that is busy every night must not go without backups unnoticed.

    BUSY = '{"bots":[{"waitingForTeammates":false,"tasks":[{"busy":true}]}]}'

    def test_the_third_skipped_run_in_a_row_fails_and_so_does_every_one_after_it(self):
        for nth, env in enumerate((dict(BOTS_JSON=self.BUSY), dict(HOLD_STATUS='409'), dict(BOTS_JSON=self.BUSY),
                                   dict(HOLD_STATUS='409')), 1):
            with self.subTest(nth=nth):
                result = self.run_job(**env)
                self.assertEqual(result.returncode, 75 if nth < 3 else 1, result.stderr)
                self.assertIn('skipped: ', result.stderr)
                self.assertEqual(f'the last {nth} scheduled backups were all skipped' in result.stderr, nth >= 3)
                self.assertEqual(self.skips(), [str(nth)])
                self.assert_never_stopped(result)

    def test_a_verified_backup_starts_the_count_again(self):
        for _ in range(2):
            self.assertEqual(self.run_job(BOTS_JSON=self.BUSY).returncode, 75)
        self.assertEqual(self.run_job(VERIFY_EXIT='1').returncode, 1)
        self.assertEqual(self.skips(), ['2'], 'a backup that could not be verified is none')
        self.assertEqual(self.run_job().returncode, 0)
        self.assertEqual(self.skips(), [])
        self.assertEqual(self.run_job(BOTS_JSON=self.BUSY).returncode, 75)

    def test_looking_only_does_not_count_as_a_skipped_run(self):
        for _ in range(4):
            self.assertEqual(self.run_job('--check-only', BOTS_JSON=self.BUSY).returncode, 75)
        self.assertEqual(self.skips(), [])

    def test_an_unreadable_count_starts_again_and_one_that_cannot_be_kept_fails(self):
        count = self.root / 'state' / 'woowtechbot' / 'scheduled-skips'
        for content, after in {'': '1', 'x\n': '1', '-1\n': '1', '$(reboot)\n': '1', '08\n': '9', '1': '2'}.items():
            with self.subTest(content=content):
                count.parent.mkdir(parents=True, exist_ok=True)
                count.write_text(content)
                self.run_job(BOTS_JSON=self.BUSY)
                self.assertEqual(self.skips(), [after])
        count.unlink()
        count.mkdir()
        result = self.run_job(BOTS_JSON=self.BUSY)
        self.assertEqual(result.returncode, 1)
        self.assertIn('cannot count the skipped backups', result.stderr)

    def test_check_only_does_not_hold_or_back_up(self):
        result = self.run_job('--check-only')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.posts(), [])
        self.assert_never_stopped(result)

    def test_arguments_are_checked(self):
        for args in (['--now'], ['--check-only', 'x']):
            with self.subTest(args=args):
                self.assertEqual(self.run_job(*args).returncode, 2)
        self.assertEqual(self.read('http-calls'), [])

    def test_installer_cannot_enable_unsafe_timer(self):
        install = SCRIPTS / 'backup-schedule-install.sh'
        config = self.root / 'config'
        result = subprocess.run(['bash', str(install), 'install'],
                                env={**self.env, 'XDG_CONFIG_HOME': str(config)},
                                capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('maintenance hold', result.stderr.lower())
        self.assertFalse(config.exists())
        self.assertEqual(self.mutations(), [])


class StopGuard(Harness):
    """The real backup.sh, up to the moment it stops the service."""

    def setUp(self):
        super().setUp()
        repo = self.root / 'repo'
        (repo / 'scripts' / 'lib').mkdir(parents=True)
        (repo / 'config').mkdir()
        for name in ('backup.sh', 'backup-lib.sh', 'common.sh', 'render-args.sh'):
            shutil.copyfile(SCRIPTS / name, repo / 'scripts' / name)
        shutil.copyfile(SCRIPTS / 'lib' / 'quadlet-lib.sh', repo / 'scripts' / 'lib' / 'quadlet-lib.sh')
        shutil.copyfile(SCRIPTS.parent / 'VERSION', repo / 'VERSION')
        home = self.root / 'home'
        (home / '.config' / 'woowtechbot').mkdir(parents=True)
        (home / '.config' / 'woowtechbot' / 'woowtechbot.env').write_text('WOOW_WTB_PORT=8080\n')
        (self.root / 'volume').mkdir()
        write_command(self.bin, 'podman', LOG_CALL + '''
case "$1 $2" in
  "volume exists") exit 0 ;;
  "volume inspect") echo "$TEST_ROOT/volume"; exit 0 ;;
  "unshare du") printf '10\\t%s\\n' "$4"; exit 0 ;;
  "ps --filter") exit 0 ;;
  inspect*) echo 'running|hc|healthy|started'; exit 0 ;;
esac
exit 3
''')
        write_command(self.bin, 'systemctl', '''
printf 'systemctl %s\\n' "$*" >> "$TEST_ROOT/control-calls"
state=$(cat "$TEST_ROOT/service-state" 2>/dev/null || echo active)
case "$*" in
  *LoadState*) echo loaded ;;
  *is-active*) [[ -n ${SERVICE_EXIT:-} ]] && exit "$SERVICE_EXIT"; [[ $state == active ]]; exit $? ;;
  *" stop "*) echo stopped > "$TEST_ROOT/service-state" ;;
  *" start "*) echo active > "$TEST_ROOT/service-state" ;;
esac
exit 0
''')

    def run_backup(self, **env):
        return subprocess.run(['bash', str(self.root / 'repo' / 'scripts' / 'backup.sh')],
                              env={**self.env, **env}, capture_output=True, text=True, timeout=120, cwd=self.root)

    def stops(self):
        return [c for c in self.read('control-calls') if ' stop ' in f' {c} ']

    def test_it_refuses_to_stop_after_the_hold_has_ended(self):
        result = self.run_backup(WTB_HOLD_STOP_DEADLINE=str(uptime() - 1))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('maintenance hold would end before the service stops', result.stderr)
        self.assertIn('nothing was stopped', result.stderr)
        self.assertEqual(self.stops(), [])
        self.assertEqual(self.read('service-state'), [])

    def test_it_refuses_a_deadline_with_leading_zeros_the_same_way(self):
        result = self.run_backup(WTB_HOLD_STOP_DEADLINE='000000000009')
        self.assertIn('maintenance hold would end before the service stops', result.stderr)
        self.assertEqual(self.stops(), [])

    def test_a_deadline_with_a_leading_zero_is_read_as_decimal(self):
        for digits in ('0', '00'):
            with self.subTest(digits=digits):
                (self.root / 'control-calls').unlink(missing_ok=True)
                result = self.run_backup(WTB_HOLD_STOP_DEADLINE=digits + str(uptime() + 120))
                self.assertEqual(self.stops(), ['systemctl --user stop woowtechbot.service'], result.stderr)

    def test_it_stops_the_service_while_the_hold_lasts(self):
        result = self.run_backup(WTB_HOLD_STOP_DEADLINE=str(uptime() + 120))
        self.assertEqual(self.stops(), ['systemctl --user stop woowtechbot.service'], result.stderr)
        self.assertNotIn('maintenance hold would end', result.stderr)

    def test_a_deadline_that_is_not_a_time_stops_nothing(self):
        for value in ('soon', '-5', '1e9', '12 3', '1' * 13):
            with self.subTest(value=value):
                (self.root / 'control-calls').unlink(missing_ok=True)
                result = self.run_backup(WTB_HOLD_STOP_DEADLINE=value)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('is not a time', result.stderr)
                self.assertEqual(self.stops(), [])

    def test_a_manual_backup_without_a_deadline_is_unchanged(self):
        result = self.run_backup()
        self.assertEqual(self.stops(), ['systemctl --user stop woowtechbot.service'], result.stderr)
        self.assertNotIn('maintenance hold', result.stderr)

    def test_a_service_that_is_not_running_needs_no_hold(self):
        result = self.run_backup(SERVICE_EXIT='3', WTB_HOLD_STOP_DEADLINE=str(uptime() - 1))
        self.assertNotIn('maintenance hold would end', result.stderr)
        self.assertEqual(self.stops(), [])


if __name__ == '__main__':
    unittest.main()
