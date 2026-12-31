#!/usr/bin/env node
'use strict';
// entry.cjs: Podman entry point for the woowtechbot Home Assistant add-on image.
//
// On Home Assistant the Supervisor writes /data/options.json from the add-on options and checks
// them against config.yaml before the add-on starts. Podman has no Supervisor, so this file does
// both jobs and then runs the add-on's own /opt/omb-addon/supervisor.cjs unchanged:
//
//   1. read the WTB_* settings (the env file Quadlet passes). From 0.1.14-1 no setting is a
//      credential, so no podman secret is mounted into the container any more;
//   2. check them the way the Supervisor checks config.yaml (types, ranges, url, email), then
//      with the add-on's own validators. Every setting is optional (0.1.9): a feature whose
//      settings are missing, half filled or in the wrong format is left off, with one log line
//      naming the feature and a reason code, and everything else starts (settle());
//   3. write the options to a private tmpfs and link /data/options.json to it, so a setting never
//      lands in the data volume or in its backups; write which features are off and why to
//      /data/.woowtechbot-feature-status.json (names and reason codes only, never a value), for the
//      Cockpit page;
//   4. start supervisor.cjs without the WTB_* variables and pass signals and the exit code on.
//
//   node entry.cjs           settle, write, run the add-on (the container command)
//   node entry.cjs --check   settle only, write nothing; lists the features left off, exit 0
//                            (78 only when even the defaults are refused: a broken image)
//   node entry.cjs --self-test   check that this image has the add-on modules entry.cjs uses
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawn } = require('node:child_process');

const EX_CONFIG = 78;
const ADDON = process.env.WTB_ADDON_DIR || '/opt/omb-addon';
const RUN_DIR = process.env.WTB_RUN_DIR || '/run/woowtechbot';
const DATA_DIR = process.env.WTB_DATA_DIR || '/data';

// This edition's own repository. From core 0.1.219 the app's About dialog and help menu open its
// releases (What's new) and issues (Send feedback) from OMB_PRODUCT_REPOSITORY; the HA image would
// otherwise point them at the HA add-on's repository. The upstream licence notice stays as it is.
const PRODUCT_REPOSITORY = 'https://github.com/WOOWTECH/Woow_podman_woowtechbot';

// Settings removed in 0.1.14-1 (the owner's 2026-12-30 trim of the settings to seven): the company
// sign-in mail relay and its Cloudflare Access pair, the optional model output gateway and its output
// ceiling, Android sideload push and the two Odoo MCP private URLs. An env file or a podman secret
// left from an older version is ignored: nothing here reads it and addonEnvironment() drops every
// WTB_* variable before the add-on starts. The model output ceiling stays 32000: the add-on's
// launcher sets OMB_OPENAI_COMPAT_MAX_TOKENS to it when the option is absent, as it is now.
// The names are listed only to log once that they are no longer used (names only, never a value).
const RETIRED_SETTINGS = Object.freeze([
  'WTB_SIGNIN_RELAY_URL', 'WTB_SIGNIN_ACCESS_CLIENT_ID', 'WTB_LLM_GW_MAX_TOKENS', 'WTB_LLM_GW_ENABLED',
  'WTB_LLM_GW_UPSTREAM', 'WTB_ANDROID_PUSH_ENABLED', 'WTB_ANDROID_PUSH_RELAY_URL',
]);
// The values the 0.1.13-1 and older example env file shipped: an untouched upgraded file is not worth a line.
const RETIRED_DEFAULTS = Object.freeze({ WTB_LLM_GW_MAX_TOKENS: '32000', WTB_LLM_GW_ENABLED: 'false', WTB_ANDROID_PUSH_ENABLED: 'false' });

class ConfigError extends Error {}

// retiredSettings(env) -> the names of removed settings that still hold a value someone set.
function retiredSettings(env) {
  return RETIRED_SETTINGS.filter(key => {
    const value = typeof env[key] === 'string' ? env[key].trim() : '';
    return value !== '' && value.toLowerCase() !== (RETIRED_DEFAULTS[key] || '');
  });
}

