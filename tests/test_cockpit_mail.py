"""Sign-in mail settings preserve existing configuration and keep credentials private."""
import importlib.util
import importlib.machinery
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import pwd
import unittest
from unittest.mock import patch

REPO = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location('mail_settings', REPO / 'cockpit/mail-settings.py')
mail = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mail)
TOKEN = 'wtbha1.' + '12345678-1234-1234-1234-123456789abc.' + 'a' * 43


class MailSettingsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        mail.ENV = Path(self.temp.name) / 'woowtechbot.env'
        mail.ENV.write_text('# keep\nWTB_PUBLIC_URL=https://bot.example\nWTB_FIRST_ADMIN_EMAIL=\n'
                            'WTB_SIGNIN_RELAY_URL=https://mail.example/api/woowtechbot/signin-mail\n'
                            'WTB_SIGNIN_ACCESS_CLIENT_ID=keep-this\n')
        mail.ENV.chmod(0o600)
        self.payload = {'firstAdminEmail': 'admin@example.test',
                        'relayUrl': 'https://mail.example/api/woowtechbot/signin-mail', 'token': ''}

    @patch.object(mail, 'token_state', return_value='set')
    def test_read_and_save_preserve_existing_token_and_unrelated_settings(self, _):
        with patch.object(mail.subprocess, 'run') as run:
            self.assertEqual(mail.read()['tokenConfigured'], True)
            self.assertEqual(mail.save(self.payload), {'saved': True})
            run.assert_not_called()
        content = mail.ENV.read_text()
        self.assertIn('WTB_FIRST_ADMIN_EMAIL=admin@example.test\n', content)
        self.assertIn('WTB_SIGNIN_ACCESS_CLIENT_ID=keep-this\n', content)
        self.assertIn('WTB_PUBLIC_URL=https://bot.example\n', content)
        self.assertNotIn(TOKEN, content)
        self.assertEqual(mail.ENV.stat().st_mode & 0o777, 0o600)

    @patch.object(mail, 'token_state', return_value='absent')
    def test_new_secret_uses_stdin_and_never_enters_configuration(self, _):
        self.payload['token'] = TOKEN
        with patch.object(mail.subprocess, 'run') as run:
            run.return_value.returncode = 0
            mail.save(self.payload)
            args, kwargs = run.call_args
            self.assertNotIn(TOKEN, str(args))
            self.assertEqual(kwargs['input'], TOKEN.encode())
        self.assertNotIn(TOKEN, mail.ENV.read_text())

    @patch.object(mail, 'token_state', return_value='absent')
    def test_rejects_bad_input_before_changing_files_or_secrets(self, _):
        cases = [
            {'firstAdminEmail': 'bad\nWTB_PUBLIC_URL=evil', 'relayUrl': self.payload['relayUrl'], 'token': TOKEN},
            {'firstAdminEmail': 'bad-email', 'relayUrl': self.payload['relayUrl'], 'token': TOKEN},
            {'firstAdminEmail': '', 'relayUrl': 'http://mail.example/api/woowtechbot/signin-mail', 'token': TOKEN},
            {'firstAdminEmail': '', 'relayUrl': self.payload['relayUrl'] + '?x=1', 'token': TOKEN},
            {'firstAdminEmail': '', 'relayUrl': self.payload['relayUrl'], 'token': ''},
            {'firstAdminEmail': '', 'relayUrl': self.payload['relayUrl'], 'token': 'wrong'},
        ]
        original = mail.ENV.read_text()
        with patch.object(mail.subprocess, 'run') as run:
            for data in cases:
                with self.subTest(data=data), self.assertRaises(mail.Invalid):
                    mail.save(data)
            run.assert_not_called()
        self.assertEqual(mail.ENV.read_text(), original)

    @patch.object(mail, 'token_state', return_value='set')
    def test_insecure_or_symlink_config_refused(self, _):
        mail.ENV.chmod(0o644)
        with self.assertRaises(mail.Invalid):
            mail.read()
        target = mail.ENV.with_name('target')
        mail.ENV.rename(target)
        mail.ENV.symlink_to(target)
        with self.assertRaises(OSError):
            mail.read()


