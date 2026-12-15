#!/usr/bin/env python3
"""Tests for scripts/install.sh --adopt-image.

The functions are cut out of install.sh and run in bash against stand-ins for podman, gh, df and
python3. The python3 stand-in runs the real scripts/verify-adopted-image.py with the Google file pins
replaced by the small fixture files, so the checks themselves are the real ones.
"""
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from adopt_image_helpers import (IMAGE_ID, REPO, SCRIPT, VERSION, base_layers, checkout_image_members,
                                 inspect_documents, load_verifier, member, runtime_members, tar_bytes)

INSTALL = (REPO / 'scripts' / 'install.sh').read_text()
FUNCTIONS = INSTALL[INSTALL.index('wtb_check_antigravity() {'):INSTALL.index('\n# ---- 1. host preflight')]
BASE = load_verifier().BASE_IMAGE
BASE_TAG = 'verified-ha-import:0.1.7-rc.31'
TAG = 'localhost/woowtechbot-podman:' + VERSION
REGISTRY_TAG = 'ghcr.io/woowtech/woowtechbot-podman:' + VERSION
REGISTRY_DIGEST = 'ghcr.io/woowtech/woowtechbot-podman@sha256:' + '5' * 64
CONTAINER = 'c' * 64
TOKEN = 'fake-gh-token-value'
GIB_KIB = 1024 * 1024
PINS = {'agy_acp_server.par': [3, hashlib.sha256(b'abc').hexdigest()],
        'localharness_external': [4, hashlib.sha256(b'defg').hexdigest()]}

