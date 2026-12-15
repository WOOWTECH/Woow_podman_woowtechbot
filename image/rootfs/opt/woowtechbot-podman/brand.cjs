#!/usr/bin/env node
'use strict';
// brand.cjs: the web app's icons are the bubble helmet of the bot avatars (patch 0019 of the HA add-on) on a
// transparent background, as the avatars are drawn on the site; the iPhone icon keeps a white square (iOS
// fills transparent pixels with black). image/brand/make-icons.mjs draws them; HA ships the same files since
// 0.1.7-rc.27. Earlier bases serve earlier icons: HA rc.26 the same helmet on a white tile, rc.25 and older the
// woowtech bot icons of the PaaS edition (blue tile, robot). While the image is built this script:
//   - checks that each icon in /app/dist/ is one of those earlier ones or already the current one, so a base
//     with other icons stops the build instead of reaching the host;
//   - copies the bubble helmet icons of /opt/woowtechbot-podman/brand over them;
//   - gives every address of an icon ?v=<first 12 hex digits of the file's sha256>, as the base does for its
//     own icons: the two links in index.html, the two icons of the web manifest, the scripts that show the
//     icon in About and in settings, and the manifest's own address in index.html. Cloudflare and browsers
//     keep an icon for 4 hours by its address, so a new address shows the new icon at once. The scripts keep
//     their file names.
//   - checks that the iPhone home screen name and the web manifest name are woowtechbot.
// When a base serves these same icons, it changes nothing and only checks.
//   brand.cjs <dist>          apply; fails, writing nothing, when the files are not as expected
//   brand.cjs --check <dist>  only check that it is applied
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');

// sha256 of brand/ next to this script: the bubble helmet icons (table in image/brand/README.md).
const ICONS = {
  'app-icon.svg': '4a991ddc765b7965f9a8ce2b5fd4ccaaf72af25e431a9fa1a20e0437d66d0d60',
  'app-icon-192.png': 'd9fbee8920207bb7785c687f420206e6d16f07d71cf8f0c583c336a2f51eb7a3',
  'app-icon-512.png': 'b72b2084d7653dff9b74d643fcbe6653cee2d986f7fe2c93abb01ee507da8e0e',
  'apple-touch-icon.png': '20bc2578d17d24a762ac8e02999a4d53da4f3da8dc291a1a2605232927ca0a3b',
};
// sha256 of the earlier icons a base may serve, the only ones this script replaces: the PaaS woowtech bot icons
// (HA 0.1.7-rc.19 to rc.25; tests/fixtures/brand/paas-icons) and the white-tile helmet of HA 0.1.7-rc.26
// (tests/fixtures/brand/tile-icons; its iPhone icon is the current one).
const BASE_ICONS = {
  'app-icon.svg': ['d9f7d603282c81a3a6645cbffdd4427ac1c5613d71fe1b994c6bb79689ab5f39', 'da902053b84000f0fb35fa80dfd94b431232c80bbcad1e8922b0edb9e6c09cae', '72a72a6a16cbc3f94492fcfa151b8186c3279b005b570d8eb823ab1ce38c256a'],
  'app-icon-192.png': ['18e0662796488c75f37a1f9962886d422f001d0abe1271ddc23042eeca259ca1', '155278417865a75afb228e600980aa9f06454e1ea32260c368e5ebf52f62e639', 'fab3d0f4f8896961cb3222d85e1eb3346f2ce9e9f8d803e30c0c09ce518520e8'],
  'app-icon-512.png': ['5f13e4046b1014d25c5689da4a47cacba3bf7ef5223df08d237985315cb69c6e', 'cfb61700608f9e8f0f6788062c38ada11f5dbbc066ffd04513ea69a542c3041d', '76e139269bcb2202723956e45a317bbf5bb49c736fe67fc992c74c8222359f81'],
  'apple-touch-icon.png': ['217fe540639eabae893ba14d284d913f2bd31b76a545d1d1612ef56ef3f8e1ac', '0316ef5e3ec4d9b1d3ddf66b843834eee9a16795225aa4d72e59c532fb9d3a7f'],
};
const SOURCE = path.join(__dirname, 'brand');
const NAME = 'woowtechbot';
const TITLE = /<meta name="apple-mobile-web-app-title" content="([^"]*)" \/>/g;
const MANIFEST = /(?<=[./])manifest\.webmanifest\?v=([0-9a-f]{12})(?![0-9a-f])/g;
// What index.html and the web manifest must ask for once each.
const ONCE = { 'index.html': ['app-icon.svg', 'apple-touch-icon.png'], 'manifest.webmanifest': ['app-icon-192.png', 'app-icon-512.png'] };

const sha256 = bytes => crypto.createHash('sha256').update(bytes).digest('hex');
const short = hex => hex.slice(0, 12);
const quote = s => s.replace(/[.?]/g, '\\$&');
// "./app-icon.svg?v=…" in the pages, "/app-icon.svg?v=…" in the scripts.
const versioned = file => new RegExp(`(?<=[./])${quote(file)}\\?v=([0-9a-f]{12})(?![0-9a-f])`, 'g');

class BrandError extends Error {}
const fail = message => { throw new BrandError(message); };
const count = (text, re) => (text.match(re) || []).length;

