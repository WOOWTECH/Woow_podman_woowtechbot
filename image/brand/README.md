The web app's icons are the bubble helmet of the bot avatars: patch 0019 of the HA add-on, the same drawing
the iOS and Android apps use. Blue #377FE6, circle outline, idle face with white features, on a white tile.
`make-icons.mjs` draws them into `image/rootfs/opt/woowtechbot-podman/brand/`. It writes `app-icon.svg` as
text, and Chromium renders the PNG files from the same drawing.

`brand.cjs` copies them over the base's icons while the image is built, and moves every icon address to
`?v=<hash of the new file>`. `tests/smoke.sh` and `scripts/check-public.sh` compare what the bot serves with
these files.

| File | Size | sha256 | Shown as |
|---|---|---|---|
| app-icon.svg | 933 | da902053b84000f0fb35fa80dfd94b431232c80bbcad1e8922b0edb9e6c09cae | browser tab, About, settings |
| app-icon-192.png | 9398 | 155278417865a75afb228e600980aa9f06454e1ea32260c368e5ebf52f62e639 | web manifest: Android home screen, installed app |
| app-icon-512.png | 26743 | cfb61700608f9e8f0f6788062c38ada11f5dbbc066ffd04513ea69a542c3041d | web manifest: splash screen, large icon |
| apple-touch-icon.png | 7250 | 0316ef5e3ec4d9b1d3ddf66b843834eee9a16795225aa4d72e59c532fb9d3a7f | iPhone and iPad home screen (square corners: iOS rounds them) |

Up to 0.1.7-rc.25-1 this edition served the woowtech bot icons of the PaaS edition: a woowtech blue #6183FC
tile with the Material Design Icons "robot-happy" glyph. HA 0.1.7-rc.26 took these four files byte for byte
(and redrew its add-on store icon.png and logo.png from the same drawing), so on the rc.26 base brand.cjs finds
them in place and only checks. The PaaS icons are kept in `tests/fixtures/brand/paas-icons`; brand.cjs pins
their sha256 as the only base icons it would replace.
