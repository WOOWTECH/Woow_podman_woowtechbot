#!/usr/bin/env python3
"""woowtechbot specifics of the Cockpit settings page (config/settings.json), next to tests/test_app_settings.py.

  manifest   every env key it writes is a setting of config/woowtechbot.env.example, every credential is one of
             the optional podman secrets of scripts/common.sh (WTB_SECRETS), and nothing else
  entry      a value the page accepts is one the container entry (image/.../entry.cjs, with the add-on test
             doubles of tests/fixtures/addon) accepts too: a runtime setting is applied by a plain restart, and
             a value the entry refuses would stop the bot with exit 78 (RestartPreventExitStatus=78)
  secrets    clearing a credential on the page leaves a placeholder secret (io.woowtech.placeholder=true; the
             engine never deletes one): render_args, install.sh's settings check and scripts/secret.sh list
             treat it as unset, so it is never mounted or offered to the app as a credential
  install    --restart (the page passes it: a replaced secret changes no unit and no env line) and
             ~/.config/woowtechbot/package-dir, which the Cockpit page uses to find this checkout

Run: python3 tests/test_settings_woowtechbot.py  (stdlib; the entry checks need node and are skipped without it)
"""
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

# Importing the engine must not leave scripts/lib/__pycache__ in the checkout.
sys.dont_write_bytecode = True

REPO = Path(__file__).resolve().parent.parent
MANIFEST = json.loads((REPO / 'config/settings.json').read_text(encoding='utf-8'))
FIELDS = {field['key']: field for field in MANIFEST['fields']}
ENTRY = REPO / 'image/rootfs/opt/woowtechbot-podman/entry.cjs'
ADDON = REPO / 'tests/fixtures/addon'
NODE = shutil.which('node')
# Built from parts so the repo's credential scan (repo-checks.yml) never sees a credential-shaped literal.
RELAY_TOKEN = 'wtbha1.' + '12345678-1234-1234-1234-123456789abc.' + 'a' * 43
ODOO_URL = 'https://odoo.example.com/' + 'private_' + 'abc' + '/mcp'
PUSH_CREDENTIAL = 'A' * 43


