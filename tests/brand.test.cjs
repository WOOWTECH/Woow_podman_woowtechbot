'use strict';
// node --test tests/: brand.cjs on a copy of the base image's web app files. tests/fixtures/brand/rc25 holds
// index.html, rail.html and the web manifest of ghcr.io/woowtech/amd64-woowtechbot:0.1.7-rc.25, plus the
// pieces of its scripts that ask for the icon (About, settings) or only name it (the HA ingress address
// rule). tests/fixtures/brand/paas-icons are the woowtech bot icons that base serves. tests/fixtures/brand/rc26
// holds the same pages and script pieces of 0.1.7-rc.26, which serves the helmet on a white tile
// (tests/fixtures/brand/tile-icons; its iPhone icon is the current one). tests/fixtures/brand/rc27 holds the same
// pieces of 0.1.7-rc.27, which ships the current transparent icons itself.
const test = require('node:test');
const assert = require('node:assert/strict');
const { spawnSync } = require('node:child_process');
const crypto = require('node:crypto');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const dir = path.join(__dirname, '..', 'image', 'rootfs', 'opt', 'woowtechbot-podman');
const script = path.join(dir, 'brand.cjs');
const icons = path.join(dir, 'brand');
const rc25 = path.join(__dirname, 'fixtures', 'brand', 'rc25');
const rc26 = path.join(__dirname, 'fixtures', 'brand', 'rc26');
const rc27 = path.join(__dirname, 'fixtures', 'brand', 'rc27');
const paas = path.join(__dirname, 'fixtures', 'brand', 'paas-icons');
const tile = path.join(__dirname, 'fixtures', 'brand', 'tile-icons');
const blue = path.join(__dirname, 'fixtures', 'brand', 'blue-icons');
const TILE = ['app-icon.svg', 'app-icon-192.png', 'app-icon-512.png'];
const { ICONS, BASE_ICONS } = require(script);
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'wtb-brand-'));
test.after(() => fs.rmSync(tmp, { recursive: true, force: true }));

const sha256 = file => crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');
const short = hex => hex.slice(0, 12);
const TEXTS = ['index.html', 'rail.html', 'manifest.webmanifest', 'assets/App-about.js', 'assets/SettingsModal-icon.js', 'assets/styles-ingress.js'];

let n = 0;
// A web app folder as the base ships it: its pages and scripts with the woowtech bot icons.
function base() {
  const d = path.join(tmp, String(n++));
  fs.mkdirSync(path.join(d, 'assets'), { recursive: true });
  for (const file of TEXTS) fs.copyFileSync(path.join(rc25, file), path.join(d, file));
  for (const file of Object.keys(ICONS)) fs.copyFileSync(path.join(paas, file), path.join(d, file));
  return d;
}
// The same for 0.1.7-rc.26: its pages, the white-tile helmet icons and the iPhone icon it shares with this image.
function base26() {
  const d = path.join(tmp, String(n++));
  fs.mkdirSync(path.join(d, 'assets'), { recursive: true });
  for (const file of TEXTS) fs.copyFileSync(path.join(rc26, file), path.join(d, file));
  for (const file of Object.keys(ICONS)) fs.copyFileSync(path.join(TILE.includes(file) ? tile : blue, file), path.join(d, file));
  return d;
}
const run = (...args) => spawnSync(process.execPath, [script, ...args], { encoding: 'utf8' });
const read = (d, file) => fs.readFileSync(path.join(d, file), 'utf8');
const snapshot = d => Object.fromEntries([...TEXTS, ...Object.keys(ICONS)].map(f => [f, fs.readFileSync(path.join(d, f)).toString('base64')]));

test('the icons in the image and the base copies are the pinned ones', () => {
  for (const file of Object.keys(ICONS)) {
    assert.equal(sha256(path.join(icons, file)), ICONS[file], file);
    assert.equal(sha256(path.join(paas, file)), BASE_ICONS[file][0], `PaaS ${file}`);
  }
  for (const file of TILE) assert.equal(sha256(path.join(tile, file)), BASE_ICONS[file][1], `rc.26 ${file}`);
});

