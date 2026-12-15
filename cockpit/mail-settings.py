#!/usr/bin/python3 -I
"""Owner-only sign-in mail settings; receives secrets on stdin and never returns them."""
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit

ENV = Path.home() / '.config/woowtechbot/woowtechbot.env'
PODMAN = '/usr/bin/podman'
TOKEN = 'woowtechbot-signin-relay-token'
# What the Cockpit settings page leaves when it clears a credential: it never deletes a podman secret, it replaces
# the value with random data and labels it. scripts/render-args.sh (wtb_secret_present) counts that as not set.
PLACEHOLDER_FORMAT = '{{index .Spec.Labels "io.woowtech.placeholder"}}'
KEYS = {'firstAdminEmail': 'WTB_FIRST_ADMIN_EMAIL', 'relayUrl': 'WTB_SIGNIN_RELAY_URL'}
TOKEN_RE = re.compile(r'(?:wtb1|wtbha1)\.[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.[A-Za-z0-9_-]{43}\Z')


class Invalid(Exception):
    pass


def token_state():
    """'absent' (no such secret), 'placeholder' (left by clearing the token on the settings page) or 'set'.

    The same rule as wtb_secret_present in scripts/render-args.sh: only the label is read, never the value. A
    podman failure is an error, never "not set": saving as if the token were gone would replace a real one."""
    result = subprocess.run([PODMAN, 'secret', 'exists', TOKEN], stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)
    if result.returncode == 1:
        return 'absent'
    if result.returncode != 0:
        raise Invalid('無法檢查登入信權杖，請稍後再試。')
    label = subprocess.run([PODMAN, 'secret', 'inspect', '--format', PLACEHOLDER_FORMAT, TOKEN],
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=15)
    if label.returncode != 0:
        raise Invalid('無法檢查登入信權杖，請稍後再試。')
    return 'placeholder' if label.stdout.decode('utf-8', 'replace').strip() == 'true' else 'set'


def token_set():
    """True when a token someone set is stored; a placeholder is not one."""
    return token_state() == 'set'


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
    return {**{key: values[value] for key, value in KEYS.items()}, 'tokenConfigured': token_set()}


def validate(data, existing):
    if not isinstance(data, dict) or set(data) != {'firstAdminEmail', 'relayUrl', 'token'}:
        raise Invalid('設定格式不正確。')
    if any(not isinstance(v, str) or any(ord(c) < 32 or ord(c) == 127 for c in v) for v in data.values()):
        raise Invalid('設定必須是單行文字。')
    email, url, token = (data[key].strip() for key in ('firstAdminEmail', 'relayUrl', 'token'))
    if email and (not email.isascii() or len(email) > 254 or not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email)):
        raise Invalid('請輸入有效的首位管理員信箱。')
    if url:
        try:
            parsed = urlsplit(url)
            port = parsed.port
        except ValueError:
            raise Invalid('登入信代寄網址格式不正確。') from None
        if (len(url) > 2048 or parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password
                or parsed.path != '/api/woowtechbot/signin-mail' or parsed.query or parsed.fragment
                or any(c.isspace() for c in url) or (port is not None and not 1 <= port <= 65535)):
            raise Invalid('請輸入 HTTPS 登入信代寄網址，路徑須為 /api/woowtechbot/signin-mail。')
    if token and not TOKEN_RE.fullmatch(token):
        raise Invalid('登入信專用權杖格式不正確。')
    if bool(url) != bool(token or existing):
        raise Invalid('登入信代寄網址與專用權杖必須一起設定。空白權杖會保留原有權杖。')
    return email, url, token


def save(data):
    lines, _ = load()
    state = token_state()
    existing = state == 'set'
    email, url, token = validate(data, existing)
    values = dict(zip(KEYS.values(), (email, url)))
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
    # Keep credentials out of the environment file and process arguments.
    if token:
        # A placeholder is a secret too: replacing it also drops its label, so the new token counts as set.
        command = [PODMAN, 'secret', 'create'] + (['--replace'] if state != 'absent' else []) + [TOKEN, '-']
        result = subprocess.run(command,
                                input=token.encode(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)
        if result.returncode:
            raise Invalid('無法儲存登入信權杖，原設定未套用；請檢查 Podman 後重試。')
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
        raise Invalid('設定檔寫入失敗；權杖可能已更新，服務尚未套用，請重新檢查並重試。') from None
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
                validate(data, token_set())
                result = {'valid': True}
            else:
                result = save(data)
        else:
            raise Invalid('不支援這個操作。')
        print(json.dumps(result, ensure_ascii=False))
    except (Invalid, OSError, ValueError, subprocess.SubprocessError) as error:
        message = str(error) if isinstance(error, Invalid) else '無法讀取或儲存設定，請檢查服務帳號與 Podman。'
        print(json.dumps({'error': message}, ensure_ascii=False))
        sys.exit(1)
