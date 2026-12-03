'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const root = path.join(__dirname, '../image/skills/file-delivery');
const manifest = JSON.parse(fs.readFileSync(path.join(root, 'manifest.json'), 'utf8'));
const instructions = fs.readFileSync(path.join(root, 'SKILL.md'), 'utf8');

test('file delivery skill is available to all bots for the requested formats', () => {
  assert.equal(manifest.id, path.basename(root));
  assert.equal(manifest.defaultEnabled, true);
  assert.deepEqual(manifest.requiredCapabilities, []);
  for (const query of ['做一份 PDF', '製作 Word 文件', 'PPT 簡報', 'MP4 影片', 'HTML 網頁', 'ZIP 壓縮', 'Excel 試算表']) {
    assert.ok(manifest.triggerTerms.some(term => query.toLowerCase().includes(term.toLowerCase())), query);
  }
  assert.match(instructions, /^---\nname: file-delivery\ndescription: .+\n---/);
});
