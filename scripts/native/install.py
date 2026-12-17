#!/usr/bin/env python3
"""Install only a reviewed Google native CLI archive. Preparation runs the offline checks only."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tarfile
import tempfile
import urllib.request

LIMIT = 512 * 1024**2
ORIGIN = 'https://storage.googleapis.com/antigravity-public/antigravity-cli/'


def check(lock):
    if lock['target'] != 'linux_amd64' or lock['minimumVersion'] != '1.5.1':
        raise ValueError('Unreviewed native CLI target or version floor')
    pin = lock['pin']
    if pin is None:
        return
    version = pin['version']
    if not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', version) or tuple(map(int, version.split('.'))) < (1, 5, 1):
        raise ValueError('Unsupported Antigravity version')
    pattern = re.escape(ORIGIN + version) + r'-[0-9]+/linux-x64/cli_linux_x64\.tar\.gz'
    if not re.fullmatch(pattern, pin['url']) or not re.fullmatch('[0-9a-f]{128}', pin['sha512']):
        raise ValueError('Expected a pinned native Linux x64 release from Google')
    for key in ('archiveBytes', 'executableBytes'):
        if type(pin[key]) is not int or not 0 < pin[key] <= LIMIT:
            raise ValueError(f'Invalid {key}')


def unpack(path, destination, pin):
    with path.open('rb') as stream:
        if path.stat().st_size != pin['archiveBytes'] or hashlib.file_digest(stream, 'sha512').hexdigest() != pin['sha512']:
            raise ValueError('Native CLI size or SHA-512 mismatch')
    with tarfile.open(path, 'r:gz') as archive:
        entry = archive.next()
        if (not entry or entry.name != 'antigravity' or entry.type not in (tarfile.REGTYPE, tarfile.AREGTYPE)
                or entry.size != pin['executableBytes'] or archive.next() is not None):
            raise ValueError('Expected one regular native executable')
        target = destination / 'antigravity'
        with archive.extractfile(entry) as src, target.open('xb') as dst:
            header = src.read(20)
            if header[:6] != b'\x7fELF\x02\x01' or header[18:20] != b'\x3e\x00':
                raise ValueError('Expected a Linux amd64 ELF')
            dst.write(header)
            shutil.copyfileobj(src, dst)
            if dst.tell() != pin['executableBytes']:
                raise ValueError('Incomplete executable')
        target.chmod(0o555)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError('Pinned native release must not redirect')


def install(lock, target):
    check(lock)
    if target.exists() or target.is_symlink():
        raise FileExistsError('Refusing to overwrite an existing runtime')
    pin = lock['pin']
    if pin is None:
        print('Antigravity is app-managed. No native CLI is pinned for preinstallation.')
        return
    if os.uname().machine != 'x86_64':
        raise RuntimeError('Expected linux/amd64')
    target.parent.mkdir(parents=True, exist_ok=True)
    required = pin['archiveBytes'] + pin['executableBytes'] + 256 * 1024**2
    if shutil.disk_usage(target.parent).free < required:
        raise RuntimeError('Insufficient staging capacity')
    with tempfile.TemporaryDirectory(prefix='.antigravity-build-', dir=target.parent) as temporary:
        archive = Path(temporary) / 'cli.tar.gz'
        request = urllib.request.Request(pin['url'], headers={'Accept-Encoding': 'identity'})
        opener = urllib.request.build_opener(NoRedirect())
        with opener.open(request, timeout=120) as response, archive.open('xb') as output:
            if response.url != pin['url'] or response.headers.get('Content-Encoding', 'identity') != 'identity':
                raise ValueError('Unexpected native release response')
            while chunk := response.read(1024 * 1024):
                if output.tell() + len(chunk) > pin['archiveBytes']:
                    raise ValueError('Oversized download')
                output.write(chunk)
        runtime = Path(temporary) / 'runtime'
        runtime.mkdir()
        unpack(archive, runtime, pin)
        (runtime / 'release.json').write_text(json.dumps(pin, indent=2) + '\n')
        (runtime / 'release.json').chmod(0o444)
        runtime.chmod(0o755)
        runtime.rename(target)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--check', action='store_true', help='validate metadata offline')
    parser.add_argument('--require-pin', action='store_true', help='preflight the image preinstallation gate offline')
    args = parser.parse_args()
    lock = json.loads(Path(__file__).with_name('release.json').read_text())
    check(lock)
    if args.require_pin and lock['pin'] is None:
        raise SystemExit('Antigravity preinstall requires a reviewed native Linux amd64 pin (>=1.5.1)')
    if args.check or args.require_pin:
        print('Antigravity native preinstall:', lock['pin']['version'] if lock['pin'] else 'UNPINNED, app-managed trial only')
    else:
        install(lock, Path('/opt/woowtechbot/antigravity'))