FAKE_PODMAN = r'''#!/bin/bash
printf '%s\n' "$*" >> "$TEST_ROOT/podman-calls"
case $1 in
  image)
    case $2 in
      exists) grep -qxF -- "$3" "$TEST_ROOT/local-images"; exit $? ;;
      inspect)
        if [[ $3 == --format ]]; then
          [[ ${INSPECT_ID_FAIL:-0} != 1 ]] || exit 125
          printf 'sha256:%s\n' "$IMAGE_ID"; exit 0
        fi
        [[ ${INSPECT_FAIL:-0} != 1 ]] || exit 125
        cat "$TEST_ROOT/inspect.json"; exit 0 ;;
    esac ;;
  info) printf '%s\n' "$TEST_ROOT/graph"; exit 0 ;;
  login)
    while (($#)); do if [[ $1 == --authfile ]]; then shift; cat > "$1"; break; fi; shift; done
    exit 0 ;;
  pull)
    printf '%s\n' "$@" > "$TEST_ROOT/pull-args"
    while (($#)); do
      if [[ $1 == --authfile ]]; then shift; if grep -qxF fake-gh-token-value "$1" 2>/dev/null; then echo yes > "$TEST_ROOT/pull-had-token"; fi; fi
      shift
    done
    [[ ${PULL_FAIL:-0} != 1 ]]; exit $? ;;
  create)
    printf '%s\n' "$@" > "$TEST_ROOT/create-args"
    while (($#)); do if [[ $1 == --cidfile ]]; then shift; printf '%s\n' "$CONTAINER" > "$1"; break; fi; shift; done
    [[ ${CREATE_FAIL:-0} != 1 ]] || exit 125
    printf '%s\n' "$CONTAINER"; exit 0 ;;
  cp)
    case ${2#*:} in
      /opt/woowtechbot-antigravity) name=tar-runtime ;;
      /opt/woowtechbot-podman) name=tar-wrapper ;;
      *) exit 125 ;;
    esac
    [[ ${CP_FAIL:-} != "$name" ]] || exit 125
    cat "$TEST_ROOT/$name"; exit 0 ;;
  rm) printf '%s\n' "$*" >> "$TEST_ROOT/container-cleanup"; [[ ${RM_FAIL:-0} != 1 ]] || exit 125; printf '%s\n' "${@: -1}"; exit 0 ;;
  run) printf '%s\n' "$@" > "$TEST_ROOT/run-args"; [[ ${PROBE_FAIL:-0} != 1 ]]; exit $? ;;
  tag)
    printf '%s\n' "$@" > "$TEST_ROOT/tag-args"
    ls "$TEST_ROOT/state/verified-images" > "$TEST_ROOT/receipts-at-tag" 2>&1 || true
    exit 0 ;;
esac
exit 2
'''
FAKE_GH = '''#!/bin/bash
case "$1 $2" in
  'api user') echo tester ;;
  'auth token') echo fake-gh-token-value ;;
  *) exit 2 ;;
esac
'''
FAKE_DF = '''#!/bin/bash
printf 'Filesystem 1024-blocks Used Available Capacity Mounted on\\nfake 1 1 %s 1%% /\\n' "${FREE_KIB:-104857600}"
'''
FAKE_PYTHON = '''#!/bin/bash
for argument in "$@"; do
  if [[ $argument == */verify-adopted-image.py ]]; then exec "$REAL_PYTHON" -I "$SHIM" "$@"; fi
done
exec "$REAL_PYTHON" "$@"
'''
SHIM = '''import importlib.util, json, os, sys
script = next(argument for argument in sys.argv[1:] if argument.endswith('verify-adopted-image.py'))
spec = importlib.util.spec_from_file_location('verify_adopted_image', script)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
module.RUNTIME_FILES = {name: tuple(pin) for name, pin in json.loads(os.environ['SHIM_RUNTIME']).items()}
sys.exit(module.main(sys.argv[sys.argv.index(script) + 1:]))
'''
HARNESS = '''set -euo pipefail
source "$LIB"
ql_info() { printf '%s\\n' "$*" >> "$TEST_ROOT/info"; }
ql_warn() { printf '%s\\n' "$*" >> "$TEST_ROOT/warn"; printf '%s\\n' "$*" >&2; }
ql_die() { printf '%s\\n' "$*" >&2; exit 1; }
app_state_dir() { printf '%s/state' "$TEST_ROOT"; }
APP=woowtechbot
''' + FUNCTIONS + '''
WTB_VERIFIED_IMAGE_ID=''
if [[ ${ONLY_KIND:-0} == 1 ]]; then
  kind=$(wtb_image_ref_kind "$REF") || { printf 'refused\\n'; exit 0; }
  printf '%s\\n' "$kind"; exit 0
fi
if wtb_adopt_image "$REF"; then printf 'adopted %s\\n' "$WTB_VERIFIED_IMAGE_ID" > "$TEST_ROOT/result"; else printf 'skipped\\n' > "$TEST_ROOT/result"; fi
if [[ ${CHECK_RECEIPT:-0} == 1 ]]; then wtb_has_verified_image "$IMAGE_ID" && echo ok > "$TEST_ROOT/receipt-check"; fi
'''


