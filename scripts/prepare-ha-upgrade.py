"""Write a proposed pin update to stdout. The reviewed SHA must come from the HA build."""
import argparse
from difflib import unified_diff
import hashlib
import json
from pathlib import Path
import re
import runpy
import sys

ROOT = Path(__file__).resolve().parents[1]
DIGEST = re.compile(r'sha256:[0-9a-f]{64}')

def propose(raw, expected, release, root=ROOT):
    image = 'sha256:' + hashlib.sha256(raw).hexdigest()
    if image != expected:
        raise ValueError('HA image config digest does not match the reviewed build')
    doc = json.loads(raw)
    config = doc['config']
    labels = config['Labels']
    if (doc['os'], doc['architecture'], config.get('Cmd')) != ('linux', 'amd64', ['node', '/opt/omb-addon/supervisor.cjs']):
        raise ValueError('unsupported HA base platform or startup command')
    for key, value in {'io.hass.name':'woowtechbot','io.hass.type':'addon','io.hass.arch':'amd64',
                       'io.hass.version':release,'org.opencontainers.image.version':release}.items():
        if labels.get(key) != value:
            raise ValueError('unexpected HA label ' + key)
    layers = doc['rootfs']['diff_ids']
    if (doc['rootfs']['type'] != 'layers' or not isinstance(layers, list) or not layers or
            not all(isinstance(v, str) and DIGEST.fullmatch(v) for v in layers)):
        raise ValueError('invalid rootfs chain')
    version = (root / 'VERSION').read_text().strip()
    old = version.rsplit('-', 1)[0]
    def order(v):
        m = re.fullmatch(r'(\d+)\.(\d+)\.(\d+)-rc\.(\d+)', v)
        if not m:
            raise ValueError('expected a versioned HA release candidate')
        return tuple(map(int, m.groups()))
    if order(release) <= order(old):
        raise ValueError('not an upgrade')
    verify = runpy.run_path(str(root / 'scripts/verify-adopted-image.py'))
    before = verify['BASE_IMAGE']
    chain = verify['chain_id'](layers)
    if image == before or chain == verify['BASE_CHAIN_ID']:
        raise ValueError('unchanged base')
    def change(path, replacements):
        text = (root / path).read_text()
        for a,b in replacements:
            if text.count(a) != 1:
                raise ValueError('unexpected base pin in ' + path)
            text = text.replace(a,b)
        return text
    fixture = 'tests/fixtures/base-ha-layers.txt'
    docs = {
        'VERSION':release+'-1\n',
        'image/Containerfile':change('image/Containerfile', [(before,image)]),
        'scripts/common.sh':change('scripts/common.sh', [
            ('WTB_BASE_TAG=verified-ha-import:'+old, 'WTB_BASE_TAG=verified-ha-import:'+release),
            ('WTB_BASE_IMAGE='+before, 'WTB_BASE_IMAGE='+image)]),
        'scripts/verify-adopted-image.py':change('scripts/verify-adopted-image.py', [
            (before,image), (verify['BASE_CHAIN_ID'],chain),
            ('BASE_LAYER_COUNT = '+str(verify['BASE_LAYER_COUNT']), 'BASE_LAYER_COUNT = '+str(len(layers)))]),
        'tests/test_adopt_image.py':change('tests/test_adopt_image.py', [
            ('verified-ha-import:'+old, 'verified-ha-import:'+release)]),
        fixture:'# Pinned HA '+release+' rootfs diff ids for '+image+'\n'+'\n'.join(layers)+'\n'
    }
    return ''.join(''.join(unified_diff((root / path).read_text().splitlines(True), text.splitlines(True),
                                     fromfile='a/'+path,tofile='b/'+path)) for path,text in docs.items())

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('config', type=Path, help='raw OCI configuration blob, not a manifest or inspect output')
    parser.add_argument('--expected-config',required=True)
    parser.add_argument('--release',required=True)
    args = parser.parse_args()
    try:
        sys.stdout.write(propose(args.config.read_bytes(), args.expected_config, args.release))
    except (KeyError, AttributeError, TypeError, ValueError, OSError) as exc:
        sys.exit('cannot prepare pins: ' + str(exc))
