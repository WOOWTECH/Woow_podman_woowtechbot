#!/usr/bin/env python3
"""Send a backup failure or explicit test notice using an authenticated TLS SMTP server."""
import argparse
import configparser
from datetime import datetime
from email.message import EmailMessage
from email.utils import format_datetime, make_msgid
import os
from pathlib import Path
import re
import smtplib
import ssl
import stat
import sys

ADDRESS = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?\Z")
HOST = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?\Z")


def load_settings(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError('configuration must be a private, owner-controlled regular file')
    config = configparser.ConfigParser(interpolation=None, strict=True)
    with path.open(encoding='utf-8') as stream:
        config.read_file(stream)
    if set(config.sections()) != {'smtp'}:
        raise ValueError('configuration must contain one smtp section')
    data = config['smtp']
    if set(data) != {'host', 'port', 'security', 'username', 'from', 'to'}:
        raise ValueError('configuration has missing or unknown settings')
    host, username, sender, recipient = (data[k].strip() for k in ('host', 'username', 'from', 'to'))
    security = data['security'].strip()
    port = int(data['port'])
    if not HOST.fullmatch(host) or len(host) > 253 or not 1 <= port <= 65535:
        raise ValueError('invalid SMTP host or port')
    if security not in ('starttls', 'tls'):
        raise ValueError('SMTP must use starttls or tls')
    if not username or len(username) > 320 or any(ord(c) < 33 or ord(c) > 126 for c in username):
        raise ValueError('invalid SMTP username')
    if any(len(value) > 254 or not ADDRESS.fullmatch(value) for value in (sender, recipient)):
        raise ValueError('invalid sender or recipient')
    return host, port, security, username, sender, recipient


def send_notice(config, is_test):
    host, port, security, username, sender, recipient = load_settings(config)
    credential_dir = os.environ.get('CREDENTIALS_DIRECTORY')
    if not credential_dir:
        raise ValueError('systemd SMTP credential is unavailable')
    password = (Path(credential_dir) / 'backup-smtp-password').read_text(encoding='utf-8').rstrip('\r\n')
    if not password or len(password) > 4096 or any(c in password for c in '\r\n\0'):
        raise ValueError('SMTP credential is empty or invalid')
    message = EmailMessage()
    message['From'] = sender
    message['To'] = recipient
    message['Date'] = format_datetime(datetime.now().astimezone())
    message['Message-ID'] = make_msgid(domain=sender.rsplit('@', 1)[1])
    if is_test:
        message['Subject'] = 'woowtechbot 備份通知測試'
        message.set_content('這是 woowtechbot 備份通知的測試信，不是備份失敗。\n')
    else:
        message['Subject'] = 'woowtechbot 備份失敗通知'
        message.set_content('woowtechbot 的排程備份工作失敗，請檢查主機狀態。\n\n'
                            '主機紀錄：journalctl --user -u woowtechbot-backup.service --since today\n'
                            '請確認服務、備份檔案與通知設定。\n')
    context = ssl.create_default_context()
    if security == 'tls':
        server = smtplib.SMTP_SSL(host, port, timeout=15, context=context)
    else:
        server = smtplib.SMTP(host, port, timeout=15)
    with server:
        if security == 'starttls':
            server.ehlo_or_helo_if_needed()
            server.starttls(context=context)
        server.login(username, password)
        server.send_message(message, from_addr=sender, to_addrs=[recipient])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    kind = parser.add_mutually_exclusive_group(required=True)
    kind.add_argument('--failure', action='store_true')
    kind.add_argument('--test', action='store_true')
    parser.add_argument('--config', type=Path, default=Path.home() / '.config/woowtechbot/backup-notify.ini')
    args = parser.parse_args()
    try:
        send_notice(args.config, args.test)
    except (OSError, ValueError, configparser.Error, smtplib.SMTPException, UnicodeError) as error:
        print(f'backup notification failed: {type(error).__name__}', file=sys.stderr)
        return 1
    print('backup notification accepted by SMTP server', file=sys.stderr)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