test('the bubble helmet app icon is the avatar drawing: blue, circle, idle', () => {
  const svg = fs.readFileSync(path.join(icons, 'app-icon.svg'), 'utf8');
  assert.match(svg, /<path d="M5 34a27 27 0 1 0 54 0a27 27 0 1 0 -54 0Z" fill="#6183FC" fill-opacity="0.25"\/>/);
  assert.match(svg, /<rect x="17" y="22" width="30" height="26" rx="11" fill="#6183FC"\/>/);
  assert.match(svg, /<circle cx="26" cy="34" r="3.2" fill="#FFFFFF"\/><circle cx="38" cy="34" r="3.2" fill="#FFFFFF"\/>/);
  assert.doesNotMatch(svg, /robot|#377FE6/i);
  assert.doesNotMatch(svg, /<rect width="512"/, 'no tile: the background is transparent');
  assert.match(svg, /scale\(8\.2\)/);
});

test('applies to the rc.25 base: the four icons and every address that asks for them, nothing else', () => {
  const d = base();
  const before = snapshot(d);
  const r = run(d);
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stdout, /bubble helmet icons in place \(7 addresses\)/);
  for (const file of Object.keys(ICONS)) assert.equal(sha256(path.join(d, file)), ICONS[file], file);

  const html = read(d, 'index.html');
  const manifest = read(d, 'manifest.webmanifest');
  assert.ok(html.includes(`href="./app-icon.svg?v=${short(ICONS['app-icon.svg'])}"`));
  assert.ok(html.includes(`href="./apple-touch-icon.png?v=${short(ICONS['apple-touch-icon.png'])}"`));
  assert.ok(html.includes(`href="./manifest.webmanifest?v=${short(crypto.createHash('sha256').update(manifest).digest('hex'))}"`));
  assert.deepEqual(JSON.parse(manifest).icons.map(icon => icon.src),
    [`./app-icon-192.png?v=${short(ICONS['app-icon-192.png'])}`, `./app-icon-512.png?v=${short(ICONS['app-icon-512.png'])}`]);
  for (const file of ['assets/App-about.js', 'assets/SettingsModal-icon.js']) {
    assert.equal(read(d, file), read(rc25, file).replace('app-icon.svg?v=d9f7d603282c', `app-icon.svg?v=${short(ICONS['app-icon.svg'])}`), file);
  }
  for (const [file, base64] of Object.entries(before)) {
    const now = fs.readFileSync(path.join(d, file)).toString('base64');
    if (['rail.html', 'assets/styles-ingress.js'].includes(file)) assert.equal(now, base64, `${file} is untouched`);
  }
  const lines = (a, b) => a.split('\n').filter((line, i) => line !== b.split('\n')[i]).length;
  assert.equal(lines(html, read(rc25, 'index.html')), 3, 'index.html: the icon, iPhone icon and manifest links');
  assert.equal(lines(manifest, read(rc25, 'manifest.webmanifest')), 2, 'the manifest: its two icons');
  for (const [icon, hashes] of Object.entries(BASE_ICONS)) {
    for (const hash of hashes) {
      for (const file of TEXTS) assert.doesNotMatch(read(d, file), new RegExp(`${icon.replace('.', '\\.')}\\?v=${short(hash)}`), `${file} ${icon}`);
    }
  }
  assert.equal(run('--check', d).status, 0);
});

test('a second run changes nothing', () => {
  const d = base();
  assert.equal(run(d).status, 0);
  const before = snapshot(d);
  const r = run(d);
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stdout, /already in place/);
  assert.deepEqual(snapshot(d), before);
});

test('a base that already serves the bubble helmet icons is only checked', () => {
  const d = base();
  assert.equal(run(d).status, 0);
  const shipped = snapshot(d);
  const again = path.join(tmp, String(n++));
  fs.cpSync(d, again, { recursive: true });
  const r = run(again);
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stdout, /already in place/);
  assert.deepEqual(snapshot(again), shipped);
});

test('applies to the real rc.26 base: all four icons and their addresses use the brand blue', () => {
  const d = base26();
  const apple = fs.readFileSync(path.join(d, 'apple-touch-icon.png'));
  assert.equal(run('--check', d).status, 1);
  const r = run(d);
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stdout, /bubble helmet icons in place \(7 addresses\)/);
  for (const file of Object.keys(ICONS)) assert.equal(sha256(path.join(d, file)), ICONS[file], file);
  assert.notDeepEqual(fs.readFileSync(path.join(d, 'apple-touch-icon.png')), apple, 'the iPhone helmet also changes to brand blue');
  const html = read(d, 'index.html');
  assert.ok(html.includes(`href="./app-icon.svg?v=${short(ICONS['app-icon.svg'])}"`));
  assert.ok(html.includes(`href="./apple-touch-icon.png?v=${short(ICONS['apple-touch-icon.png'])}"`));
  for (const file of ['assets/App-about.js', 'assets/SettingsModal-icon.js']) {
    assert.equal(read(d, file), read(rc26, file).replace('app-icon.svg?v=da902053b840', `app-icon.svg?v=${short(ICONS['app-icon.svg'])}`), file);
  }
  assert.equal(run('--check', d).status, 0);
  const from25 = base();
  assert.equal(run(from25).status, 0);
  const strip = text => text.replace(/assets\/[A-Za-z]+-[A-Za-z0-9_-]+\.(js|css)/g, 'assets/X');
  for (const file of ['index.html', 'manifest.webmanifest']) {
    assert.equal(strip(read(from25, file)), strip(read(d, file)), `${file}: rc.25 and rc.26 end up the same`);
  }
});

