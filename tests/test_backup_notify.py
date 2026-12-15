#!/usr/bin/env python3
"""Send through a local STARTTLS SMTP server without any real accounts or mail."""
import base64
import email
import os
from pathlib import Path
import socketserver
import ssl
import subprocess
import tempfile
import threading
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'backup-notify.py'


class SMTPHandler(socketserver.StreamRequestHandler):
    def handle(self):
        self.wfile.write(b'220 fixture ESMTP\r\n')
        in_data = False
        lines = []
        while line := self.rfile.readline(8192):
            if in_data:
                if line == b'.\r\n':
                    self.server.messages.append(b''.join(lines))
                    self.server.message_received.set()
                    self.wfile.write(b'250 queued\r\n')
                    self.wfile.flush()
                    in_data = False
                else:
                    lines.append(line)
                continue
            verb, _, arg = line.rstrip(b'\r\n').partition(b' ')
            verb = verb.upper()
            if verb == b'EHLO':
                self.wfile.write(b'250-fixture\r\n250-STARTTLS\r\n250 AUTH PLAIN\r\n')
            elif verb == b'STARTTLS':
                self.wfile.write(b'220 ready\r\n')
                self.wfile.flush()
                self.connection = self.server.context.wrap_socket(self.connection, server_side=True)
                self.rfile = self.connection.makefile('rb')
                self.wfile = self.connection.makefile('wb')
            elif verb == b'AUTH':
                self.server.auth.append(base64.b64decode(arg.split(b' ', 1)[1]))
                self.wfile.write(b'535 invalid\r\n' if self.server.reject_auth else b'235 accepted\r\n')
            elif verb in (b'MAIL', b'RCPT'):
                self.wfile.write(b'250 accepted\r\n')
            elif verb == b'DATA':
                self.wfile.write(b'354 continue\r\n')
                in_data = True
            elif verb == b'QUIT':
                self.wfile.write(b'221 bye\r\n')
                break
            else:
                self.wfile.write(b'250 ok\r\n')
            self.wfile.flush()

    def finish(self):
        super().finish()
        self.connection.close()


class SMTPServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass


class BackupNotify(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix='wtb-notify-test-')
        cls.root = Path(cls.tmp.name)
        cert, key = cls.root / 'cert.pem', cls.root / 'key.pem'
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
                        '-subj', '/CN=localhost', '-addext', 'subjectAltName=DNS:localhost',
                        '-keyout', str(key), '-out', str(cert)], check=True, capture_output=True)
        cls.server = SMTPServer(('127.0.0.1', 0), SMTPHandler)
        cls.server.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        cls.server.context.load_cert_chain(cert, key)
        cls.server.messages = []
        cls.server.message_received = threading.Event()
        cls.server.auth = []
        cls.server.reject_auth = False
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.cert = cert

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()
        cls.tmp.cleanup()

    def setUp(self):
        self.server.messages.clear()
        self.server.message_received.clear()
        self.server.auth.clear()
        self.server.reject_auth = False
        self.creds = self.root / 'credentials'
        self.creds.mkdir(exist_ok=True)
        (self.creds / 'backup-smtp-password').write_text('test-only-password')
        self.config = self.root / 'notify.ini'
        self.config.write_text(f'''[smtp]\nhost=localhost\nport={self.server.server_address[1]}\nsecurity=starttls\nusername=sender@example.test\nfrom=sender@example.test\nto=recipient@example.test\n''')
        self.config.chmod(0o600)

    def send(self, *args, trust=True):
        env = {**os.environ, 'CREDENTIALS_DIRECTORY': str(self.creds)}
        if trust:
            env['SSL_CERT_FILE'] = str(self.cert)
        else:
            env.pop('SSL_CERT_FILE', None)
        return subprocess.run(['python3', str(SCRIPT), '--config', str(self.config), *args],
                              env=env, capture_output=True, text=True, timeout=15)

    def test_failure_notification_over_verified_starttls(self):
        result = self.send('--failure')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.server.auth, [b'\0sender@example.test\0test-only-password'])
        self.assertEqual(len(self.server.messages), 1)
        msg = email.message_from_bytes(self.server.messages[0])
        self.assertEqual(msg['To'], 'recipient@example.test')
        body = msg.get_payload(decode=True).decode('utf-8')
        self.assertIn('備份', body)
        self.assertIn('失敗', body)
        self.assertNotIn('test-only-password', result.stderr)

    def test_test_message_does_not_claim_backup_failed(self):
        self.assertEqual(self.send('--test').returncode, 0)
        msg = email.message_from_bytes(self.server.messages[0])
        body = msg.get_payload(decode=True).decode('utf-8')
        self.assertIn('測試', body)
        self.assertIn('不是備份失敗', body)

    def test_implicit_tls_sends_test_message(self):
        server = SMTPServer(('127.0.0.1', 0), SMTPHandler)
        server.context = self.server.context
        server.messages = []
        server.message_received = threading.Event()
        server.auth = []
        server.reject_auth = False
        server.socket = server.context.wrap_socket(server.socket, server_side=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            self.config.write_text(self.config.read_text().replace(
                f'port={self.server.server_address[1]}\nsecurity=starttls',
                f'port={server.server_address[1]}\nsecurity=tls'))
            result = self.send('--test')
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(len(server.messages), 1)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

    def test_auth_failure_does_not_report_success_or_leak_password(self):
        self.server.reject_auth = True
        result = self.send('--failure')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.server.messages, [])
        self.assertNotIn('test-only-password', result.stderr)

    def test_untrusted_tls_certificate_refuses_to_send(self):
        result = self.send('--test', trust=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.server.messages, [])
        self.assertEqual(self.server.auth, [])

    def test_missing_secret_and_insecure_config_fail_closed(self):
        (self.creds / 'backup-smtp-password').unlink()
        self.assertNotEqual(self.send('--failure').returncode, 0)
        (self.creds / 'backup-smtp-password').write_text('test-only-password')
        self.config.chmod(0o644)
        self.assertNotEqual(self.send('--failure').returncode, 0)
        self.assertEqual(self.server.messages, [])

    def test_plain_smtp_is_refused(self):
        self.config.write_text(self.config.read_text().replace('security=starttls', 'security=plain'))
        self.assertNotEqual(self.send('--failure').returncode, 0)
        self.assertEqual(self.server.messages, [])
        self.assertEqual(self.server.auth, [])

    def test_backup_service_only_alerts_on_failure(self):
        unit = (SCRIPT.parent.parent / 'backup-schedule' / 'woowtechbot-backup.service').read_text()
        self.assertIn('OnFailure=woowtechbot-backup-email.service', unit)
        self.assertIn('SuccessExitStatus=75', unit)

    @unittest.skipUnless(os.environ.get('WTB_TEST_USER_SYSTEMD') == '1', 'requires an isolated user systemd')
    def test_user_systemd_passes_credentials_and_sends_test_notice(self):
        unit = f'wtb-notify-fixture-{os.getpid()}'
        result = subprocess.run([
            'systemd-run', '--user', '--unit', unit, '--wait', '--pipe', '--collect',
            '--property', f'LoadCredential=backup-smtp-password:{self.creds / "backup-smtp-password"}',
            '--setenv', f'SSL_CERT_FILE={self.cert}',
            '/usr/bin/python3', str(SCRIPT), '--config', str(self.config), '--test',
        ], capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(self.server.messages), 1)
        self.assertNotIn('test-only-password', result.stderr)

    @unittest.skipUnless(os.environ.get('WTB_TEST_USER_SYSTEMD') == '1', 'requires an isolated user systemd')
    def test_systemd_onfailure_sends_only_for_failure(self):
        runtime = Path(os.environ['XDG_RUNTIME_DIR']) / 'systemd' / 'user'
        runtime.mkdir(parents=True, exist_ok=True)
        prefix = f'wtb-notify-fixture-{os.getpid()}'
        alert, fail, skip = (f'{prefix}-{name}.service' for name in ('alert', 'fail', 'skip'))
        files = [runtime / name for name in (alert, fail, skip)]
        self.assertTrue(all(not file.exists() for file in files))
        files[0].write_text(f'''[Unit]\nDescription=Temporary backup email fixture\n[Service]\nType=oneshot\nLoadCredential=backup-smtp-password:{self.creds / "backup-smtp-password"}\nEnvironment=SSL_CERT_FILE={self.cert}\nExecStart=/usr/bin/python3 {SCRIPT} --config {self.config} --failure\n''')
        files[1].write_text(f'''[Unit]\nDescription=Temporary failed backup fixture\nOnFailure={alert}\n[Service]\nType=oneshot\nExecStart=/usr/bin/false\n''')
        files[2].write_text(f'''[Unit]\nDescription=Temporary skipped backup fixture\nOnFailure={alert}\n[Service]\nType=oneshot\nSuccessExitStatus=75\nExecStart=/bin/sh -c "exit 75"\n''')
        def systemctl(*args):
            return subprocess.run(['systemctl', '--user', *args], capture_output=True, text=True, timeout=20)
        try:
            self.assertEqual(systemctl('daemon-reload').returncode, 0)
            self.assertEqual(systemctl('start', skip).returncode, 0)
            self.assertFalse(self.server.message_received.wait(0.5), 'a skip must not send a failure email')
            self.assertNotEqual(systemctl('start', fail).returncode, 0)
            self.assertTrue(self.server.message_received.wait(10), 'OnFailure did not send')
            self.assertEqual(len(self.server.messages), 1)
            message = email.message_from_bytes(self.server.messages[0])
            self.assertIn('失敗', message.get_payload(decode=True).decode('utf-8'))
        finally:
            systemctl('stop', alert, fail, skip)
            systemctl('reset-failed', alert, fail, skip)
            for file in files:
                file.unlink(missing_ok=True)
            systemctl('daemon-reload')


if __name__ == '__main__':
    unittest.main()
