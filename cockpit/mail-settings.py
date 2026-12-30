#!/usr/bin/python3 -I
"""Owner-only first administrator email setting of the Cockpit page (Tools > woowtechbot).

The file keeps its name (and its install path /usr/local/libexec/woowtechbot-mail/) from the time it also held the
company sign-in mail relay URL and token. Those settings were removed in 0.1.14-1: this helper no longer reads, writes
or checks them, and it touches no podman secret. A WTB_SIGNIN_RELAY_URL line an older version left in the env file is
kept as it is (the container ignores it)."""
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile

ENV = Path.home() / '.config/woowtechbot/woowtechbot.env'
KEYS = {'firstAdminEmail': 'WTB_FIRST_ADMIN_EMAIL'}


class Invalid(Exception):
    pass


def load():
    fd = os.open(ENV, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    with os.fdopen(fd, 'r', encoding='utf-8') as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077 or st.st_size > 262144:
            raise Invalid('設定檔必須由服務帳號擁有，且只有該帳號可讀寫。')
        lines = f.read().splitlines()
    values = {key: '' for key in KEYS.values()}
    for line in lines:
        key, sep, value = line.partition('=')
        if sep and key in values:
            values[key] = value
    return lines, values


def read():
    _, values = load()
    return {key: values[value] for key, value in KEYS.items()}


def validate(data):
    if not isinstance(data, dict) or set(data) != set(KEYS):
        raise Invalid('設定格式不正確。')
    if any(not isinstance(v, str) or any(ord(c) < 32 or ord(c) == 127 for c in v) for v in data.values()):
        raise Invalid('設定必須是單行文字。')
    email = data['firstAdminEmail'].strip()
    if email and (not email.isascii() or len(email) > 254 or not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email)):
        raise Invalid('請輸入有效的首位管理員信箱。')
    return email


def save(data):
    lines, _ = load()
    email = validate(data)
    values = {KEYS['firstAdminEmail']: email}
    found = set()
    updated = []
    for line in lines:
        key, sep, _ = line.partition('=')
        if sep and key in values:
            if key not in found:
                updated.append(f'{key}={values[key]}')
                found.add(key)
        else:
            updated.append(line)
    updated.extend(f'{key}={value}' for key, value in values.items() if key not in found)
    try:
        fd, name = tempfile.mkstemp(prefix='.woowtechbot.env.', dir=ENV.parent)
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                f.write('\n'.join(updated) + '\n')
                f.flush()
                os.fsync(f.fileno())
            os.replace(name, ENV)
        finally:
            if os.path.exists(name):
                os.unlink(name)
    except OSError:
        raise Invalid('設定檔寫入失敗，服務尚未套用，請重新檢查並重試。') from None
    return {'saved': True}


if __name__ == '__main__':
    try:
        if sys.argv[1:] == ['read']:
            result = read()
        elif sys.argv[1:] in (['save'], ['validate']):
            raw = sys.stdin.buffer.read(16385)
            if len(raw) > 16384:
                raise Invalid('設定資料過大。')
            data = json.loads(raw)
            if sys.argv[1] == 'validate':
                load()
                validate(data)
                result = {'valid': True}
            else:
                result = save(data)
        else:
            raise Invalid('不支援這個操作。')
        print(json.dumps(result, ensure_ascii=False))
    except (Invalid, OSError, ValueError) as error:
        message = str(error) if isinstance(error, Invalid) else '無法讀取或儲存設定，請檢查服務帳號。'
        print(json.dumps({'error': message}, ensure_ascii=False))
        sys.exit(1)