class AdoptImage(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='adopt-image-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.repo = self.root / 'repo'
        (self.repo / 'scripts').mkdir(parents=True)
        (self.repo / 'scripts' / 'verify-adopted-image.py').symlink_to(SCRIPT)
        (self.repo / 'image').symlink_to(REPO / 'image')
        (self.root / 'graph').mkdir()
        (self.root / 'run').mkdir(mode=0o700)
        (self.root / 'local-images').write_text('')
        self.documents = inspect_documents(BASE)
        self.runtime = runtime_members()
        self.wrapper = checkout_image_members()
        bin_dir = self.root / 'bin'
        bin_dir.mkdir()
        for name, text in (('podman', FAKE_PODMAN), ('gh', FAKE_GH), ('df', FAKE_DF), ('python3', FAKE_PYTHON)):
            path = bin_dir / name
            path.write_text(text)
            path.chmod(0o755)
        (self.root / 'shim.py').write_text(SHIM)

    def run_adopt(self, ref, local=(), documents=None, runtime=None, wrapper=None, **extra):
        (self.root / 'local-images').write_text(''.join(line + '\n' for line in local))
        (self.root / 'inspect.json').write_text(json.dumps(self.documents if documents is None else documents))
        (self.root / 'tar-runtime').write_bytes(tar_bytes(self.runtime if runtime is None else runtime))
        (self.root / 'tar-wrapper').write_bytes(tar_bytes(self.wrapper if wrapper is None else wrapper))
        env = {**os.environ, 'LIB': str(REPO / 'scripts/lib/quadlet-lib.sh'), 'REPO': str(self.repo),
               'TEST_ROOT': str(self.root), 'IMAGE_ID': IMAGE_ID, 'CONTAINER': CONTAINER, 'WTB_IMAGE': TAG,
               'WTB_VERSION': VERSION, 'WTB_BASE_IMAGE': BASE, 'WTB_BASE_TAG': BASE_TAG, 'dry': '0', 'gh_auth': '0',
               'XDG_RUNTIME_DIR': str(self.root / 'run'), 'REAL_PYTHON': sys.executable,
               'SHIM': str(self.root / 'shim.py'), 'SHIM_RUNTIME': json.dumps(PINS), 'REF': ref,
               'PATH': str(self.root / 'bin') + ':' + os.environ['PATH'], **extra}
        return subprocess.run(['bash', '-c', HARNESS], env=env, capture_output=True, text=True)

    # what the stand-ins saw
    def read(self, name):
        path = self.root / name
        return path.read_text() if path.exists() else ''

    def calls(self):
        return self.read('podman-calls').splitlines()

    def first(self, prefix):
        for index, line in enumerate(self.calls()):
            if line.startswith(prefix):
                return index
        self.fail(f'podman was never called with {prefix!r}: {self.calls()}')

    def called(self, prefix):
        return any(line.startswith(prefix) for line in self.calls())

    def receipts(self):
        directory = self.root / 'state' / 'verified-images'
        return sorted(path.name for path in directory.iterdir()) if directory.exists() else []

    def build_dir(self):
        directory = self.repo / '.build'
        return sorted(path.name for path in directory.iterdir()) if directory.exists() else []

    def assert_left_unchanged(self, result, message=None, container=True):
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertEqual(result.stdout, '', 'a failure must not print a stray container ID or anything else on stdout')
        if message:
            self.assertRegex(result.stderr, message)
        self.assertFalse(self.called('tag '), 'a failed adoption must not move the image tag')
        self.assertEqual(self.receipts(), [], 'a failed adoption must not write a verification receipt')
        self.assertEqual(self.build_dir(), [], 'the temporary directory must be gone')
        if container and self.called('create '):
            self.assertTrue(self.called('rm --volumes --force --ignore ' + CONTAINER),
                            'the disposable container must be removed')

    # reference forms
    def kind(self, ref):
        result = self.run_adopt(ref, ONLY_KIND='1')
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def test_reference_kinds(self):
        digest = '@sha256:' + 'a' * 64
        cases = {
            'registry': [REGISTRY_TAG, 'ghcr.io/woowtech/woowtechbot-podman' + digest, REGISTRY_TAG + digest,
                         'registry.example.com:5000/team/app:1', 'quay.io/a/b', 'localhost:5000/a/b:c'],
            'local': ['localhost/woowtechbot-podman:' + VERSION, 'localhost/a', IMAGE_ID, 'sha256:' + IMAGE_ID],
            'refused': ['', 'woowtechbot-podman:' + VERSION, 'library/ubuntu', 'ubuntu', 'docker://ghcr.io/a/b',
                        'oci-archive:/tmp/a.tar', 'dir:/tmp/x', 'docker-daemon:foo:1', 'ghcr.io/Woowtech/x',
                        '-ghcr.io/a/b', 'ghcr.io/a/b c', 'ghcr.io/a/b\nx', 'ghcr.io/a/b:', 'ghcr.io//b', 'ghcr.io/',
                        'ghcr.io', 'ghcr.io/a/b@sha256:abc', 'ghcr.io/a/b@sha256:' + 'A' * 64, 'ghcr.io/a/b:' + 'x' * 129,
                        'ghcr.io/' + 'a' * 300, '../x', '/abs/path', 'localhost', IMAGE_ID.upper(), IMAGE_ID[:-1],
                        'sha256:' + IMAGE_ID[:-1], 'sha256:' + IMAGE_ID.upper(), 'ghcr.io/a/b:$(id)', 'ghcr.io/a/b;id'],
        }
        for expected, refs in cases.items():
            for ref in refs:
                with self.subTest(ref=ref):
                    self.assertEqual(self.kind(ref), expected)

    # the way through
    def test_adopts_a_registry_reference_by_digest(self):
        result = self.run_adopt(REGISTRY_DIGEST, gh_auth='1', CHECK_RECEIPT='1')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, '')
        self.assertEqual(self.read('result').strip(), 'adopted ' + IMAGE_ID)
        steps = ['image exists ' + BASE, 'pull ', 'image inspect --format', 'image inspect ' + IMAGE_ID, 'create ',
                 'cp ' + CONTAINER + ':/opt/woowtechbot-antigravity -', 'cp ' + CONTAINER + ':/opt/woowtechbot-podman -',
                 'rm ', 'run ', 'tag ']
        order = [self.first(step) for step in steps]
        self.assertEqual(order, sorted(order), f'steps out of order: {self.calls()}')
        self.assertEqual(self.read('tag-args').splitlines(), ['tag', IMAGE_ID, TAG])
        self.assertEqual(self.read('warn'), '', 'a digest needs no warning')

    def test_probe_runs_the_image_by_id_without_network(self):
        self.assertEqual(self.run_adopt(REGISTRY_DIGEST).returncode, 0)
        arguments = self.read('run-args').splitlines()
        for wanted in ('--network=none', '--read-only', IMAGE_ID, '/opt/woowtechbot-podman/antigravity-check.cjs'):
            self.assertIn(wanted, arguments)

    def test_container_for_reading_files_is_disposable_and_leaves_no_volume(self):
        self.assertEqual(self.run_adopt(REGISTRY_DIGEST).returncode, 0)
        arguments = self.read('create-args').splitlines()
        self.assertEqual(arguments[0], 'create')
        for wanted in ('--pull=never', '--network=none', '--cidfile'):
            self.assertIn(wanted, arguments)
        self.assertEqual(arguments[-1], IMAGE_ID)
        self.assertTrue(any(a.startswith('/data') for a in arguments), 'the image declares VOLUME /data: cover it with a tmpfs')
        self.assertIn('--tmpfs', arguments)
        removals = [line for line in self.read('container-cleanup').splitlines() if CONTAINER in line]
        self.assertEqual(removals, ['rm --volumes --force --ignore ' + CONTAINER])

    def test_a_container_that_cannot_be_removed_is_reported_without_undoing_the_check(self):
        result = self.run_adopt(REGISTRY_DIGEST, RM_FAIL='1')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.read('result').strip(), 'adopted ' + IMAGE_ID)
        self.assertRegex(self.read('warn'), r'could not remove the disposable container ' + CONTAINER)
        failed = self.run_adopt(REGISTRY_DIGEST, runtime=runtime_members(first=b'abX'), RM_FAIL='1')
        self.assertNotEqual(failed.returncode, 0, 'the exit hook must not turn a failure into success')
        self.assertRegex(failed.stderr, r'could not remove the disposable container ' + CONTAINER)

    def test_writes_the_receipt_before_moving_the_tag_and_it_is_the_one_a_build_writes(self):
        result = self.run_adopt(REGISTRY_DIGEST, CHECK_RECEIPT='1')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.receipts(), [IMAGE_ID])
        self.assertEqual(self.read('receipts-at-tag').split(), [IMAGE_ID])
        receipt = self.root / 'state' / 'verified-images' / IMAGE_ID
        self.assertEqual(receipt.read_text().splitlines(), ['wtb-antigravity-image-v1', IMAGE_ID, VERSION, BASE])
        self.assertEqual(stat.S_IMODE(receipt.stat().st_mode), 0o600)
        self.assertEqual(self.read('receipt-check').strip(), 'ok', 'wtb_has_verified_image must accept it on the next run')
        self.assertEqual(self.build_dir(), [])

    def test_a_tag_reference_is_adopted_with_a_warning_and_a_digest_is_not(self):
        tagged = self.run_adopt(REGISTRY_TAG)
        self.assertEqual(tagged.returncode, 0, tagged.stderr)
        self.assertRegex(self.read('warn'), r'is a tag, which .* can move to another image; adopt name@sha256:DIGEST')

    def test_registry_login_uses_a_private_file_and_never_the_command_line(self):
        result = self.run_adopt(REGISTRY_DIGEST, gh_auth='1')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.read('pull-had-token').strip(), 'yes')
        pull = self.read('pull-args').splitlines()
        self.assertEqual(pull[:2], ['pull', '--authfile'])
        self.assertEqual(pull[-1], REGISTRY_DIGEST)
        for text in self.read('podman-calls').splitlines() + [result.stdout, result.stderr]:
            self.assertNotIn(TOKEN, text)
        self.assertEqual(list((self.root / 'run').iterdir()), [], 'the login file must be removed')
        self.assertTrue(self.called('login ghcr.io --authfile'))
        self.assertIn(' --username tester --password-stdin', self.read('podman-calls'))

    def test_a_failed_pull_leaves_no_login_file_behind(self):
        result = self.run_adopt(REGISTRY_DIGEST, gh_auth='1', PULL_FAIL='1')
        self.assert_left_unchanged(result, r'cannot pull')
        self.assertEqual(self.read('pull-had-token').strip(), 'yes', 'the login file existed during the pull')
        self.assertEqual(list((self.root / 'run').iterdir()), [], 'the token file must not outlive a failed pull')
        self.assertNotIn(TOKEN, result.stdout + result.stderr)

    def test_without_gh_auth_the_pull_has_no_login(self):
        self.assertEqual(self.run_adopt(REGISTRY_DIGEST).returncode, 0)
        self.assertFalse(self.called('login'))
        self.assertEqual(self.read('pull-args').splitlines(), ['pull', REGISTRY_DIGEST])

    def test_local_references_are_never_pulled(self):
        for ref, local in ((TAG, [TAG]), (IMAGE_ID, [IMAGE_ID]), ('sha256:' + IMAGE_ID, ['sha256:' + IMAGE_ID])):
            with self.subTest(ref=ref):
                (self.root / 'podman-calls').unlink(missing_ok=True)
                result = self.run_adopt(ref, local=local, gh_auth='1')
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertFalse(self.called('pull'))
                self.assertFalse(self.called('login'))
                self.assertEqual(self.read('result').strip(), 'adopted ' + IMAGE_ID)

    def test_a_local_reference_that_is_not_there_stops_at_once(self):
        result = self.run_adopt(TAG, local=[])
        self.assert_left_unchanged(result, r'not in the local Podman store')
        self.assertFalse(self.called('pull'))
        self.assertFalse(self.called('create'))

    def test_a_refused_reference_never_reaches_podman(self):
        result = self.run_adopt('docker://ghcr.io/a/b')
        self.assert_left_unchanged(result, r'--adopt-image')
        self.assertEqual(self.calls(), [])

    def test_dry_run_touches_nothing(self):
        result = self.run_adopt(REGISTRY_DIGEST, dry='1')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.read('result').strip(), 'skipped')
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.receipts(), [])
        self.assertEqual(self.build_dir(), [])
        self.assertRegex(self.read('info'), r'\[dry-run\] would adopt ' + re.escape(REGISTRY_DIGEST))

    # disk space
    def test_pull_needs_room_for_the_whole_image_when_the_base_is_not_there(self):
        short = self.run_adopt(REGISTRY_DIGEST, FREE_KIB=str(11 * GIB_KIB))
        self.assert_left_unchanged(short, r'less than 12 GiB free')
        self.assertFalse(self.called('pull'))
        enough = self.run_adopt(REGISTRY_DIGEST, FREE_KIB=str(12 * GIB_KIB + 1))
        self.assertEqual(enough.returncode, 0, enough.stderr)

    def test_pull_needs_less_room_when_the_base_layers_are_already_there(self):
        short = self.run_adopt(REGISTRY_DIGEST, local=[BASE], FREE_KIB=str(3 * GIB_KIB))
        self.assert_left_unchanged(short, r'less than 4 GiB free')
        self.assertFalse(self.called('pull'))
        enough = self.run_adopt(REGISTRY_DIGEST, local=[BASE], FREE_KIB=str(4 * GIB_KIB + 1))
        self.assertEqual(enough.returncode, 0, enough.stderr)

    def test_an_image_already_in_the_store_needs_no_room(self):
        result = self.run_adopt(TAG, local=[TAG], FREE_KIB='1')
        self.assertEqual(result.returncode, 0, result.stderr)

    # every way it can fail leaves the host as it was
    def test_nothing_changes_when_a_step_fails(self):
        def with_documents(change):
            documents = inspect_documents(BASE)
            change(documents)
            return {'documents': documents}

        def wrong_version(documents):
            documents[0]['Config']['Labels']['org.opencontainers.image.version'] = '0.0.0-1'

        def other_base_layer(documents):
            documents[0]['RootFS']['Layers'][3] = 'sha256:' + '9' * 64

        def changed_start(documents):
            documents[0]['Config']['Cmd'] = ['node', '/evil.cjs']

        entry = next(i for i, (info, _) in enumerate(checkout_image_members()) if info.name.endswith('/entry.cjs'))
        edited = checkout_image_members()
        edited[entry] = member(edited[entry][0].name, data=edited[entry][1] + b'\n', mode=0o644)

        # (what fails, how, the message, container created, container to clean up, image run)
        cases = [
            ('the pull fails', {'extra': {'PULL_FAIL': '1'}}, r'cannot pull', False, False, False),
            ('the image ID cannot be read', {'extra': {'INSPECT_ID_FAIL': '1'}}, r'cannot inspect', False, False, False),
            ('the image cannot be inspected', {'extra': {'INSPECT_FAIL': '1'}}, r'does not match this checkout', False, False, False),
            ('another version', with_documents(wrong_version), r'org\.opencontainers\.image\.version', False, False, False),
            ('another base layer', with_documents(other_base_layer), r'base layers', False, False, False),
            ('another start command', with_documents(changed_start), r'Cmd', False, False, False),
            ('the container cannot be created', {'extra': {'CREATE_FAIL': '1'}}, r'cannot create', True, False, False),
            ('a Google file differs', {'runtime': runtime_members(first=b'abX')}, r'agy_acp_server\.par: SHA-256', True, True, False),
            ('a Google file is missing', {'runtime': runtime_members()[:2]}, r'localharness_external: missing', True, True, False),
            ("an extra file next to Google's",
             {'runtime': runtime_members() + [member('woowtechbot-antigravity/x', data=b'x')]}, r'x: unexpected', True, True, False),
            ('the Google files cannot be copied', {'extra': {'CP_FAIL': 'tar-runtime'}},
             r'could not verify the Google runtime files', True, True, False),
            ('a Podman file differs', {'wrapper': edited}, r'entry\.cjs: (size|SHA-256)', True, True, False),
            ('an extra Podman file',
             {'wrapper': checkout_image_members() + [member('woowtechbot-podman/evil.cjs', data=b'x', mode=0o644)]},
             r'evil\.cjs: unexpected', True, True, False),
            ('the Podman files cannot be copied', {'extra': {'CP_FAIL': 'tar-wrapper'}},
             r'could not verify the Podman files', True, True, False),
            ('the offline check fails', {'extra': {'PROBE_FAIL': '1'}}, r'validation failed', True, True, True),
        ]
        for name, options, message, created, cleaned, probed in cases:
            with self.subTest(name):
                for leftover in ('podman-calls', 'run-args', 'tag-args', 'create-args', 'container-cleanup', 'warn'):
                    (self.root / leftover).unlink(missing_ok=True)
                arguments = {key: value for key, value in options.items() if key != 'extra'}
                result = self.run_adopt(REGISTRY_DIGEST, **arguments, **options.get('extra', {}))
                self.assert_left_unchanged(result, message, container=cleaned)
                self.assertEqual(self.called('create '), created)
                self.assertEqual(self.called('rm '), cleaned)
                self.assertEqual(self.called('run '), probed, 'the image must not run before every static check passed')

    def test_a_failed_adoption_does_not_disturb_an_earlier_one(self):
        self.assertEqual(self.run_adopt(REGISTRY_DIGEST).returncode, 0)
        before = (self.root / 'state' / 'verified-images' / IMAGE_ID).read_text()
        failed = self.run_adopt(REGISTRY_DIGEST, runtime=runtime_members(first=b'abX'))
        self.assertNotEqual(failed.returncode, 0)
        self.assertEqual(self.receipts(), [IMAGE_ID])
        self.assertEqual((self.root / 'state' / 'verified-images' / IMAGE_ID).read_text(), before)


