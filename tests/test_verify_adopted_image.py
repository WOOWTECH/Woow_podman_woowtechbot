#!/usr/bin/env python3
"""Tests for scripts/verify-adopted-image.py: the checks install.sh --adopt-image makes on a prebuilt image."""
import copy
import hashlib
import importlib.util
import io
import json
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from adopt_image_helpers import (IMAGE_ID, REPO, RUNTIME, SCRIPT, VERSION, WRAPPER, WRAPPER_SOURCE, base_layers,
                                 checkout_image_members, inspect_documents, load_verifier, member, runtime_members,
                                 tar_bytes)

module = load_verifier()
TEST_FILES = {'agy_acp_server.par': (3, hashlib.sha256(b'abc').hexdigest()),
              'localharness_external': (4, hashlib.sha256(b'defg').hexdigest())}


def documents():
    return inspect_documents(module.BASE_IMAGE)


def check(members, top=RUNTIME, files=None, dirs=frozenset(), **kwargs):
    data = members if isinstance(members, bytes) else tar_bytes(members)
    return module.check_tree(io.BytesIO(data), top, TEST_FILES if files is None else files, dirs, **kwargs)


class ConfigChecks(unittest.TestCase):
    def check(self, docs, **overrides):
        arguments = {'image_id': IMAGE_ID, 'version': VERSION, 'base_image': module.BASE_IMAGE}
        arguments.update(overrides)
        return module.check_config(docs, **arguments)

    def test_the_pinned_base_matches_the_recorded_layers(self):
        layers = base_layers()
        self.assertEqual(len(layers), module.BASE_LAYER_COUNT)
        self.assertEqual(module.chain_id(layers), module.BASE_CHAIN_ID)

    def test_chain_id_follows_the_oci_image_spec(self):
        a, b, c = ('sha256:' + ch * 64 for ch in 'abc')
        ab = 'sha256:' + hashlib.sha256((a + ' ' + b).encode()).hexdigest()
        abc = 'sha256:' + hashlib.sha256((ab + ' ' + c).encode()).hexdigest()
        self.assertEqual(module.chain_id([a]), a)
        self.assertEqual(module.chain_id([a, b]), ab)
        self.assertEqual(module.chain_id([a, b, c]), abc)

    def test_accepts_the_image_this_checkout_would_build(self):
        self.check(documents())

    def test_core_label_is_required_when_pinned(self):
        if not module.CORE_SHA256:
            self.skipTest('legacy release without a core pin')
        for value in (None, '0' * 64):
            docs = documents()
            labels = docs[0]['Config']['Labels']
            if value is None:
                del labels['io.woowtech.core.sha256']
            else:
                labels['io.woowtech.core.sha256'] = value
            with self.subTest(value=value), self.assertRaisesRegex(module.VerifyError, 'unexpected application core'):
                self.check(docs)

    def test_rejects_every_mismatch(self):
        def edit(path, value):
            def apply(docs):
                target = docs[0]
                for key in path[:-1]:
                    target = target[key]
                if value is KeyError:
                    del target[path[-1]]
                else:
                    target[path[-1]] = value
            return apply

        def layers(new):
            return lambda docs: docs[0]['RootFS'].__setitem__('Layers', new)

        def replace_layer(docs):
            docs[0]['RootFS']['Layers'][module.BASE_LAYER_COUNT - 1] = 'sha256:' + '9' * 64

        def env(new):
            return lambda docs: docs[0]['Config'].__setitem__('Env', new)

        cases = [
            ('another version', edit(['Config', 'Labels', 'org.opencontainers.image.version'], '0.0.0-1'),
             r'label org\.opencontainers\.image\.version'),
            ('no app label', edit(['Config', 'Labels', 'io.woowtech.app'], KeyError), r'label io\.woowtech\.app'),
            ('other app', edit(['Config', 'Labels', 'io.woowtech.app'], 'other'), r'label io\.woowtech\.app'),
            ('another base label', edit(['Config', 'Labels', 'io.woowtech.base-image'], 'sha256:' + '1' * 64),
             r'label io\.woowtech\.base-image'),
            ('not linux', edit(['Os'], 'windows'), r'linux/amd64'),
            ('not amd64', edit(['Architecture'], 'arm64'), r'linux/amd64'),
            ('another image', edit(['Id'], 'cd' + '0' * 62), r'image ID'),
            ('another entrypoint', edit(['Config', 'Entrypoint'], ['/bin/sh']), r'Entrypoint'),
            ('another command', edit(['Config', 'Cmd'], ['node', '/evil.cjs']), r'Cmd'),
            ('another user', edit(['Config', 'User'], 'maus'), r'User'),
            ('runtime directory not first on PATH', env(['PATH=/usr/bin:/opt/woowtechbot-antigravity']), r'PATH'),
            ('no PATH', env(['NODE_ENV=production']), r'PATH'),
            ('no edition version', env(['PATH=/opt/woowtechbot-antigravity:/usr/bin']), r'OMB_EDITION_VERSION is not set'),
            ('the HA add-on\'s edition version', env(['PATH=/opt/woowtechbot-antigravity:/usr/bin', 'OMB_EDITION_VERSION=0.1.8']),
             r'OMB_EDITION_VERSION is 0\.1\.8, expected'),
            ('an edition version overridden later', env(['PATH=/opt/woowtechbot-antigravity:/usr/bin',
                                                         'OMB_EDITION_VERSION=' + VERSION, 'OMB_EDITION_VERSION=9.9.9']),
             r'OMB_EDITION_VERSION is 9\.9\.9'),
            ('a base layer replaced', replace_layer, r'base layers'),
            ('the last base layer replaced', layers(base_layers()[:-1] + ['sha256:' + '8' * 64]), r'base layers'),
            ('fewer layers than the base', layers(base_layers()[:-1]), r'base layers'),
            ('a squashed image', layers(['sha256:' + '7' * 64]), r'base layers'),
            ('no layer added to the base', layers(base_layers()), r'adds no layers'),
            ('layers are not hashes', layers(['nope'] * 91), r'layer list'),
            ('layers missing', edit(['RootFS', 'Layers'], KeyError), r'layer list'),
            ('not a layer image', edit(['RootFS', 'Type'], 'other'), r'layer list'),
        ]
        for name, change, pattern in cases:
            with self.subTest(name):
                docs = copy.deepcopy(documents())
                change(docs)
                with self.assertRaisesRegex(module.VerifyError, pattern):
                    self.check(docs)

    def test_needs_exactly_one_document(self):
        for name, docs in (('none', []), ('two', documents() * 2), ('an object', documents()[0]), ('text', 'x'),
                           ('a number inside', [1])):
            with self.subTest(name), self.assertRaisesRegex(module.VerifyError, 'exactly one image'):
                self.check(docs)

    def test_refuses_when_the_checkout_and_the_verifier_pin_different_bases(self):
        with self.assertRaisesRegex(module.VerifyError, 'base pin'):
            self.check(documents(), base_image='sha256:' + '1' * 64)

    def test_refuses_a_malformed_image_id_argument(self):
        for bad in ('', 'sha256:' + IMAGE_ID, IMAGE_ID.upper(), IMAGE_ID[:-1]):
            with self.subTest(bad), self.assertRaisesRegex(module.VerifyError, 'image ID'):
                self.check(documents(), image_id=bad)


