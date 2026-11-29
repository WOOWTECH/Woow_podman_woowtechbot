The web app's icons are the bubble helmet of the bot avatars: patch 0019 of the HA add-on, the same drawing
the iOS and Android apps use. Blue #377FE6, circle outline, idle face with white features, on a transparent
background like the avatars on the site (owner, 2026-11-29: 「favicon圖例都要去用去背的」「像網站上面的」). The
iPhone home screen icon keeps a white square: iOS fills the transparent pixels of such an icon with black.
`make-icons.mjs` draws them into `image/rootfs/opt/woowtechbot-podman/brand/`. It writes `app-icon.svg` as
text, and Chromium renders the PNG files from the same drawing.

`brand.cjs` copies them over the base's icons while the image is built, and moves every icon address to
`?v=<hash of the new file>`. `tests/smoke.sh` and `scripts/check-public.sh` compare what the bot serves with
these files.

| File | Size | sha256 | Shown as |
|---|---|---|---|
| app-icon.svg | 861 | 72a72a6a16cbc3f94492fcfa151b8186c3279b005b570d8eb823ab1ce38c256a | browser tab, About, settings (transparent) |
| app-icon-192.png | 10255 | fab3d0f4f8896961cb3222d85e1eb3346f2ce9e9f8d803e30c0c09ce518520e8 | web manifest: Android home screen, installed app (transparent) |
| app-icon-512.png | 28466 | 76e139269bcb2202723956e45a317bbf5bb49c736fe67fc992c74c8222359f81 | web manifest: splash screen, large icon (transparent) |
| apple-touch-icon.png | 7250 | 0316ef5e3ec4d9b1d3ddf66b843834eee9a16795225aa4d72e59c532fb9d3a7f | iPhone and iPad home screen (square corners: iOS rounds them) |

Earlier icons, the only ones brand.cjs replaces (their sha256 are pinned there):
- up to 0.1.7-rc.25-1, the woowtech bot icons of the PaaS edition: a woowtech blue #6183FC tile with the
  Material Design Icons "robot-happy" glyph (`tests/fixtures/brand/paas-icons`);
- 0.1.7-rc.26-1, the HA rc.26 base: the same helmet on a white rounded tile (`tests/fixtures/brand/tile-icons`);
  its iPhone icon is the current one.
HA ships these four files since 0.1.7-rc.27 (its store icon.png and logo.png are drawn from the same SVG), so
on the pinned rc.27 base brand.cjs finds them in place and only checks.
