#!/usr/bin/env python3
"""Check a prebuilt woowtechbot image on this host before scripts/install.sh --adopt-image uses it.

Nothing from the image is run here. install.sh hands this script the image's metadata
(podman image inspect) and the contents of two directories (podman cp CONTAINER:DIR -, a tar
stream), and it compares them with the pins below and with this checkout:

  verify-adopted-image.py config --image-id ID --version VERSION --base-image sha256:ID < inspect.json
  verify-adopted-image.py runtime                                                       < /opt/woowtechbot-antigravity
  verify-adopted-image.py wrapper SOURCE_DIR                                            < /opt/woowtechbot-podman

Exit status: 0 it matches (one line on stdout), 1 it does not (one line on stderr), 2 wrong usage.

What this cannot show: the rest of the image (the application in the base layers is only tied to
the pinned base by its layer hashes). Only the manifest digest of the image that was built and
verified on the build host fixes every byte, so adopt by name@sha256:DIGEST when you have it.

Pins to update together with their sources:
  RUNTIME_FILES  the sha256sum lines of image/Containerfile and MEMBERS of scripts/prepare-antigravity.py
  BASE_*         tests/fixtures/base-ha-layers.txt, made from `podman image inspect <base> --format
                 '{{range .RootFS.Layers}}{{println .}}{{end}}'`; BASE_LAYER_COUNT is its number of
                 sha256 lines and BASE_CHAIN_ID is chain_id() of them
  CMD, PATH      the CMD and ENV lines of image/Containerfile
tests/test_verify_adopted_image.py fails when one of them is out of step.
"""
import argparse
import hashlib
import json
import os
import re
import stat
import sys
import tarfile
from pathlib import Path

# The two Google files in the image: size and SHA-256, as image/Containerfile verifies them.
RUNTIME_DIR = 'woowtechbot-antigravity'
RUNTIME_FILES = {
    'agy_acp_server.par': (927707135, '7e06ec4aab6dcff53911a16c124692bc95c8848b2a1fd3220be6f67dbe7efafb'),
    'localharness_external': (133926136, '55b2d1d8206d3f38353cdba3c5c5d087cd718241b90500bce4f8009f64495285'),
}
CORE_SHA256 = '3d0927bf8b73569cf5dc3a80de22ea975bb04086ea7f130eb92d3071e660f1c9'
if CORE_SHA256:
    raw = (Path(__file__).resolve().parents[1] / 'config/core.lock.json').read_bytes()
    # Only scripts/prepare-ha-upgrade.py and scripts/test-local-core.py set WTB_PIN_UPDATE: they read these
    # pins after config/core.lock.json already names the next HA release's core, then replace CORE_SHA256.
    if hashlib.sha256(raw).hexdigest() != CORE_SHA256 and not globals().get('WTB_PIN_UPDATE'):
        raise ValueError('unexpected core lock')
    core = json.loads(raw)
    RUNTIME_FILES = {n: (row['bytes'], row['sha256']) for n, row in core['native_amd64'].items()}
RUNTIME_PATH = '/opt/woowtechbot-antigravity'
WRAPPER_DIR = 'woowtechbot-podman'

# The base the image must be built on: scripts/common.sh WTB_BASE_IMAGE. An image built on it holds its
# layers first and in the same order, so the chain ID (OCI image spec) of that many leading layers is
# one hash for all of them.
BASE_IMAGE = 'sha256:fa456519bbd197050db923b47806f0693fe20275b9b4993794d013a96a1896e5'
BASE_LAYER_COUNT = 41
BASE_CHAIN_ID = 'sha256:6aaf0bc2ee4ad0413e56cd4ee3a6353f248902eeffca59b408f3d22e63ac2366'

ENTRYPOINT = ['/usr/bin/tini', '-s', '--']
CMD = ['node', '/opt/woowtechbot-podman/entry.cjs']
USER = 'root'

HEX64 = re.compile(r'[0-9a-f]{64}')
DIFF_ID = re.compile(r'sha256:[0-9a-f]{64}')
CHUNK = 1024 * 1024


class VerifyError(ValueError):
    pass


def _safe(text):
    """A name from the image, fit for one line of output."""
    return re.sub(r'[^\x20-\x7e]', '?', str(text))


def chain_id(diff_ids):
    chain = None
    for diff_id in diff_ids:
        chain = diff_id if chain is None else 'sha256:' + hashlib.sha256(f'{chain} {diff_id}'.encode()).hexdigest()
    return chain


