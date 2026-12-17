#!/usr/bin/env python3
import hashlib
import io
import json
import tarfile
import importlib.util
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'prepare-antigravity.py'
spec = importlib.util.spec_from_file_location('prepare_antigravity', SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class PrepareAntigravity(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='antigravity-prepare-')
        self.root = Path(self.temp.name)
        self.archive = self.root / 'fixture.zip'
        self.output = self.root / 'runtime'
        self.output.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def write_zip(self, entries):
        with zipfile.ZipFile(self.archive, 'w') as z:
            for name, content in entries:
                z.writestr(name, content)

    def test_extracts_only_the_exact_regular_files(self):
        self.write_zip([('agy_acp_server.par', b'abc'), ('localharness_external', b'defg')])
        module.extract(self.archive, self.output, {'agy_acp_server.par': 3, 'localharness_external': 4})
        self.assertEqual((self.output / 'agy_acp_server.par').read_bytes(), b'abc')
        self.assertEqual((self.output / 'localharness_external').read_bytes(), b'defg')
        self.assertEqual((self.output / 'agy_acp_server.par').stat().st_mode & 0o777, 0o755)

    def test_rejects_extra_path_and_incorrect_size(self):
        for entries in ([('agy_acp_server.par', b'abc'), ('../outside', b'defg')],
                        [('agy_acp_server.par', b'abc'), ('localharness_external', b'bad')]):
            with self.subTest(entries=entries):
                self.write_zip(entries)
                with self.assertRaises(ValueError):
                    module.extract(self.archive, self.output, {'agy_acp_server.par': 3, 'localharness_external': 4})
                self.assertFalse((self.root / 'outside').exists())

    def test_rejects_symlink_entry(self):
        link = zipfile.ZipInfo('agy_acp_server.par')
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        self.write_zip([(link, b'abc'), ('localharness_external', b'defg')])
        with self.assertRaises(ValueError):
            module.extract(self.archive, self.output, {'agy_acp_server.par': 3, 'localharness_external': 4})

    def test_download_requires_exact_hash_and_size(self):
        class Response:
            def __enter__(self): return self
            def __exit__(self, *_): pass
            def geturl(self): return 'https://dl.google.com/fixture'
            def read(self, _):
                if getattr(self, 'done', False): return b''
                self.done = True
                return b'content'
        class Opener:
            def open(self, *_args, **_kwargs): return Response()
        with patch.object(module.urllib.request, 'build_opener', return_value=Opener()):
            module.download(module.URL, self.root / 'ok', 7, hashlib.sha256(b'content').hexdigest())
            with self.assertRaises(ValueError):
                module.download(module.URL, self.root / 'bad-hash', 7, '0' * 64)
            with self.assertRaises(ValueError):
                module.download(module.URL, self.root / 'bad-size', 6, '0' * 64)

    def test_redirect_must_remain_on_google_https(self):
        handler = module.GoogleRedirect()
        request = urllib.request.Request(module.URL)
        for url in ('http://dl.google.com/file', 'https://other.example/file', 'https://evil@dl.google.com/file'):
            with self.subTest(url=url), self.assertRaises(ValueError):
                handler.redirect_request(request, None, 302, 'redirect', {}, url)

    def test_checks_combined_space_when_context_and_graph_share_a_filesystem(self):
        free = module.ARCHIVE_BYTES + 2 * sum(module.MEMBERS.values()) + module.MARGIN
        same = lambda _path: SimpleNamespace(st_dev=1)
        module.check_space('context', 'graph', stat_fn=same,
                           statvfs_fn=lambda _path: SimpleNamespace(f_bavail=free, f_frsize=1))
        with self.assertRaisesRegex(ValueError, 'insufficient'):
            module.check_space('context', 'graph', stat_fn=same,
                               statvfs_fn=lambda _path: SimpleNamespace(f_bavail=free - 1, f_frsize=1))

    def test_checks_both_filesystems_when_they_differ(self):
        disks = {'context': 1, 'graph': 2}
        enough = {'context': module.ARCHIVE_BYTES + sum(module.MEMBERS.values()) + module.MARGIN,
                  'graph': sum(module.MEMBERS.values()) + module.MARGIN}
        stat_fn = lambda path: SimpleNamespace(st_dev=disks[path])
        fs_fn = lambda path: SimpleNamespace(f_bavail=enough[path], f_frsize=1)
        module.check_space('context', 'graph', stat_fn=stat_fn, statvfs_fn=fs_fn)
        enough['graph'] -= 1
        with self.assertRaisesRegex(ValueError, 'graph'):
            module.check_space('context', 'graph', stat_fn=stat_fn, statvfs_fn=fs_fn)

    @patch.object(module, 'CORE_SHA256', '')
    def test_legacy_offline_archive_is_verified_and_preserved(self):
        self.write_zip([('agy_acp_server.par', b'abc'), ('localharness_external', b'defg')])
        raw = self.archive.read_bytes()
        context = self.root / 'context'
        context.mkdir()
        args = ['prepare-antigravity.py', str(context), str(self.root), '--archive', str(self.archive)]
        with patch.object(sys, 'argv', args), patch.object(module, 'ARCHIVE_BYTES', len(raw)), \
             patch.object(module, 'SHA256', hashlib.sha256(raw).hexdigest()), \
             patch.object(module, 'MEMBERS', {'agy_acp_server.par': 3, 'localharness_external': 4}), \
             patch.object(module, 'download', side_effect=AssertionError('must not access network')):
            module.main()
        self.assertEqual(self.archive.read_bytes(), raw)
        self.assertEqual((context / 'runtime' / 'agy_acp_server.par').read_bytes(), b'abc')
        self.assertFalse((context / 'download.zip').exists())

    @patch.object(module, 'CORE_SHA256', '')
    def test_legacy_offline_archive_with_wrong_hash_is_rejected(self):
        self.write_zip([('agy_acp_server.par', b'abc'), ('localharness_external', b'defg')])
        raw = self.archive.read_bytes()
        context = self.root / 'context'
        context.mkdir()
        args = ['prepare-antigravity.py', str(context), str(self.root), '--archive', str(self.archive)]
        with patch.object(sys, 'argv', args), patch.object(module, 'ARCHIVE_BYTES', len(raw)), \
             patch.object(module, 'SHA256', '0' * 64), \
             patch.object(module, 'download', side_effect=AssertionError('must not access network')):
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                module.main()
        self.assertEqual(self.archive.read_bytes(), raw)
        self.assertFalse((context / 'download.zip').exists())

    def native_archive(self, *, bad_hash=False, bad_content=False):
        if not module.CORE_SHA256:
            self.skipTest('legacy release without the native CLI')
        raw = b'\x7fELF\x02\x01' + bytes(12) + b'\x3e\x00' + b'fixture'
        path = self.root / 'native.tar.gz'
        entry = tarfile.TarInfo('antigravity')
        entry.size = len(raw)
        with tarfile.open(path, 'w:gz') as archive:
            archive.addfile(entry, io.BytesIO(raw))
        saved = path.read_bytes()
        pin = dict(module.native_lock['pin'], executableBytes=len(raw), archiveBytes=len(saved),
                   sha512='0' * 128 if bad_hash else hashlib.sha512(saved).hexdigest())
        metadata = (json.dumps(pin, indent=2) + '\n').encode()
        payloads = {'antigravity': raw, 'release.json': metadata}
        rows = {key: {'bytes': len(value), 'sha256': hashlib.sha256(value).hexdigest()}
                for key, value in payloads.items()}
        if bad_content:
            rows['antigravity']['sha256'] = '0' * 64
        args = ['prepare-antigravity.py', str(self.output), str(self.root), '--archive', str(path)]
        with patch.object(sys, 'argv', args), patch.dict(module.native_lock, pin=pin), \
             patch.dict(module.core, native_amd64=rows), \
             patch.object(module.urllib.request, 'build_opener', side_effect=AssertionError('unexpected network')):
            module.main()
        self.assertEqual(path.read_bytes(), saved)
        for name, want in payloads.items():
            target = self.output / 'runtime' / name
            self.assertEqual(target.read_bytes(), want)
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o555 if name == 'antigravity' else 0o444)

    def test_native_archive_offline(self):
        self.native_archive()

    def test_native_archive_rejects_wrong_hash(self):
        with self.assertRaisesRegex(ValueError, 'SHA-512'):
            self.native_archive(bad_hash=True)

    def test_native_archive_checks_extracted_files(self):
        with self.assertRaisesRegex(ValueError, 'native runtime content mismatch'):
            self.native_archive(bad_content=True)

    def test_install_build_prepares_and_cleans_an_offline_context(self):
        repo = Path(__file__).resolve().parents[1]
        install = (repo / 'scripts' / 'install.sh').read_text()
        start = install.index('wtb_build_image() {')
        end = install.index('\n# wtb_check_settings:', start)
        script = install[start:end]
        probe_start = install.index('wtb_check_antigravity() {')
        probe_end = install.index('\n# ---- 1. host preflight', probe_start)
        probe_script = install[probe_start:probe_end]
        fake_repo = self.root / 'repo'
        (fake_repo / 'image').mkdir(parents=True)
        fake_bin = self.root / 'bin'
        fake_bin.mkdir()
        prepare = fake_bin / 'python3'
        prepare.write_text('#!/bin/bash\nmkdir -p "$2/runtime"\nprintf fixture > "$2/runtime/agy_acp_server.par"\n[[ ${PREPARE_FAIL:-0} != 1 ]]\n')
        prepare.chmod(0o755)
        podman = fake_bin / 'podman'
        podman.write_text('''#!/bin/bash
if [[ $1 == image && $2 == exists ]]; then exit 1; fi
if [[ $1 == image && $2 == inspect ]]; then
  if [[ ${IMAGE_CHANGED:-0} == 1 && -e "$TEST_ROOT/inspected" ]]; then printf '%064d\\n' 1; else printf '%064d\\n' 0; fi
  touch "$TEST_ROOT/inspected"
  exit 0
fi
if [[ $1 == info ]]; then printf '%s\\n' "$TEST_ROOT"; exit 0; fi
if [[ $1 == build ]]; then
  printf '%s\\n' "$@" > "$TEST_ROOT/podman-args"
  while (($#)); do
    if [[ $1 == --iidfile ]]; then shift; printf 'sha256:%064d\\n' 0 > "$1"; break; fi
    shift
  done
  exit 0
fi
if [[ $1 == run ]]; then printf '%s\\n' "$@" > "$TEST_ROOT/run-args"; [[ ${PROBE_FAIL:-0} != 1 ]]; exit $?; fi
if [[ $1 == tag ]]; then printf '%s\\n' "$@" > "$TEST_ROOT/tag-args"; exit 0; fi
if [[ $1 == stop || $1 == rm ]]; then printf '%s\\n' "$*" >> "$TEST_ROOT/container-cleanup"; [[ ${CLEANUP_FAIL:-0} != 1 ]]; exit $?; fi
exit 2
''')
        podman.chmod(0o755)
        cleanup = fake_bin / 'rm'
        cleanup.write_text('''#!/bin/bash
if [[ ${RM_FAIL_ONCE:-0} == 1 && ! -e "$TEST_ROOT/rm-failed" ]]; then
  touch "$TEST_ROOT/rm-failed"
  exit 1
fi
exec /bin/rm "$@"
''')
        cleanup.chmod(0o755)
        mktemp = fake_bin / 'mktemp'
        mktemp.write_text('#!/bin/bash\n[[ ${MKTEMP_FAIL:-0} != 1 ]] || exit 1\nexec /usr/bin/mktemp "$@"\n')
        mktemp.chmod(0o755)
        timeout = fake_bin / 'timeout'
        timeout.write_text('''#!/bin/bash
if [[ ${PROBE_TIMEOUT:-0} == 1 && " $* " == *' podman run '* ]]; then
  while (($#)); do
    if [[ $1 == --cidfile ]]; then shift; printf '%064d\\n' 1 > "$1"; break; fi
    shift
  done
  exit 124
fi
exec /usr/bin/timeout "$@"
''')
        timeout.chmod(0o755)
        shell = '''set -euo pipefail
source "$LIB"
ql_info() { :; }
ql_warn() { printf '%s\\n' "$*" >&2; }
ql_die() { printf '%s\\n' "$*" >&2; exit 1; }
app_state_dir() { printf '%s/state' "$TEST_ROOT"; }
''' + script + '\n' + probe_script + '''
if [[ ${TEST_ACTION:-build} == existing ]]; then
  wtb_check_existing_antigravity
else
  wtb_build_image ${TEST_FORCE:+"$TEST_FORCE"}
fi
'''
        env = {**os.environ, 'LIB': str(repo / 'scripts/lib/quadlet-lib.sh'),
               'REPO': str(fake_repo), 'WTB_IMAGE': 'fixture', 'WTB_BASE_TAG': 'fixture-base',
               'WTB_BASE_IMAGE': 'fixture-base', 'WTB_VERSION': 'fixture', 'dry': '0',
               'TEST_ROOT': str(self.root), 'PATH': str(fake_bin) + ':' + os.environ['PATH']}
        result = subprocess.run(['bash', '-c', shell], env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        arguments = (self.root / 'podman-args').read_text().splitlines()
        self.assertIn('--network=none', arguments)
        self.assertIn('--build-context', arguments)
        self.assertTrue(any(arg.startswith('antigravity=') for arg in arguments))
        self.assertTrue((self.root / 'tag-args').exists())
        self.assertEqual(list((fake_repo / '.build').iterdir()), [])
        (self.root / 'podman-args').unlink()
        failure = subprocess.run(['bash', '-c', shell], env={**env, 'PREPARE_FAIL': '1'}, capture_output=True, text=True)
        self.assertNotEqual(failure.returncode, 0)
        self.assertFalse((self.root / 'podman-args').exists())
        self.assertEqual(list((fake_repo / '.build').iterdir()), [])
        cleanup_failure = subprocess.run(['bash', '-c', shell], env={**env, 'RM_FAIL_ONCE': '1'}, capture_output=True, text=True)
        self.assertEqual(cleanup_failure.returncode, 0, cleanup_failure.stderr)
        self.assertIn('cleanup will be retried', cleanup_failure.stderr)
        self.assertEqual(list((fake_repo / '.build').iterdir()), [])
        (self.root / 'podman-args').unlink()
        tmp_failure = subprocess.run(['bash', '-c', shell], env={**env, 'MKTEMP_FAIL': '1'}, capture_output=True, text=True)
        self.assertNotEqual(tmp_failure.returncode, 0)
        self.assertFalse((self.root / 'podman-args').exists())
        (self.root / 'tag-args').unlink()
        for force in ('', '--force'):
            for attempt in range(2):
                with self.subTest(force=force, attempt=attempt):
                    result = subprocess.run(['bash', '-c', shell], env={**env, 'PROBE_FAIL': '1', 'TEST_FORCE': force}, capture_output=True, text=True)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn('existing image tag was not changed', result.stderr)
                    self.assertFalse((self.root / 'tag-args').exists())
                    self.assertEqual(list((fake_repo / '.build').iterdir()), [])
        timed_out = subprocess.run(['bash', '-c', shell], env={**env, 'PROBE_TIMEOUT': '1'}, capture_output=True, text=True)
        self.assertNotEqual(timed_out.returncode, 0)
        self.assertFalse((self.root / 'tag-args').exists())
        cleanup_calls = (self.root / 'container-cleanup').read_text().splitlines()
        self.assertEqual(cleanup_calls, ['stop --time=5 ' + '0' * 63 + '1', 'rm ' + '0' * 63 + '1'])
        self.assertEqual(list((fake_repo / '.build').iterdir()), [])
        cleanup_failed = subprocess.run(['bash', '-c', shell], env={**env, 'PROBE_TIMEOUT': '1', 'CLEANUP_FAIL': '1'}, capture_output=True, text=True)
        self.assertNotEqual(cleanup_failed.returncode, 0)
        self.assertIn('could not stop disposable Antigravity probe ' + '0' * 63 + '1', cleanup_failed.stderr)
        self.assertIn('could not remove disposable Antigravity probe ' + '0' * 63 + '1', cleanup_failed.stderr)
        for attempt in range(2):
            with self.subTest(existing_image_probe_failure=attempt):
                failed_existing = subprocess.run(['bash', '-c', shell], env={**env, 'TEST_ACTION': 'existing', 'PROBE_FAIL': '1'}, capture_output=True, text=True)
                self.assertNotEqual(failed_existing.returncode, 0)
                self.assertFalse((self.root / 'tag-args').exists())
        valid_existing = subprocess.run(['bash', '-c', shell], env={**env, 'TEST_ACTION': 'existing'}, capture_output=True, text=True)
        self.assertEqual(valid_existing.returncode, 0, valid_existing.stderr)
        self.assertFalse((self.root / 'tag-args').exists())
        (self.root / 'inspected').unlink(missing_ok=True)
        changed = subprocess.run(['bash', '-c', shell], env={**env, 'TEST_ACTION': 'existing', 'IMAGE_CHANGED': '1'}, capture_output=True, text=True)
        self.assertNotEqual(changed.returncode, 0)
        self.assertIn('image tag changed during validation', changed.stderr)
        receipt = self.root / 'state/verified-images' / ('0' * 64)
        self.assertEqual(receipt.stat().st_mode & 0o777, 0o600)
        receipt.unlink()
        (self.root / 'run-args').unlink(missing_ok=True)
        unverified = subprocess.run(['bash', '-c', shell], env={**env, 'TEST_ACTION': 'existing'}, capture_output=True, text=True)
        self.assertNotEqual(unverified.returncode, 0)
        self.assertIn('no local verification receipt', unverified.stderr)
        self.assertFalse((self.root / 'run-args').exists())
        receipt.write_text('corrupt\n')
        receipt.chmod(0o600)
        corrupted = subprocess.run(['bash', '-c', shell], env={**env, 'TEST_ACTION': 'existing'}, capture_output=True, text=True)
        self.assertNotEqual(corrupted.returncode, 0)
        self.assertFalse((self.root / 'run-args').exists())
        receipt.unlink()
        receipt.symlink_to(self.archive)
        symlinked = subprocess.run(['bash', '-c', shell], env={**env, 'TEST_ACTION': 'existing'}, capture_output=True, text=True)
        self.assertNotEqual(symlinked.returncode, 0)
        self.assertFalse((self.root / 'run-args').exists())


    def test_install_pins_the_verified_image_before_installing_the_units(self):
        install = (Path(__file__).resolve().parents[1] / 'scripts' / 'install.sh').read_text()
        checked = install.index('wtb_check_settings "$WTB_VERIFIED_IMAGE_ID"')
        pinned = install.index('wtb_pin_image "$WTB_VERIFIED_IMAGE_ID"')
        installed = install.index('ql_install_files "$WORK/out"')
        pulled = install.index('ql_pull_images "$WORK/out"')
        self.assertLess(checked, pinned)
        self.assertLess(pinned, installed)
        self.assertLess(pinned, pulled)

    def pin_run(self, image_id, **extra_env):
        repo = Path(__file__).resolve().parents[1]
        install = (repo / 'scripts' / 'install.sh').read_text()
        start = install.index('wtb_pin_image() {')
        end = install.index('\n# ---- 1. host preflight', start)
        work = self.root / 'work'
        if not work.exists():
            (work / 'src').mkdir(parents=True)
            (work / 'out').mkdir()
            for pattern in ('*.container', '*.volume', '*.network'):
                for unit in (repo / 'quadlet').glob(pattern):
                    shutil.copy2(unit, work / 'src')
        fake_bin = self.root / 'pin-bin'
        fake_bin.mkdir(exist_ok=True)
        podman = fake_bin / 'podman'
        podman.write_text('#!/bin/bash\nexit 1\n')  # no podman secret exists, so no Secret= lines
        podman.chmod(0o755)
        shell = '''set -euo pipefail
source "$LIB"
source "$REPO/scripts/render-args.sh"
ql_info() { :; }
ql_die() { printf '%s\\n' "$*" >&2; exit 1; }
ql_dryrun() { printf '%s\\n' "$*" >> "$TEST_ROOT/dryrun-calls"; [[ ${DRYRUN_FAIL:-0} != 1 ]]; }
RENDER_ENV=$REPO/config/woowtechbot.env.example
QL_ENV_MODE_CHECK=0 ql_env_load "$RENDER_ENV"
if [[ ! -e $WORK/out/woowtechbot.container ]]; then
  RENDER_ARGS=()
  render_args "$RENDER_ENV"
  ql_render "$WORK/src" "$RENDER_ENV" "$REPO/quadlet/render-vars" "$WORK/out" "${RENDER_ARGS[@]}"
fi
''' + install[start:end] + '\nwtb_pin_image "$PIN_ID"\n'
        env = {**os.environ, 'LIB': str(repo / 'scripts/lib/quadlet-lib.sh'), 'REPO': str(repo),
               'WORK': str(work), 'TEST_ROOT': str(self.root), 'PIN_ID': image_id,
               'PATH': str(fake_bin) + ':' + os.environ['PATH'], **extra_env}
        return subprocess.run(['bash', '-c', shell], env=env, capture_output=True, text=True), work

    def test_pin_replaces_the_rendered_unit_with_the_verified_image_id(self):
        image_id = 'ab' + '0' * 61 + '7'
        before_run, work = self.pin_run('')  # an empty ID is refused; this also renders the tag form once
        self.assertNotEqual(before_run.returncode, 0)
        self.assertIn('the verified image ID is invalid', before_run.stderr)
        unit = work / 'out' / 'woowtechbot.container'
        tag_form = unit.read_text()
        self.assertRegex(tag_form, r'(?m)^Image=localhost/woowtechbot-podman:\S+$')
        for bad in ('sha256:' + image_id, image_id.upper(), image_id[:-1], image_id + '0', '../' + image_id):
            with self.subTest(bad=bad):
                refused, _ = self.pin_run(bad)
                self.assertNotEqual(refused.returncode, 0)
                self.assertIn('the verified image ID is invalid', refused.stderr)
                self.assertEqual(unit.read_text(), tag_form)
                self.assertFalse((work / 'out-pinned').exists())
        failed, _ = self.pin_run(image_id, DRYRUN_FAIL='1')
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn('failed the Quadlet dry-run; nothing was installed', failed.stderr)
        self.assertEqual(unit.read_text(), tag_form, 'a failed dry-run must leave the first render in place')
        self.assertFalse((work / 'out-pinned').exists(), 'a failed dry-run must not leave its directory behind')
        done, _ = self.pin_run(image_id)
        self.assertEqual(done.returncode, 0, done.stderr)
        pinned_text = unit.read_text()
        self.assertIn('Image=sha256:' + image_id + '\n', pinned_text)
        self.assertNotIn('Image=localhost/', pinned_text)
        changed = [line for line in pinned_text.splitlines() if line not in tag_form.splitlines()]
        self.assertEqual(changed, ['Image=sha256:' + image_id], 'only the Image= line may change')
        self.assertEqual(len(pinned_text.splitlines()), len(tag_form.splitlines()))
        self.assertFalse((work / 'out-pinned').exists())
        self.assertEqual(sorted(path.name for path in (work / 'out').iterdir()),
                         ['woowtechbot-data.volume', 'woowtechbot.container', 'woowtechbot.network'])
        calls = (self.root / 'dryrun-calls').read_text().splitlines()
        self.assertEqual(len(calls), 2, 'refused IDs never reach the dry-run; only the failed and the final run do')
        for call in calls:
            self.assertIn('--verify', call)
            self.assertTrue(call.startswith(str(work / 'out-pinned')))


if __name__ == '__main__':
    unittest.main()