# A fake podman that keeps its secrets in $FAKE_STATE ({name: {"kind": "real"|"placeholder", "value": str}}), like the
# podman the settings page and secret.sh talk to: create without --replace refuses an existing name, create with it
# drops the old labels. $FAKE_FAIL (a comma list of exists, inspect, create) makes those calls fail with 125, the
# way podman answers when its database is locked. Every call is appended to $FAKE_LOG.
FAKE_PODMAN = """#!%(python)s
import json, os, sys
with open(os.environ['FAKE_LOG'], 'a') as log:
    log.write(' '.join(sys.argv[1:]) + '\\n')
fail = os.environ.get('FAKE_FAIL', '').split(',')
state_file = os.environ['FAKE_STATE']
state = json.load(open(state_file))
args = sys.argv[1:]
if args[:2] == ['secret', 'exists']:
    if 'exists' in fail:
        sys.exit(125)
    sys.exit(0 if args[2] in state else 1)
if args[:2] == ['secret', 'inspect']:
    name = args[-1]
    if 'inspect' in fail or name not in state or '--showsecret' in args:
        sys.exit(125)
    print('true' if state[name]['kind'] == 'placeholder' else '')
    sys.exit(0)
if args[:2] == ['secret', 'create']:
    name = args[-2]
    if 'create' in fail or (name in state and '--replace' not in args) or args[-1] != '-':
        sys.exit(125)
    state[name] = {'kind': 'real', 'value': sys.stdin.read()}
    json.dump(state, open(state_file, 'w'))
    sys.exit(0)
sys.exit(125)
"""


