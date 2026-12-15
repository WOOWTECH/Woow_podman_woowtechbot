'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawnSync } = require('node:child_process');

test('an unknown server bundle is refused without modifying it', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'wtb-attachment-overlay-'));
  try {
    const bundle = path.join(dir, 'index.js');
    fs.writeFileSync(bundle, 'console.log("unknown server");\n');
    const run = spawnSync(process.execPath, [path.join(__dirname, '../image/rootfs/opt/woowtechbot-podman/file-attachments.cjs'), bundle], { encoding: 'utf8' });
    assert.notEqual(run.status, 0);
    assert.match(run.stderr, /Unrecognised server bundle/);
    assert.equal(fs.readFileSync(bundle, 'utf8'), 'console.log("unknown server");\n');
    assert.deepEqual(fs.readdirSync(dir), ['index.js']);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});
