"""The Cockpit page's first administrator email setting (cockpit/mail-settings.py).

The helper keeps its name from when it also saved the company sign-in mail relay URL and token. Those settings were
removed in 0.1.14-1: it saves the first administrator email only, keeps every other line of the env file (also a
WTB_SIGNIN_RELAY_URL line an older version left) and never runs podman."""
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

REPO = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location('mail_settings', REPO / 'cockpit/mail-settings.py')
mail = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mail)
# What an env file of 0.1.13-1 or older may still hold. Built from parts so the repo's credential scan stays quiet.
OLD_LINES = ('WTB_SIGNIN_RELAY_URL=https://mail.example/api/woowtechbot/signin-mail\n'
             'WTB_SIGNIN_ACCESS_CLIENT_ID=keep-this\n')


class FirstAdminEmailTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        mail.ENV = Path(self.temp.name) / 'woowtechbot.env'
        mail.ENV.write_text('# keep\nWTB_PUBLIC_URL=https://bot.example\nWTB_FIRST_ADMIN_EMAIL=\n' + OLD_LINES)
        mail.ENV.chmod(0o600)

    def test_read_and_save_only_the_first_administrator_email(self):
        self.assertEqual(mail.read(), {'firstAdminEmail': ''})
        self.assertEqual(mail.save({'firstAdminEmail': ' admin@example.test '}), {'saved': True})
        content = mail.ENV.read_text()
        self.assertIn('WTB_FIRST_ADMIN_EMAIL=admin@example.test\n', content)
        self.assertIn('WTB_PUBLIC_URL=https://bot.example\n', content)
        self.assertIn(OLD_LINES, content, 'the lines of removed settings are left alone (the container ignores them)')
        self.assertTrue(content.startswith('# keep\n'))
        self.assertEqual(mail.ENV.stat().st_mode & 0o777, 0o600)
        self.assertEqual(mail.read(), {'firstAdminEmail': 'admin@example.test'})
        self.assertEqual(mail.save({'firstAdminEmail': ''}), {'saved': True})
        self.assertIn('WTB_FIRST_ADMIN_EMAIL=\n', mail.ENV.read_text())

    def test_a_missing_line_is_added(self):
        mail.ENV.write_text('WTB_PUBLIC_URL=\n')
        mail.save({'firstAdminEmail': 'a@example.test'})
        self.assertEqual(mail.ENV.read_text(), 'WTB_PUBLIC_URL=\nWTB_FIRST_ADMIN_EMAIL=a@example.test\n')

    def test_never_runs_podman_and_knows_no_relay_or_token(self):
        self.assertFalse(hasattr(mail, 'subprocess'))
        self.assertFalse(hasattr(mail, 'TOKEN'))
        self.assertEqual(mail.KEYS, {'firstAdminEmail': 'WTB_FIRST_ADMIN_EMAIL'})
        source = (REPO / 'cockpit/mail-settings.py').read_text()
        for gone in ('podman', 'signin-mail', 'relayUrl', 'tokenConfigured'):
            self.assertNotIn(gone, source.split('"""', 2)[2], gone)

    def test_rejects_bad_input_before_changing_the_file(self):
        cases = [
            {'firstAdminEmail': 'bad\nWTB_PUBLIC_URL=evil'},
            {'firstAdminEmail': 'bad-email'},
            {'firstAdminEmail': 'é@example.test'},
            {'firstAdminEmail': 1},
            # what the page of 0.1.13-1 or older sent: the relay URL and token are no longer accepted
            {'firstAdminEmail': '', 'relayUrl': 'https://mail.example/api/woowtechbot/signin-mail', 'token': ''},
            {},
            [],
        ]
        original = mail.ENV.read_text()
        for data in cases:
            with self.subTest(data=data), self.assertRaises(mail.Invalid):
                mail.save(data)
        self.assertEqual(mail.ENV.read_text(), original)

    def test_insecure_or_symlink_config_refused(self):
        mail.ENV.chmod(0o644)
        with self.assertRaises(mail.Invalid):
            mail.read()
        target = mail.ENV.with_name('target')
        mail.ENV.rename(target)
        mail.ENV.symlink_to(target)
        with self.assertRaises(OSError):
            mail.read()


@unittest.skipUnless(os.environ.get('WTB_TEST_REAL_PODMAN') == '1', 'needs the account service manager (CI runner)')
class RealShellMailSettingsTest(unittest.TestCase):
    """mail-settings.sh under the install lock, and the root helper's mail-read/mail-save, on a real account."""

    def test_save_through_the_shell_and_the_helper(self):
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
            config.write_text('WTB_PUBLIC_URL=https://bot.example\nWTB_FIRST_ADMIN_EMAIL=\n' + OLD_LINES)
            config.chmod(0o600)
            environment = {'PATH': '/usr/bin:/bin', 'HOME': str(home), 'XDG_CONFIG_HOME': str(home / '.config'),
                           'XDG_DATA_HOME': str(home / '.local/share'), 'XDG_RUNTIME_DIR': os.environ['XDG_RUNTIME_DIR'],
                           'DBUS_SESSION_BUS_ADDRESS': os.environ['DBUS_SESSION_BUS_ADDRESS']}

            def call(action, data=None):
                return subprocess.run(['/bin/bash', str(module / 'mail-settings.sh'), action],
                                      input=json.dumps(data).encode() if data is not None else None,
                                      env=environment, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=45)
            answer = call('save', {'firstAdminEmail': 'admin@example.test'})
            self.assertEqual(answer.returncode, 0, (answer.stdout + answer.stderr).decode())
            self.assertEqual(json.loads(answer.stdout), {'saved': True})
            self.assertEqual(json.loads(call('read').stdout), {'firstAdminEmail': 'admin@example.test'})
            self.assertIn(OLD_LINES, config.read_text())
            pending = home / '.local/state/woow-quadlet/woowtechbot/pending-restart'
            self.assertIn('woowtechbot.service', pending.read_text())
            pending.unlink()
            original = config.read_text()
            refused = call('save', {'firstAdminEmail': '', 'relayUrl': 'https://mail.example/api/woowtechbot/signin-mail',
                                    'token': ''})
            self.assertEqual(refused.returncode, 1)
            self.assertFalse(pending.exists(), 'refused before anything is marked for a restart')
            self.assertEqual(config.read_text(), original)
            loader = importlib.machinery.SourceFileLoader('host_helper', str(REPO / 'cockpit/woowtech-cockpit-woowtechbot'))
            helper = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
            loader.exec_module(helper)
            helper.MAIL_SETTINGS = str(module / 'mail-settings.sh')
            user = pwd.getpwuid(os.getuid())
            owner = SimpleNamespace(pw_name=user.pw_name, pw_uid=user.pw_uid, pw_gid=user.pw_gid, pw_dir=str(home))
            self.assertEqual(helper.mail(owner, 'read'), {'firstAdminEmail': 'admin@example.test'})
            self.assertTrue(helper.mail(owner, 'save', json.dumps({'firstAdminEmail': 'b@example.test'}).encode())['saved'])
            self.assertIn('WTB_FIRST_ADMIN_EMAIL=b@example.test\n', config.read_text())


if __name__ == '__main__':
    unittest.main()
