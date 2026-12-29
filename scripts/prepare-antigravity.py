#!/usr/bin/env python3
"""Prepare Google's pinned ACP runtime in an isolated build context."""
import hashlib
import json
import runpy
import os
from pathlib import Path
import shutil
import stat
import sys
import urllib.request
import urllib.parse
import zipfile

URL = 'https://dl.google.com/agy-extensions/releases/linux/agy-acp-server-1.4.3-linux-x86_64.zip'
SHA256 = '0634ce5306ba92c932945455e7a83fda78e2d99c33fa8aa6ee0566206a382714'
ARCHIVE_BYTES = 336846435
MEMBERS = {'agy_acp_server.par': 927707135, 'localharness_external': 133926136}
CORE_SHA256 = '26d79bb40f8d3a60c7a2f887e153dc70e83756df8fcc55f5272be41b6158d84e'
if CORE_SHA256:
    root = Path(__file__).resolve().parents[1]
    raw = (root / 'config/core.lock.json').read_bytes()
    # Only scripts/prepare-ha-upgrade.py and scripts/test-local-core.py set WTB_PIN_UPDATE: they read these
    # pins after config/core.lock.json already names the next HA release's core, then replace CORE_SHA256.
    if hashlib.sha256(raw).hexdigest() != CORE_SHA256 and not globals().get('WTB_PIN_UPDATE'):
        raise ValueError('unexpected core lock')
    core = json.loads(raw)
    metadata = (root / 'scripts/native/release.json').read_bytes()
    if hashlib.sha256(metadata).hexdigest() != core['runtime']['antigravity/release.json']:
        raise ValueError('native metadata differs from the core')
    native_lock = json.loads(metadata)
    native_api = runpy.run_path(str(root / 'scripts/native/install.py'))
    native_api['check'](native_lock)
    MEMBERS = {n: row['bytes'] for n, row in core['native_amd64'].items()}
    ARCHIVE_BYTES = native_lock['pin']['archiveBytes']
MARGIN = 1024 * 1024 * 1024


class GoogleRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        url = urllib.parse.urlparse(newurl)
        if url.scheme != 'https' or url.hostname != 'dl.google.com' or url.username or url.password:
            raise ValueError('download redirected outside dl.google.com')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def copy_verified(source, output, expected_size, expected_hash):
    digest = hashlib.sha256()
    total = 0
    with output.open('xb') as stream:
        while chunk := source.read(1024 * 1024):
            total += len(chunk)
            if total > expected_size:
                raise ValueError('download exceeds pinned size')
            digest.update(chunk)
            stream.write(chunk)
    if total != expected_size or digest.hexdigest() != expected_hash:
        raise ValueError('archive does not match pinned size and SHA-256')


def download(url, output, expected_size, expected_hash):
    req = urllib.request.Request(url, headers={'Accept-Encoding': 'identity'})
    with urllib.request.build_opener(GoogleRedirect).open(req, timeout=60) as response:
        if urllib.parse.urlparse(response.geturl()).hostname != 'dl.google.com':
            raise ValueError('unexpected download origin')
        copy_verified(response, output, expected_size, expected_hash)


def check_space(context, graph, *, stat_fn=os.stat, statvfs_fn=os.statvfs):
    runtime_bytes = sum(MEMBERS.values())
    staging = ARCHIVE_BYTES + runtime_bytes
    image = runtime_bytes
    if stat_fn(context).st_dev == stat_fn(graph).st_dev:
        checks = [(context, staging + image + MARGIN)]
    else:
        checks = [(context, staging + MARGIN), (graph, image + MARGIN)]
    for path, required in checks:
        fs = statvfs_fn(path)
        if fs.f_bavail * fs.f_frsize < required:
            raise ValueError(f'insufficient free disk space at {path}; need at least {required} bytes')


def extract(archive, destination, members):
    with zipfile.ZipFile(archive) as source:
        entries = source.infolist()
        if len(entries) != len(members) or {entry.filename for entry in entries} != set(members):
            raise ValueError('archive members do not match the pinned release')
        for entry in entries:
            mode = entry.external_attr >> 16
            if entry.is_dir() or (stat.S_IFMT(mode) not in (0, stat.S_IFREG)) or entry.file_size != members[entry.filename]:
                raise ValueError('unsafe or incorrectly sized archive member')
            with source.open(entry) as src, (destination / entry.filename).open('xb') as dst:
                shutil.copyfileobj(src, dst, 1024 * 1024)
            os.chmod(destination / entry.filename, 0o755)


def main():
    if len(sys.argv) not in (3, 5) or (len(sys.argv) == 5 and sys.argv[3] != '--archive'):
        raise SystemExit('usage: prepare-antigravity.py EMPTY_BUILD_CONTEXT PODMAN_GRAPH_ROOT [--archive ARCHIVE]')
    context = Path(sys.argv[1])
    if context.is_symlink() or not context.is_dir() or any(context.iterdir()):
        raise SystemExit('build context must be an existing empty directory')
    check_space(context, Path(sys.argv[2]))
    archive = context / 'download.zip'
    runtime = context / 'runtime'
    if CORE_SHA256:
        if len(sys.argv) == 5:
            pin = native_lock['pin']
            runtime.mkdir(mode=0o755)
            native_api['unpack'](Path(sys.argv[4]), runtime, pin)
            metadata_path = runtime / 'release.json'
            metadata_path.write_text(json.dumps(pin, indent=2) + chr(10))
            metadata_path.chmod(0o444)
        else:
            native_api['install'](native_lock, runtime)
        for name, row in core['native_amd64'].items():
            with (runtime / name).open('rb') as stream:
                if hashlib.file_digest(stream, 'sha256').hexdigest() != row['sha256']:
                    raise ValueError('native runtime content mismatch')
        print('Verified native runtime', native_lock['pin']['version'])
        return
    runtime.mkdir(mode=0o700)
    try:
        if len(sys.argv) == 5:
            with Path(sys.argv[4]).open('rb') as existing:
                copy_verified(existing, archive, ARCHIVE_BYTES, SHA256)
        else:
            download(URL, archive, ARCHIVE_BYTES, SHA256)
        extract(archive, runtime, MEMBERS)
    finally:
        archive.unlink(missing_ok=True)
    print('Antigravity official runtime 1.4.3 verified for linux-x64')


if __name__ == '__main__':
    main()