class TreeChecks(unittest.TestCase):
    def test_accepts_the_exact_tree(self):
        check(runtime_members(), executable=True)

    def test_accepts_nested_directories_that_are_expected(self):
        members = [member(WRAPPER, 'dir'), member(WRAPPER + '/a.cjs', data=b'abc', mode=0o644),
                   member(WRAPPER + '/brand', 'dir'), member(WRAPPER + '/brand/x.png', data=b'defg', mode=0o644)]
        files = {'a.cjs': TEST_FILES['agy_acp_server.par'], 'brand/x.png': TEST_FILES['localharness_external']}
        check(members, top=WRAPPER, files=files, dirs={'brand'})

    def test_rejects_content_that_differs(self):
        for name, data in (('same size', b'abd'), ('longer', b'abcd'), ('shorter', b'ab'), ('empty', b'')):
            with self.subTest(name):
                with self.assertRaisesRegex(module.VerifyError, r'agy_acp_server\.par: (SHA-256|size)'):
                    check(runtime_members(first=data), executable=True)
        with self.subTest('the second file'), self.assertRaisesRegex(module.VerifyError, r'localharness_external: SHA-256'):
            check(runtime_members(second=b'defh'), executable=True)

    def test_rejects_missing_extra_and_nested_entries(self):
        good = runtime_members()
        cases = {
            'missing file': (good[:2], r'localharness_external: missing'),
            'extra file': (good + [member(RUNTIME + '/extra', data=b'x')], r'extra: unexpected'),
            'extra directory': (good + [member(RUNTIME + '/sub', 'dir')], r'sub: unexpected'),
            'nested file': (good + [member(RUNTIME + '/sub/deep', data=b'x')], r'sub/deep: unexpected'),
            'another top directory': (good + [member('etc/passwd', data=b'x')], r'etc/passwd: unsafe path'),
        }
        for name, (members, pattern) in cases.items():
            with self.subTest(name), self.assertRaisesRegex(module.VerifyError, pattern):
                check(members, executable=True)

    def test_rejects_anything_but_regular_files_and_directories(self):
        for kind, extra in (('symlink', {'linkname': '/etc/passwd'}),
                            ('hardlink', {'linkname': RUNTIME + '/localharness_external'}), ('fifo', {})):
            with self.subTest(kind):
                members = runtime_members()
                members[1] = member(RUNTIME + '/agy_acp_server.par', kind, **extra)
                with self.assertRaisesRegex(module.VerifyError, 'regular file'):
                    check(members, executable=True)

    def test_rejects_unsafe_and_repeated_names(self):
        for name in ('/' + RUNTIME + '/agy_acp_server.par', RUNTIME + '/../agy_acp_server.par',
                     RUNTIME + '/./agy_acp_server.par', RUNTIME + '//agy_acp_server.par'):
            with self.subTest(name):
                members = runtime_members()
                members[1] = member(name, data=b'abc')
                with self.assertRaisesRegex(module.VerifyError, 'unsafe path'):
                    check(members, executable=True)
        with self.subTest('the same file twice'), self.assertRaisesRegex(module.VerifyError, 'twice'):
            check(runtime_members() + [member(RUNTIME + '/agy_acp_server.par', data=b'abc')], executable=True)
        with self.subTest('the directory twice'), self.assertRaisesRegex(module.VerifyError, 'twice'):
            check([member(RUNTIME, 'dir')] + runtime_members(), executable=True)

    def test_rejects_permissions_and_owners_the_app_could_abuse(self):
        cases = {
            'setuid': dict(mode=0o4755),
            'setgid': dict(mode=0o2755),
            'sticky': dict(mode=0o1755),
            'group writable': dict(mode=0o775),
            'world writable': dict(mode=0o757),
            'unreadable for others': dict(mode=0o700),
            'not executable': dict(mode=0o644),
            'owned by the app user': dict(uid=1000),
            'group owned by the app user': dict(gid=1000),
        }
        for name, change in cases.items():
            with self.subTest(name):
                members = runtime_members()
                members[1] = member(RUNTIME + '/agy_acp_server.par', data=b'abc', **change)
                with self.assertRaisesRegex(module.VerifyError, r'permissions|owner'):
                    check(members, executable=True)
        with self.subTest('a writable directory'), self.assertRaisesRegex(module.VerifyError, r'permissions'):
            check([member(RUNTIME, 'dir', mode=0o777)] + runtime_members()[1:], executable=True)
        with self.subTest('a directory owned by the app user'), self.assertRaisesRegex(module.VerifyError, r'owner'):
            check([member(RUNTIME, 'dir', uid=1000)] + runtime_members()[1:], executable=True)

    def test_plain_files_need_no_execute_bit(self):
        members = [member(WRAPPER, 'dir'), member(WRAPPER + '/a.cjs', data=b'abc', mode=0o644)]
        check(members, top=WRAPPER, files={'a.cjs': TEST_FILES['agy_acp_server.par']})

    def test_rejects_streams_that_are_not_complete_archives(self):
        good = tar_bytes(runtime_members())
        for name, data in (('empty', b''), ('text', b'not a tar archive' * 100), ('cut in the first file', good[:1500]),
                           ('cut in a header', good[:700])):
            with self.subTest(name), self.assertRaisesRegex(module.VerifyError, r'tar|missing'):
                check(data, executable=True)

    def test_judges_the_declared_size_before_reading_any_content(self):
        info = member(RUNTIME + '/agy_acp_server.par')[0]
        info.size = 10 ** 12
        data = tar_bytes([member(RUNTIME, 'dir')])[:512] + info.tobuf(tarfile.PAX_FORMAT)
        with self.assertRaisesRegex(module.VerifyError, r'agy_acp_server\.par: size'):
            check(data, executable=True)


