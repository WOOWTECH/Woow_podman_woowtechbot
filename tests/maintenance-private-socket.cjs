// Disposable-container experiment, not wired into the application or the backup scheduler.
// The root parent creates a private Unix socket and hands the listening fd to a non-root child.
'use strict';
const fs = require('node:fs');
const net = require('node:net');
const os = require('node:os');
const path = require('node:path');
const assert = require('node:assert/strict');
const { spawn, spawnSync } = require('node:child_process');
const { once } = require('node:events');

async function childMain() {
  const { WorkspaceBackupMaintenance } = await import('/app/dist-server/server/workspace-backup-maintenance.js');
  const gate = new WorkspaceBackupMaintenance();
  let busy = false;
  let unlock = null;
  let operation = null;
  const hooks = { idle: () => !busy, pause() {}, resume() {}, async flush() {} };
  const server = net.createServer(socket => {
    socket.setEncoding('utf8');
    let input = '';
    socket.on('error', () => {});
    socket.on('data', chunk => {
      input += chunk;
      if (!input.includes('\n')) return;
      const command = input.split('\n', 1)[0];
      const reply = result => { if (!socket.destroyed) socket.end(`${result}\n`); };
      if (command === 'busy') { busy = true; reply('ok'); }
      else if (command === 'idle') { busy = false; reply('ok'); }
      else if (command === 'work') {
        try { gate.request()(); reply('accepted'); } catch { reply('blocked'); }
      } else if (command === 'hold') {
        if (operation) { reply('already-held'); return; }
        operation = gate.run(async () => {
          await new Promise(resolve => { unlock = resolve; reply('held'); });
        }, hooks).catch(error => { reply(`error:${error.status || 'unexpected'}`); })
          .finally(() => { operation = null; unlock = null; });
      } else if (command === 'release') {
        if (!unlock) { reply('not-held'); return; }
        unlock();
        operation.then(() => reply('released'));
      } else reply('unknown');
    });
  });
  server.listen({ fd: 3 }, () => process.stdout.write('ready\n'));
}

function command(socketPath, request) {
  return new Promise((resolve, reject) => {
    const socket = net.createConnection(socketPath);
    let response = '';
    socket.setEncoding('utf8');
    socket.setTimeout(3000, () => socket.destroy(new Error('socket timeout')));
    socket.on('connect', () => socket.write(`${request}\n`));
    socket.on('data', data => { response += data; });
    socket.on('end', () => resolve(response.trim()));
    socket.on('error', reject);
  });
}

async function main() {
  assert.equal(process.getuid(), 0, 'run as root inside a disposable container');
  const uid = Number(spawnSync('id', ['-u', 'maus'], { encoding: 'utf8' }).stdout.trim());
  const gid = Number(spawnSync('id', ['-g', 'maus'], { encoding: 'utf8' }).stdout.trim());
  assert.ok(uid > 0 && gid > 0);
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'wtb-private-socket-'));
  fs.chmodSync(dir, 0o700);
  const socketPath = path.join(dir, 'control.sock');
  const bootstrapPath = path.join(dir, 'bootstrap.sock');
  const parent = net.createServer(socket => socket.destroy());
  let child;
  try {
    parent.listen(bootstrapPath);
    await once(parent, 'listening');
    // Node unlinks its original socket name when this parent closes the server.
    fs.linkSync(bootstrapPath, socketPath);
    // An open listening socket survives privilege dropping and descriptor inheritance.
    child = spawn(process.execPath, [__filename, 'child'], {
      uid, gid, stdio: ['ignore', 'pipe', 'inherit', parent._handle.fd],
    });
    const [ready] = await once(child.stdout, 'data');
    assert.equal(String(ready).trim(), 'ready');
    parent.close();
    const probe = spawnSync(process.execPath, ['-e', `const n=require('node:net');const s=n.connect(process.argv[1]);s.on('connect',()=>process.exit(1));s.on('error',e=>process.exit(e.code==='EACCES'?0:2))`, socketPath], { uid, gid, timeout: 3000 });
    assert.equal(probe.status, 0, 'unprivileged process must not connect');
    assert.equal(await command(socketPath, 'busy'), 'ok');
    assert.equal(await command(socketPath, 'hold'), 'error:409');
    assert.equal(await command(socketPath, 'idle'), 'ok');
    assert.equal(await command(socketPath, 'hold'), 'held');
    // The first client's connection has already closed; the gate must still block work.
    assert.equal(await command(socketPath, 'work'), 'blocked');
    assert.equal(await command(socketPath, 'release'), 'released');
    assert.equal(await command(socketPath, 'work'), 'accepted');
    process.stdout.write('private socket experiment: unprivileged access denied; busy refused; disconnect keeps gate; explicit release resumes work\n');
  } finally {
    if (child) { child.kill('SIGTERM'); await once(child, 'exit').catch(() => {}); }
    if (parent.listening) parent.close();
    fs.rmSync(dir, { recursive: true, force: true });
  }
}
if (process.argv[2] === 'child') childMain().catch(error => { console.error(error); process.exitCode = 1; });
else main().catch(error => { console.error(error); process.exitCode = 1; });
