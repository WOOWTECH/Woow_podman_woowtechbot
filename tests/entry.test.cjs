'use strict';
// node --test tests/: entry.cjs with test doubles of the add-on modules (tests/fixtures/addon).
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const ADDON = path.join(__dirname, 'fixtures', 'addon');
const entry = require('../image/rootfs/opt/woowtechbot-podman/entry.cjs');
const { ConfigError } = entry;

const made = [];
function tmpdir(prefix) { const dir = fs.mkdtempSync(path.join(os.tmpdir(), prefix)); made.push(dir); return dir; }
test.after(() => { for (const dir of made) fs.rmSync(dir, { recursive: true, force: true }); });

// Settings removed in 0.1.14-1, with the kind of value an older env file may still hold. The relay token is
// built from parts so the repo's credential scan does not flag this fake one.
const TOKEN = ['wtbha1', '12345678-1234-1234-1234-123456789abc', 'A'.repeat(43)].join('.');
const RETIRED_ENV = {
  WTB_SIGNIN_RELAY_URL: 'https://relay.example.com/api/woowtechbot/signin-mail', WTB_SIGNIN_ACCESS_CLIENT_ID: 'abc.access',
  WTB_LLM_GW_MAX_TOKENS: '64000', WTB_LLM_GW_ENABLED: 'true', WTB_LLM_GW_UPSTREAM: 'https://llm.example.com/v1',
  WTB_ANDROID_PUSH_ENABLED: 'true', WTB_ANDROID_PUSH_RELAY_URL: 'https://push.example.com/v1/android-push',
};
const RETIRED_OPTIONS = ['signin_relay_url', 'signin_relay_token', 'signin_access_client_id', 'signin_access_client_secret',
  'llm_gw_max_tokens', 'llm_gw_enabled', 'llm_gw_upstream', 'android_push_enabled', 'android_push_relay_url',
  'android_push_credential', 'apporo_odoo_mcp_url', 'woow_prod_odoo_mcp_url'];

test('defaults give the HA add-on default options and leave the optional ones out', () => {
  // No llm_gw_max_tokens either: the add-on's launcher keeps its built-in 32000 for direct model connections.
  assert.deepEqual(entry.buildOptions({}), { public_url: '', ingress_origin: 'http://127.0.0.1' });
});

test('every setting maps to its add-on option', () => {
  const options = entry.buildOptions({
    WTB_PUBLIC_URL: 'https://bot.example.com', WTB_PUBLISHED_URL: 'https://apps.example.net',
    WTB_FIRST_ADMIN_EMAIL: 'admin@example.com',
  });
  assert.deepEqual(options, { public_url: 'https://bot.example.com', ingress_origin: 'https://bot.example.com',
    published_url: 'https://apps.example.net', first_admin_email: 'admin@example.com' });
});

test('settings removed in 0.1.14-1 reach no add-on option, however they are filled in', () => {
  for (const env of [RETIRED_ENV, { WTB_LLM_GW_ENABLED: 'yes', WTB_LLM_GW_MAX_TOKENS: '0', WTB_ANDROID_PUSH_ENABLED: 'maybe',
    WTB_SIGNIN_ACCESS_CLIENT_ID: 'a\nb' }]) {
    assert.deepEqual(entry.buildOptions(env), entry.buildOptions({}));
    const settled = settle(env);
    assert.deepEqual(settled.features, [], JSON.stringify(env));
    assert.deepEqual(settled.options, entry.buildOptions({}));
    for (const key of RETIRED_OPTIONS) assert.equal(Object.hasOwn(settled.options, key), false, key);
    entry.validateWithAddon(settled.options, ADDON);
  }
  assert.equal('SECRET_OPTIONS' in entry, false, 'no setting is a podman secret any more');
  assert.equal('readSecret' in entry, false);
});

test('the ingress origin is the bot origin without path', () => {
  assert.equal(entry.buildOptions({ WTB_PUBLIC_URL: 'http://192.168.1.5:18799' }).ingress_origin, 'http://192.168.1.5:18799');
});

test('schema problems are all reported with their setting names', () => {
  assert.throws(() => entry.buildOptions({
    WTB_PUBLIC_URL: 'ftp://x', WTB_PUBLISHED_URL: 'nope', WTB_FIRST_ADMIN_EMAIL: 'nobody',
  }), error => {
    assert.ok(error instanceof ConfigError);
    for (const key of ['WTB_PUBLIC_URL', 'WTB_PUBLISHED_URL', 'WTB_FIRST_ADMIN_EMAIL']) {
      assert.match(error.message, new RegExp(key));
    }
    return true;
  });
});