class WrapperExpectation(unittest.TestCase):
    def tree(self, root):
        (root / 'brand').mkdir()
        (root / 'entry.cjs').write_bytes(b'entry')
        (root / 'brand' / 'icon.png').write_bytes(b'\x89PNG')

    def test_reads_files_and_directories_of_the_checkout(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.tree(root)
            files, dirs = module.wrapper_expectation(root)
        self.assertEqual(files, {'entry.cjs': (5, hashlib.sha256(b'entry').hexdigest()),
                                 'brand/icon.png': (4, hashlib.sha256(b'\x89PNG').hexdigest())})
        self.assertEqual(dirs, {'brand'})

    def test_refuses_a_tree_it_cannot_describe(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.tree(root)
            (root / 'link').symlink_to('entry.cjs')
            with self.assertRaisesRegex(module.VerifyError, 'symbolic link|regular'):
                module.wrapper_expectation(root)
        with tempfile.TemporaryDirectory() as temp, self.assertRaisesRegex(module.VerifyError, 'no files'):
            module.wrapper_expectation(Path(temp))
        with self.assertRaisesRegex(module.VerifyError, 'directory'):
            module.wrapper_expectation(Path('/nonexistent-wrapper-source'))

    def test_the_real_checkout_tree_matches_an_image_made_from_it(self):
        members = checkout_image_members()
        files, dirs = module.wrapper_expectation(WRAPPER_SOURCE)
        self.assertIn('entry.cjs', files)
        self.assertIn('antigravity-check.cjs', files)
        check(members, top=WRAPPER, files=files, dirs=dirs)
        for index, (info, data) in enumerate(members):
            if not info.isreg():
                continue
            for how, changed_data in (('grown', data + b'\n'), ('flipped', data[:-1] + bytes([data[-1] ^ 1]))):
                with self.subTest(info.name, how=how):
                    changed = list(members)
                    changed[index] = member(info.name, data=changed_data, mode=0o644)
                    with self.assertRaisesRegex(module.VerifyError, 'size|SHA-256'):
                        check(changed, top=WRAPPER, files=files, dirs=dirs)
        with self.assertRaisesRegex(module.VerifyError, 'evil.cjs: unexpected'):
            check(members + [member(WRAPPER + '/evil.cjs', data=b'x', mode=0o644)], top=WRAPPER, files=files, dirs=dirs)


class CommandLine(unittest.TestCase):
    def run_script(self, *arguments, stdin=b''):
        return subprocess.run([sys.executable, '-I', str(SCRIPT), *arguments], input=stdin, capture_output=True)

    def config_arguments(self, **overrides):
        values = {'--image-id': IMAGE_ID, '--version': VERSION, '--base-image': module.BASE_IMAGE}
        values.update(overrides)
        return ['config', *[part for pair in values.items() for part in pair]]

    def test_config_passes_and_says_so(self):
        result = self.run_script(*self.config_arguments(), stdin=json.dumps(documents()).encode())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b'config ok', result.stdout)

    def test_config_failure_exits_1_with_one_line_on_stderr(self):
        result = self.run_script(*self.config_arguments(**{'--version': '0.0.0-1'}),
                                 stdin=json.dumps(documents()).encode())
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, b'')
        lines = result.stderr.decode().splitlines()
        self.assertEqual(len(lines), 1, lines)
        self.assertIn('org.opencontainers.image.version', lines[0])

    def test_config_refuses_text_that_is_not_json(self):
        result = self.run_script(*self.config_arguments(), stdin=b'not json')
        self.assertEqual(result.returncode, 1)
        self.assertIn(b'JSON', result.stderr)

    def test_runtime_refuses_files_that_are_not_googles(self):
        result = self.run_script('runtime', stdin=tar_bytes(runtime_members()))
        self.assertEqual(result.returncode, 1)
        self.assertIn(b'agy_acp_server.par', result.stderr)

    def test_runtime_passes_with_the_pinned_files(self):
        out = io.StringIO()
        with patch.object(module, 'RUNTIME_FILES', TEST_FILES), patch('sys.stdout', out):
            status = module.main(['runtime'], stdin=io.BytesIO(tar_bytes(runtime_members())))
        self.assertEqual(status, 0)
        self.assertIn('runtime ok', out.getvalue())

    def test_wrapper_passes_for_an_image_made_from_this_checkout(self):
        result = self.run_script('wrapper', str(WRAPPER_SOURCE), stdin=tar_bytes(checkout_image_members()))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b'wrapper ok', result.stdout)

    def test_wrapper_refuses_a_changed_file(self):
        members = checkout_image_members()
        index = next(i for i, (info, _) in enumerate(members) if info.name.endswith('/entry.cjs'))
        members[index] = member(members[index][0].name, data=members[index][1] + b'//', mode=0o644)
        result = self.run_script('wrapper', str(WRAPPER_SOURCE), stdin=tar_bytes(members))
        self.assertEqual(result.returncode, 1)
        self.assertIn(b'entry.cjs', result.stderr)

    def test_usage_errors_exit_2(self):
        for arguments in ([], ['nothing'], ['config'], ['config', '--image-id', IMAGE_ID], ['runtime', 'extra'],
                          ['wrapper'], ['wrapper', 'a', 'b']):
            with self.subTest(arguments):
                self.assertEqual(self.run_script(*arguments).returncode, 2)


