#!/usr/bin/env python3
"""Exercise scheduled backup safety decisions without touching the installed service."""
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest

SOURCE = pathlib.Path(__file__).resolve().parents[1] / 'scripts' / 'backup-scheduled.sh'


class ScheduledBackup(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='wtb-schedule-test-')
        self.root = pathlib.Path(self.tmp.name)
        scripts = self.root / 'scripts'
        (scripts / 'lib').mkdir(parents=True)
        shutil.copyfile(SOURCE, scripts / 'backup-scheduled.sh')
        shutil.copyfile(SOURCE.with_name('backup-retention.py'), scripts / 'backup-retention.py')
        (scripts / 'lib' / 'quadlet-lib.sh').write_text('''
ql_require_rootless() { :; }
ql_require_user_systemd() { :; }
ql_lock() { :; }
ql_info() { echo "$*" >&2; }
ql_warn() { echo "$*" >&2; }
''')
        (scripts / 'common.sh').write_text('APP=woowtechbot\nWTB_IMAGE=expected-image\nBACKUP_ROOT="$TEST_ROOT/backups"\n')
        (scripts / 'backup.sh').write_text('''#!/bin/bash
echo backup >> "$TEST_ROOT/calls"
[[ ${BACKUP_EXIT:-0} == 0 ]] || exit "$BACKUP_EXIT"
[[ $1 == --dest ]]
mkdir -p "$2"
printf '%s\\n' "$2"
''')
        (scripts / 'restore.sh').write_text('''#!/bin/bash
echo verify >> "$TEST_ROOT/calls"
[[ "$2" == --verify-only ]]
exit "${VERIFY_EXIT:-0}"
''')
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.command('systemctl', '''
printf 'systemctl %s\\n' "$*" >> "$TEST_ROOT/control-calls"
exit "${SERVICE_EXIT:-0}"
''')
        self.command('podman', '''
printf 'podman %s\\n' "$*" >> "$TEST_ROOT/control-calls"
if [[ $1 == inspect ]]; then printf '%s\\n' "${IMAGE:-expected-image}"; exit 0; fi
if [[ $1 == exec ]]; then NODE_OPTIONS="--require=$TEST_ROOT/fetch.cjs" node --input-type=module; exit $?; fi
exit 2
''')
        (self.root / 'fetch.cjs').write_text('''
global.fetch = async () => {
  if (process.env.FETCH_FAIL) throw Error('offline');
  return {ok: !process.env.HTTP_FAIL, json: async () => JSON.parse(process.env.BOTS_JSON)};
};
''')
        self.env = dict(os.environ, PATH=f'{self.bin}:{os.environ["PATH"]}', TEST_ROOT=str(self.root),
                        BOTS_JSON='{"bots":[{"busy":false,"waitingForTeammates":false}]}')

    def tearDown(self):
        self.tmp.cleanup()

    def command(self, name, body):
        p = self.bin / name
        p.write_text('#!/bin/bash\n' + body + '\n')
        p.chmod(0o755)

    def run_job(self, *args, **env):
        return subprocess.run(['bash', str(self.root / 'scripts' / 'backup-scheduled.sh'), *args],
                              env={**self.env, **env}, capture_output=True, text=True)

    def calls(self):
        p = self.root / 'calls'
        return p.read_text().splitlines() if p.exists() else []

    def assert_no_service_mutations(self):
        p = self.root / 'control-calls'
        commands = p.read_text().splitlines() if p.exists() else []
        for command in commands:
            self.assertTrue(
                command == 'systemctl --user is-active --quiet woowtechbot.service'
                or command == "podman inspect --format {{.ImageName}} woowtechbot"
                or command == 'podman exec -i woowtechbot node --input-type=module',
                command,
            )

    def test_idle_does_not_stop_service_without_a_maintenance_lease(self):
        result = self.run_job()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.calls(), [])
        self.assertIn('maintenance', result.stderr.lower())
        self.assert_no_service_mutations()

    def test_busy_and_waiting_skip_without_backup(self):
        for bots in ('{"bots":[{"busy":true,"waitingForTeammates":false}]}',
                     '{"bots":[{"busy":false,"waitingForTeammates":true}]}'):
            with self.subTest(bots=bots):
                self.assertEqual(self.run_job(BOTS_JSON=bots).returncode, 75)
                self.assertEqual(self.calls(), [])
                self.assert_no_service_mutations()

    def test_unknown_or_unreachable_fails_closed(self):
        for args in ({'BOTS_JSON': '{"bots":[{}]}'}, {'BOTS_JSON': '{}'},
                     {'BOTS_JSON': 'invalid'}, {'FETCH_FAIL': '1'}, {'HTTP_FAIL': '1'}):
            with self.subTest(args=args):
                self.assertEqual(self.run_job(**args).returncode, 1)
                self.assertEqual(self.calls(), [])
                self.assert_no_service_mutations()

    def test_stopped_or_different_image_skips(self):
        self.assertEqual(self.run_job(SERVICE_EXIT='3').returncode, 75)
        self.assertEqual(self.run_job(IMAGE='other-image').returncode, 75)
        self.assertEqual(self.calls(), [])
        self.assert_no_service_mutations()

    def test_installer_cannot_enable_unsafe_timer(self):
        install = SOURCE.with_name('backup-schedule-install.sh')
        config = self.root / 'config'
        result = subprocess.run(['bash', str(install), 'install'],
                                env={**self.env, 'XDG_CONFIG_HOME': str(config)},
                                capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('maintenance', result.stderr.lower())
        self.assertFalse(config.exists())
        self.assert_no_service_mutations()

    def test_check_only_does_not_back_up(self):
        result = self.run_job('--check-only')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls(), [])
        self.assert_no_service_mutations()


if __name__ == '__main__':
    unittest.main()
