"""Sign-in mail settings preserve existing configuration and keep credentials private."""
import importlib.util
import importlib.machinery
import json
import os
from pathlib import Path
import shutil
import subprocess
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

    @patch.object(mail, 'token_exists', return_value=True)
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

    @patch.object(mail, 'token_exists', return_value=False)
    def test_new_secret_uses_stdin_and_never_enters_configuration(self, _):
        self.payload['token'] = TOKEN
        with patch.object(mail.subprocess, 'run') as run:
            run.return_value.returncode = 0
            mail.save(self.payload)
            args, kwargs = run.call_args
            self.assertNotIn(TOKEN, str(args))
            self.assertEqual(kwargs['input'], TOKEN.encode())
        self.assertNotIn(TOKEN, mail.ENV.read_text())

    @patch.object(mail, 'token_exists', return_value=False)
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

    @patch.object(mail, 'token_exists', return_value=True)
    def test_insecure_or_symlink_config_refused(self, _):
        mail.ENV.chmod(0o644)
        with self.assertRaises(mail.Invalid):
            mail.read()
        target = mail.ENV.with_name('target')
        mail.ENV.rename(target)
        mail.ENV.symlink_to(target)
        with self.assertRaises(OSError):
            mail.read()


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


if __name__ == '__main__':
    unittest.main()
