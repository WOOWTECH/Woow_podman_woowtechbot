'use strict';
// The stand-in for the application in tests/scheduled-backup.sh. It answers what the daily backup asks of the real
// one on its loopback API (health, the bots, the maintenance hold) with the same statuses and fields, and writes down
// what happens to it in its data volume, so the test can read it there and in the backup.
//   /data/mode        how to behave: nothing, busy, busy-late (looks idle, refuses the hold), no-hold,
//                     short-hold (grants 60 s), slow-stop (takes 10 s to stop)
//   /data/events.log  one line for each thing that happened
//   /data/leases      the lease ids given out, which must never show up in a log of the host
const crypto = require('node:crypto');
const fs = require('node:fs');
const http = require('node:http');

const note = line => fs.appendFileSync('/data/events.log', `${line}\n`);
const mode = () => { try { return fs.readFileSync('/data/mode', 'utf8').trim(); } catch { return ''; } };
let hold = null;
const held = () => {
  if (hold && hold.until <= Date.now()) { hold = null; note('hold ran out'); }
  return hold !== null;
};

function takeHold(input) {
  if (held()) return [409, { error: 'The workspace is already held.' }];
  if (mode() === 'busy-late') { note('hold refused'); return [409, { error: 'Wait for bot turns to finish first.' }]; }
  if (!Number.isInteger(input.ttlSeconds) || input.ttlSeconds < 5 || input.ttlSeconds > 600) return [400, { error: 'ttlSeconds' }];
  const ttlSeconds = mode() === 'short-hold' ? 60 : input.ttlSeconds;
  hold = { id: crypto.randomUUID(), until: Date.now() + ttlSeconds * 1000 };
  fs.appendFileSync('/data/leases', `${hold.id}\n`);
  note(`hold taken for ${ttlSeconds} s`);
  return [200, { held: true, leaseId: hold.id, expiresAt: new Date(hold.until).toISOString(), ttlSeconds }];
}

function releaseHold(input) {
  if (!held() || input.leaseId !== hold.id) { note('release without a hold'); return [404, { error: 'No such hold.' }]; }
  hold = null;
  note('hold released');
  return [200, { released: true }];
}

function answer(method, path, input) {
  if (path === '/api/health') return [200, { app: 'stand-in' }];
  if (path === '/api/workspace-backup/hold' && mode() !== 'no-hold') {
    if (method === 'POST') return takeHold(input);
    if (method === 'DELETE') return releaseHold(input);
  }
  if (held()) return [503, { error: 'The workspace is held for maintenance.' }];
  if (method === 'GET' && path === '/api/bots') {
    return [200, { bots: [{ id: 'b1', waitingForTeammates: false, tasks: [{ threadId: 't1', busy: mode() === 'busy' }] }] }];
  }
  return [404, { error: 'Not found.' }];
}

const server = http.createServer((req, res) => {
  const chunks = [];
  req.on('data', chunk => chunks.push(chunk)).on('end', () => {
    let input = {};
    try { input = JSON.parse(Buffer.concat(chunks).toString() || '{}'); } catch { /* an empty input */ }
    const [status, body] = answer(req.method, new URL(req.url, 'http://127.0.0.1').pathname, input);
    res.writeHead(status, { 'content-type': 'application/json' }).end(JSON.stringify(body));
  });
});

// Like the real volume: a file only the bots' user can read, and the link to the options outside the volume.
if (!fs.existsSync('/data/private')) {
  fs.writeFileSync('/data/private', 'only for the bots\n', { mode: 0o600 });
  fs.chownSync('/data/private', 1000, 1000);
  fs.symlinkSync('/run/woowtechbot/options.json', '/data/options.json');
}
server.listen(8799, '127.0.0.1', () => note('started'));
process.on('SIGTERM', () => {
  note('stopping');
  setTimeout(() => { note(held() ? 'stopped while held' : 'stopped without a hold'); process.exit(0); },
    mode() === 'slow-stop' ? 10000 : 100);
});
