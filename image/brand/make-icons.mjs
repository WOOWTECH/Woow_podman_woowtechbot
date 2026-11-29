// make-icons.mjs: draws the four web app icons in image/rootfs/opt/woowtechbot-podman/brand. The picture is
// the bubble helmet of the bot avatars (patch 0019 of the HA add-on, the same drawing as the iOS and Android
// apps): blue #377FE6, circle outline, idle face, on a white tile. app-icon.svg is written as text; Chromium
// renders the PNG files from the same drawing. Run it only to change the artwork, then put the new sha256
// values in image/rootfs/opt/woowtechbot-podman/brand.cjs and image/brand/README.md.
//   PLAYWRIGHT_CORE=<playwright-core directory> CHROME=<chromium binary> node image/brand/make-icons.mjs
import { writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';

const dir = new URL('../rootfs/opt/woowtechbot-podman/brand/', import.meta.url).pathname;

// The helmet in the 64 × 64 box of the avatars. Blue is dark enough (relative luminance 0.4 or less) for
// white features. The bubble's centre (32, 34) goes to the middle of the tile.
const FILL = '#377FE6';
const INK = '#FFFFFF';
const CIRCLE = 'M5 34a27 27 0 1 0 54 0a27 27 0 1 0 -54 0Z';
const HELMET = [
  `<path d="${CIRCLE}" fill="${FILL}" fill-opacity="0.25"/>`,
  `<path d="${CIRCLE}" fill="none" stroke="${FILL}" stroke-width="2.5" stroke-linejoin="round"/>`,
  '<path d="M19 23a18 18 0 0 1 10-7.5" fill="none" stroke="#FFFFFF" stroke-width="2.5" stroke-linecap="round" stroke-opacity="0.7"/>',
  `<rect x="17" y="22" width="30" height="26" rx="11" fill="${FILL}"/>`,
  `<circle cx="26" cy="34" r="3.2" fill="${INK}"/><circle cx="38" cy="34" r="3.2" fill="${INK}"/>`,
  `<path d="M29 40q3 2.4 6 0" fill="none" stroke="${INK}" stroke-width="2" stroke-linecap="round"/>`,
].join('');

// rx 112 is the corner of the earlier woowtech bot tile. The iPhone icon has square corners: iOS rounds it.
const icon = rx => '<svg xmlns="http://www.w3.org/2000/svg" width="512" height="512" viewBox="0 0 512 512">'
  + '<!-- woowtechbot app icon: the bubble helmet of the bot avatars (blue #377FE6, circle, idle) on a white tile. -->'
  + `<rect width="512" height="512"${rx ? ` rx="${rx}"` : ''} fill="#FFFFFF"/>`
  + `<g transform="translate(256 256) scale(7.2) translate(-32 -34)">${HELMET}</g></svg>\n`;

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME || undefined });
async function png(svg, size, file, opaque) {
  const page = await browser.newPage({ viewport: { width: size, height: size }, deviceScaleFactor: 1 });
  const src = `data:image/svg+xml;base64,${Buffer.from(svg).toString('base64')}`;
  await page.setContent(`<style>html,body{margin:0;background:transparent}img{display:block}</style><img src="${src}" width="${size}" height="${size}">`);
  await page.locator('img').evaluate(img => img.decode());
  await page.screenshot({ path: dir + file, omitBackground: !opaque, clip: { x: 0, y: 0, width: size, height: size } });
  await page.close();
}
try {
  writeFileSync(dir + 'app-icon.svg', icon(112));
  await png(icon(112), 192, 'app-icon-192.png', false);
  await png(icon(112), 512, 'app-icon-512.png', false);
  await png(icon(0), 180, 'apple-touch-icon.png', true);
} finally {
  await browser.close();
}