class PlaceholderTokenTest(unittest.TestCase):
    """The settings page never deletes a credential: clearing one leaves a placeholder (label
    io.woowtech.placeholder=true). This page must count it as no token, like scripts/render-args.sh does."""

    URL = 'https://mail.example/api/woowtechbot/signin-mail'

    def setUp(self):
        self.temp = Path(tempfile.mkdtemp(prefix='wtb-mail-placeholder-'))
        self.addCleanup(shutil.rmtree, self.temp, ignore_errors=True)
        fake = self.temp / 'podman'
        fake.write_text(FAKE_PODMAN % {'python': sys.executable}, encoding='utf-8')
        fake.chmod(0o755)
        self.state, self.log = self.temp / 'state.json', self.temp / 'podman.log'
        self.log.touch()
        for patcher in (patch.object(mail, 'PODMAN', str(fake)), patch.object(mail, 'ENV', self.temp / 'woowtechbot.env'),
                        patch.dict(os.environ, {'FAKE_STATE': str(self.state), 'FAKE_LOG': str(self.log), 'FAKE_FAIL': ''})):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.env_text = '# keep\nWTB_PUBLIC_URL=https://bot.example\nWTB_FIRST_ADMIN_EMAIL=\nWTB_SIGNIN_RELAY_URL=\n'
        mail.ENV.write_text(self.env_text)
        mail.ENV.chmod(0o600)
        self.secrets({})

    def secrets(self, kind):
        """Start with no secret (None), a real token or a placeholder."""
        self.state.write_text(json.dumps({mail.TOKEN: {'kind': kind, 'value': 'old-' + kind}} if kind else {}))

    def stored(self):
        return json.loads(self.state.read_text()).get(mail.TOKEN)

    def calls(self):
        return self.log.read_text().splitlines()

    def payload(self, token='', url=URL):
        return {'firstAdminEmail': '', 'relayUrl': url, 'token': token}

    def test_the_three_states(self):
        for kinds, state, configured in ((None, 'absent', False), ('real', 'set', True), ('placeholder', 'placeholder', False)):
            with self.subTest(state=state):
                self.secrets(kinds)
                self.assertEqual(mail.token_state(), state)
                self.assertEqual(mail.token_set(), configured)
                self.assertEqual(mail.read()['tokenConfigured'], configured)

    def test_the_value_of_the_secret_is_never_read(self):
        for kinds in (None, 'real', 'placeholder'):
            self.secrets(kinds)
            mail.read()
        self.assertTrue(self.calls())
        self.assertFalse([call for call in self.calls() if '--showsecret' in call or 'SecretData' in call])

    def test_a_placeholder_is_not_a_token_to_keep(self):
        # Before: "secret exists" made the page keep a token that is random data, so a relay URL was saved without a
        # token and the bot's own check refused it at the next install.
        self.secrets('placeholder')
        with self.assertRaisesRegex(mail.Invalid, '必須一起設定'):
            mail.save(self.payload())
        self.assertEqual(mail.ENV.read_text(), self.env_text)
        self.assertFalse([call for call in self.calls() if call.startswith('secret create')])
        self.assertEqual(self.stored(), {'kind': 'placeholder', 'value': 'old-placeholder'})

    def test_a_placeholder_can_be_replaced_by_a_new_token(self):
        self.secrets('placeholder')
        self.assertEqual(mail.save(self.payload(TOKEN)), {'saved': True})
        self.assertEqual(self.stored(), {'kind': 'real', 'value': TOKEN}, 'the new secret has no placeholder label')
        self.assertIn(f'secret create --replace {mail.TOKEN} -', self.calls())
        self.assertEqual(mail.token_state(), 'set')
        self.assertTrue(mail.read()['tokenConfigured'])
        self.assertIn(f'WTB_SIGNIN_RELAY_URL={self.URL}\n', mail.ENV.read_text())
        self.assertNotIn(TOKEN, mail.ENV.read_text())

    def test_a_new_token_is_created_without_replace_and_a_real_one_is_kept(self):
        self.assertEqual(mail.save(self.payload(TOKEN)), {'saved': True})
        self.assertIn(f'secret create {mail.TOKEN} -', self.calls())
        self.secrets('real')
        before = len(self.calls())
        self.assertEqual(mail.save(self.payload()), {'saved': True}, 'a blank token keeps the real one')
        self.assertEqual(self.stored(), {'kind': 'real', 'value': 'old-real'})
        self.assertFalse([call for call in self.calls()[before:] if call.startswith('secret create')])

    def test_the_relay_url_can_be_cleared_while_only_a_placeholder_is_stored(self):
        self.secrets('placeholder')
        mail.ENV.write_text(self.env_text.replace('WTB_SIGNIN_RELAY_URL=', f'WTB_SIGNIN_RELAY_URL={self.URL}'))
        mail.ENV.chmod(0o600)
        self.assertEqual(mail.save(self.payload(url='')), {'saved': True})
        self.assertIn('WTB_SIGNIN_RELAY_URL=\n', mail.ENV.read_text())

    def test_a_podman_failure_is_not_taken_for_an_unset_token(self):
        self.secrets('real')
        original = mail.ENV.read_text()
        for failing in ('exists', 'inspect'):
            with self.subTest(failing=failing), patch.dict(os.environ, {'FAKE_FAIL': failing}):
                with self.assertRaisesRegex(mail.Invalid, '無法檢查登入信權杖'):
                    mail.read()
                with self.assertRaisesRegex(mail.Invalid, '無法檢查登入信權杖'):
                    mail.save(self.payload(TOKEN))
        self.assertEqual(mail.ENV.read_text(), original)
        self.assertEqual(self.stored(), {'kind': 'real', 'value': 'old-real'}, 'the real token was not replaced')
        with patch.dict(os.environ, {'FAKE_FAIL': 'create'}), self.assertRaisesRegex(mail.Invalid, '無法儲存登入信權杖'):
            mail.save(self.payload(TOKEN))
        self.assertEqual(mail.ENV.read_text(), original, 'a failed secret leaves the settings file alone')