def check_config(documents, *, image_id, version, base_image):
    """documents: the JSON of `podman image inspect <id>`."""
    if base_image != BASE_IMAGE:
        raise VerifyError(f'base pin: this checkout builds on {_safe(base_image)}, the layer pin of this script is for '
                          f'{BASE_IMAGE}; update BASE_* in verify-adopted-image.py')
    if not isinstance(image_id, str) or not HEX64.fullmatch(image_id):
        raise VerifyError('the image ID to adopt is not 64 lowercase hex characters')
    if not isinstance(documents, list) or len(documents) != 1 or not isinstance(documents[0], dict):
        raise VerifyError('expected exactly one image in the inspect output')
    doc = documents[0]
    if str(doc.get('Id', '')).removeprefix('sha256:') != image_id:
        raise VerifyError(f'the inspected image ID {_safe(doc.get("Id"))} is not the image being adopted ({image_id})')
    if doc.get('Os') != 'linux' or doc.get('Architecture') != 'amd64':
        raise VerifyError(f'the image is {_safe(doc.get("Os"))}/{_safe(doc.get("Architecture"))}, not linux/amd64')
    config = doc.get('Config')
    if not isinstance(config, dict):
        raise VerifyError('the image has no Config section')
    labels = config.get('Labels')
    if not isinstance(labels, dict):
        labels = {}
    for key, expected in (('io.woowtech.app', 'woowtechbot'), ('org.opencontainers.image.version', version),
                          ('io.woowtech.base-image', base_image)):
        if labels.get(key) != expected:
            raise VerifyError(f'label {key} is {_safe(labels.get(key))!r}, expected {_safe(expected)!r}')
    if CORE_SHA256 and labels.get('io.woowtech.core.sha256') != CORE_SHA256:
        raise VerifyError('unexpected application core')
    for key, expected in (('Entrypoint', ENTRYPOINT), ('Cmd', CMD), ('User', USER)):
        if config.get(key) != expected:
            raise VerifyError(f'{key} is {_safe(config.get(key))}, expected {expected}')
    env = config.get('Env')
    paths = [entry[5:] for entry in env if isinstance(entry, str) and entry.startswith('PATH=')] if isinstance(env, list) else []
    if not paths or paths[-1].split(':')[0] != RUNTIME_PATH:
        raise VerifyError(f'PATH must start with {RUNTIME_PATH}, it is {_safe(paths[-1]) if paths else "not set"}')
    # About shows this package's version (image/Containerfile sets OMB_EDITION_VERSION from WTB_VERSION).
    editions = [entry[20:] for entry in env if isinstance(entry, str) and entry.startswith('OMB_EDITION_VERSION=')] \
        if isinstance(env, list) else []
    if not editions or editions[-1] != version:
        raise VerifyError(f'OMB_EDITION_VERSION is {_safe(editions[-1]) if editions else "not set"}, expected {_safe(version)}')
    rootfs = doc.get('RootFS')
    layers = rootfs.get('Layers') if isinstance(rootfs, dict) and rootfs.get('Type') == 'layers' else None
    if not isinstance(layers, list) or not all(isinstance(layer, str) and DIFF_ID.fullmatch(layer) for layer in layers):
        raise VerifyError('the layer list of the image is missing or malformed')
    if len(layers) < BASE_LAYER_COUNT or chain_id(layers[:BASE_LAYER_COUNT]) != BASE_CHAIN_ID:
        raise VerifyError(f'the image does not start with the {BASE_LAYER_COUNT} pinned base layers of {BASE_IMAGE}')
    if len(layers) == BASE_LAYER_COUNT:
        raise VerifyError('the image adds no layers to the base')


def _relative(name, top):
    parts = name.split('/')
    if name.startswith('/') or '\0' in name or parts[0] != top or any(part in ('', '.', '..') for part in parts):
        raise VerifyError(f'{_safe(name)}: unsafe path')
    return '/'.join(parts[1:])


def _check_permissions(entry, executable):
    name = _safe(entry.name)
    if entry.uid != 0 or entry.gid != 0:
        raise VerifyError(f'{name}: owner {entry.uid}:{entry.gid} is not root:root')
    wanted = 0o555 if entry.isdir() or executable else 0o444
    if entry.mode & 0o7000 or entry.mode & 0o022 or entry.mode & wanted != wanted:
        raise VerifyError(f'{name}: permissions {entry.mode & 0o7777:04o} are not acceptable for the app\'s files')


