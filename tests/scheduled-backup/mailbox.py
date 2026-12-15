#!/usr/bin/env python3
"""The mail server of tests/scheduled-backup.sh: keeps what it gets in DIR/mail, says where it listens in DIR/port."""
import pathlib
import ssl
import sys
import threading

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from test_backup_notify import SMTPHandler, SMTPServer  # noqa: E402


class Mailbox(list):
    def append(self, message):
        super().append(message)
        (root / 'mail' / f'{len(self)}.eml').write_bytes(message)


root = pathlib.Path(sys.argv[1])
server = SMTPServer(('127.0.0.1', 0), SMTPHandler)
server.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
server.context.load_cert_chain(root / 'cert.pem', root / 'key.pem')
server.messages, server.auth, server.reject_auth, server.message_received = Mailbox(), [], False, threading.Event()
(root / 'port').write_text(str(server.server_address[1]))
server.serve_forever()
