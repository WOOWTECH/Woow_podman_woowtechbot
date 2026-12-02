'use strict';

// This overlay is restricted to the pinned rc.27 server bundle. Active markup is
// always downloaded as inert bytes; it must never be served as a same-origin page.
const fs = require('node:fs');
const crypto = require('node:crypto');
const { spawnSync } = require('node:child_process');
const path = require('node:path');

const file = process.argv[2] || '/app/dist-server/index.js';
const source = fs.readFileSync(file, 'utf8');
const expected = 'd158d276fb472716039935c219af82a30b0195dcfbd4c346efecb92548cd2607';
const actual = crypto.createHash('sha256').update(source).digest('hex');
if (actual !== expected) throw new Error('Unrecognised server bundle: refusing attachment overlay');

let result = source;
function replaceOne(before, after) {
  const first = result.indexOf(before);
  if (first < 0 || result.indexOf(before, first + before.length) !== -1) {
    throw new Error('Attachment overlay anchor is missing or ambiguous');
  }
  result = result.slice(0, first) + after + result.slice(first + before.length);
}

replaceOne('FILE_MIMES={', 'FILE_MIMES={"text/html":".html","image/svg+xml":".svg",');
replaceOne('function mimeFor(path8){switch(extname3(path8).toLowerCase()){',
  'function mimeFor(path8){switch(extname3(path8).toLowerCase()){case".html":return"text/html; charset=utf-8";case".svg":return"image/svg+xml";');
replaceOne('function mimeForExt(ext){switch(ext){',
  'function mimeForExt(ext){switch(ext){case".html":case".svg":return"application/octet-stream";');
replaceOne('(streamsMessageImage||botAttachment?.kind==="image")&&!file2.mime.startsWith("image/")',
  '(streamsMessageImage||botAttachment?.kind==="image")&&(!file2.mime.startsWith("image/")||file2.mime==="image/svg+xml")');
replaceOne('"content-type":file2.mime,"content-length":String(end-start+1)',
  '"content-type":file2.mime.startsWith("text/html")||file2.mime==="image/svg+xml"?"application/octet-stream":file2.mime,"content-length":String(end-start+1)');
replaceOne('headers={"content-type":attachment.mime,"cache-control":"private, no-store","x-content-type-options":"nosniff"}',
  'headers={"content-type":attachment.mime,"cache-control":"private, no-store","x-content-type-options":"nosniff",.../\\.(?:html|svg)$/i.test(m3[1])?{"content-disposition":messageFileDisposition(m3[1])}:{}}');
replaceOne('ATTACH_SUPPORTED_TYPES="images (png, jpg, gif, webp), video (mp4, webm, mov), audio (mp3, m4a, aac, wav, ogg, opus, flac), pdf, Word/Excel/PowerPoint and OpenDocument files, csv, tsv, txt, md, json, rtf, and archives',
  'ATTACH_SUPPORTED_TYPES="images (png, jpg, gif, webp), video (mp4, webm, mov), audio (mp3, m4a, aac, wav, ogg, opus, flac), pdf, Word/Excel/PowerPoint and OpenDocument files, html, svg, csv, tsv, txt, md, json, rtf, and archives');

const temp = path.join(path.dirname(file), `.file-attachments-${process.pid}.js`);
try {
  fs.writeFileSync(temp, result, { mode: fs.statSync(file).mode & 0o777, flag: 'wx' });
  const check = spawnSync(process.execPath, ['--check', temp], { encoding: 'utf8' });
  if (check.status !== 0) throw new Error('Patched bundle did not pass syntax validation');
  fs.renameSync(temp, file);
} finally {
  fs.rmSync(temp, { force: true });
}