function text(env, key) {
  const value = env[key];
  if (value === undefined) return '';
  if (/[\r\n\0]/.test(value)) throw new ConfigError(`${key}: must be a single line`);
  return value.trim();
}

function isHttpUrl(value) {
  try { return ['http:', 'https:'].includes(new URL(value).protocol); } catch { return false; }
}

// buildOptions(env) -> the add-on options object, the same keys and types the HA Supervisor writes.
// Unset optional settings are left out, as the Supervisor does (it rejects an explicit null). Throws
// ConfigError with every problem it found.
function buildOptions(env) {
  const problems = [];
  const get = (key, fallback = '') => {
    try { return text(env, key) || fallback; } catch (error) { problems.push(error.message); return fallback; }
  };
  const options = {};

  const publicUrl = get('WTB_PUBLIC_URL');
  options.public_url = publicUrl;
  if (publicUrl && !isHttpUrl(publicUrl)) problems.push('WTB_PUBLIC_URL: must be an http(s) URL');
  // The add-on requires ingress_origin (HA's own address). Podman has no Ingress and never
  // publishes port 8099, so the bot's own origin stands in; without one, a loopback origin.
  options.ingress_origin = publicUrl && isHttpUrl(publicUrl) ? new URL(publicUrl).origin : 'http://127.0.0.1';

  const published = get('WTB_PUBLISHED_URL');
  if (published) {
    if (!isHttpUrl(published)) problems.push('WTB_PUBLISHED_URL: must be an http(s) URL');
    options.published_url = published;
  }
  const email = get('WTB_FIRST_ADMIN_EMAIL');
  if (email) {
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) problems.push('WTB_FIRST_ADMIN_EMAIL: must be one email address');
    options.first_admin_email = email;
  }
  if (problems.length) throw new ConfigError(problems.join('\n'));
  return options;
}

function turnsMaxRunning(env) {
  const value = (env.WTB_TURNS_MAX_RUNNING || '3').trim();
  if (value !== 'auto' && (!/^\d{1,3}$/.test(value) || Number(value) < 1 || Number(value) > 64)) {
    throw new ConfigError('WTB_TURNS_MAX_RUNNING: must be auto or a whole number from 1 to 64');
  }
  return value;
}

// The label of this server in the apps (OMB_SERVER_NAME), as bot.serverName on PaaS. Empty keeps the
// app's own default, the container's host name.
function serverName(env) {
  const value = text(env, 'WTB_SERVER_NAME');
  if (value.length > 64 || /[\x00-\x1f\x7f]/.test(value)) {
    throw new ConfigError('WTB_SERVER_NAME: must be at most 64 printable characters');
  }
  return value;
}

// validateWithAddon(options, addonDir): run the add-on's own checks, the ones supervisor.cjs and
// launcher.cjs run at start, so a value they would refuse is reported now with its setting name.
const OPTION_SETTING = Object.freeze({
  public_url: 'WTB_PUBLIC_URL', published_url: 'WTB_PUBLISHED_URL', ingress_origin: 'WTB_PUBLIC_URL',
  hosting: 'WTB_PUBLIC_URL',
});
function validateWithAddon(options, addonDir = ADDON) {
  const problems = [];
  const run = (label, fn) => { try { fn(); } catch (error) { problems.push(`${OPTION_SETTING[label] || label}: ${error.message}`); } };
  const load = name => require(path.join(addonDir, name));
  run('public_url', () => {
    if (!options.public_url) return;
    const u = new URL(options.public_url);
    if (!['http:', 'https:'].includes(u.protocol) || u.username || u.password || u.pathname !== '/' || u.search || u.hash) {
      throw new Error('public_url must be an http(s) origin without credentials, path, query or fragment');
    }
  });
  run('ingress_origin', () => load('ingress-path.cjs').ingressOrigin(options.ingress_origin));
  run('published_url', () => load('publication-settings.cjs').publicationSettings(options));
  run('hosting', () => load('hosting-settings.cjs').hostingSettings(options, () => 'x'.repeat(64)));
  if (problems.length) throw new ConfigError(problems.join('\n'));
}

