'use strict';

// Only repair the exact legacy file installed by bb6baa5. User-edited skills
// are not ours to migrate. The backup stays beside the original in /data.
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');

const LEGACY_SHA = '99a2b8d695e0e9f52a87b8d28d9d4b51acf02952fd1933d622943343b43e9425';
const CURRENT_SHA = '7712d92aa8a9797ce71c4e57711f66a07b3d7d91c32c4b26e5c133884f941b5a';
const oldText = '`attach_file` currently accepts PDF, Office formats, MP4, PNG and ZIP, among others, but rejects raw HTML and SVG. For HTML or SVG delivery, preserve the original file(s) inside a ZIP and attach the archive; explain this when delivering.';
const newText = 'Attach requested HTML and SVG as original files when supported; if the server rejects them, preserve the originals in a ZIP and explain the fallback.';
const sha = (bytes) => crypto.createHash('sha256').update(bytes).digest('hex');

function repair(file) {
  let stat;
  try { stat = fs.lstatSync(file); } catch (err) { if (err.code === 'ENOENT') return 'missing'; throw err; }
  if (!stat.isFile() || stat.isSymbolicLink()) return 'unsupported';
  const bytes = fs.readFileSync(file);
  const digest = sha(bytes);
  if (digest === CURRENT_SHA) return 'current';
  if (digest !== LEGACY_SHA) return 'custom-or-unknown';
  const text = bytes.toString('utf8');
  if (text.split(oldText).length !== 2) throw new Error('legacy guidance is not unique');
  const updated = Buffer.from(text.replace(oldText, newText));
  if (sha(updated) !== CURRENT_SHA) throw new Error('updated guidance hash mismatch');
  const backup = path.join(path.dirname(file), 'SKILL.before-html-svg-20261204.bak');
  try { fs.writeFileSync(backup, bytes, { flag: 'wx', mode: 0o600 }); }
  catch (err) {
    if (err.code !== 'EEXIST' || !fs.lstatSync(backup).isFile() || fs.lstatSync(backup).isSymbolicLink() || sha(fs.readFileSync(backup)) !== LEGACY_SHA) throw err;
  }
  const tmp = path.join(path.dirname(file), `.skill-repair-${process.pid}-${crypto.randomBytes(8).toString('hex')}`);
  try {
    fs.writeFileSync(tmp, updated, { flag: 'wx', mode: stat.mode & 0o777 });
    if (sha(fs.readFileSync(file)) !== LEGACY_SHA) throw new Error('guidance changed during repair');
    fs.renameSync(tmp, file);
  } finally { fs.rmSync(tmp, { force: true }); }
  return 'repaired';
}

// Node's stdin entry point has no require.main, unlike a script on disk.
if (require.main === module || (process.argv[1] === '-' && !module.parent)) {
  try {
    const outcome = repair(process.argv[2] || '/data/.openmausbot/skills/file-delivery/SKILL.md');
    console.log(`file-delivery guidance: ${outcome}`);
    if (outcome === 'unsupported') process.exitCode = 1;
  } catch (err) { console.error(`file-delivery guidance repair failed: ${err.message}`); process.exitCode = 1; }
}
module.exports = { repair, LEGACY_SHA, CURRENT_SHA, oldText, newText };
