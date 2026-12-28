"""Exercise an unpublished HA trial image in disposable, rootless Podman storage."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import runpy
import shutil
import subprocess as sp
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def inspect(ref):
    image, = json.loads(sp.check_output(['podman', 'image', 'inspect', ref]))
    return image


def check_trial_version(labels, expected):
    version = labels['io.hass.version']
    check(labels.get('org.opencontainers.image.version') == version, 'HA and OCI versions differ')
    if expected is None:
        check(re.fullmatch(r'\d+\.\d+\.\d+-dev\.\d+', version), 'trial requires a development image')
    else:
        check(re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', expected) and version == expected,
              'trial requires the exact unreleased stable version')
    return version + '-trial'


def trial(config_id, work, expected):
    check(re.fullmatch(r'sha256:[0-9a-f]{64}', config_id), 'expected a local config ID')
    base = inspect(config_id)
    check(base['Id'].removeprefix('sha256:') == config_id[7:] and base['Architecture'] == 'amd64'
          and base['Os'] == 'linux', 'unexpected base')
    labels = base['Config']['Labels']
    raw = (ROOT / 'config/core.lock.json').read_bytes()
    lock = json.loads(raw)
    core_id = hashlib.sha256(raw).hexdigest()
    for key, value in {'io.hass.arch': 'amd64', 'io.hass.name': 'woowtechbot',
                       'io.woowtech.core.sha256': core_id,
                       'io.woowtech.core.version': lock['upstream_version'],
                       'io.woowtech.core.revision': lock['upstream_commit']}.items():
        check(labels.get(key) == value, 'unexpected label ' + key)
    version = check_trial_version(labels, expected)
    layers = base['RootFS']['Layers']
    check(layers and all(re.fullmatch('sha256:[a-f0-9]{64}', v) for v in layers), 'invalid layer list')
    for sub in ['config', 'image', 'scripts']:
        shutil.copytree(ROOT / sub, work / sub)
    script = 'scripts/verify-adopted-image.py'
    recipe = 'image/Containerfile'
    verifier = runpy.run_path(str(work / script), init_globals={'WTB_PIN_UPDATE': True})
    docs = {path: (work / path).read_text().replace(verifier['BASE_IMAGE'], config_id)
            for path in (script, recipe)}
    docs[script] = docs[script].replace(verifier['BASE_CHAIN_ID'], verifier['chain_id'](layers)).replace(
        'BASE_LAYER_COUNT = '+str(verifier['BASE_LAYER_COUNT']), 'BASE_LAYER_COUNT = '+str(len(layers)))
    runpy.run_path(str(ROOT / 'scripts/prepare-ha-upgrade.py'))['apply_runtime'](
        docs, work, verifier, core_id, lock['native_amd64'])
    for path, text in docs.items():
        (work / path).write_text(text)
    context = work / 'context'
    context.mkdir()
    graph = sp.check_output(['podman', 'info', '--format', '{{.Store.GraphRoot}}'], text=True).strip()
    sp.run([sys.executable, '-B', 'scripts/prepare-antigravity.py', context, graph], check=True, cwd=work)
    iid = work / 'iid'
    sp.run(['podman', 'build', '--pull=never', '--network=none', '--iidfile', iid, '-f', recipe,
            '--build-context', 'antigravity='+str(context), '--build-arg', 'BASE_IMAGE='+config_id,
            '--build-arg', 'WTB_VERSION='+version, 'image'], check=True, cwd=work)
    image = iid.read_text().strip().removeprefix('sha256:')
    runpy.run_path(str(work / script))['check_config'](
        [inspect(image)], image_id=image, version=version, base_image=config_id)
    run = ['podman', 'run', '--rm', '--network=none']
    sp.run(run + ['--read-only', '--user', '1001:1001', '--tmpfs', '/tmp:rw,mode=1777,size=1g',
                  '--entrypoint', 'node', image, '/opt/woowtechbot-podman/antigravity-check.cjs'], check=True)
    sp.run(run + ['--tmpfs', '/run/woowtechbot:rw,mode=0700,size=1m', '--env-file',
                  str(ROOT / 'config/woowtechbot.env.example'), image, 'node',
                  '/opt/woowtechbot-podman/entry.cjs', '--check'], check=True)
    print(json.dumps(dict(trial=True, version=version, image=image, base=config_id, core=core_id, layers=len(layers))))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('config_id')
    parser.add_argument('--preview-version', help='require this exact stable version in a disposable build')
    args = parser.parse_args()
    check(sp.check_output(['podman', 'info', '--format', '{{.Host.Security.Rootless}}']).strip()
          == b'true', 'rootless Podman required')
    with tempfile.TemporaryDirectory(prefix='woowtechbot-trial-') as directory:
        trial(args.config_id, Path(directory), args.preview_version)
