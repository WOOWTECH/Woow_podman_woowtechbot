"""Builders shared by tests/test_verify_adopted_image.py and tests/test_adopt_image.py.

They make what `podman image inspect` and `podman cp CONTAINER:DIR -` print for a prebuilt image,
from the pinned base layers in tests/fixtures/base-ha-layers.txt and from the files of this checkout.
"""
import hashlib
import importlib.util
import io
import tarfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / 'scripts' / 'verify-adopted-image.py'
WRAPPER_SOURCE = REPO / 'image' / 'rootfs' / 'opt' / 'woowtechbot-podman'
VERSION = (REPO / 'VERSION').read_text().strip()
IMAGE_ID = 'ab' + '0' * 61 + '7'
RUNTIME = 'woowtechbot-antigravity'
WRAPPER = 'woowtechbot-podman'


def load_verifier():
    spec = importlib.util.spec_from_file_location('verify_adopted_image', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def base_layers():
    lines = (REPO / 'tests/fixtures/base-ha-layers.txt').read_text().splitlines()
    return [line for line in lines if line.startswith('sha256:')]


def inspect_documents(base_image, version=VERSION, image_id=IMAGE_ID):
    """What `podman image inspect <id>` prints for an image this checkout would have built."""
    layers = base_layers() + ['sha256:' + format(n, '064x') for n in range(1, 5)]
    core_labels = {}
    if load_verifier().CORE_SHA256:
        core_labels['io.woowtech.core.sha256'] = hashlib.sha256((REPO / 'config/core.lock.json').read_bytes()).hexdigest()
    return [{'Id': image_id, 'Os': 'linux', 'Architecture': 'amd64',
             'Config': {'Labels': {**core_labels, 'io.woowtech.app': 'woowtechbot',
                                   'org.opencontainers.image.version': version,
                                   'io.woowtech.base-image': base_image},
                        'Entrypoint': ['/usr/bin/tini', '-s', '--'],
                        'Cmd': ['node', '/opt/woowtechbot-podman/entry.cjs'],
                        'User': 'root',
                        'Env': ['NODE_ENV=production',
                                'PATH=/opt/woowtechbot-antigravity:/opt/omb-bin:/usr/bin',
                                'OMB_EDITION_VERSION=' + version]},
             'RootFS': {'Type': 'layers', 'Layers': layers}}]


def member(name, kind='file', data=b'', mode=None, uid=0, gid=0, linkname=''):
    info = tarfile.TarInfo(name)
    info.uid, info.gid = uid, gid
    if kind == 'dir':
        info.type, info.mode = tarfile.DIRTYPE, 0o755 if mode is None else mode
    elif kind == 'file':
        info.type, info.mode, info.size = tarfile.REGTYPE, 0o755 if mode is None else mode, len(data)
    elif kind == 'symlink':
        info.type, info.mode, info.linkname = tarfile.SYMTYPE, 0o777, linkname
    elif kind == 'hardlink':
        info.type, info.mode, info.linkname = tarfile.LNKTYPE, 0o755, linkname
    elif kind == 'fifo':
        info.type, info.mode = tarfile.FIFOTYPE, 0o644
    else:
        raise ValueError(kind)
    return info, data


def tar_bytes(members):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode='w', format=tarfile.PAX_FORMAT) as archive:
        for info, data in members:
            archive.addfile(info, io.BytesIO(data) if info.isreg() else None)
    return buffer.getvalue()


def runtime_members(first=b'abc', second=b'defg'):
    """The two Google files, as `podman cp CONTAINER:/opt/woowtechbot-antigravity -` lists them."""
    return [member(RUNTIME, 'dir'), member(RUNTIME + '/agy_acp_server.par', data=first),
            member(RUNTIME + '/localharness_external', data=second)]


def checkout_image_members(source=WRAPPER_SOURCE):
    """The Podman files as an image built from this checkout holds them (root owned, mode 0644)."""
    members = [member(WRAPPER, 'dir')]
    for path in sorted(source.rglob('*')):
        name = WRAPPER + '/' + path.relative_to(source).as_posix()
        members.append(member(name, 'dir') if path.is_dir() else member(name, data=path.read_bytes(), mode=0o644))
    return members
