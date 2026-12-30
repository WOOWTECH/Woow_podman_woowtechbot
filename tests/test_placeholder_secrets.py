#!/usr/bin/env python3
"""A placeholder podman secret is "not set" for the encrypted cold backup, as it is for render-args.sh.

The Cockpit settings page never deletes a credential: clearing one replaces its value with random data and labels
the secret io.woowtech.placeholder=true (scripts/lib/woow_app_settings.py). scripts/render-args.sh already counts
that as not set (wtb_secret_present). Here:

  state     wtb_secret_state agrees with wtb_secret_present, and tells "podman could not say" from "not set"
  backup    scripts/backup-lib.sh (wtb_capture, wtb_export_secrets) leaves placeholders out of an encrypted backup,
            keeps every real secret byte for byte, and stops instead of skipping a secret podman cannot be asked about
  restore   wtb_restore_secret_set never turns anything into a placeholder look-alike: only real values come back
  status    scripts/cockpit-page.sh status says whether the first administrator email helper (named mail-settings
            from when it also held the sign-in mail relay) on the host is the repo's copy

From 0.1.14-1 the bot's own secrets here are those of removed settings (scripts/common.sh WTB_RETIRED_SECRETS): the
container no longer reads them, but a host may still have them and older backups carry them, so the backup keeps
them as they are. The Cockpit page's helper (cockpit/mail-settings.py) is tested in tests/test_cockpit_mail.py.

podman and age are test doubles (python scripts on PATH), like in tests/test_settings_woowtechbot.py: no container,
no volume, no encryption. tests/backup-restore.sh runs the same functions against real podman and age on a host.

Run: python3 tests/test_placeholder_secrets.py  (stdlib and bash)
"""
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = Path(__file__).resolve().parent.parent
RELAY, ACCESS, APPORO, WOOW, PUSH = ('woowtechbot-' + name for name in (
    'signin-relay-token', 'signin-access-client-secret', 'apporo-odoo-mcp-url', 'woow-prod-odoo-mcp-url',
    'android-push-credential'))
TUNNEL, APPS_TUNNEL = 'woowtechbot-tunnel-token', 'woowtechbot-apps-tunnel-token'
# Values with a trailing newline, and without any, to prove nothing is altered on the way into the backup.
VALUES = {RELAY: 'relay-value\n', WOOW: 'woow-value', APPS_TUNNEL: 'apps-tunnel-value\n\n', ACCESS: 'access-value',
          APPORO: 'apporo-value', PUSH: 'push-value', TUNNEL: 'tunnel-value'}

FAKE_PODMAN = '''#!%(python)s
"""Fake podman: secrets in $FAKE_STATE ({name: {"kind": "real"|"placeholder", "value": str}}); every call goes to
$FAKE_LOG. $FAKE_FAIL is a comma list of op:name (exists, inspect) that fail with 125, the way podman answers when its
database is locked."""
import json, os, sys
args = sys.argv[1:]
with open(os.environ['FAKE_LOG'], 'a') as log:
    log.write(' '.join(args) + '\\n')
fail = set(filter(None, os.environ.get('FAKE_FAIL', '').split(',')))
state_file = os.environ['FAKE_STATE']
state = json.load(open(state_file))


def save():
    json.dump(state, open(state_file, 'w'))


if args[:2] == ['secret', 'exists']:
    if f'exists:{args[2]}' in fail:
        sys.exit(125)
    sys.exit(0 if args[2] in state else 1)
if args[:2] == ['secret', 'inspect']:
    name = args[-1]
    if f'inspect:{name}' in fail or name not in state:
        sys.stderr.write('Error: inspecting secret\\n')
        sys.exit(125)
    if '--showsecret' in args:
        print(json.dumps(state[name]['value']))
    else:
        print('true' if state[name]['kind'] == 'placeholder' else '')
    sys.exit(0)
if args[:2] == ['secret', 'create']:
    name = args[-2]
    if (name in state and '--replace' not in args) or args[-1] != '-':
        sys.exit(125)
    state[name] = {'kind': 'real', 'value': sys.stdin.read()}   # a new secret has none of the old labels
    save()
    sys.exit(0)
if args[:2] == ['secret', 'rm']:
    state.pop(args[2], None)
    save()
    sys.exit(0)
if args[:2] == ['volume', 'exists']:
    sys.exit(0)
if args[:2] == ['volume', 'export']:
    if '-o' in args:
        open(args[args.index('-o') + 1], 'wb').write(b'volume-bytes')
    else:
        sys.stdout.buffer.write(b'volume-bytes')
    sys.exit(0)
sys.exit(125)
'''

