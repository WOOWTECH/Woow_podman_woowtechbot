'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const crypto = require('node:crypto');
const { spawnSync } = require('node:child_process');
const { repair, LEGACY_SHA, CURRENT_SHA, oldText, newText } = require('../scripts/repair-file-delivery.cjs');

const current = fs.readFileSync(path.join(__dirname, '../image/skills/file-delivery/SKILL.md'), 'utf8');
const legacy = current.replace(newText, oldText);
const hash = (s) => crypto.createHash('sha256').update(s).digest('hex');
function fixture(t, content) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'file-delivery-repair-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const file = path.join(dir, 'SKILL.md');
  if (content !== undefined) fs.writeFileSync(file, content, { mode: 0o600 });
  return { file, backup: path.join(dir, 'SKILL.before-html-svg-20261204.bak') };
}
test('repairs only the known legacy file and preserves a backup; second run is a no-op', (t) => {
  assert.equal(hash(legacy), LEGACY_SHA); assert.equal(hash(current), CURRENT_SHA);
  const f = fixture(t, legacy);
  assert.equal(repair(f.file), 'repaired');
  assert.equal(fs.readFileSync(f.file, 'utf8'), current);
  assert.equal(fs.readFileSync(f.backup, 'utf8'), legacy);
  assert.equal(fs.statSync(f.file).mode & 0o777, 0o600);
  assert.equal(repair(f.file), 'current');
});
test('does not change a custom file or create a missing skill', (t) => {
  const f = fixture(t, legacy + '\ncustom');
  assert.equal(repair(f.file), 'custom-or-unknown');
  assert.equal(fs.readFileSync(f.file, 'utf8'), legacy + '\ncustom');
  fs.unlinkSync(f.file); assert.equal(repair(f.file), 'missing');
  assert.equal(fs.existsSync(f.backup), false);
});
test('refuses a symlink and a conflicting backup without modifying the skill', (t) => {
  const f = fixture(t, legacy);
  fs.writeFileSync(f.backup, 'different');
  assert.throws(() => repair(f.file)); assert.equal(fs.readFileSync(f.file, 'utf8'), legacy);
  const link = path.join(path.dirname(f.file), 'link'); fs.symlinkSync(f.file, link);
  assert.equal(repair(link), 'unsupported');
});
test('the stdin entry point actually repairs the specified legacy fixture', (t) => {
  const f = fixture(t, legacy);
  const source = fs.readFileSync(path.join(__dirname, '../scripts/repair-file-delivery.cjs'));
  const result = spawnSync(process.execPath, ['-', f.file], { input: source, encoding: 'utf8' });
  assert.equal(result.status, 0, result.stderr);
  assert.match(result.stdout, /file-delivery guidance: repaired/);
  assert.equal(fs.readFileSync(f.file, 'utf8'), current);
});
