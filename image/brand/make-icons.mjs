// make-icons.mjs: draws the four web app icons in image/rootfs/opt/woowtechbot-podman/brand. The picture is
// the bubble helmet of the bot avatars (patch 0019 of the HA add-on, the same drawing as the iOS and Android
// apps): blue #6183FC, circle outline, idle face, on a transparent background (owner 2026-11-29: 「favicon圖例都要
//去用去背的」). The iPhone icon keeps a white square: iOS fills transparent pixels of a home screen icon with
// black. app-icon.svg is written as text; librsvg renders the PNG files from the same drawing. Run it only to change the artwork, then put the new sha256
// values in image/rootfs/opt/woowtechbot-podman/brand.cjs and image/brand/README.md.
//   node image/brand/make-icons.mjs
import { writeFileSync } from 'node:fs';
import { execFileSync } from 'node:child_process';

const dir = new URL('../rootfs/opt/woowtechbot-podman/brand/', import.meta.url).pathname;

// The helmet in the 64 × 64 box of the avatars. Blue is dark enough (relative luminance 0.4 or less) for
// white features. The bubble's centre (32, 34) goes to the middle of the tile.
const FILL = '#6183FC';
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

// Without a tile the helmet (56.5 units across, its edge included) fills 90 % of the icon. The iPhone icon is a
// white square with the helmet at 7.2, as before: iOS rounds the corners itself.
const svg = (inner, scale) => '<svg xmlns="http://www.w3.org/2000/svg" width="512" height="512" viewBox="0 0 512 512">'
  + `<!-- woowtechbot app icon: the bubble helmet of the bot avatars (blue #6183FC, circle, idle). -->${inner}`
  + `<g transform="translate(256 256) scale(${scale}) translate(-32 -34)">${HELMET}</g></svg>\n`;
const transparent = svg('', 8.2);
const iphone = svg('<rect width="512" height="512" fill="#FFFFFF"/>', 7.2);

// Render the SVG through librsvg/Cairo. No browser or GPU is needed.
// Debian/Ubuntu: python3-gi gir1.2-rsvg-2.0.
const render = `
import json,sys,gi
gi.require_version('Rsvg', '2.0')
from gi.repository import Rsvg
for item in json.load(sys.stdin):
    size = item['size']
    data = item['svg'].replace('width="512" height="512"', f'width="{size}" height="{size}"', 1)
    svg = Rsvg.Handle.new_from_data(data.encode())
    svg.get_pixbuf().savev(item['file'], 'png', [], [])
`;
writeFileSync(dir + 'app-icon.svg', transparent);
writeFileSync(dir + 'tile-square.svg', iphone);
execFileSync(process.env.RSVG_PYTHON || '/usr/bin/python3', ['-c', render], {
  input: JSON.stringify([
    { svg: transparent, size: 128, file: dir + 'icon.png' },
    { svg: transparent, size: 256, file: dir + 'logo.png' },
    { svg: transparent, size: 192, file: dir + 'app-icon-192.png' },
    { svg: transparent, size: 512, file: dir + 'app-icon-512.png' },
    { svg: iphone, size: 180, file: dir + 'apple-touch-icon.png' },
  ]),
});
