#!/usr/bin/env python3
"""Fetch exactly the public HA image approved for this Podman release, without running it."""
import argparse
import json
from pathlib import Path
import re
import runpy
import shutil
import subprocess

ROOT=Path(__file__).resolve().parents[1]
REPOSITORY='ghcr.io/woowtech/amd64-woowtechbot'
DIGEST=re.compile('sha256:[a-f0-9]{64}')

def reference(receipt, config_id, version):
    if receipt.get('image')!=REPOSITORY or receipt.get('arch')!='amd64':
        raise ValueError('unexpected HA repository or platform')
    if receipt.get('release')!=version.rsplit('-',1)[0] or receipt.get('config')!=config_id:
        raise ValueError('base receipt and packaged pin do not match')
    if not DIGEST.fullmatch(config_id) or not DIGEST.fullmatch(receipt.get('manifest','')):
        raise ValueError('missing full HA config or manifest digest')
    return REPOSITORY+'@'+receipt['manifest']

def pull(ref, config_id, run=subprocess.check_output, free=lambda p:shutil.disk_usage(p).free):
    graph=run(['podman','info','--format','{{.Store.GraphRoot}}'],text=True).strip()
    if not graph or free(graph)<=8*1024**3:
        raise ValueError('insufficient space for the HA base, keep over 8 GiB available')
    run(['podman','pull','--platform','linux/amd64',ref],text=True)
    docs=json.loads(run(['podman','image','inspect',ref],text=True))
    if len(docs)!=1:
        raise ValueError('ambiguous image reference')
    doc=docs[0]
    if (doc.get('Os'),doc.get('Architecture'))!=('linux','amd64') or doc.get('Id','').removeprefix('sha256:')!=config_id[7:]:
        raise ValueError('the pulled HA image does not match the approved base')
    if ref not in doc.get('RepoDigests',[]):
        raise ValueError('registry digest was not retained by the local store')

def main():
    args=argparse.ArgumentParser(description=__doc__)
    args.add_argument('--dry-run',action='store_true')
    opts=args.parse_args()
    receipt=json.loads((ROOT/'config/ha-base.json').read_text())
    pin=runpy.run_path(str(ROOT/'scripts/verify-adopted-image.py'))['BASE_IMAGE']
    version=(ROOT/'VERSION').read_text().strip()
    ref=reference(receipt,pin,version)
    if not opts.dry_run:
        pull(ref,pin)
    print(('would fetch ' if opts.dry_run else 'verified ')+ref)

if __name__=='__main__':
    try:
        main()
    except (ValueError,KeyError,TypeError,OSError,subprocess.CalledProcessError) as error:
        raise SystemExit('HA base not accepted: '+str(error))