def load_engine():
    spec = importlib.util.spec_from_file_location('woow_app_settings_for_woowtechbot', REPO / 'scripts/lib/woow_app_settings.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ENGINE = load_engine()
NORMALIZED = {field['key']: field for field in ENGINE.validate_manifest(MANIFEST)['fields']}


def example_env():
    env = {}
    for line in (REPO / 'config/woowtechbot.env.example').read_text(encoding='utf-8').splitlines():
        match = re.fullmatch(r'([A-Za-z_][A-Za-z0-9_]*)=(.*)', line)
        if match:
            env[match.group(1)] = match.group(2)
    return env


def page_text(key, value):
    """The env text the page stores for `value`, or None when the page refuses it."""
    field = NORMALIZED[key]
    try:
        checked = ENGINE.normalize(field, value, reserved=frozenset(), outside=frozenset())
    except ENGINE.Refusal:
        return None
    return ENGINE.encode(field, checked)


CHECK_JS = r"""'use strict';
// For each case: null when entry.cjs accepts the settings, else its problem text.
const [entryPath, addonDir] = process.argv.slice(2);
const entry = require(entryPath);
const cases = JSON.parse(require('fs').readFileSync(0, 'utf8'));
process.stdout.write(JSON.stringify(cases.map(({ env, secrets }) => {
  try {
    const options = entry.buildOptions(env, name => (secrets || {})[name] || '');
    entry.turnsMaxRunning(env);
    entry.serverName(env);
    entry.validateWithAddon(options, addonDir);
    return null;
  } catch (error) {
    if (!(error instanceof entry.ConfigError)) throw error;
    return error.message;
  }
})));
"""


class Manifest(unittest.TestCase):
    def test_env_keys_are_settings_of_the_example(self):
        example = example_env()
        for field in NORMALIZED.values():
            for name in field['env']:
                self.assertIn(name, example, f'{field["key"]} writes {name}, which the example does not define')
                self.assertTrue(name.startswith('WTB_') or name == 'TZ', f'{name} is not a container setting')

    def test_every_optional_credential_and_only_those(self):
        common = (REPO / 'scripts/common.sh').read_text(encoding='utf-8')
        listed = re.search(r'WTB_SECRETS=\(([^)]*)\)', common).group(1).split()
        secrets = [f['storage']['name'] for f in NORMALIZED.values() if f['storage']['kind'] == 'podman_secret']
        self.assertEqual(sorted(secrets), sorted(listed))
        for field in NORMALIZED.values():
            if field['type'] == 'password':
                self.assertEqual(field['storage']['kind'], 'podman_secret', field['key'])
                # Secret= lines are rendered by install.sh, and a cleared one must be dropped again
                self.assertEqual((field['apply'], field['clearable']), ('install', True), field['key'])

    def test_every_setting_is_optional(self):
        # 0.1.9 (owner, 12-28): no field is required; empty uses the default, a half-filled feature stays off
        self.assertEqual([f['key'] for f in NORMALIZED.values() if f['required']], [])
        for field in NORMALIZED.values():
            self.assertRegex(field['description'], r'^選填', field['key'])
            self.assertNotIn('檢查不通過時服務不會重新啟動', field['description'], field['key'])

    def test_installer_knobs_and_tunnel_tokens_stay_out(self):
        written = {name for f in NORMALIZED.values() for name in f['env']}
        self.assertFalse({n for n in written if n.startswith('WOOW_')}, 'ports, binds and limits are platform-owned')
        self.assertNotIn('WTB_FIRST_ADMIN_EMAIL', written)
        self.assertFalse([f for f in NORMALIZED.values() if 'tunnel' in f['storage'].get('name', '')])

    def test_settings_the_entry_checks_against_others_run_the_installer(self):
        # The installer checks every setting in a throwaway container before it replaces the running one; a
        # plain restart does not. Only settings the entry checks on their own may be runtime.
        runtime = sorted(f['key'] for f in NORMALIZED.values() if f['apply'] == 'runtime')
        self.assertEqual(runtime, ['llm_gw_max_tokens', 'server_name', 'timezone', 'turns_max_running'])
        self.assertEqual(MANIFEST['install']['argv'], ['scripts/install.sh', '--restart'])


@unittest.skipIf(NODE is None, 'node is not installed')
class EntryAgreement(unittest.TestCase):
    def entry(self, cases):
        with tempfile.TemporaryDirectory(prefix='settings-entry.') as temp:
            script = Path(temp) / 'check.cjs'
            script.write_text(CHECK_JS, encoding='utf-8')
            result = subprocess.run([NODE, str(script), str(ENTRY), str(ADDON)], input=json.dumps(cases),
                                    capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def agree(self, key, values, context=None, secrets=None, refused=()):
        """Every value the page accepts passes the entry with `context`; `refused` must be refused by the page."""
        field = NORMALIZED[key]
        cases, shown = [], []
        for value in values:
            text = page_text(key, value)
            if text is None:
                continue
            env = {**example_env(), **(context or {})}
            for name in field['env']:
                env[name] = text
            cases.append({'env': env, 'secrets': secrets or {}})
            shown.append(value)
        self.assertTrue(cases, f'{key}: the page refused every sample')
        for value, problem in zip(shown, self.entry(cases)):
            self.assertIsNone(problem, f'{key}={value!r}: the page accepts it, the entry refuses it')
        for value in refused:
            self.assertIsNone(page_text(key, value), f'{key}={value!r}: the page must refuse it')

    def test_the_example_itself_passes(self):
        self.assertEqual(self.entry([{'env': example_env(), 'secrets': {}}]), [None])

    def test_runtime_settings(self):
        long_name = '伺服器' * 21 + 'ab'  # 65 characters
        self.agree('server_name', ['WOOWTECH 辦公室', '', 'x' * 64, 'bot-1 (lab)', '伺服器' * 21 + 'a'],
                   refused=[long_name, 'bot' + chr(0x1F600), 'a\tb', 'a' + chr(0x202E)])
        self.agree('turns_max_running', ['auto', '1', '9', '10', '59', '64', '3', ''],
                   refused=['0', '65', '007', '-1', 'Auto', '3.5', '100'])
        self.agree('timezone', [o['value'] for o in NORMALIZED['timezone']['options']] + [''], refused=['Mars/Base'])
        self.agree('llm_gw_max_tokens', [1, 4096, 32000, 1000000], refused=[0, 1000001, 1.5, True])

    def test_installer_settings_in_a_consistent_context(self):
        self.agree('public_url', ['https://bot.example.com', 'http://192.168.1.20:18799', 'https://bot.example.com/',
                                  'http://[fd7a:115c:a1e0::1]:18799', 'http://localhost:18799', ''],
                   refused=['bot.example.com', 'https://bot.example.com/app', 'https://u:p@bot.example.com',
                            'https://bot.example.com?x=1', 'ftp://bot.example.com', 'https://bot.example.com:0'])
        self.agree('published_url', ['https://bot-apps.example.net', 'https://apps.example.org:8443/', ''],
                   context={'WTB_PUBLIC_URL': 'https://bot.example.com'},
                   refused=['http://bot-apps.example.net', 'https://bot-apps.example.net/x'])
        self.agree('llm_gw_upstream', ['https://models.example.com/v1', 'http://litellm:4000', 'http://10.0.0.5:4000/v1'],
                   context={'WTB_LLM_GW_ENABLED': 'true'},
                   refused=['https://key@models.example.com/v1', 'https://models.example.com/v1?key=1',
                            'models.example.com', 'https://models.example.com/#x'])
        self.agree('signin_relay_url', ['https://odoo.example.com/api/woowtechbot/signin-mail',
                                        'https://mail.example.com:8443/api/woowtechbot/signin-mail'],
                   secrets={'woowtechbot-signin-relay-token': RELAY_TOKEN},
                   refused=['http://odoo.example.com/api/woowtechbot/signin-mail', 'https://odoo.example.com/',
                            'https://odoo.example.com/api/woowtechbot/signin-mail?x=1'])
        self.agree('android_push_relay_url', ['https://push.example.com/v1/android-push',
                                              'https://push.example.com:8443/v1/android-push'],
                   context={'WTB_ANDROID_PUSH_ENABLED': 'true'},
                   secrets={'woowtechbot-android-push-credential': PUSH_CREDENTIAL},
                   refused=['http://push.example.com/v1/android-push', 'https://push.example.com/v1/android-push?a=1',
                            'https://u:p@push.example.com/v1/android-push'])

    def test_credentials(self):
        for key, name, good, bad in [
                ('apporo_odoo_mcp_url', 'woowtechbot-apporo-odoo-mcp-url', ODOO_URL,
                 ['http://odoo.example.com/private_abc/mcp', 'https://odoo.example.com/mcp', ODOO_URL + ' ']),
                ('woow_prod_odoo_mcp_url', 'woowtechbot-woow-prod-odoo-mcp-url', ODOO_URL, [ODOO_URL + '/x']),
                ('android_push_credential', 'woowtechbot-android-push-credential', PUSH_CREDENTIAL,
                 ['A' * 42, 'A' * 129, 'A' * 42 + '=']),
                ('signin_relay_token', 'woowtechbot-signin-relay-token', RELAY_TOKEN,
                 [RELAY_TOKEN[:-1], 'Bearer ' + RELAY_TOKEN, RELAY_TOKEN.upper()])]:
            with self.subTest(key):
                self.assertEqual(page_text(key, good), good)
                for value in bad:
                    self.assertIsNone(page_text(key, value), f'{key}: {value[:12]}... must be refused')
                env = example_env()
                if key == 'android_push_credential':
                    env.update(WTB_ANDROID_PUSH_ENABLED='true', WTB_ANDROID_PUSH_RELAY_URL='https://push.example.com/v1/android-push')
                if key == 'signin_relay_token':
                    env.update(WTB_SIGNIN_RELAY_URL='https://odoo.example.com/api/woowtechbot/signin-mail')
                self.assertEqual(self.entry([{'env': env, 'secrets': {name: good}}]), [None])


FAKE_PODMAN = r'''#!/bin/bash
# Fake podman: secrets from $FAKE_SECRETS ("name label" per line: real or placeholder); records every call.
printf '%s\n' "$*" >>"$FAKE_LOG"
if [[ $1 == secret && $2 == inspect ]]; then
  name=${!#}
  kind=$(awk -v n="$name" '$1 == n { print $2 }' "$FAKE_SECRETS")
  [[ -n $kind ]] || exit 125
  if [[ $* == *'--format'* ]]; then
    [[ $kind == placeholder ]] && echo true || echo
  else
    echo '[]'
  fi
  exit 0
fi
if [[ $1 == secret && $2 == exists ]]; then
  awk -v n="$3" '$1 == n { found = 1 } END { exit !found }' "$FAKE_SECRETS"
  exit
fi
exit 0
'''


class Placeholders(unittest.TestCase):
    """Bash against a fake podman: a placeholder never counts as a credential."""

    SECRETS = {'woowtechbot-signin-relay-token': 'real', 'woowtechbot-apporo-odoo-mcp-url': 'placeholder',
               'woowtechbot-android-push-credential': 'placeholder', 'woowtechbot-tunnel-token': 'placeholder',
               'woowtechbot-apps-tunnel-token': 'real'}

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='settings-placeholders.'))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        (self.root / 'bin').mkdir()
        podman = self.root / 'bin/podman'
        podman.write_text(FAKE_PODMAN, encoding='utf-8')
        podman.chmod(0o755)
        (self.root / 'secrets').write_text(''.join(f'{n} {k}\n' for n, k in self.SECRETS.items()), encoding='utf-8')
        self.log = self.root / 'podman.log'
        self.env = {'PATH': f'{self.root / "bin"}:/usr/bin:/bin', 'HOME': str(self.root / 'home'),
                    'XDG_RUNTIME_DIR': str(self.root / 'run'), 'LANG': 'C.UTF-8', 'REPO': str(REPO),
                    'FAKE_SECRETS': str(self.root / 'secrets'), 'FAKE_LOG': str(self.log),
                    'QL_STATE_ROOT': str(self.root / 'state')}

    def bash(self, body, *args):
        script = self.root / 'driver.sh'
        script.write_text('set -euo pipefail\n'
                          '. "$REPO/scripts/lib/quadlet-lib.sh"\n'
                          '. "$REPO/scripts/common.sh"\n'
                          '. "$REPO/scripts/render-args.sh"\n' + body, encoding='utf-8')
        return subprocess.run(['bash', str(script), *args], env=self.env, capture_output=True, text=True, timeout=60)

    def test_wtb_secret_present(self):
        result = self.bash('for s in "$@"; do if wtb_secret_present "$s"; then echo "$s set"; else echo "$s unset"; fi; done\n',
                           'woowtechbot-signin-relay-token', 'woowtechbot-apporo-odoo-mcp-url',
                           'woowtechbot-woow-prod-odoo-mcp-url')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.split('\n')[:3], ['woowtechbot-signin-relay-token set',
                                                         'woowtechbot-apporo-odoo-mcp-url unset',
                                                         'woowtechbot-woow-prod-odoo-mcp-url unset'])
        self.assertNotIn('--showsecret', self.log.read_text(), 'the value of a secret must never be read')

    def test_render_args_mounts_only_set_credentials(self):
        result = self.bash('QL_ENV_MODE_CHECK=0 ql_env_load "$REPO/config/woowtechbot.env.example"\n'
                           'RENDER_ARGS=()\nrender_args "$REPO/config/woowtechbot.env.example"\n'
                           'printf "%s\\n" "${RENDER_ARGS[@]}"\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = [line for line in result.stdout.splitlines() if 'Secret=' in line]
        self.assertEqual(lines, ['WTB_SECRET_LINES=Secret=woowtechbot-signin-relay-token,type=mount,uid=0,gid=0,mode=0400'])

    def test_render_args_with_every_value_empty_uses_the_defaults(self):
        empty = self.root / 'empty.env'
        empty.write_text(re.sub(r'(?m)^([A-Z][A-Z0-9_]*)=.*$', r'\1=',
                                (REPO / 'config/woowtechbot.env.example').read_text(encoding='utf-8')), encoding='utf-8')
        empty.chmod(0o600)
        blank = self.root / 'blank.env'
        blank.write_text('', encoding='utf-8')
        blank.chmod(0o600)
        for env_file in (empty, blank):
            result = self.bash(f'QL_ENV_MODE_CHECK=0 ql_env_load "{env_file}"\n'
                               f'RENDER_ARGS=()\nrender_args "{env_file}"\n'
                               'printf "%s\\n" "${RENDER_ARGS[@]}"\n')
            self.assertEqual(result.returncode, 0, result.stderr)
            args = dict(line.split('=', 1) for line in result.stdout.splitlines() if '=' in line and not line.startswith('Secret'))
            self.assertEqual(args['WTB_PUBLISH'], '127.0.0.1:18799', env_file)
            self.assertEqual(args['WTB_PUBLISH_PUBLISHED'], '', env_file)
            self.assertEqual((args['WOOW_WTB_MEMORY'], args['WOOW_WTB_CPUS'], args['WOOW_WTB_PIDS_LIMIT']), ('4g', '2', '4096'))
        example = {k: v for k, v in example_env().items() if k.startswith('WOOW_WTB_')}
        render = (REPO / 'scripts/render-args.sh').read_text(encoding='utf-8')
        defaults = dict(re.findall(r'\[(WOOW_WTB_[A-Z_]+)\]=(\S+?)[\s)]', render))
        self.assertEqual(defaults, example, 'the example shows the defaults an empty knob gets')

    def test_the_settings_check_mounts_only_set_credentials(self):
        install = (REPO / 'scripts/install.sh').read_text(encoding='utf-8')
        start = install.index('wtb_check_settings() {')
        end = install.index('\n# Verify the newly built image', start)
        result = self.bash(install[start:end] + '\n'
                           'dry=0 sets=() ENV_FILE=$REPO/config/woowtechbot.env.example\n'
                           'wtb_check_settings sha256:0000\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        run = [line for line in self.log.read_text().splitlines() if line.startswith('run ')]
        self.assertEqual(len(run), 1, run)
        mounts = re.findall(r'--secret (\S+)', run[0])
        self.assertEqual(mounts, ['woowtechbot-signin-relay-token,type=mount,uid=0,gid=0,mode=0400'])

    def test_secret_list_shows_a_placeholder_as_unset(self):
        result = subprocess.run(['bash', str(REPO / 'scripts/secret.sh'), 'list'], env=self.env, capture_output=True,
                                text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), [
            'set    signin-relay-token', 'unset  signin-access-client-secret', 'unset  apporo-odoo-mcp-url',
            'unset  woow-prod-odoo-mcp-url', 'unset  android-push-credential', 'unset  tunnel-token',
            'set    apps-tunnel-token'])

    def test_the_installer_starts_a_tunnel_only_for_a_set_token(self):
        install = (REPO / 'scripts/install.sh').read_text(encoding='utf-8')
        self.assertIn('wtb_secret_present "$t-token" || continue', install)
        self.assertNotIn('podman secret exists', install)


class InstallerWiring(unittest.TestCase):
    INSTALL = (REPO / 'scripts/install.sh').read_text(encoding='utf-8')

    def run_install(self, *arguments):
        with tempfile.TemporaryDirectory(prefix='settings-install.') as temp:
            root = Path(temp)
            (root / 'bin').mkdir()
            sentinel = root / 'bin/podman'
            sentinel.write_text('#!/bin/bash\necho "$*" >>"$SENTINEL"\nexit 99\n', encoding='utf-8')
            sentinel.chmod(0o755)
            env = {**os.environ, 'HOME': str(root), 'SENTINEL': str(root / 'called'), 'XDG_RUNTIME_DIR': str(root),
                   'QL_STATE_ROOT': str(root / 'state'), 'PATH': f'{root / "bin"}:{os.environ["PATH"]}'}
            result = subprocess.run(['bash', str(REPO / 'scripts/install.sh'), *arguments], env=env, capture_output=True,
                                    text=True, timeout=60, stdin=subprocess.DEVNULL)
            return result, (root / 'called').exists()

    def test_restart_is_an_option(self):
        result, called = self.run_install('--help')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('--restart', result.stdout)
        self.assertTrue(result.stdout.rstrip().endswith('apply -> health.'), 'the help shows the whole header')
        result, called = self.run_install('--restart', '--no-such-option')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('--no-such-option', result.stderr)
        self.assertNotIn('unknown option --restart', result.stderr)
        self.assertFalse(called)

    def test_restart_marks_the_bot_like_a_changed_setting(self):
        force = self.INSTALL.index('((force_restart == 0)) || restart=1')
        self.assertLess(self.INSTALL.index('app_env_changed && restart=1'), force)
        self.assertLess(force, self.INSTALL.index('((restart == 0)) || ql_mark_changed "$APP" woowtechbot.service'))

    def test_the_checkout_is_recorded_before_the_first_run_stops_for_review(self):
        recorded = self.INSTALL.index('\napp_record_package_dir\n')
        self.assertLess(self.INSTALL.index('ql_env_ensure "$ENV_EXAMPLE" "$ENV_FILE"'), recorded)
        self.assertLess(recorded, self.INSTALL.index('if [[ $QL_ENV_CREATED == 1 && $review == 1'))


class PackageDir(unittest.TestCase):
    def record(self, *, dry=False, make_dir=True):
        root = Path(tempfile.mkdtemp(prefix='settings-package-dir.'))
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        if make_dir:
            (root / 'home/.config/woowtechbot').mkdir(parents=True)
        script = root / 'driver.sh'
        script.write_text('set -euo pipefail\n. "$REPO/scripts/lib/quadlet-lib.sh"\n. "$REPO/scripts/common.sh"\n'
                          'app_record_package_dir\n', encoding='utf-8')
        env = {'PATH': '/usr/bin:/bin', 'HOME': str(root / 'home'), 'REPO': str(REPO), 'LANG': 'C.UTF-8'}
        if dry:
            env['QL_DRY_RUN'] = '1'
        result = subprocess.run(['bash', str(script)], env=env, capture_output=True, text=True, timeout=60)
        return result, root / 'home/.config/woowtechbot/package-dir'

    def test_records_the_checkout_privately(self):
        result, path = self.record()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(path.read_text(encoding='utf-8'), f'{REPO}\n')
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(sorted(p.name for p in path.parent.iterdir()), ['package-dir'])

    def test_dry_run_and_missing_settings_write_nothing(self):
        result, path = self.record(dry=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(path.exists())
        result, path = self.record(make_dir=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(path.parent.exists())


if __name__ == '__main__':
    unittest.main(verbosity=2)
