// Run against the actual pinned image in an isolated container. This tests the upstream primitive,
// not the missing external cold-backup lease or the entire application's admission paths.
import assert from 'node:assert/strict';
import { WorkspaceBackupMaintenance } from '/app/dist-server/server/workspace-backup-maintenance.js';

const gate = new WorkspaceBackupMaintenance();
let paused = false;
let idle = true;
let release;
const waiting = new Promise(resolve => { release = resolve; });
const hooks = {
  idle: () => idle,
  pause: () => { paused = true; },
  resume: () => { paused = false; },
  flush: async () => {},
};

const inflight = gate.request();
await assert.rejects(gate.run(async () => {}, hooks), e => e.status === 409);
inflight();
idle = false;
await assert.rejects(gate.run(async () => {}, hooks), e => e.status === 409);
idle = true;
const job = gate.run(async () => waiting, hooks);
await new Promise(resolve => setImmediate(resolve));
assert.equal(gate.active, true);
assert.equal(paused, true);
assert.throws(() => gate.request(), e => e.status === 503);
release();
await job;
assert.equal(gate.active, false);
assert.equal(paused, false);
const done = gate.request();
done();
await assert.rejects(gate.run(async () => { throw Error('simulated failure'); }, hooks), /simulated failure/);
assert.equal(gate.active, false);
assert.equal(paused, false);
await assert.rejects(gate.run(async () => {}, { ...hooks, flush: async () => { idle = false; } }), e => e.status === 409);
assert.equal(gate.active, false);
assert.equal(paused, false);
console.log('maintenance primitive: pending requests, busy, held gate, release and failures passed');
