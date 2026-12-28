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

const noSecrets = () => '';
// Built from parts so the repo's credential scan does not flag this fake token.
const TOKEN = ['wtbha1', '12345678-1234-1234-1234-123456789abc', 'A'.repeat(43)].join('.');

test('defaults give the HA add-on default options and leave the optional ones out', () => {
  assert.deepEqual(entry.buildOptions({}, noSecrets), {
    public_url: '', ingress_origin: 'http://127.0.0.1', llm_gw_enabled: false, llm_gw_upstream: '',
    llm_gw_max_tokens: 32000, android_push_enabled: false, android_push_relay_url: '',
    apporo_odoo_mcp_url: '', woow_prod_odoo_mcp_url: '',
  });
});

test('every setting maps to its add-on option', () => {
  const secrets = { 'woowtechbot-signin-relay-token': TOKEN, 'woowtechbot-signin-access-client-secret': 's3cr3t',
    'woowtechbot-apporo-odoo-mcp-url': 'https://apun-mcp-odoo.example.io/private_x/mcp' };
  const options = entry.buildOptions({
    WTB_PUBLIC_URL: 'https://bot.example.com', WTB_PUBLISHED_URL: 'https://apps.example.net',
    WTB_FIRST_ADMIN_EMAIL: 'admin@example.com', WTB_SIGNIN_RELAY_URL: 'https://relay.example.com/api/woowtechbot/signin-mail',
    WTB_SIGNIN_ACCESS_CLIENT_ID: 'abc.access', WTB_LLM_GW_ENABLED: 'TRUE', WTB_LLM_GW_UPSTREAM: 'https://llm.example.com',
    WTB_LLM_GW_MAX_TOKENS: '64000',
  }, name => secrets[name] || '');
  assert.equal(options.ingress_origin, 'https://bot.example.com');
  assert.equal(options.published_url, 'https://apps.example.net');
  assert.equal(options.first_admin_email, 'admin@example.com');
  assert.equal(options.signin_relay_token, TOKEN);
  assert.equal(options.signin_access_client_secret, 's3cr3t');
  assert.equal(options.signin_access_client_id, 'abc.access');
  assert.equal(options.apporo_odoo_mcp_url, 'https://apun-mcp-odoo.example.io/private_x/mcp');
  assert.equal(options.woow_prod_odoo_mcp_url, '');
  assert.equal(options.llm_gw_enabled, true);
  assert.equal(options.llm_gw_max_tokens, 64000);
});

test('the ingress origin is the bot origin without path', () => {
  assert.equal(entry.buildOptions({ WTB_PUBLIC_URL: 'http://192.168.1.5:18799' }, noSecrets).ingress_origin, 'http://192.168.1.5:18799');
});

test('schema problems are all reported with their setting names', () => {
  assert.throws(() => entry.buildOptions({
    WTB_PUBLIC_URL: 'ftp://x', WTB_LLM_GW_ENABLED: 'yes', WTB_LLM_GW_MAX_TOKENS: '0', WTB_FIRST_ADMIN_EMAIL: 'nobody',
  }, noSecrets), error => {
    assert.ok(error instanceof ConfigError);
    for (const key of ['WTB_PUBLIC_URL', 'WTB_LLM_GW_ENABLED', 'WTB_LLM_GW_MAX_TOKENS', 'WTB_FIRST_ADMIN_EMAIL']) {
      assert.match(error.message, new RegExp(key));
    }
    return true;
  });
});

test('the gateway needs an upstream when it is on', () => {
  assert.throws(() => entry.buildOptions({ WTB_LLM_GW_ENABLED: 'true' }, noSecrets), /WTB_LLM_GW_UPSTREAM/);
});