test('multi-line values are refused', () => {
  assert.throws(() => entry.buildOptions({ WTB_FIRST_ADMIN_EMAIL: 'a@example.com\nb' }), /single line/);
});

test('turns: default 3, auto, a range check', () => {
  assert.equal(entry.turnsMaxRunning({}), '3');
  assert.equal(entry.turnsMaxRunning({ WTB_TURNS_MAX_RUNNING: 'auto' }), 'auto');
  assert.equal(entry.turnsMaxRunning({ WTB_TURNS_MAX_RUNNING: '5' }), '5');
  assert.throws(() => entry.turnsMaxRunning({ WTB_TURNS_MAX_RUNNING: '0' }), ConfigError);
  assert.throws(() => entry.turnsMaxRunning({ WTB_TURNS_MAX_RUNNING: '65' }), ConfigError);
});

test('the server name: empty keeps the app default, a name is passed on, bad ones are refused', () => {
  assert.equal(entry.serverName({}), '');
  assert.equal(entry.serverName({ WTB_SERVER_NAME: '  woowtechbot-家裡  ' }), 'woowtechbot-家裡');
  assert.equal(entry.addonEnvironment({}, '3', 'my-bot').OMB_SERVER_NAME, 'my-bot');
  assert.equal(entry.addonEnvironment({}, '3').OMB_SERVER_NAME, undefined);
  assert.throws(() => entry.serverName({ WTB_SERVER_NAME: 'x'.repeat(65) }), ConfigError);
  assert.throws(() => entry.serverName({ WTB_SERVER_NAME: 'a\nb' }), ConfigError);
  assert.throws(() => entry.serverName({ WTB_SERVER_NAME: 'a\tb' }), ConfigError);
});

test('the add-on gets no WTB_ or WOOW_WTB_ variables, and the turn limit', () => {
  const env = entry.addonEnvironment({ WTB_PUBLIC_URL: 'x', WOOW_WTB_PORT: '1', TZ: 'Asia/Taipei', OMB_X: '1' }, '3');
  assert.deepEqual(env, { TZ: 'Asia/Taipei', OMB_X: '1', OMB_TURNS_MAX_RUNNING: '3',
    OMB_PRODUCT_REPOSITORY: 'https://github.com/WOOWTECH/Woow_podman_woowtechbot' });
  assert.equal(entry.addonEnvironment({}, 'auto').OMB_TURNS_MAX_RUNNING, undefined);
});

test("What's new and Send feedback open this edition's repository, not the HA add-on's", () => {
  assert.equal(entry.PRODUCT_REPOSITORY, 'https://github.com/WOOWTECH/Woow_podman_woowtechbot');
  for (const env of [{}, { OMB_PRODUCT_REPOSITORY: 'https://github.com/WOOWTECH/Woow_ha_woowtechbot_add_on' },
    { OMB_PRODUCT_REPOSITORY: '' }, { WTB_PRODUCT_REPOSITORY: 'https://github.com/someone/else' }]) {
    const out = entry.addonEnvironment(env, 'auto');
    assert.equal(out.OMB_PRODUCT_REPOSITORY, entry.PRODUCT_REPOSITORY);
    assert.equal(Object.hasOwn(out, 'WTB_PRODUCT_REPOSITORY'), false);
  }
});

test("About's version line: the image's OMB_EDITION_VERSION reaches the add-on unchanged", () => {
  // image/Containerfile sets it from VERSION over the HA image's value; entry.cjs passes it on as is.
  assert.equal(entry.addonEnvironment({ OMB_EDITION_VERSION: '0.1.8-1' }, 'auto').OMB_EDITION_VERSION, '0.1.8-1');
  assert.equal(Object.hasOwn(entry.addonEnvironment({}, 'auto'), 'OMB_EDITION_VERSION'), false);
});

test('the add-on validators run and name the setting', () => {
  const base = entry.buildOptions({ WTB_PUBLIC_URL: 'https://bot.example.com' });
  entry.validateWithAddon(base, ADDON);
  assert.throws(() => entry.validateWithAddon({ ...base, public_url: 'https://bot.example.com/path' }, ADDON), /WTB_PUBLIC_URL/);
  assert.throws(() => entry.validateWithAddon({ ...base, published_url: 'https://x.bot.example.com' }, ADDON), /WTB_PUBLISHED_URL/);
});