@unittest.skipUnless(os.environ.get('WTB_TEST_REAL_PODMAN') == '1', 'requires isolated Podman storage')
class RealPodmanMailSettingsTest(unittest.TestCase):
    def test_save_with_real_secrets_in_isolated_storage(self):
        with tempfile.TemporaryDirectory(prefix='wtb-mail-isolated-') as temporary:
            home = Path(temporary)
            module = home / 'module'
            module.mkdir()
            for name in ('mail-settings.py', 'mail-settings.sh'):
                shutil.copy(REPO / 'cockpit' / name, module / name)
            (module / 'mail-settings.sh').chmod(0o755)
            shutil.copy(REPO / 'scripts/lib/quadlet-lib.sh', module / 'quadlet-lib.sh')
            config = home / '.config/woowtechbot/woowtechbot.env'
            config.parent.mkdir(parents=True)
            config.write_text('WTB_PUBLIC_URL=https://bot.example\nWTB_FIRST_ADMIN_EMAIL=\nWTB_SIGNIN_RELAY_URL=\n')
            config.chmod(0o600)
            environment = {'PATH': '/usr/bin:/bin', 'HOME': str(home), 'XDG_CONFIG_HOME': str(home / '.config'),
                           'XDG_DATA_HOME': str(home / '.local/share'), 'XDG_RUNTIME_DIR': os.environ['XDG_RUNTIME_DIR'],
                           'DBUS_SESSION_BUS_ADDRESS': os.environ['DBUS_SESSION_BUS_ADDRESS']}
            def call(action, data=None):
                return subprocess.run(['/bin/bash', str(module / 'mail-settings.sh'), action],
                                      input=json.dumps(data).encode() if data is not None else None,
                                      env=environment, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=45)
            payload = {'firstAdminEmail': 'admin@example.test',
                       'relayUrl': 'https://mail.example/api/woowtechbot/signin-mail', 'token': TOKEN}
            answer = call('save', payload)
            self.assertEqual(answer.returncode, 0, (answer.stdout + answer.stderr).decode())
            self.assertEqual(json.loads(answer.stdout), {'saved': True})
            self.assertNotIn(TOKEN.encode(), answer.stdout + answer.stderr)
            self.assertNotIn(TOKEN, config.read_text())
            result = json.loads(call('read').stdout)
            self.assertEqual(result, {'firstAdminEmail': 'admin@example.test', 'relayUrl': payload['relayUrl'], 'tokenConfigured': True})
            pending = home / '.local/state/woow-quadlet/woowtechbot/pending-restart'
            self.assertIn('woowtechbot.service', pending.read_text())
            payload['token'] = ''
            self.assertEqual(call('save', payload).returncode, 0)
            self.assertTrue(json.loads(call('read').stdout)['tokenConfigured'])
            payload['token'] = TOKEN[:-1] + 'b'
            self.assertEqual(call('save', payload).returncode, 0, 'existing Podman secret can be replaced')
            loader = importlib.machinery.SourceFileLoader('host_helper', str(REPO / 'cockpit/woowtech-cockpit-woowtechbot'))
            helper = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
            loader.exec_module(helper)
            helper.MAIL_SETTINGS = str(module / 'mail-settings.sh')
            user = pwd.getpwuid(os.getuid())
            owner = SimpleNamespace(pw_name=user.pw_name, pw_uid=user.pw_uid, pw_gid=user.pw_gid, pw_dir=str(home))
            self.assertTrue(helper.mail(owner, 'read')['tokenConfigured'])
            payload['token'] = ''
            self.assertTrue(helper.mail(owner, 'save', json.dumps(payload).encode())['saved'])
            original = config.read_text()
            payload['relayUrl'] = 'http://invalid.example/'
            self.assertNotEqual(call('save', payload).returncode, 0)
            self.assertEqual(config.read_text(), original)
            # Clearing the token on the settings page leaves a labelled secret: not a token, until a real one replaces it.
            cleared = subprocess.run(['podman', 'secret', 'create', '--replace', '--label', 'io.woowtech.placeholder=true',
                                      mail.TOKEN, '-'], input=b'random data', env=environment, capture_output=True, timeout=45)
            self.assertEqual(cleared.returncode, 0, cleared.stderr.decode())
            self.assertFalse(json.loads(call('read').stdout)['tokenConfigured'])
            pending.unlink()
            payload['relayUrl'] = 'https://mail.example/api/woowtechbot/signin-mail'
            refused = call('save', payload)
            self.assertEqual(refused.returncode, 1)
            self.assertIn('必須一起設定', json.loads(refused.stdout)['error'])
            self.assertFalse(pending.exists(), 'refused before anything is marked for a restart')
            self.assertEqual(config.read_text(), original)
            payload['token'] = TOKEN
            self.assertEqual(call('save', payload).returncode, 0)
            self.assertTrue(json.loads(call('read').stdout)['tokenConfigured'], 'the replacement has no placeholder label')


if __name__ == '__main__':
    unittest.main()