test('Android push uses a dedicated secret and the add-on rejects incomplete or unsafe settings', () => {
  const relay = 'https://assistant-push-test.woowtech.io/v1/android-push';
  const credential = 'B'.repeat(43);
  const source = { WTB_ANDROID_PUSH_ENABLED: 'true', WTB_ANDROID_PUSH_RELAY_URL: relay };
  const options = entry.buildOptions(source, name => name === 'woowtechbot-android-push-credential' ? credential : '');
  assert.equal(options.android_push_enabled, true);
  assert.equal(options.android_push_relay_url, relay);
  assert.equal(options.android_push_credential, credential);
  entry.validateWithAddon(options, ADDON);
  assert.throws(() => entry.validateWithAddon(entry.buildOptions(source, noSecrets), ADDON), /woowtechbot-android-push-credential/);
  assert.throws(() => entry.validateWithAddon({ ...options, android_push_relay_url: 'http://insecure.example/v1/android-push' }, ADDON), /WTB_ANDROID_PUSH_RELAY_URL/);
  assert.throws(() => entry.validateWithAddon({ ...options, android_push_relay_url: relay + '?key=x' }, ADDON), /WTB_ANDROID_PUSH_RELAY_URL/);
  assert.throws(() => entry.buildOptions({ WTB_ANDROID_PUSH_ENABLED: 'yes' }, noSecrets), /WTB_ANDROID_PUSH_ENABLED/);
  const off = entry.buildOptions({}, name => name === 'woowtechbot-android-push-credential' ? credential : '');
  assert.equal(off.android_push_enabled, false);
  assert.equal(off.android_push_credential, credential);
  assert.equal(require('./fixtures/addon/android-push-settings.cjs').androidPushSettings(off).env.WOOWTECH_ANDROID_PUSH_CREDENTIAL, undefined);
});

test('multi-line values are refused, also in secrets', () => {
  assert.throws(() => entry.buildOptions({ WTB_SIGNIN_ACCESS_CLIENT_ID: 'a\nb' }, noSecrets), /single line/);
  assert.throws(() => entry.buildOptions({}, name => name.endsWith('relay-token') ? 'a\nb' : ''), /single line/);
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
  const base = entry.buildOptions({ WTB_PUBLIC_URL: 'https://bot.example.com' }, noSecrets);
  entry.validateWithAddon(base, ADDON);
  assert.throws(() => entry.validateWithAddon({ ...base, public_url: 'https://bot.example.com/path' }, ADDON), /WTB_PUBLIC_URL/);
  assert.throws(() => entry.validateWithAddon({ ...base, published_url: 'https://x.bot.example.com' }, ADDON), /WTB_PUBLISHED_URL/);
  assert.throws(() => entry.validateWithAddon({ ...base, signin_relay_url: 'https://relay.example.com/api/woowtechbot/signin-mail' }, ADDON),
    /WTB_SIGNIN_RELAY_URL.*both/);
  assert.throws(() => entry.validateWithAddon({ ...base, apporo_odoo_mcp_url: 'https://h/x' }, ADDON), /odoo-mcp-url/);
});