test('options go to the run dir with mode 0600 and /data/options.json links to them', () => {
  const root = tmpdir('wtb-write-');
  const runDir = path.join(root, 'run'), dataDir = path.join(root, 'data');
  fs.mkdirSync(dataDir);
  fs.writeFileSync(path.join(dataDir, 'options.json'), '{"old":true}');
  const target = entry.writeOptions({ public_url: '' }, { runDir, dataDir, checkTmpfs: false });
  assert.equal(fs.statSync(target).mode & 0o777, 0o600);
  assert.equal(fs.statSync(runDir).mode & 0o777, 0o700);
  assert.ok(fs.lstatSync(path.join(dataDir, 'options.json')).isSymbolicLink());
  assert.deepEqual(JSON.parse(fs.readFileSync(path.join(dataDir, 'options.json'), 'utf8')), { public_url: '' });
  entry.writeOptions({ public_url: 'x' }, { runDir, dataDir, checkTmpfs: false });
  assert.deepEqual(JSON.parse(fs.readFileSync(path.join(dataDir, 'options.json'), 'utf8')), { public_url: 'x' });
  assert.deepEqual(fs.readdirSync(runDir), ['options.json']);
});

test('the options are written to a tmpfs only', () => {
  const dir = tmpdir('wtb-tmpfs-');
  const real = fs.realpathSync(dir);
  entry.assertTmpfs(dir, `tmpfs ${real} tmpfs rw 0 0\n`);
  assert.throws(() => entry.assertTmpfs(dir, `/dev/sda1 ${real} ext4 rw 0 0\n`), ConfigError);
});

const ENTRY = require.resolve('../image/rootfs/opt/woowtechbot-podman/entry.cjs');
function checkRun(extra) {
  const { spawnSync } = require('node:child_process');
  const root = tmpdir('wtb-check-');
  const env = { PATH: process.env.PATH, WTB_ADDON_DIR: ADDON, WTB_RUN_DIR: path.join(root, 'run'), WTB_DATA_DIR: root, ...extra };
  return { root, result: spawnSync(process.execPath, [ENTRY, '--check'], { env, encoding: 'utf8' }) };
}

test('--check passes with a wrong value, names the feature and reason only, and writes nothing', () => {
  const { root, result } = checkRun({ TZ: 'Mars/Base', WTB_PUBLIC_URL: 'bot.example.com' });
  assert.equal(result.status, 0, result.stderr);
  assert.match(result.stderr, /timezone: invalid_value_using_default/);
  assert.match(result.stderr, /手機可連線的服務網址 未啟用：格式不對（public_url: invalid_value）/);
  assert.doesNotMatch(result.stderr, /bot\.example\.com|Mars/);
  assert.equal(fs.existsSync(path.join(root, 'run')), false);
  assert.equal(fs.existsSync(path.join(root, entry.STATUS_FILE)), false);
  const good = checkRun({ TZ: 'Asia/Tokyo' });
  assert.equal(good.result.status, 0, good.result.stderr);
  assert.equal(good.result.stderr, '');
});

test('--check after an upgrade: removed settings are named once, never their values, and change nothing', () => {
  const { result } = checkRun(RETIRED_ENV);
  assert.equal(result.status, 0, result.stderr);
  assert.equal(result.stdout.trim(), 'woowtechbot: settings OK');
  const lines = result.stderr.trim().split('\n');
  assert.equal(lines.length, 1, result.stderr);
  assert.match(lines[0], /已在 0\.1\.14-1 移除/);
  for (const key of Object.keys(RETIRED_ENV)) assert.match(lines[0], new RegExp(key));
  for (const value of Object.values(RETIRED_ENV).filter(v => v.length > 4)) assert.ok(!result.stderr.includes(value), value);
  // the untouched lines of a 0.1.13-1 or older example file are not worth a line
  const untouched = checkRun({ WTB_LLM_GW_MAX_TOKENS: '32000', WTB_LLM_GW_ENABLED: 'false', WTB_ANDROID_PUSH_ENABLED: 'false',
    WTB_LLM_GW_UPSTREAM: '', WTB_SIGNIN_RELAY_URL: '', WTB_SIGNIN_ACCESS_CLIENT_ID: '', WTB_ANDROID_PUSH_RELAY_URL: '' });
  assert.equal(untouched.result.status, 0, untouched.result.stderr);
  assert.equal(untouched.result.stderr, '');
  assert.deepEqual(entry.retiredSettings({ WTB_LLM_GW_ENABLED: 'TRUE', WTB_SIGNIN_RELAY_URL: ' ' }), ['WTB_LLM_GW_ENABLED']);
  assert.deepEqual([...entry.RETIRED_SETTINGS].sort(), Object.keys(RETIRED_ENV).sort());
});