test('the real rc.27 transparent icons upgrade to the same brand-blue icons as rc.25 and rc.26', () => {
  const d = path.join(tmp, String(n++));
  fs.mkdirSync(path.join(d, 'assets'), { recursive: true });
  for (const file of TEXTS) fs.copyFileSync(path.join(rc27, file), path.join(d, file));
  for (const file of Object.keys(ICONS)) fs.copyFileSync(path.join(blue, file), path.join(d, file));
  const before = snapshot(d);
  assert.equal(run('--check', d).status, 1);
  const r = run(d);
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stdout, /bubble helmet icons in place \(7 addresses\)/);
  assert.notDeepEqual(snapshot(d), before);
  for (const file of Object.keys(ICONS)) assert.equal(sha256(path.join(d, file)), ICONS[file], file);
  assert.equal(run('--check', d).status, 0);
  const strip = text => text.replace(/assets\/[A-Za-z]+-[A-Za-z0-9_-]+\.(js|css)/g, 'assets/X');
  for (const make of [base, base26]) {
    const applied = make();
    assert.equal(run(applied).status, 0);
    for (const file of ['index.html', 'manifest.webmanifest']) assert.equal(strip(read(applied, file)), strip(read(d, file)), `${file}`);
  }
});

test('--check fails on the base as shipped and names the icon', () => {
  const r = run('--check', base());
  assert.equal(r.status, 1);
  assert.match(r.stderr, /app-icon\.svg is still an earlier icon of the base/);
});

test('refuses an unknown or missing icon and writes nothing', () => {
  const d = base();
  const before = snapshot(d);
  fs.writeFileSync(path.join(d, 'app-icon-512.png'), 'not the icon');
  let r = run(d);
  assert.equal(r.status, 1);
  assert.match(r.stderr, /app-icon-512\.png is neither a known earlier icon nor the current bubble helmet one/);
  for (const file of TEXTS) assert.equal(fs.readFileSync(path.join(d, file)).toString('base64'), before[file], file);
  assert.equal(fs.readFileSync(path.join(d, 'app-icon.svg')).toString('base64'), before['app-icon.svg']);
  fs.rmSync(path.join(d, 'app-icon-512.png'));
  r = run(d);
  assert.equal(r.status, 1);
  assert.match(r.stderr, /app-icon-512\.png is missing/);
});

test('stops, writing nothing, when a new base asks for its icons differently', () => {
  for (const [file, from, to, why] of [
    ['assets/App-about.js', 'app-icon.svg?v=d9f7d603282c', 'app-icon.svg?v=0123456789ab', /asks for app-icon\.svg\?v=0123456789ab, which is no known icon/],
    ['index.html', /<link rel="apple-touch-icon"[^>]*>\n/, '', /index\.html does not ask for apple-touch-icon\.png once/],
    ['manifest.webmanifest', './app-icon-192.png?v=18e066279648', './icon-192.png', /does not ask for app-icon-192\.png once/],
    ['index.html', /manifest\.webmanifest\?v=[0-9a-f]{12}/, 'manifest.webmanifest?v=0123456789ab', /manifest\.webmanifest\?v=0123456789ab, which is not the manifest's hash/],
    ['index.html', /<meta name="apple-mobile-web-app-title"[^>]*>\n/, '', /iPhone home screen name is not woowtechbot/],
    ['manifest.webmanifest', '"short_name": "woowtechbot"', '"short_name": "OpenMausBot"', /web manifest name is not woowtechbot/],
  ]) {
    const d = base();
    fs.writeFileSync(path.join(d, file), read(d, file).replace(from, to));
    const before = snapshot(d);
    const r = run(d);
    assert.equal(r.status, 1, `${file}: ${r.stdout}`);
    assert.match(r.stderr, why);
    assert.deepEqual(snapshot(d), before, 'nothing written');
  }
});

test('a web app without index.html is an error, not a crash', () => {
  const d = base();
  fs.rmSync(path.join(d, 'index.html'));
  const r = run(d);
  assert.equal(r.status, 1);
  assert.match(r.stderr, /^brand: ENOENT/);
});

test('usage', () => {
  assert.equal(run().status, 2);
  assert.equal(run('--check').status, 2);
  assert.equal(run('a', 'b').status, 2);
});