// The options stay off the data volume and its backups: refuse to write them anywhere but a tmpfs.
function assertTmpfs(dir, mounts = fs.readFileSync('/proc/self/mounts', 'utf8')) {
  const real = fs.realpathSync(dir);
  const ok = mounts.split('\n').some(line => {
    const [, mountPoint, type] = line.split(' ');
    return type === 'tmpfs' && mountPoint === real;
  });
  if (!ok) throw new ConfigError(`${dir} is not a private tmpfs mount; refusing to write the settings there`);
}

function writeOptions(options, { runDir = RUN_DIR, dataDir = DATA_DIR, checkTmpfs = true } = {}) {
  fs.mkdirSync(runDir, { recursive: true, mode: 0o700 });
  fs.chmodSync(runDir, 0o700);
  if (checkTmpfs) assertTmpfs(runDir);
  const target = path.join(runDir, 'options.json');
  const tmp = path.join(runDir, `.options.${process.pid}.json`);
  fs.writeFileSync(tmp, JSON.stringify(options), { mode: 0o600, flag: 'w' });
  fs.renameSync(tmp, target);
  const link = path.join(dataDir, 'options.json');
  let current = null;
  try { current = fs.lstatSync(link); } catch (error) { if (error.code !== 'ENOENT') throw error; }
  if (current && current.isSymbolicLink() && fs.readlinkSync(link) === target) return target;
  // A regular file here comes from an older layout or an imported HA backup; Podman's settings
  // are the source of truth, and the credentials an older file may hold must not stay in the volume.
  if (current) fs.rmSync(link, { force: true });
  fs.symlinkSync(target, link);
  return target;
}

// The add-on and the bots it runs get the image's environment, not this edition's settings or
// installer knobs (WTB_*, WOOW_WTB_*): they already reached the add-on through options.json.
// OMB_PRODUCT_REPOSITORY is always this edition's repository, whatever the image or env file says.
function addonEnvironment(env, turns, name = '', tz = '') {
  const out = {};
  for (const [key, value] of Object.entries(env)) if (!/^(WTB_|WOOW_WTB_)/.test(key)) out[key] = value;
  out.OMB_PRODUCT_REPOSITORY = PRODUCT_REPOSITORY;
  if (turns !== 'auto') out.OMB_TURNS_MAX_RUNNING = turns;
  if (name) out.OMB_SERVER_NAME = name;
  if (tz) out.TZ = tz;
  return out;
}

// ---- every setting optional (0.1.9) -------------------------------------------------------------
// settle(env, addonDir) -> { options, turns, name, tz, features, retired }. The strict checks above stay
// what they were (the settings page agrees with them); settle() runs the same checks one feature at a
// time and leaves a feature off instead of refusing the start. features lists only the features that
// are not as asked: { name, enabled, reason } with reason codes from REASONS. enabled true means the
// value was replaced by its default. No value or URL ever goes into a feature entry. retired lists
// the removed settings (RETIRED_SETTINGS) that still hold a value; they change nothing.
const DEFAULT_TZ = 'Asia/Taipei';
const DEFAULT_TURNS = '3';
const STATUS_FILE = '.woowtechbot-feature-status.json';
const STATUS_SCHEMA = 'woowtechbot-feature-status-v1';
const FEATURES = Object.freeze({
  public_url: '手機可連線的服務網址', published_url: '發布網站的獨立網址', first_admin_email: '首位管理員 email',
  turns_max_running: '同時任務數', server_name: '伺服器名稱', timezone: '時區', optional_settings: '選填設定',
});
const REASONS = Object.freeze({
  invalid_value: '格式不對', needs_https_public_url: '服務網址必須是 HTTPS',
  rejected: '這組設定不被接受', invalid_value_using_default: '格式不對，改用預設值',
});

