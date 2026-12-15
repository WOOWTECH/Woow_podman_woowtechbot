#!/usr/bin/env python3
"""Exercise the image probe using synthetic ACP servers in disposable containers."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

IMAGE = os.environ.get('WTB_PROBE_TEST_IMAGE')
SCRIPT = Path(__file__).resolve().parents[1] / 'image/rootfs/opt/woowtechbot-podman/antigravity-check.cjs'


class Probe(unittest.TestCase):
    def run_probe(self, version='1.4.3', harness=True):
        with tempfile.TemporaryDirectory(prefix='wtb-agy-probe-fixture-') as temp:
            root = Path(temp)
            root.chmod(0o755)
            data = {'jsonrpc': '2.0', 'id': 1, 'result': {'protocolVersion': 1,
                    'agentInfo': {'name': 'Google Antigravity', 'version': version},
                    'agentCapabilities': {'loadSession': True, 'sessionCapabilities': {'resume': {}}, 'auth': {'logout': {}}},
                    'authMethods': [{'id': 'oauth-personal'}]}}
            binary = root / 'agy_acp_server.par'
            binary.write_text('#!/bin/sh\nread -r request\nprintf \'%s\\n\' \'%s\'\nsleep 2\n' % ('%s', json.dumps(data)))
            binary.chmod(0o755)
            if harness:
                sibling = root / 'localharness_external'
                sibling.write_text('#!/bin/sh\nexit 0\n')
                sibling.chmod(0o755)
            return subprocess.run(['podman', 'run', '--rm', '--network=none', '--pull=never', '--read-only',
                                   '--user', 'maus', '--memory=1g', '--cpus=1', '--pids-limit=128',
                                   '--tmpfs', '/tmp:rw,mode=1777,size=1g',
                                   '--mount', f'type=bind,src={root},dst=/opt/woowtechbot-antigravity,ro=true',
                                   '--mount', f'type=bind,src={SCRIPT},dst=/probe.cjs,ro=true',
                                   '--entrypoint', 'node', IMAGE, '/probe.cjs'],
                                  capture_output=True, text=True, timeout=30)

    def test_valid_initialize(self):
        result = self.run_probe()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('initialize OK', result.stdout)

    def test_wrong_version_is_rejected(self):
        result = self.run_probe(version='0.0.0')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('initialize failed', result.stdout)

    def test_missing_harness_is_rejected(self):
        result = self.run_probe(harness=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('missing or not executable', result.stderr)


if __name__ == '__main__':
    if not IMAGE:
        raise SystemExit('set WTB_PROBE_TEST_IMAGE to a locally available image with Node and the maus user')
    unittest.main()