class InstallScriptWiring(unittest.TestCase):
    """The option itself, run through the real script; nothing before the option checks may touch the host."""

    def run_install(self, *arguments):
        with tempfile.TemporaryDirectory(prefix='adopt-wiring-') as temp:
            root = Path(temp)
            (root / 'bin').mkdir()
            sentinel = root / 'bin' / 'podman'
            sentinel.write_text('#!/bin/bash\necho "$*" >> "$SENTINEL"\nexit 99\n')
            sentinel.chmod(0o755)
            env = {**os.environ, 'HOME': str(root), 'SENTINEL': str(root / 'podman-was-called'),
                   'QL_STATE_ROOT': str(root / 'state'), 'XDG_RUNTIME_DIR': str(root),
                   'PATH': str(root / 'bin') + ':' + os.environ['PATH']}
            result = subprocess.run(['bash', str(REPO / 'scripts' / 'install.sh'), *arguments], env=env,
                                    capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
            return result, (root / 'podman-was-called').exists()

    def test_help_lists_the_option(self):
        result, called = self.run_install('--help')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('--adopt-image', result.stdout)
        self.assertFalse(called)

    def test_bad_option_use_stops_before_anything_else_runs(self):
        digest = 'ghcr.io/woowtech/woowtechbot-podman@sha256:' + '5' * 64
        cases = [
            (['--adopt-image'], r'--adopt-image needs'),
            (['--adopt-image', digest, '--rebuild'], r'--adopt-image and --rebuild'),
            (['--rebuild', '--adopt-image=' + digest], r'--adopt-image and --rebuild'),
            (['--adopt-image', 'not a reference'], r'--adopt-image'),
            (['--adopt-image=docker://ghcr.io/a/b'], r'--adopt-image'),
            (['--adopt-image', 'woowtechbot-podman:1'], r'--adopt-image'),
            (['--adopt-image', ''], r'--adopt-image'),
        ]
        for arguments, message in cases:
            with self.subTest(arguments):
                result, called = self.run_install(*arguments)
                self.assertNotEqual(result.returncode, 0)
                self.assertRegex(result.stderr, message)
                self.assertFalse(called, 'podman must not be called before the options are accepted')

    def test_adopting_replaces_the_pull_and_the_build_and_skips_the_second_probe(self):
        adopt = INSTALL.index('wtb_adopt_image "$adopt_ref"')
        pull = INSTALL.index('\n  wtb_pull_base\n')
        build = INSTALL.index('wtb_build_image --force')
        check = INSTALL.index('wtb_check_settings "$WTB_VERIFIED_IMAGE_ID"')
        pin = INSTALL.index('wtb_pin_image "$WTB_VERIFIED_IMAGE_ID"')
        self.assertLess(adopt, pull)
        self.assertLess(INSTALL.index('else', adopt), pull, 'pull and build belong to the else branch')
        self.assertLess(pull, build)
        self.assertLess(build, check)
        self.assertLess(adopt, check)
        self.assertLess(check, pin)
        self.assertIn('((image_rebuilt == 0 && image_adopted == 0))', INSTALL)
        self.assertIn('--adopt-image', INSTALL[:INSTALL.index('set -euo pipefail')])

    def test_a_pulled_image_without_receipt_points_to_the_new_option(self):
        self.assertRegex(INSTALL, r'no local verification receipt; run again with --rebuild[^\n]*--adopt-image')

    def test_adopting_does_not_make_the_unit_restart_by_itself(self):
        # the restart comes from the changed unit (a new Image=sha256:<id>), exactly as for a build,
        # so adopting the image that already runs restarts nothing
        self.assertNotRegex(INSTALL, r'image_adopted\s*[^=\n]*restart=1')
        self.assertNotRegex(INSTALL, r'restart=1[^\n]*image_adopted')


if __name__ == '__main__':
    unittest.main()
