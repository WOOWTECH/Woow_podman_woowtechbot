#!/usr/bin/env python3
"""Verify a cached HA base by content or fetch the approved manifest without running it."""
import argparse
import json
from pathlib import Path
import re
import runpy
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = 'ghcr.io/woowtech/amd64-woowtechbot'
DIGEST = re.compile('sha256:[a-f0-9]{64}')
PINS = runpy.run_path(str(ROOT / 'scripts/verify-adopted-image.py'))


def reference(receipt, config_id, version):
    if receipt.get('image') != REPOSITORY or receipt.get('arch') != 'amd64':
        raise ValueError('unexpected HA repository or platform')
    if receipt.get('release') != version.rsplit('-', 1)[0] or receipt.get('config') != config_id:
        raise ValueError('base receipt and packaged pin do not match')
    if not DIGEST.fullmatch(config_id) or not DIGEST.fullmatch(receipt.get('manifest', '')):
        raise ValueError('missing full HA config or manifest digest')
    if (receipt.get('public_manifest_config') is not True or
            not re.fullmatch('[0-9a-f]{40}', receipt.get('commit', '')) or
            any(type(receipt.get(k)) is not int or receipt[k] <= 0
                for k in ('layers', 'run', 'compressed_bytes')) or
            receipt['layers'] != PINS['BASE_LAYER_COUNT']):
        raise ValueError('missing or inconsistent HA release receipt')
    return REPOSITORY + '@' + receipt['manifest']


def inspect_base(config_id, ref=None, run=subprocess.check_output):
    docs = json.loads(run(['podman', 'image', 'inspect', ref or config_id], text=True))
    if not isinstance(docs, list) or len(docs) != 1 or not isinstance(docs[0], dict):
        raise ValueError('ambiguous image reference')
    doc = docs[0]
    if ((doc.get('Os'), doc.get('Architecture')) != ('linux', 'amd64') or
            str(doc.get('Id', '')).removeprefix('sha256:') != config_id[7:]):
        raise ValueError('the HA image does not match the approved base')
    root = doc.get('RootFS')
    layers = root.get('Layers') if isinstance(root, dict) and root.get('Type') == 'layers' else None
    if (not isinstance(layers, list) or len(layers) != PINS['BASE_LAYER_COUNT'] or
            not all(isinstance(d, str) and DIGEST.fullmatch(d) for d in layers) or
            PINS['chain_id'](layers) != PINS['BASE_CHAIN_ID']):
        raise ValueError('missing, changed or out-of-order HA base layers')
    if ref is not None:
        digests = doc.get('RepoDigests')
        if not isinstance(digests, list) or ref not in digests:
            raise ValueError('registry digest was not retained by the local store')


def pull(ref, config_id, run=subprocess.check_output, free=lambda p: shutil.disk_usage(p).free):
    graph = run(['podman', 'info', '--format', '{{.Store.GraphRoot}}'], text=True).strip()
    if not graph or free(graph) <= 8 * 1024**3:
        raise ValueError('insufficient space for the HA base, keep over 8 GiB available')
    run(['podman', 'pull', '--platform', 'linux/amd64', ref], text=True)
    inspect_base(config_id, ref, run)


def main():
    args = argparse.ArgumentParser(description=__doc__)
    modes = args.add_mutually_exclusive_group()
    modes.add_argument('--dry-run', action='store_true')
    modes.add_argument('--verify-local', action='store_true', help='only inspect the local configuration ID')
    opts = args.parse_args()
    receipt = json.loads((ROOT / 'config/ha-base.json').read_text())
    pin = PINS['BASE_IMAGE']
    version = (ROOT / 'VERSION').read_text().strip()
    ref = reference(receipt, pin, version)
    if opts.verify_local:
        inspect_base(pin)
        print('verified local HA content ' + pin)
    elif opts.dry_run:
        print('would fetch ' + ref)
    else:
        pull(ref, pin)
        print('verified ' + ref)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, TypeError, AttributeError, OSError, subprocess.CalledProcessError) as error:
        raise SystemExit('HA base not accepted: ' + str(error))