// The text files that may hold an icon address: the pages, the web manifest, the scripts and styles.
function texts(dist) {
  const top = fs.readdirSync(dist).filter(f => f.endsWith('.html') || f === 'manifest.webmanifest');
  if (!top.includes('index.html')) fs.readFileSync(path.join(dist, 'index.html'));
  const assets = path.join(dist, 'assets');
  const inner = fs.existsSync(assets) ? fs.readdirSync(assets).filter(f => /\.(js|css)$/.test(f)).map(f => `assets/${f}`) : [];
  return [...top, ...inner];
}

// What has to change, without writing anything: { copy: [icon files], writes: Map(file -> text), addresses }.
function plan(dist) {
  const copy = [];
  for (const [file, want] of Object.entries(ICONS)) {
    let got;
    try { got = sha256(fs.readFileSync(path.join(dist, file))); } catch { fail(`${file} is missing`); }
    if (got === want) continue;
    if (!BASE_ICONS[file].includes(got)) fail(`${file} is neither a known earlier icon nor the current bubble helmet one: the base changed, look before building`);
    copy.push(file);
  }
  const writes = new Map();
  let addresses = 0;
  let manifestBefore, manifestAfter;
  for (const file of texts(dist)) {
    const before = fs.readFileSync(path.join(dist, file), 'utf8');
    let text = before;
    for (const icon of Object.keys(ICONS)) {
      text = text.replace(versioned(icon), (match, v) => {
        if (v !== short(ICONS[icon]) && !BASE_ICONS[icon].some(hex => short(hex) === v)) fail(`${file} asks for ${icon}?v=${v}, which is no known icon: the base changed, look before building`);
        addresses += 1;
        return `${icon}?v=${short(ICONS[icon])}`;
      });
    }
    for (const icon of ONCE[file] || []) {
      if (count(text, versioned(icon)) !== 1) fail(`${file} does not ask for ${icon} once: the base changed, look before building`);
    }
    if (file === 'manifest.webmanifest') { manifestBefore = before; manifestAfter = text; }
    if (text !== before) writes.set(file, text);
  }
  if (manifestAfter === undefined) fail('manifest.webmanifest is missing');
  let json;
  try { json = JSON.parse(manifestAfter); } catch { fail('manifest.webmanifest is not valid JSON'); }
  if (json.name !== NAME || json.short_name !== NAME) fail('the web manifest name is not woowtechbot');

  let html = writes.get('index.html') ?? fs.readFileSync(path.join(dist, 'index.html'), 'utf8');
  const titles = [...html.matchAll(TITLE)];
  if (titles.length !== 1 || titles[0][1] !== NAME) fail('the iPhone home screen name is not woowtechbot: the base changed, look before building');
  if (count(html, MANIFEST) !== 1) fail('index.html does not ask for manifest.webmanifest once: the base changed, look before building');
  const known = [short(sha256(manifestBefore)), short(sha256(manifestAfter))];
  html = html.replace(MANIFEST, (match, v) => {
    if (!known.includes(v)) fail(`index.html asks for manifest.webmanifest?v=${v}, which is not the manifest's hash: the base changed, look before building`);
    return `manifest.webmanifest?v=${known[1]}`;
  });
  if (html !== fs.readFileSync(path.join(dist, 'index.html'), 'utf8')) writes.set('index.html', html);
  else writes.delete('index.html');
  return { copy, writes, addresses: addresses + 1 };
}

function apply(dist) {
  const { copy, writes } = plan(dist);
  if (!copy.length && !writes.size) return 'already in place';
  for (const file of copy) {
    const bytes = fs.readFileSync(path.join(SOURCE, file));
    if (sha256(bytes) !== ICONS[file]) fail(`the image's own ${file} is not the pinned bubble helmet icon`);
  }
  for (const file of copy) fs.copyFileSync(path.join(SOURCE, file), path.join(dist, file));
  for (const [file, text] of writes) fs.writeFileSync(path.join(dist, file), text);
  const left = plan(dist);
  if (left.copy.length || left.writes.size) fail('the icons are still not in place after writing them');
  return 'in place';
}

function check(dist) {
  const { copy, writes } = plan(dist);
  for (const file of copy) fail(`${file} is still an earlier icon of the base`);
  for (const file of writes.keys()) fail(`${file} does not ask for the bubble helmet icons by their hash`);
}

function main(argv) {
  const checkOnly = argv[0] === '--check';
  const dist = checkOnly ? argv[1] : argv[0];
  if (!dist || argv.length > (checkOnly ? 2 : 1)) {
    process.stderr.write('usage: brand.cjs [--check] <dist>\n');
    return 2;
  }
  try {
    let state = 'in place';
    if (checkOnly) check(dist);
    else state = apply(dist);
    process.stdout.write(`brand: bubble helmet icons ${state} (${plan(dist).addresses} addresses)\n`);
    return 0;
  } catch (err) {
    if (!(err instanceof BrandError) && err.code !== 'ENOENT') throw err;
    process.stderr.write(`brand: ${err.message}\n`);
    return 1;
  }
}

if (require.main === module) process.exitCode = main(process.argv.slice(2));
module.exports = { ICONS, BASE_ICONS, main };