FAKE_AGE = '''#!%(python)s
"""Fake age: "encrypting" puts a header line in front; "decrypting" takes it off. No cryptography."""
import sys
args = sys.argv[1:]
if args[:1] == ['-d']:
    out, source = None, None
    rest = iter(args[1:])
    for word in rest:
        if word == '-i':
            next(rest)
        elif word == '-o':
            out = next(rest)
        else:
            source = word
    header, _, body = open(source, 'rb').read().partition(b'\\n')
    assert header.startswith(b'FAKE-AGE '), header
    if out:
        open(out, 'wb').write(body)
    else:
        sys.stdout.buffer.write(body)
elif args[:1] == ['-r']:
    data = open(args[2], 'rb').read() if len(args) > 2 else sys.stdin.buffer.read()
    sys.stdout.buffer.write(b'FAKE-AGE ' + args[1].encode() + b'\\n' + data)
else:
    sys.exit(2)
'''

RECIPIENT = 'age1' + 'q' * 20


class Host(unittest.TestCase):
    """A scratch HOME with the fake podman and age on PATH, and bash to drive the repo's functions."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='placeholder-secrets.'))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        (self.root / 'bin').mkdir()
        for name, text in (('podman', FAKE_PODMAN), ('age', FAKE_AGE)):
            tool = self.root / 'bin' / name
            tool.write_text(text % {'python': sys.executable}, encoding='utf-8')
            tool.chmod(0o755)
        self.state, self.log = self.root / 'secrets.json', self.root / 'podman.log'
        self.log.touch()
        self.home = self.root / 'home'
        (self.home / '.config/woowtechbot').mkdir(parents=True)
        shutil.copy(REPO / 'config/woowtechbot.env.example', self.home / '.config/woowtechbot/woowtechbot.env')
        self.env = {'PATH': f'{self.root / "bin"}:/usr/bin:/bin', 'HOME': str(self.home), 'LANG': 'C.UTF-8',
                    'XDG_RUNTIME_DIR': str(self.root / 'run'), 'QL_STATE_ROOT': str(self.root / 'state'), 'REPO': str(REPO),
                    'FAKE_STATE': str(self.state), 'FAKE_LOG': str(self.log), 'FAKE_FAIL': ''}
        self.host({})

    def host(self, kinds):
        """The secrets on the host: {name: 'real' | 'placeholder'}; their values are VALUES[name]."""
        self.state.write_text(json.dumps({name: {'kind': kind, 'value': VALUES[name]} for name, kind in kinds.items()}))

    def secrets(self):
        return json.loads(self.state.read_text())

    def bash(self, body, *args, fail='', libs=('render-args.sh', 'backup-lib.sh')):
        script = self.root / 'driver.sh'
        script.write_text('set -euo pipefail\n. "$REPO/scripts/lib/quadlet-lib.sh"\n. "$REPO/scripts/common.sh"\n' +
                          ''.join(f'. "$REPO/scripts/{lib}"\n' for lib in libs) + body, encoding='utf-8')
        return subprocess.run(['bash', str(script), *args], env={**self.env, 'FAKE_FAIL': fail}, capture_output=True,
                              text=True, timeout=120)

    def calls(self):
        return self.log.read_text().splitlines()


class SecretState(Host):
    def states(self, fail=''):
        names = [RELAY, ACCESS, PUSH]
        result = self.bash('for s in "$@"; do\n'
                           '  state=$(wtb_secret_state "$s") && rc=0 || rc=$?\n'
                           '  if wtb_secret_present "$s"; then present=yes; else present=no; fi\n'
                           '  echo "${s#woowtechbot-} state=[$state] rc=$rc present=$present"\n'
                           'done\n', *names, fail=fail, libs=('render-args.sh',))
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.splitlines()

    def test_the_three_states_and_the_old_rule_agree(self):
        self.host({RELAY: 'real', ACCESS: 'placeholder'})
        self.assertEqual(self.states(), [
            'signin-relay-token state=[set] rc=0 present=yes',
            'signin-access-client-secret state=[placeholder] rc=0 present=no',
            'android-push-credential state=[absent] rc=0 present=no'])
        self.assertFalse([call for call in self.calls() if '--showsecret' in call], 'only the label is read')

    def test_a_podman_failure_is_not_a_state(self):
        self.host({RELAY: 'real', ACCESS: 'placeholder'})
        # wtb_secret_present answers "not set" when podman fails (right for a unit file: the bot's own check then
        # complains); the state function says it cannot tell, which the backup turns into an error.
        self.assertEqual(self.states(fail=f'inspect:{RELAY},exists:{ACCESS}')[:2], [
            'signin-relay-token state=[] rc=1 present=no', 'signin-access-client-secret state=[] rc=1 present=no'])


class ColdBackup(Host):
    CAPTURE = ('dest=$1\n'
               'wtb_capture "$dest" "$2"\n'
               'wtb_manifest_load "$dest"\n'
               'printf "exported=%s\\nmanifest=%s\\n" "$WTB_EXPORTED_SECRETS" "$WTB_B_SECRETS"\n')

    def capture(self, recipient=RECIPIENT, fail=''):
        dest = self.root / 'backup'
        result = self.bash(self.CAPTURE, str(dest), recipient, fail=fail)
        return result, dest

    def decrypted(self, dest, name):
        data = (dest / 'secrets' / f'{name}.age').read_bytes()
        header, _, body = data.partition(b'\n')
        self.assertEqual(header, b'FAKE-AGE ' + RECIPIENT.encode())
        return body.decode('utf-8')

    def test_placeholders_stay_out_and_every_real_secret_is_kept(self):
        self.host({RELAY: 'real', ACCESS: 'placeholder', APPORO: 'placeholder', WOOW: 'real', TUNNEL: 'placeholder',
                   APPS_TUNNEL: 'real'})
        result, dest = self.capture()
        self.assertEqual(result.returncode, 0, result.stderr)
        kept = [RELAY, WOOW, APPS_TUNNEL]
        self.assertEqual(result.stdout.splitlines(), [f'exported={" ".join(kept)}', f'manifest={" ".join(kept)}'])
        self.assertEqual(sorted(path.name for path in (dest / 'secrets').iterdir()), sorted(f'{name}.age' for name in kept))
        self.assertEqual(re.findall(r'^secrets=(.*)$', (dest / 'manifest.txt').read_text(), re.M), [' '.join(kept)])
        for name in kept:
            self.assertEqual(self.decrypted(dest, name), VALUES[name], f'{name} is stored unchanged')
        for name in (ACCESS, APPORO, TUNNEL):
            self.assertIn(f'not backing up {name}', result.stderr)
            self.assertFalse([call for call in self.calls() if '--showsecret' in call and call.endswith(name)],
                             'the random content of a placeholder is never read')
        self.assertEqual(self.secrets()[ACCESS]['kind'], 'placeholder', 'a backup changes nothing on the host')

    def test_nothing_real_is_left_out(self):
        self.host({name: 'real' for name in (RELAY, ACCESS, APPORO, WOOW, PUSH, TUNNEL, APPS_TUNNEL)})
        result, dest = self.capture()
        self.assertEqual(result.returncode, 0, result.stderr)
        everything = [RELAY, ACCESS, APPORO, WOOW, PUSH, TUNNEL, APPS_TUNNEL]
        self.assertEqual(result.stdout.splitlines()[0], f'exported={" ".join(everything)}')
        for name in everything:
            self.assertEqual(self.decrypted(dest, name), VALUES[name])

    def test_only_placeholders_or_nothing_gives_an_empty_secret_list(self):
        self.host({ACCESS: 'placeholder'})
        result, dest = self.capture()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ['exported=', 'manifest='])
        self.assertEqual(list((dest / 'secrets').iterdir()), [])

    def test_a_podman_failure_stops_the_backup_instead_of_skipping_a_real_secret(self):
        self.host({RELAY: 'real', WOOW: 'real'})
        for fail in (f'exists:{RELAY}', f'inspect:{RELAY}'):
            with self.subTest(fail=fail):
                shutil.rmtree(self.root / 'backup', ignore_errors=True)
                result, dest = self.capture(fail=fail)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(f'cannot tell whether the podman secret {RELAY} holds a value', result.stderr)
                self.assertFalse((dest / 'manifest.txt').exists(), 'no backup is declared complete without the secret')

    def test_a_backup_without_a_recipient_has_no_secrets_and_never_asks_podman(self):
        self.host({RELAY: 'real', ACCESS: 'placeholder'})
        result, dest = self.capture(recipient='')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((dest / 'secrets').exists())
        self.assertFalse([call for call in self.calls() if call.startswith('secret')])

    def test_the_library_asks_for_the_state_function(self):
        self.host({RELAY: 'real'})
        result = self.bash('wtb_export_secrets "$1" "$2"\n', str(self.root / 'x'), RECIPIENT, libs=('backup-lib.sh',))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('wtb_secret_state is not defined', result.stderr)


class Restore(Host):
    def test_restoring_gives_back_real_values_only(self):
        self.host({RELAY: 'real', ACCESS: 'placeholder', WOOW: 'real'})
        result = self.bash(ColdBackup.CAPTURE, str(self.root / 'backup'), RECIPIENT)
        self.assertEqual(result.returncode, 0, result.stderr)
        names = result.stdout.splitlines()[0].removeprefix('exported=')
        self.assertEqual(names, f'{RELAY} {WOOW}')
        # The host has since changed: another relay token, a placeholder, a secret that is not in the backup.
        self.state.write_text(json.dumps({RELAY: {'kind': 'real', 'value': 'changed'},
                                          ACCESS: {'kind': 'placeholder', 'value': 'random'},
                                          APPORO: {'kind': 'real', 'value': 'not in the backup'}}))
        identity = self.root / 'identity'
        identity.write_text('fake identity\n')
        restored = self.bash('wtb_restore_secret_set "$1" "$2" "$3"\n', str(self.root / 'backup'), names, str(identity))
        self.assertEqual(restored.returncode, 0, restored.stderr)
        after = self.secrets()
        self.assertEqual(after, {RELAY: {'kind': 'real', 'value': VALUES[RELAY]}, WOOW: {'kind': 'real', 'value': VALUES[WOOW]}})
        self.assertNotIn('placeholder', json.dumps(after), 'no placeholder comes back as a credential')


class CockpitPageStatus(unittest.TestCase):
    """scripts/cockpit-page.sh status: the first administrator email helper is a separate copy on the host."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='cockpit-page-status.'))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        (self.root / 'scripts/lib').mkdir(parents=True)
        shutil.copy(REPO / 'scripts/lib/quadlet-lib.sh', self.root / 'scripts/lib/quadlet-lib.sh')
        shutil.copytree(REPO / 'cockpit', self.root / 'cockpit')
        text = (REPO / 'scripts/cockpit-page.sh').read_text(encoding='utf-8')
        # the script installs under /usr/local and /etc: point those at the scratch directory
        for name, path in (('PAGES', 'share'), ('HELPER', 'libexec/helper'), ('MAIL_DIR', 'libexec/mail'), ('ETC', 'etc')):
            text, count = re.subn(rf'^{name}=.*$', f'{name}={self.root / path}', text, flags=re.M)
            self.assertEqual(count, 1, name)
        (self.root / 'scripts/cockpit-page.sh').write_text(text, encoding='utf-8')
        self.mail = self.root / 'libexec/mail'

    def status(self):
        result = subprocess.run(['bash', str(self.root / 'scripts/cockpit-page.sh'), 'status'], capture_output=True,
                                text=True, timeout=60, env={'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8'})
        self.assertEqual(result.returncode, 0, result.stderr)
        found = re.findall(r'^管理員設定元件\s+(.*)$', result.stdout, re.M)
        self.assertEqual(len(found), 1, result.stdout)
        return found[0]

    def install_mail_helper(self):
        self.mail.mkdir(parents=True)
        for name, source in (('mail-settings.sh', 'cockpit/mail-settings.sh'), ('mail-settings.py', 'cockpit/mail-settings.py'),
                             ('quadlet-lib.sh', 'scripts/lib/quadlet-lib.sh')):
            shutil.copy(self.root / source, self.mail / name)

    def test_not_installed_the_same_or_older(self):
        self.assertEqual(self.status(), '未安裝')
        self.install_mail_helper()
        self.assertEqual(self.status(), '和 repo 相同')
        for name in ('mail-settings.py', 'mail-settings.sh', 'quadlet-lib.sh'):
            with self.subTest(older=name):
                self.install_mail_helper_copy = (self.mail / name).read_bytes()
                (self.mail / name).write_bytes(self.install_mail_helper_copy + b'# an older copy\n')
                self.assertEqual(self.status(), '和 repo 不同（要更新就重新 install）')
                (self.mail / name).write_bytes(self.install_mail_helper_copy)
        (self.mail / 'mail-settings.sh').unlink()
        self.assertEqual(self.status(), '和 repo 不同（要更新就重新 install）')


if __name__ == '__main__':
    unittest.main(verbosity=2)