function parsedUrl(value) { try { return new URL(value); } catch { return null; } }
// an http(s) URL without credentials, query or fragment (what the add-on accepts for an upstream)
function plainHttpUrl(value) {
  const u = parsedUrl(value);
  return Boolean(u && ['http:', 'https:'].includes(u.protocol) && !u.username && !u.password && !u.search && !u.hash &&
    !/[?#]/.test(value));
}
function httpOrigin(value) {
  const u = parsedUrl(value);
  return Boolean(plainHttpUrl(value) && u.pathname === '/');
}
function validTimezone(value) {
  try { new Intl.DateTimeFormat('en-US', { timeZone: value }); return true; } catch { return false; }
}

function settle(env, addonDir = ADDON) {
  const features = [];
  const note = (name, enabled, reason) => {
    if (!features.some(entry => entry.name === name)) features.push({ name, enabled, reason });
  };
  const load = name => require(path.join(addonDir, name));
  const passes = fn => { try { fn(); return true; } catch { return false; } };
  // a single-line setting, trimmed; a multi-line one is the feature's format error
  const value = (key, feature, fallback = '') => {
    try { return text(env, key) || fallback; } catch { note(feature, false, 'invalid_value'); return fallback; }
  };
  const options = {};

  // the bot's address: without one (or with a wrong one) the bot works in a browser on this host
  let publicUrl = value('WTB_PUBLIC_URL', 'public_url');
  if (publicUrl && !httpOrigin(publicUrl)) { note('public_url', false, 'invalid_value'); publicUrl = ''; }
  const setPublic = url => {
    options.public_url = url;
    options.ingress_origin = url ? new URL(url).origin : 'http://127.0.0.1';
  };
  setPublic(publicUrl);
  if (publicUrl && !passes(() => {
    load('ingress-path.cjs').ingressOrigin(options.ingress_origin);
    load('hosting-settings.cjs').hostingSettings(options, () => 'x'.repeat(64));
  })) { note('public_url', false, 'rejected'); setPublic(''); }

  const published = value('WTB_PUBLISHED_URL', 'published_url');
  if (published) {
    if (!plainHttpUrl(published)) note('published_url', false, 'invalid_value');
    else if (!passes(() => load('publication-settings.cjs').publicationSettings({ ...options, published_url: published }))) {
      note('published_url', false, options.public_url.startsWith('https:') ? 'rejected' : 'needs_https_public_url');
    } else options.published_url = published;
  }

  const email = value('WTB_FIRST_ADMIN_EMAIL', 'first_admin_email');
  if (email) {
    if (/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) options.first_admin_email = email;
    else note('first_admin_email', false, 'invalid_value');
  }

  let turns = DEFAULT_TURNS;
  if ((env.WTB_TURNS_MAX_RUNNING || '').trim()) {
    try { turns = turnsMaxRunning(env); } catch { note('turns_max_running', true, 'invalid_value_using_default'); }
  }
  let name = '';
  try { name = serverName(env); } catch { note('server_name', true, 'invalid_value_using_default'); }
  let tz = (typeof env.TZ === 'string' ? env.TZ : '').trim();
  if (!tz) tz = DEFAULT_TZ;
  else if (/[\r\n\0]/.test(tz) || !validTimezone(tz)) { note('timezone', true, 'invalid_value_using_default'); tz = DEFAULT_TZ; }

  // A newer add-on may check something this file does not know yet: then start with no optional setting.
  let settled = options;
  try { validateWithAddon(settled, addonDir); } catch {
    settled = { public_url: '', ingress_origin: 'http://127.0.0.1' };
    note('optional_settings', false, 'rejected');
    validateWithAddon(settled, addonDir); // throws ConfigError: the image itself is broken
  }
  return { options: settled, turns, name, tz, features, retired: retiredSettings(env) };
}

// One line per feature that is not as asked; never a value.
function describeFeature({ name, enabled, reason }) {
  return `${FEATURES[name] || name}${enabled ? '使用預設值' : ' 未啟用'}：${REASONS[reason] || reason}（${name}: ${reason}）`;
}

// The Cockpit page reads this through pair.cjs; written on every start so it never describes an older one.
function writeFeatureStatus(features, dataDir = DATA_DIR) {
  const target = path.join(dataDir, STATUS_FILE);
  const tmp = path.join(dataDir, `.feature-status.${process.pid}.json`);
  const body = { schema: STATUS_SCHEMA, source: 'podman-entry',
    features: features.map(({ name, enabled, reason }) => ({ name, enabled: Boolean(enabled), reason })) };
  fs.writeFileSync(tmp, JSON.stringify(body) + '\n', { mode: 0o644 });
  fs.renameSync(tmp, target);
  return target;
}

function selfTest(addonDir = ADDON) {
  const want = {
    'supervisor.cjs': null, 'launcher.cjs': null, 'qr.cjs': 'qrSvg',
    'ingress-path.cjs': 'ingressOrigin', 'publication-settings.cjs': 'publicationSettings',
    'hosting-settings.cjs': 'hostingSettings',
  };
  for (const [file, fn] of Object.entries(want)) {
    const full = path.join(addonDir, file);
    if (!fs.existsSync(full)) throw new Error(`add-on file missing: ${full}`);
    if (fn && typeof require(full)[fn] !== 'function') throw new Error(`${full} no longer exports ${fn}()`);
  }
  for (const user of ['maus', 'woow-mcp']) {
    if (!fs.readFileSync('/etc/passwd', 'utf8').split('\n').some(line => line.startsWith(user + ':'))) {
      throw new Error(`image user ${user} missing`);
    }
  }
}

function main(argv = process.argv.slice(2), env = process.env) {
  const mode = argv[0] || 'run';
  if (mode === '--self-test') { selfTest(); console.log('entry: self-test passed'); return; }
  if (mode !== 'run' && mode !== '--check') { console.error(`entry: unknown argument ${mode}`); process.exit(2); }
  let settled;
  try {
    settled = settle(env);
  } catch (error) {
    if (!(error instanceof ConfigError)) throw error;
    console.error('woowtechbot: even the default settings are refused by this image; nothing was started.');
    for (const line of error.message.split('\n')) console.error('  - ' + line);
    process.exit(EX_CONFIG);
  }
  for (const feature of settled.features) console.error(`woowtechbot: ${describeFeature(feature)}`);
  if (settled.retired.length) {
    console.error(`woowtechbot: 這些設定已在 0.1.14-1 移除、不再使用，可從設定檔刪掉：${settled.retired.join(', ')}` +
      '（settings removed in 0.1.14-1 and ignored）');
  }
  if (mode === '--check') {
    console.log(settled.features.length ? `woowtechbot: settings OK; ${settled.features.length} item(s) left off or at their default, see above`
      : 'woowtechbot: settings OK');
    return;
  }
  try { writeOptions(settled.options); } catch (error) {
    console.error(`woowtechbot: ${error.message}`);
    process.exit(EX_CONFIG);
  }
  try { writeFeatureStatus(settled.features); } catch (error) {
    console.error(`woowtechbot: could not write ${STATUS_FILE} (${error.code || 'error'}); the Cockpit page will not list what is off`);
  }
  const child = spawn(process.execPath, [path.join(ADDON, 'supervisor.cjs')], {
    stdio: 'inherit', env: addonEnvironment(env, settled.turns, settled.name, settled.tz),
  });
  for (const signal of ['SIGTERM', 'SIGINT', 'SIGHUP']) {
    process.on(signal, () => { if (child.exitCode === null) child.kill(signal); });
  }
  child.on('error', error => { console.error(`woowtechbot: cannot start the add-on: ${error.message}`); process.exit(1); });
  child.on('exit', (code, signal) => {
    process.exit(code ?? (signal ? 128 + (os.constants.signals[signal] || 0) : 1));
  });
}

module.exports = {
  DEFAULT_TZ, EX_CONFIG, FEATURES, PRODUCT_REPOSITORY, REASONS, RETIRED_SETTINGS, STATUS_FILE, STATUS_SCHEMA, ConfigError,
  addonEnvironment, assertTmpfs, buildOptions, describeFeature, retiredSettings, selfTest, serverName, settle,
  turnsMaxRunning, validateWithAddon, writeFeatureStatus, writeOptions,
};
if (require.main === module) main();