test('secrets: missing is empty, one trailing newline is dropped', () => {
  const dir = tmpdir('wtb-secrets-');
  fs.writeFileSync(path.join(dir, 'woowtechbot-signin-relay-token'), TOKEN + '\n');
  assert.equal(entry.readSecret('woowtechbot-signin-relay-token', dir), TOKEN);
  assert.equal(entry.readSecret('woowtechbot-apporo-odoo-mcp-url', dir), '');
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

test('credentials are written to a tmpfs only', () => {
  const dir = tmpdir('wtb-tmpfs-');
  const real = fs.realpathSync(dir);
  entry.assertTmpfs(dir, `tmpfs ${real} tmpfs rw 0 0\n`);
  assert.throws(() => entry.assertTmpfs(dir, `/dev/sda1 ${real} ext4 rw 0 0\n`), ConfigError);
});

const ENTRY = require.resolve('../image/rootfs/opt/woowtechbot-podman/entry.cjs');
function checkRun(extra, secretsDir) {
  const { spawnSync } = require('node:child_process');
  const root = secretsDir || tmpdir('wtb-check-');
  const env = { PATH: process.env.PATH, WTB_ADDON_DIR: ADDON, WTB_SECRETS_DIR: root, WTB_RUN_DIR: path.join(root, 'run'),
    WTB_DATA_DIR: root, ...extra };
  return { root, result: spawnSync(process.execPath, [ENTRY, '--check'], { env, encoding: 'utf8' }) };
}

test('--check passes with a wrong value, names the feature and reason only, and writes nothing', () => {
  const { root, result } = checkRun({ WTB_LLM_GW_MAX_TOKENS: 'many', WTB_ANDROID_PUSH_ENABLED: 'true' });
  assert.equal(result.status, 0, result.stderr);
  assert.match(result.stderr, /llm_gw_max_tokens: invalid_value_using_default/);
  assert.match(result.stderr, /Android 推播 未啟用：缺少推播中繼網址（android_push: missing_relay_url）/);
  assert.doesNotMatch(result.stderr, /many/);
  assert.equal(fs.existsSync(path.join(root, 'run')), false);
  assert.equal(fs.existsSync(path.join(root, entry.STATUS_FILE)), false);
  const good = checkRun({ WTB_LLM_GW_MAX_TOKENS: '32000' });
  assert.equal(good.result.status, 0, good.result.stderr);
  assert.equal(good.result.stderr, '');
});

// ---- 0.1.9: every setting optional ----------------------------------------------------------------
const EXAMPLE = fs.readFileSync(path.join(__dirname, '..', 'config', 'woowtechbot.env.example'), 'utf8');
const exampleKeys = [...EXAMPLE.matchAll(/^([A-Z][A-Z0-9_]*)=/gm)].map(m => m[1]);
const settle = (env, secrets = {}) => entry.settle(env, name => secrets[name] || '', ADDON);
const byName = features => Object.fromEntries(features.map(f => [f.name, f]));

test('settings all empty: the add-on defaults, nothing reported, Asia/Taipei and 3 turns', () => {
  const empty = Object.fromEntries(exampleKeys.map(key => [key, '']));
  assert.ok(exampleKeys.includes('TZ') && exampleKeys.includes('WTB_TURNS_MAX_RUNNING'));
  for (const env of [{}, empty]) {
    const settled = settle(env);
    assert.deepEqual(settled.features, []);
    assert.deepEqual(settled.options, entry.buildOptions({}, noSecrets));
    assert.equal(settled.turns, '3');
    assert.equal(settled.name, '');
    assert.equal(settled.tz, 'Asia/Taipei');
    assert.equal(entry.addonEnvironment(env, settled.turns, settled.name, settled.tz).TZ, 'Asia/Taipei');
  }
  const { result } = checkRun(empty);
  assert.equal(result.status, 0, result.stderr);
  assert.equal(result.stdout.trim(), 'woowtechbot: settings OK');
});

test('settled options from complete settings equal the strict ones', () => {
  const secrets = { 'woowtechbot-signin-relay-token': TOKEN, 'woowtechbot-signin-access-client-secret': 's3cr3t',
    'woowtechbot-apporo-odoo-mcp-url': 'https://apun-mcp-odoo.example.io/private_x/mcp',
    'woowtechbot-android-push-credential': 'B'.repeat(43) };
  const env = {
    WTB_PUBLIC_URL: 'https://bot.example.com', WTB_PUBLISHED_URL: 'https://apps.example.net',
    WTB_FIRST_ADMIN_EMAIL: 'admin@example.com', WTB_SIGNIN_RELAY_URL: 'https://relay.example.com/api/woowtechbot/signin-mail',
    WTB_SIGNIN_ACCESS_CLIENT_ID: 'abc.access', WTB_LLM_GW_ENABLED: 'true', WTB_LLM_GW_UPSTREAM: 'https://llm.example.com/v1',
    WTB_LLM_GW_MAX_TOKENS: '64000', WTB_ANDROID_PUSH_ENABLED: 'true', WTB_ANDROID_PUSH_RELAY_URL: 'https://push.example.com/v1/android-push',
    WTB_TURNS_MAX_RUNNING: 'auto', WTB_SERVER_NAME: 'lab', TZ: 'Asia/Tokyo',
  };
  const settled = settle(env, secrets);
  assert.deepEqual(settled.features, []);
  assert.deepEqual(settled.options, entry.buildOptions(env, name => secrets[name] || ''));
  assert.deepEqual([settled.turns, settled.name, settled.tz], ['auto', 'lab', 'Asia/Tokyo']);
});

test('a switch on with its settings missing or wrong leaves only that feature off', () => {
  const credential = 'B'.repeat(43);
  const cases = [
    [{ WTB_ANDROID_PUSH_ENABLED: 'true' }, {}, 'android_push', 'missing_relay_url'],
    [{ WTB_ANDROID_PUSH_ENABLED: 'true', WTB_ANDROID_PUSH_RELAY_URL: 'https://push.example.com/v1/android-push' }, {},
      'android_push', 'missing_credential'],
    [{ WTB_ANDROID_PUSH_ENABLED: 'true', WTB_ANDROID_PUSH_RELAY_URL: 'http://push.example.com/v1/android-push' },
      { 'woowtechbot-android-push-credential': credential }, 'android_push', 'invalid_relay_url'],
    [{ WTB_ANDROID_PUSH_ENABLED: 'true', WTB_ANDROID_PUSH_RELAY_URL: 'https://push.example.com/v1/android-push' },
      { 'woowtechbot-android-push-credential': 'short' }, 'android_push', 'invalid_credential'],
    [{ WTB_ANDROID_PUSH_ENABLED: 'yes' }, {}, 'android_push', 'invalid_switch'],
    [{ WTB_LLM_GW_ENABLED: 'true' }, {}, 'llm_gw', 'missing_upstream'],
    [{ WTB_LLM_GW_ENABLED: 'true', WTB_LLM_GW_UPSTREAM: 'https://key@models.example.com/v1' }, {}, 'llm_gw', 'invalid_upstream'],
    [{ WTB_SIGNIN_RELAY_URL: 'https://relay.example.com/api/woowtechbot/signin-mail' }, {}, 'signin_relay', 'missing_token'],
    [{}, { 'woowtechbot-signin-relay-token': TOKEN }, 'signin_relay', 'missing_url'],
    [{ WTB_SIGNIN_RELAY_URL: 'https://relay.example.com/other' }, { 'woowtechbot-signin-relay-token': TOKEN }, 'signin_relay', 'invalid_url'],
    [{ WTB_SIGNIN_RELAY_URL: 'https://relay.example.com/api/woowtechbot/signin-mail', WTB_SIGNIN_ACCESS_CLIENT_ID: 'id' },
      { 'woowtechbot-signin-relay-token': TOKEN }, 'cloudflare_access', 'missing_client_secret'],
    [{ WTB_SIGNIN_RELAY_URL: 'https://relay.example.com/api/woowtechbot/signin-mail' },
      { 'woowtechbot-signin-relay-token': TOKEN, 'woowtechbot-signin-access-client-secret': 's3cr3t' }, 'cloudflare_access', 'missing_client_id'],
    [{ WTB_PUBLIC_URL: 'bot.example.com' }, {}, 'public_url', 'invalid_value'],
    [{ WTB_PUBLIC_URL: 'https://bot.example.com/app' }, {}, 'public_url', 'invalid_value'],
    [{ WTB_PUBLISHED_URL: 'https://apps.example.net' }, {}, 'published_url', 'needs_https_public_url'],
    [{ WTB_PUBLIC_URL: 'https://bot.example.com', WTB_PUBLISHED_URL: 'https://x.bot.example.com' }, {}, 'published_url', 'rejected'],
    [{ WTB_FIRST_ADMIN_EMAIL: 'nobody' }, {}, 'first_admin_email', 'invalid_value'],
    [{}, { 'woowtechbot-apporo-odoo-mcp-url': 'https://h/x' }, 'apporo_odoo_mcp', 'invalid_value'],
    [{ WTB_LLM_GW_MAX_TOKENS: '0' }, {}, 'llm_gw_max_tokens', 'invalid_value_using_default'],
    [{ WTB_TURNS_MAX_RUNNING: '65' }, {}, 'turns_max_running', 'invalid_value_using_default'],
    [{ WTB_SERVER_NAME: 'a\tb' }, {}, 'server_name', 'invalid_value_using_default'],
    [{ TZ: 'Mars/Base' }, {}, 'timezone', 'invalid_value_using_default'],
    [{ WTB_SIGNIN_ACCESS_CLIENT_ID: 'a\nb', WTB_SIGNIN_RELAY_URL: 'https://relay.example.com/api/woowtechbot/signin-mail' },
      { 'woowtechbot-signin-relay-token': TOKEN, 'woowtechbot-signin-access-client-secret': 's3cr3t' }, 'cloudflare_access', 'invalid_value'],
  ];
  for (const [env, secrets, name, reason] of cases) {
    const settled = settle({ WTB_SERVER_NAME: 'ok', ...env }, secrets);
    const label = `${JSON.stringify(env)} -> ${name}`;
    assert.deepEqual(settled.features.map(f => [f.name, f.reason]), [[name, reason]], label);
    assert.ok(entry.FEATURES[name] && entry.REASONS[reason], label);
    entry.validateWithAddon(settled.options, ADDON); // what is left starts
    if (name === 'android_push') assert.equal(settled.options.android_push_enabled, false, label);
    if (name === 'llm_gw') assert.equal(settled.options.llm_gw_enabled, false, label);
    if (name === 'signin_relay') assert.equal(settled.options.signin_relay_url, undefined, label);
    if (name === 'cloudflare_access') {
      assert.equal(settled.options.signin_relay_url, 'https://relay.example.com/api/woowtechbot/signin-mail', label);
      assert.equal(settled.options.signin_access_client_id, undefined, label);
      assert.equal(settled.options.signin_access_client_secret, undefined, label);
    }
    if (name === 'public_url') assert.deepEqual([settled.options.public_url, settled.options.ingress_origin], ['', 'http://127.0.0.1']);
    if (name === 'published_url') assert.equal(settled.options.published_url, undefined, label);
  }
  // the other features stay on when one is off
  const mixed = settle({ WTB_PUBLIC_URL: 'https://bot.example.com', WTB_ANDROID_PUSH_ENABLED: 'true',
    WTB_LLM_GW_ENABLED: 'true', WTB_LLM_GW_UPSTREAM: 'https://llm.example.com/v1' });
  assert.deepEqual(Object.keys(byName(mixed.features)), ['android_push']);
  assert.equal(mixed.options.public_url, 'https://bot.example.com');
  assert.equal(mixed.options.llm_gw_enabled, true);
});

test('an unreadable secret leaves its feature off; no value ever reaches a feature entry or log line', () => {
  const failing = name => { if (name === 'woowtechbot-android-push-credential') throw new ConfigError('x'); return ''; };
  const settled = entry.settle({ WTB_ANDROID_PUSH_ENABLED: 'true', WTB_ANDROID_PUSH_RELAY_URL: 'https://push.example.com/v1/android-push' },
    failing, ADDON);
  assert.deepEqual(settled.features, [{ name: 'android_push', enabled: false, reason: 'secret_unreadable' }]);
  const secretValue = 'S'.repeat(50);
  const leaky = settle({ WTB_SIGNIN_RELAY_URL: 'https://relay.example.com/x?token=' + secretValue, WTB_SIGNIN_ACCESS_CLIENT_ID: secretValue },
    { 'woowtechbot-signin-relay-token': TOKEN, 'woowtechbot-android-push-credential': secretValue + '!' });
  const text = JSON.stringify(leaky.features) + leaky.features.map(entry.describeFeature).join('\n');
  for (const value of [secretValue, TOKEN, 'relay.example.com']) assert.ok(!text.includes(value), value);
  for (const f of leaky.features) assert.deepEqual(Object.keys(f).sort(), ['enabled', 'name', 'reason']);
});

test('a newer add-on that refuses what is left: start with no optional setting, report it', () => {
  const dir = tmpdir('wtb-addon-');
  for (const file of fs.readdirSync(ADDON)) {
    if (file.endsWith('.cjs')) fs.copyFileSync(path.join(ADDON, file), path.join(dir, file));
  }
  fs.writeFileSync(path.join(dir, 'hosting-settings.cjs'),
    "module.exports = { hostingSettings: o => { if (o.first_admin_email) throw new Error('new rule'); return { enabled: false }; } };");
  const settled = entry.settle({ WTB_FIRST_ADMIN_EMAIL: 'admin@example.com' }, noSecrets, dir);
  assert.deepEqual(settled.features, [{ name: 'optional_settings', enabled: false, reason: 'rejected' }]);
  assert.equal(settled.options.first_admin_email, undefined);
});

test('the feature status file: names, switches and reason codes, replaced at every start', () => {
  const dir = tmpdir('wtb-status-');
  const file = entry.writeFeatureStatus([{ name: 'android_push', enabled: false, reason: 'missing_relay_url', extra: 'x' }], dir);
  assert.equal(path.basename(file), '.woowtechbot-feature-status.json');
  assert.deepEqual(JSON.parse(fs.readFileSync(file, 'utf8')), { schema: 'woowtechbot-feature-status-v1', source: 'podman-entry',
    features: [{ name: 'android_push', enabled: false, reason: 'missing_relay_url' }] });
  entry.writeFeatureStatus([], dir);
  assert.deepEqual(JSON.parse(fs.readFileSync(file, 'utf8')).features, []);
  assert.deepEqual(fs.readdirSync(dir), ['.woowtechbot-feature-status.json']);
  const pair = require('../image/rootfs/opt/woowtechbot-podman/pair.cjs');
  entry.writeFeatureStatus([{ name: 'llm_gw', enabled: false, reason: 'missing_upstream' }], dir);
  assert.deepEqual(pair.featureStatus(file), [{ name: 'llm_gw', enabled: false, reason: 'missing_upstream' }]);
  fs.writeFileSync(file, JSON.stringify({ schema: 'woowtechbot-feature-status-v1', features: [
    { name: 'llm_gw', enabled: false, reason: 'https://leak.example' }, { name: 'Bad Name', enabled: false, reason: 'x' },
    { name: 'android_push', enabled: 'no', reason: 'x' }, { name: 'timezone', enabled: true, reason: 'invalid_value_using_default' }] }));
  assert.deepEqual(pair.featureStatus(file), [{ name: 'timezone', enabled: true, reason: 'invalid_value_using_default' }]);
  fs.writeFileSync(file, '{"schema":"other","features":[{"name":"a","enabled":false,"reason":"b"}]}');
  assert.deepEqual(pair.featureStatus(file), []);
  assert.deepEqual(pair.featureStatus(path.join(dir, 'missing.json')), []);
});
