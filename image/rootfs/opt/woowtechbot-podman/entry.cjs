#!/usr/bin/env node
'use strict';
// entry.cjs: Podman entry point for the woowtechbot Home Assistant add-on image.
//
// On Home Assistant the Supervisor writes /data/options.json from the add-on options and checks
// them against config.yaml before the add-on starts. Podman has no Supervisor, so this file does
// both jobs and then runs the add-on's own /opt/omb-addon/supervisor.cjs unchanged:
//
//   1. read the WTB_* settings (the env file Quadlet passes) and the optional podman secrets
//      mounted under /run/secrets/woowtechbot-*;
//   2. check them the way the Supervisor checks config.yaml (types, ranges, url, email), then
//      with the add-on's own validators. Every setting is optional (0.1.9): a feature whose
//      settings are missing, half filled or in the wrong format is left off, with one log line
//      naming the feature and a reason code, and everything else starts (settle());
//   3. write the options to a private tmpfs and link /data/options.json to it, so credentials
//      never land in the data volume or in its backups; write which features are off and why to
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
const SECRETS = process.env.WTB_SECRETS_DIR || '/run/secrets';
const RUN_DIR = process.env.WTB_RUN_DIR || '/run/woowtechbot';
const DATA_DIR = process.env.WTB_DATA_DIR || '/data';

// This edition's own repository. From core 0.1.219 the app's About dialog and help menu open its
// releases (What's new) and issues (Send feedback) from OMB_PRODUCT_REPOSITORY; the HA image would
// otherwise point them at the HA add-on's repository. The upstream licence notice stays as it is.
const PRODUCT_REPOSITORY = 'https://github.com/WOOWTECH/Woow_podman_woowtechbot';

// The add-on options that hold credentials come from podman secrets, never from the env file.
const SECRET_OPTIONS = Object.freeze({
  signin_relay_token: 'woowtechbot-signin-relay-token',
  signin_access_client_secret: 'woowtechbot-signin-access-client-secret',
  apporo_odoo_mcp_url: 'woowtechbot-apporo-odoo-mcp-url',
  woow_prod_odoo_mcp_url: 'woowtechbot-woow-prod-odoo-mcp-url',
  android_push_credential: 'woowtechbot-android-push-credential',
});

class ConfigError extends Error {}

