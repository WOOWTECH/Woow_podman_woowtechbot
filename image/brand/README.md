The web app's icons are the bubble helmet of the bot avatars: patch 0019 of the HA add-on, the same drawing
the iOS and Android apps use. Woowtech brand blue #6183FC (owner 2026-12-01), circle outline, idle face with white features, on a transparent
background like the avatars on the site (owner, 2026-11-29: 「favicon圖例都要去用去背的」「像網站上面的」). The
iPhone home screen icon keeps a white square: iOS fills the transparent pixels of such an icon with black.
`make-icons.mjs` draws them into `image/rootfs/opt/woowtechbot-podman/brand/`. It writes `app-icon.svg` as
text, and librsvg renders the PNG files from the same drawing.

`brand.cjs` copies them over the base's icons while the image is built, and moves every icon address to
`?v=<hash of the new file>`. `tests/smoke.sh` and `scripts/check-public.sh` compare what the bot serves with
these files.

| File | Size | sha256 | Shown as |
|---|---|---|---|
| app-icon.svg | 861 | 4a991ddc765b7965f9a8ce2b5fd4ccaaf72af25e431a9fa1a20e0437d66d0d60 | browser tab, About, settings (transparent) |
| app-icon-192.png | 10030 | d9fbee8920207bb7785c687f420206e6d16f07d71cf8f0c583c336a2f51eb7a3 | web manifest: Android home screen, installed app (transparent) |
| app-icon-512.png | 28457 | b72b2084d7653dff9b74d643fcbe6653cee2d986f7fe2c93abb01ee507da8e0e | web manifest: splash screen, large icon (transparent) |
| apple-touch-icon.png | 7485 | 20bc2578d17d24a762ac8e02999a4d53da4f3da8dc291a1a2605232927ca0a3b | iPhone and iPad home screen (square corners: iOS rounds them) |

Earlier icons, the only ones brand.cjs replaces (their sha256 are pinned there):
- up to 0.1.7-rc.25-1, the woowtech bot icons of the PaaS edition: a woowtech blue #6183FC tile with the
  Material Design Icons "robot-happy" glyph (`tests/fixtures/brand/paas-icons`);
- 0.1.7-rc.26-1, the HA rc.26 base: the same helmet on a white rounded tile (`tests/fixtures/brand/tile-icons`);
  its iPhone icon is the current one.
HA ships these four files since 0.1.7-rc.27 (its store icon.png and logo.png are drawn from the same SVG), so
on the pinned rc.27 base brand.cjs finds them in place and only checks.

Since 2026-12-01 the common artwork uses #6183FC, matching the woowtech Cockpit theme. All four web icons change, including the helmet on the white iPhone tile. Earlier #377FE6 transparent icons are retained as upgrade fixtures. PaaS, HA and Podman consume the same four files; Cockpit uses app-icon.svg, and HA store icon.png (128) and logo.png (256) are generated from the same drawing.

Regenerate with `node image/brand/make-icons.mjs` (Debian/Ubuntu packages `python3-gi gir1.2-rsvg-2.0`; optional `RSVG_PYTHON`). The SVG is rasterized with librsvg/GdkPixbuf without browser/GPU dependencies. Copy the generated files to all editions and refresh their digest pins together. `tile-square.svg` is the iPhone source.
