#!/usr/bin/env node
'use strict';
// A disposable, unauthenticated ACP initialize check before installing the image.
const { spawn } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const root = '/opt/woowtechbot-antigravity';
const native = fs.existsSync(root + '/release.json');
const release = native ? JSON.parse(fs.readFileSync(root + '/release.json', 'utf8')) : null;
const binary = native ? root + '/antigravity' : '/opt/woowtechbot-antigravity/agy_acp_server.par';
const harness = '/opt/woowtechbot-antigravity/localharness_external';
try {
  for (const file of (native ? [binary] : [binary, harness])) {
    if (!fs.statSync(file).isFile()) throw new Error('not a regular file');
    fs.accessSync(file, fs.constants.X_OK);
  }
} catch {
  console.error('Antigravity ACP runtime or harness is missing or not executable');
  process.exit(1);
}
const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'wtb-antigravity-check-'));
let settled = false, ok = false, buffer = '';
const child = spawn(binary, native ? ['acp', '--gemini-dir', temp, '--app-data-dir', 'antigravity-acp'] : ['--uid='], {
  cwd: temp,
  env: { PATH: process.env.PATH, HOME: temp, TMPDIR: temp, GEMINI_HOME: temp,
    AGY_ACP_FORCE_FILE_STORAGE: '1', AGY_CLI_DISABLE_AUTO_UPDATE: 'true',
    AGY_CLI_FORCE_FILE_TOKEN_STORAGE: '1', SSH_CONNECTION: '127.0.0.1 0 127.0.0.1 0', ANTIGRAVITY_HARNESS_PATH: harness, PYTHONUNBUFFERED: '1' },
  stdio: ['pipe', 'pipe', 'ignore'],
});
const timer = setTimeout(() => finish(false), 90000);
let forceTimer;
function finish(success) {
  if (settled) return;
  settled = true;
  ok = success;
  clearTimeout(timer);
  child.stdin?.end();
  child.kill('SIGTERM');
  forceTimer = setTimeout(() => child.kill('SIGKILL'), 5000);
  forceTimer.unref();
}
child.on('error', () => finish(false));
child.stdout.setEncoding('utf8');
child.stdout.on('data', chunk => {
  buffer += chunk;
  if (Buffer.byteLength(buffer) > 1024 * 1024) return finish(false);
  let newline;
  while ((newline = buffer.indexOf('\n')) >= 0) {
    const line = buffer.slice(0, newline);
    buffer = buffer.slice(newline + 1);
    let frame;
    try { frame = JSON.parse(line); } catch { continue; }
    if (frame.id !== 1) continue;
    const result = frame.result;
    const advertised = value => value === true || (value && typeof value === 'object' && !Array.isArray(value));
    const version = String(result?.agentInfo?.version ?? '').replace(/^agy_acp_server_/, '');
    const valid = native ? result?.protocolVersion === 1 && result?.agentInfo?.name === 'Antigravity ACP Server'
      && version.replace(/^v/, '') === release.version
      && result?.authMethods?.some(method => method?.id === 'oauth-personal')
      : result?.protocolVersion === 1 && ['antigravity-acp', 'Google Antigravity'].includes(result?.agentInfo?.name)
      && version === '1.4.3' && result?.agentCapabilities?.loadSession === true
      && advertised(result?.agentCapabilities?.sessionCapabilities?.resume)
      && advertised(result?.agentCapabilities?.auth?.logout)
      && Array.isArray(result?.authMethods) && result.authMethods.some(method => method?.id === 'oauth-personal');
    finish(Boolean(valid));
  }
});
child.on('close', () => {
  clearTimeout(timer);
  if (forceTimer) clearTimeout(forceTimer);
  try { fs.rmSync(temp, { recursive: true, force: true }); } catch { ok = false; }
  console.log(ok ? 'Antigravity ACP ' + (native ? release.version : '1.4.3') + ' initialize OK' : 'Antigravity ACP initialize failed');
  process.exitCode = ok ? 0 : 1;
});
child.stdin.on('error', () => finish(false));
child.stdin.write(JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'initialize', params: {
  protocolVersion: 1, clientInfo: { name: 'zed', version: '0.0.0' },
  clientCapabilities: { fs: { readTextFile: false, writeTextFile: false }, terminal: false },
} }) + '\n');