function readSecret(name, dir = SECRETS) {
  const file = path.join(dir, name);
  let value;
  try { value = fs.readFileSync(file, 'utf8'); } catch (error) {
    if (error.code === 'ENOENT') return '';
    throw new ConfigError(`secret ${name}: cannot be read`);
  }
  // podman stores what `podman secret create` got; a trailing newline from `echo` is not part of it
  return value.replace(/\r?\n$/, '');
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

// buildOptions(env, secret) -> the add-on options object, the same keys and types the HA
// Supervisor writes. Unset optional settings are left out, as the Supervisor does (it rejects an
// explicit null). Throws ConfigError with every problem it found.
function buildOptions(env, secret = name => readSecret(name)) {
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
  const relay = get('WTB_SIGNIN_RELAY_URL');
  if (relay) {
    if (!isHttpUrl(relay)) problems.push('WTB_SIGNIN_RELAY_URL: must be an http(s) URL');
    options.signin_relay_url = relay;
  }
  const accessId = get('WTB_SIGNIN_ACCESS_CLIENT_ID');
  if (accessId) options.signin_access_client_id = accessId;

  const enabled = get('WTB_LLM_GW_ENABLED', 'false').toLowerCase();
  if (!['true', 'false'].includes(enabled)) problems.push('WTB_LLM_GW_ENABLED: must be true or false');
  options.llm_gw_enabled = enabled === 'true';
  options.llm_gw_upstream = get('WTB_LLM_GW_UPSTREAM');
  const maxTokens = get('WTB_LLM_GW_MAX_TOKENS', '32000');
  if (!/^\d{1,7}$/.test(maxTokens) || Number(maxTokens) < 1 || Number(maxTokens) > 1000000) {
    problems.push('WTB_LLM_GW_MAX_TOKENS: must be a whole number from 1 to 1000000');
  }
  options.llm_gw_max_tokens = Number(maxTokens);
  if (options.llm_gw_enabled && !isHttpUrl(options.llm_gw_upstream)) {
    problems.push('WTB_LLM_GW_UPSTREAM: required as an http(s) URL when WTB_LLM_GW_ENABLED=true');
  }

  const androidPushEnabled = get('WTB_ANDROID_PUSH_ENABLED', 'false').toLowerCase();
  if (!['true', 'false'].includes(androidPushEnabled)) problems.push('WTB_ANDROID_PUSH_ENABLED: must be true or false');
  options.android_push_enabled = androidPushEnabled === 'true';
  options.android_push_relay_url = get('WTB_ANDROID_PUSH_RELAY_URL');

  for (const [option, name] of Object.entries(SECRET_OPTIONS)) {
    let value = '';
    try { value = secret(name); } catch (error) { problems.push(error.message); }
    if (/[\r\n\0]/.test(value)) problems.push(`secret ${name}: must be a single line`);
    // The two Odoo options default to "" in config.yaml; the relay credentials have no default.
    if (value || option.endsWith('_odoo_mcp_url')) options[option] = value.trim();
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
  signin_relay: 'WTB_SIGNIN_RELAY_URL / woowtechbot-signin-relay-token / WTB_SIGNIN_ACCESS_CLIENT_ID',
  hosting: 'WTB_PUBLIC_URL', odoo: 'woowtechbot-*-odoo-mcp-url secrets',
  android_push: 'WTB_ANDROID_PUSH_ENABLED / WTB_ANDROID_PUSH_RELAY_URL / woowtechbot-android-push-credential',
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
  run('signin_relay', () => load('mail-settings.cjs').mailSettings(options, {}));
  run('odoo', () => load('odoo-mcp-settings.cjs').odooMcpSettings(options));
  run('android_push', () => load('android-push-settings.cjs').androidPushSettings(options));
  if (problems.length) throw new ConfigError(problems.join('\n'));
}

// The options carry credentials: refuse to write them anywhere but a tmpfs.
function assertTmpfs(dir, mounts = fs.readFileSync('/proc/self/mounts', 'utf8')) {
  const real = fs.realpathSync(dir);
  const ok = mounts.split('\n').some(line => {
    const [, mountPoint, type] = line.split(' ');
    return type === 'tmpfs' && mountPoint === real;
  });
  if (!ok) throw new ConfigError(`${dir} is not a private tmpfs mount; refusing to write credentials there`);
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
  // are the source of truth, and its credentials must not stay in the volume.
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
// settle(env, secret, addonDir) -> { options, turns, name, tz, features }. The strict checks above stay
// what they were (the settings page agrees with them); settle() runs the same checks one feature at a
// time and leaves a feature off instead of refusing the start. features lists only the features that
// are not as asked: { name, enabled, reason } with reason codes from REASONS. enabled true means the
// value was replaced by its default. No value, secret or URL ever goes into a feature entry.
const DEFAULT_TZ = 'Asia/Taipei';
const DEFAULT_TURNS = '3';
const DEFAULT_MAX_TOKENS = 32000;
const STATUS_FILE = '.woowtechbot-feature-status.json';
const STATUS_SCHEMA = 'woowtechbot-feature-status-v1';
const FEATURES = Object.freeze({
  public_url: '手機可連線的服務網址', published_url: '發布網站的獨立網址', first_admin_email: '首位管理員 email',
  signin_relay: '公司登入信代寄', cloudflare_access: 'Cloudflare Access 服務驗證', llm_gw: '模型輸出上限閘道',
  llm_gw_max_tokens: 'OpenAI 相容模型輸出上限', android_push: 'Android 推播', apporo_odoo_mcp: 'Apporo Odoo MCP',
  woow_prod_odoo_mcp: 'WOOWTECH Odoo 正式站 MCP', turns_max_running: '同時任務數', server_name: '伺服器名稱',
  timezone: '時區', optional_settings: '選填設定',
});
const REASONS = Object.freeze({
  invalid_value: '格式不對', invalid_switch: '開關只能是 true 或 false', missing_url: '缺少代寄網址',
  invalid_url: '網址格式不對', missing_token: '缺少專用權杖', missing_client_id: '缺少 Client ID',
  missing_client_secret: '缺少 Client Secret', missing_upstream: '缺少模型服務網址',
  invalid_upstream: '模型服務網址格式不對', missing_relay_url: '缺少推播中繼網址',
  invalid_relay_url: '推播中繼網址格式不對', missing_credential: '缺少推播安裝權杖', invalid_credential: '權杖格式不對',
  needs_https_public_url: '服務網址必須是 HTTPS', secret_unreadable: '讀不到對應的 podman secret',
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
function relayUrlOk(value, pathname) {
  const u = parsedUrl(value);
  return Boolean(plainHttpUrl(value) && u.protocol === 'https:' && u.pathname === pathname);
}
function validTimezone(value) {
  try { new Intl.DateTimeFormat('en-US', { timeZone: value }); return true; } catch { return false; }
}

function settle(env, secret = name => readSecret(name), addonDir = ADDON) {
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
  const sw = (key, feature) => {
    const raw = value(key, feature, 'false').toLowerCase();
    if (raw === 'true' || raw === 'false') return raw === 'true';
    note(feature, false, 'invalid_switch');
    return false;
  };
  // credentials: '' when absent; problems are reported by the feature that needs the value
  const creds = {}, credProblem = {};
  for (const [option, name] of Object.entries(SECRET_OPTIONS)) {
    let raw = '';
    try { raw = secret(name); } catch { credProblem[option] = 'secret_unreadable'; }
    if (/[\r\n\0]/.test(raw)) { credProblem[option] = 'invalid_credential'; raw = ''; }
    creds[option] = raw.trim();
  }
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

  // company sign-in mail: the URL and its token together, the Cloudflare Access pair on top of them
  const relay = value('WTB_SIGNIN_RELAY_URL', 'signin_relay');
  const token = creds.signin_relay_token;
  if (relay || token || credProblem.signin_relay_token) {
    let reason = '';
    if (!relay) reason = 'missing_url';
    else if (!relayUrlOk(relay, '/api/woowtechbot/signin-mail')) reason = 'invalid_url';
    else if (credProblem.signin_relay_token) reason = credProblem.signin_relay_token;
    else if (!token) reason = 'missing_token';
    if (reason) note('signin_relay', false, reason);
    else {
      const mail = { signin_relay_url: relay, signin_relay_token: token };
      const accessId = value('WTB_SIGNIN_ACCESS_CLIENT_ID', 'cloudflare_access');
      const accessSecret = creds.signin_access_client_secret;
      if (accessId || accessSecret || credProblem.signin_access_client_secret) {
        if (credProblem.signin_access_client_secret) note('cloudflare_access', false, credProblem.signin_access_client_secret);
        else if (!accessSecret) note('cloudflare_access', false, 'missing_client_secret');
        else if (!accessId) note('cloudflare_access', false, 'missing_client_id');
        else if (!/^[A-Za-z0-9._-]{1,256}$/.test(accessId)) note('cloudflare_access', false, 'invalid_value');
        else Object.assign(mail, { signin_access_client_id: accessId, signin_access_client_secret: accessSecret });
      }
      if (passes(() => load('mail-settings.cjs').mailSettings({ ...options, ...mail }, {}))) Object.assign(options, mail);
      else if (mail.signin_access_client_id && passes(() => load('mail-settings.cjs').mailSettings({ ...options,
        signin_relay_url: relay, signin_relay_token: token }, {}))) {
        note('cloudflare_access', false, 'rejected');
        Object.assign(options, { signin_relay_url: relay, signin_relay_token: token });
      } else note('signin_relay', false, 'rejected');
    }
  }

  // the optional request-normalising gateway and the output ceiling every model call uses
  let gateway = sw('WTB_LLM_GW_ENABLED', 'llm_gw');
  let upstream = value('WTB_LLM_GW_UPSTREAM', 'llm_gw');
  if (gateway) {
    if (!upstream) { note('llm_gw', false, 'missing_upstream'); gateway = false; }
    else if (!plainHttpUrl(upstream)) { note('llm_gw', false, 'invalid_upstream'); gateway = false; }
  }
  if (!gateway && upstream && !plainHttpUrl(upstream)) upstream = '';
  options.llm_gw_enabled = gateway;
  options.llm_gw_upstream = upstream;
  let maxTokens = '';
  try { maxTokens = text(env, 'WTB_LLM_GW_MAX_TOKENS') || String(DEFAULT_MAX_TOKENS); } catch { /* multi-line: default */ }
  if (/^\d{1,7}$/.test(maxTokens) && Number(maxTokens) >= 1 && Number(maxTokens) <= 1000000) options.llm_gw_max_tokens = Number(maxTokens);
  else {
    note('llm_gw_max_tokens', true, 'invalid_value_using_default');
    options.llm_gw_max_tokens = DEFAULT_MAX_TOKENS;
  }

  // Android push: the switch, the relay URL and this installation's credential
  let push = sw('WTB_ANDROID_PUSH_ENABLED', 'android_push');
  const pushUrl = value('WTB_ANDROID_PUSH_RELAY_URL', 'android_push');
  const pushUrlOk = Boolean(pushUrl) && relayUrlOk(pushUrl, '/v1/android-push');
  const credential = creds.android_push_credential;
  const credentialOk = /^[A-Za-z0-9_-]{43,128}$/.test(credential);
  if (push) {
    let reason = '';
    if (!pushUrl) reason = 'missing_relay_url';
    else if (!pushUrlOk) reason = 'invalid_relay_url';
    else if (credProblem.android_push_credential) reason = credProblem.android_push_credential;
    else if (!credential) reason = 'missing_credential';
    else if (!credentialOk) reason = 'invalid_credential';
    if (reason) { note('android_push', false, reason); push = false; }
  }
  options.android_push_enabled = push;
  options.android_push_relay_url = pushUrlOk ? pushUrl : '';
  if (credential && credentialOk) options.android_push_credential = credential;
  if (!passes(() => load('android-push-settings.cjs').androidPushSettings(options))) {
    if (push) note('android_push', false, 'rejected');
    options.android_push_enabled = false;
  }

  // the two read-only Odoo gateways, each on its own
  for (const [option, feature] of [['apporo_odoo_mcp_url', 'apporo_odoo_mcp'], ['woow_prod_odoo_mcp_url', 'woow_prod_odoo_mcp']]) {
    options[option] = '';
    if (credProblem[option]) { note(feature, false, credProblem[option] === 'invalid_credential' ? 'invalid_value' : credProblem[option]); continue; }
    if (!creds[option]) continue;
    const alone = { ...options, apporo_odoo_mcp_url: '', woow_prod_odoo_mcp_url: '', [option]: creds[option] };
    if (passes(() => load('odoo-mcp-settings.cjs').odooMcpSettings(alone))) options[option] = creds[option];
    else note(feature, false, 'invalid_value');
  }
  if (!passes(() => load('odoo-mcp-settings.cjs').odooMcpSettings(options))) {
    for (const [option, feature] of [['apporo_odoo_mcp_url', 'apporo_odoo_mcp'], ['woow_prod_odoo_mcp_url', 'woow_prod_odoo_mcp']]) {
      if (options[option]) { note(feature, false, 'rejected'); options[option] = ''; }
    }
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
    settled = { public_url: '', ingress_origin: 'http://127.0.0.1', llm_gw_enabled: false, llm_gw_upstream: '',
      llm_gw_max_tokens: options.llm_gw_max_tokens, android_push_enabled: false, android_push_relay_url: '',
      apporo_odoo_mcp_url: '', woow_prod_odoo_mcp_url: '' };
    note('optional_settings', false, 'rejected');
    validateWithAddon(settled, addonDir); // throws ConfigError: the image itself is broken
  }
  return { options: settled, turns, name, tz, features };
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
    'hosting-settings.cjs': 'hostingSettings', 'mail-settings.cjs': 'mailSettings',
    'odoo-mcp-settings.cjs': 'odooMcpSettings',
    'android-push-settings.cjs': 'androidPushSettings',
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
  DEFAULT_TZ, EX_CONFIG, FEATURES, PRODUCT_REPOSITORY, REASONS, SECRET_OPTIONS, STATUS_FILE, STATUS_SCHEMA, ConfigError,
  addonEnvironment, assertTmpfs, buildOptions, describeFeature, readSecret, selfTest, serverName, settle, turnsMaxRunning,
  validateWithAddon, writeFeatureStatus, writeOptions,
};
if (require.main === module) main();