// ---- 0.1.9: every setting optional ----------------------------------------------------------------
const EXAMPLE = fs.readFileSync(path.join(__dirname, '..', 'config', 'woowtechbot.env.example'), 'utf8');
const exampleKeys = [...EXAMPLE.matchAll(/^([A-Z][A-Z0-9_]*)=/gm)].map(m => m[1]);
const settle = env => entry.settle(env, ADDON);
const byName = features => Object.fromEntries(features.map(f => [f.name, f]));

test('settings all empty: the add-on defaults, nothing reported, Asia/Taipei and 3 turns', () => {
  const empty = Object.fromEntries(exampleKeys.map(key => [key, '']));
  assert.ok(exampleKeys.includes('TZ') && exampleKeys.includes('WTB_TURNS_MAX_RUNNING'));
  for (const env of [{}, empty]) {
    const settled = settle(env);
    assert.deepEqual(settled.features, []);
    assert.deepEqual(settled.options, entry.buildOptions({}));
    assert.equal(settled.turns, '3');
    assert.equal(settled.name, '');
    assert.equal(settled.tz, 'Asia/Taipei');
    assert.equal(entry.addonEnvironment(env, settled.turns, settled.name, settled.tz).TZ, 'Asia/Taipei');
  }
  const { result } = checkRun(empty);
  assert.equal(result.status, 0, result.stderr);
  assert.equal(result.stdout.trim(), 'woowtechbot: settings OK');
  assert.equal(result.stderr, '');
  for (const key of exampleKeys) assert.ok(!entry.RETIRED_SETTINGS.includes(key), `${key} is back in the example file`);
});

test('settled options from complete settings equal the strict ones', () => {
  const env = {
    WTB_PUBLIC_URL: 'https://bot.example.com', WTB_PUBLISHED_URL: 'https://apps.example.net',
    WTB_FIRST_ADMIN_EMAIL: 'admin@example.com', WTB_TURNS_MAX_RUNNING: 'auto', WTB_SERVER_NAME: 'lab', TZ: 'Asia/Tokyo',
  };
  const settled = settle(env);
  assert.deepEqual(settled.features, []);
  assert.deepEqual(settled.retired, []);
  assert.deepEqual(settled.options, entry.buildOptions(env));
  assert.deepEqual([settled.turns, settled.name, settled.tz], ['auto', 'lab', 'Asia/Tokyo']);
  const upgraded = settle({ ...env, ...RETIRED_ENV });
  assert.deepEqual(upgraded.options, settled.options, 'the removed settings change nothing');
  assert.deepEqual(upgraded.retired.sort(), Object.keys(RETIRED_ENV).sort());
});

test('a setting missing or wrong leaves only that feature off', () => {
  const cases = [
    [{ WTB_PUBLIC_URL: 'bot.example.com' }, 'public_url', 'invalid_value'],
    [{ WTB_PUBLIC_URL: 'https://bot.example.com/app' }, 'public_url', 'invalid_value'],
    [{ WTB_PUBLISHED_URL: 'https://apps.example.net' }, 'published_url', 'needs_https_public_url'],
    [{ WTB_PUBLIC_URL: 'https://bot.example.com', WTB_PUBLISHED_URL: 'https://x.bot.example.com' }, 'published_url', 'rejected'],
    [{ WTB_FIRST_ADMIN_EMAIL: 'nobody' }, 'first_admin_email', 'invalid_value'],
    [{ WTB_TURNS_MAX_RUNNING: '65' }, 'turns_max_running', 'invalid_value_using_default'],
    [{ WTB_SERVER_NAME: 'a\tb' }, 'server_name', 'invalid_value_using_default'],
    [{ TZ: 'Mars/Base' }, 'timezone', 'invalid_value_using_default'],
  ];
  for (const [env, name, reason] of cases) {
    const settled = settle({ WTB_SERVER_NAME: 'ok', ...env });
    const label = `${JSON.stringify(env)} -> ${name}`;
    assert.deepEqual(settled.features.map(f => [f.name, f.reason]), [[name, reason]], label);
    assert.ok(entry.FEATURES[name] && entry.REASONS[reason], label);
    entry.validateWithAddon(settled.options, ADDON); // what is left starts
    if (name === 'public_url') assert.deepEqual([settled.options.public_url, settled.options.ingress_origin], ['', 'http://127.0.0.1']);
    if (name === 'published_url') assert.equal(settled.options.published_url, undefined, label);
  }
  // the other settings stay on when one is off
  const mixed = settle({ WTB_PUBLIC_URL: 'https://bot.example.com', WTB_FIRST_ADMIN_EMAIL: 'nobody', TZ: 'Asia/Tokyo' });
  assert.deepEqual(Object.keys(byName(mixed.features)), ['first_admin_email']);
  assert.equal(mixed.options.public_url, 'https://bot.example.com');
  assert.equal(mixed.tz, 'Asia/Tokyo');
  // the feature and reason names left are exactly the ones a setting can produce
  assert.deepEqual(Object.keys(entry.FEATURES).sort(), ['first_admin_email', 'optional_settings', 'public_url', 'published_url',
    'server_name', 'timezone', 'turns_max_running']);
});