def _check_member(archive, entry, top, files, dirs, executable, seen):
    rel = _relative(entry.name, top)
    if rel in seen:
        raise VerifyError(f'{_safe(entry.name)}: present twice')
    seen.add(rel)
    if entry.isdir():
        if rel and rel not in dirs:
            raise VerifyError(f'{_safe(rel)}: unexpected directory')
        _check_permissions(entry, False)
        return
    if not entry.isreg() or entry.issparse():
        raise VerifyError(f'{_safe(entry.name)}: not a regular file or directory')
    if rel not in files:
        raise VerifyError(f'{_safe(rel or entry.name)}: unexpected file')
    expected_size, expected_hash = files[rel]
    if entry.size != expected_size:
        raise VerifyError(f'{_safe(rel)}: size {entry.size} differs from the pinned {expected_size}')
    _check_permissions(entry, executable and rel != 'release.json')
    digest = hashlib.sha256()
    source = archive.extractfile(entry)
    remaining = entry.size
    while remaining:
        chunk = source.read(min(CHUNK, remaining))
        if not chunk:
            raise VerifyError(f'{_safe(rel)}: the tar stream ended inside the file')
        digest.update(chunk)
        remaining -= len(chunk)
    if digest.hexdigest() != expected_hash:
        raise VerifyError(f'{_safe(rel)}: SHA-256 {digest.hexdigest()} differs from the pinned {expected_hash}')


def check_tree(stream, top, files, dirs=frozenset(), *, executable=False):
    """stream: `podman cp CONTAINER:/path/to/<top> -`. Every entry must be one of `files` ({path: (size,
    sha256)}) or `dirs`, owned by root, not writable by anyone else; nothing else may be there."""
    seen = set()
    try:
        with tarfile.open(fileobj=stream, mode='r|') as archive:
            for entry in archive:
                _check_member(archive, entry, top, files, dirs, executable, seen)
    except (tarfile.TarError, EOFError, OSError) as error:
        raise VerifyError(f'not a complete tar stream: {_safe(error)}') from None
    for rel in sorted(files):
        if rel not in seen:
            raise VerifyError(f'{_safe(rel)}: missing')


def wrapper_expectation(source):
    """The files and directories of the checkout that the image must hold, as ({path: (size, sha256)}, {dirs})."""
    source = Path(source)
    if not source.is_dir():
        raise VerifyError(f'{_safe(source)} is not a directory')
    files, dirs = {}, set()
    for current, names, filenames in os.walk(source, followlinks=False):
        for name in names + filenames:
            path = Path(current) / name
            rel = path.relative_to(source).as_posix()
            mode = path.lstat().st_mode
            if stat.S_ISLNK(mode):
                raise VerifyError(f'{_safe(rel)} is a symbolic link; the checkout tree must hold regular files only')
            if stat.S_ISDIR(mode):
                dirs.add(rel)
            elif stat.S_ISREG(mode):
                files[rel] = (path.stat().st_size, hashlib.sha256(path.read_bytes()).hexdigest())
            else:
                raise VerifyError(f'{_safe(rel)} is not a regular file')
    if not files:
        raise VerifyError(f'{_safe(source)} holds no files')
    return files, dirs


def main(argv=None, stdin=None):
    parser = argparse.ArgumentParser(prog='verify-adopted-image.py', description=__doc__.split('\n\n')[0])
    commands = parser.add_subparsers(dest='command', required=True)
    config = commands.add_parser('config', help='labels, platform, start command and layers (podman image inspect JSON on stdin)')
    config.add_argument('--image-id', required=True)
    config.add_argument('--version', required=True)
    config.add_argument('--base-image', required=True)
    commands.add_parser('runtime', help='the Google files (tar of /opt/woowtechbot-antigravity on stdin)')
    wrapper = commands.add_parser('wrapper', help="the Podman files (tar of /opt/woowtechbot-podman on stdin)")
    wrapper.add_argument('source', help="the checkout's image/rootfs/opt/woowtechbot-podman")
    args = parser.parse_args(argv)
    stream = sys.stdin.buffer if stdin is None else stdin
    try:
        if args.command == 'config':
            try:
                documents = json.load(stream)
            except (json.JSONDecodeError, UnicodeDecodeError) as error:
                raise VerifyError(f'the inspect output is not valid JSON: {_safe(error)}') from None
            check_config(documents, image_id=args.image_id, version=args.version, base_image=args.base_image)
            print(f'config ok: labels, platform, start command and the {BASE_LAYER_COUNT} base layers match')
        elif args.command == 'runtime':
            check_tree(stream, RUNTIME_DIR, RUNTIME_FILES, executable=True)
            print(f'runtime ok: {len(RUNTIME_FILES)} Google files match the pinned size and SHA-256')
        else:
            files, dirs = wrapper_expectation(args.source)
            check_tree(stream, WRAPPER_DIR, files, dirs)
            print(f'wrapper ok: {len(files)} Podman files equal the checkout')
    except VerifyError as error:
        print(f'verify-adopted-image: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