class StayInStepWithTheRest(unittest.TestCase):
    """The pins here repeat facts that live elsewhere in the repo: a change there must break a test here."""

    def containerfile(self):
        return (REPO / 'image' / 'Containerfile').read_text()

    def test_google_files_are_the_ones_prepare_antigravity_extracts(self):
        prepare_spec = importlib.util.spec_from_file_location('prepare_antigravity', REPO / 'scripts' / 'prepare-antigravity.py')
        prepare = importlib.util.module_from_spec(prepare_spec)
        prepare_spec.loader.exec_module(prepare)
        self.assertEqual({name: size for name, (size, _) in module.RUNTIME_FILES.items()}, prepare.MEMBERS)

    def test_google_file_hashes_are_the_ones_the_containerfile_checks(self):
        text = self.containerfile()
        for name, (_, digest) in module.RUNTIME_FILES.items():
            self.assertRegex(digest, r'^[0-9a-f]{64}$')
            self.assertIn(f"'{digest}  /opt/woowtechbot-antigravity/{name}'", text)

    def test_base_pin_is_the_one_in_common_sh_and_the_containerfile(self):
        common = (REPO / 'scripts' / 'common.sh').read_text()
        self.assertIn(f'WTB_BASE_IMAGE={module.BASE_IMAGE}\n', common)
        self.assertIn(f"test \"$BASE_IMAGE\" = '{module.BASE_IMAGE}'", self.containerfile())

    def test_start_command_and_path_are_the_ones_the_containerfile_sets(self):
        text = self.containerfile()
        self.assertIn('CMD ' + json.dumps(module.CMD), text)
        self.assertIn('ENV PATH="/opt/woowtechbot-antigravity:${PATH}"', text)
        self.assertIn('ENV OMB_EDITION_VERSION="${WTB_VERSION}"', text)

    def test_directories_are_the_ones_the_containerfile_fills(self):
        text = self.containerfile()
        for name in module.RUNTIME_FILES:
            self.assertIn(f'/opt/{module.RUNTIME_DIR}/{name}', text)
        self.assertIn(f'COPY rootfs/opt/{module.WRAPPER_DIR}/ /opt/{module.WRAPPER_DIR}/', text)

    def test_labels_are_the_ones_the_containerfile_sets(self):
        text = self.containerfile()
        for label in ('io.woowtech.app="woowtechbot"', 'org.opencontainers.image.version="${WTB_VERSION}"',
                      'io.woowtech.base-image="${BASE_IMAGE}"'):
            self.assertIn(label, text)


if __name__ == '__main__':
    unittest.main()