test('no value ever reaches a feature entry or log line', () => {
  const secretValue = 'S'.repeat(50);
  const leaky = settle({ WTB_PUBLIC_URL: 'https://bot.example.com/x?token=' + secretValue, WTB_FIRST_ADMIN_EMAIL: secretValue,
    ...RETIRED_ENV, WTB_SIGNIN_ACCESS_CLIENT_ID: secretValue });
  const text = JSON.stringify(leaky.features) + leaky.features.map(entry.describeFeature).join('\n') + leaky.retired.join(',');
  for (const value of [secretValue, TOKEN, 'relay.example.com', 'bot.example.com']) assert.ok(!text.includes(value), value);
  for (const f of leaky.features) assert.deepEqual(Object.keys(f).sort(), ['enabled', 'name', 'reason']);
});

test('a newer add-on that refuses what is left: start with no optional setting, report it', () => {
  const dir = tmpdir('wtb-addon-');
  for (const file of fs.readdirSync(ADDON)) {
    if (file.endsWith('.cjs')) fs.copyFileSync(path.join(ADDON, file), path.join(dir, file));
  }
  fs.writeFileSync(path.join(dir, 'hosting-settings.cjs'),
    "module.exports = { hostingSettings: o => { if (o.first_admin_email) throw new Error('new rule'); return { enabled: false }; } };");
  const settled = entry.settle({ WTB_FIRST_ADMIN_EMAIL: 'admin@example.com' }, dir);
  assert.deepEqual(settled.features, [{ name: 'optional_settings', enabled: false, reason: 'rejected' }]);
  assert.equal(settled.options.first_admin_email, undefined);
});

test('the feature status file: names, switches and reason codes, replaced at every start', () => {
  const dir = tmpdir('wtb-status-');
  const file = entry.writeFeatureStatus([{ name: 'published_url', enabled: false, reason: 'needs_https_public_url', extra: 'x' }], dir);
  assert.equal(path.basename(file), '.woowtechbot-feature-status.json');
  assert.deepEqual(JSON.parse(fs.readFileSync(file, 'utf8')), { schema: 'woowtechbot-feature-status-v1', source: 'podman-entry',
    features: [{ name: 'published_url', enabled: false, reason: 'needs_https_public_url' }] });
  entry.writeFeatureStatus([], dir);
  assert.deepEqual(JSON.parse(fs.readFileSync(file, 'utf8')).features, []);
  assert.deepEqual(fs.readdirSync(dir), ['.woowtechbot-feature-status.json']);
  const pair = require('../image/rootfs/opt/woowtechbot-podman/pair.cjs');
  entry.writeFeatureStatus([{ name: 'first_admin_email', enabled: false, reason: 'invalid_value' }], dir);
  assert.deepEqual(pair.featureStatus(file), [{ name: 'first_admin_email', enabled: false, reason: 'invalid_value' }]);
  fs.writeFileSync(file, JSON.stringify({ schema: 'woowtechbot-feature-status-v1', features: [
    { name: 'public_url', enabled: false, reason: 'https://leak.example' }, { name: 'Bad Name', enabled: false, reason: 'x' },
    { name: 'published_url', enabled: 'no', reason: 'x' }, { name: 'timezone', enabled: true, reason: 'invalid_value_using_default' }] }));
  assert.deepEqual(pair.featureStatus(file), [{ name: 'timezone', enabled: true, reason: 'invalid_value_using_default' }]);
  fs.writeFileSync(file, '{"schema":"other","features":[{"name":"a","enabled":false,"reason":"b"}]}');
  assert.deepEqual(pair.featureStatus(file), []);
  assert.deepEqual(pair.featureStatus(path.join(dir, 'missing.json')), []);
});
