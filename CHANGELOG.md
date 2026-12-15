# Changelog

Versions are `<HA add-on version>-<Podman revision>`: the HA add-on image the edition runs, and
the revision of this repo's packaging on it.

## Unreleased: Cockpit settings page (VERSION unchanged)

- Settings engine 2.0.4 candidate: refuse settings, actions and retries when systemd state cannot be confirmed, before writing settings or starting a job; pinned by SHA-256.

- Settings engine 2.0.3 candidate (Woow_cockpit commit `07c1731e0087e78274d846d540e377fc8159e379`): bound replay checks the observed run ID under the settings lock; new run IDs include random entropy. Legacy unbound replay remains available to old clients.

- The Cockpit 「應用軟體」 page can show and change this package's settings (app settings protocol v2, the
  three-platform settings parity): `scripts/settings.py` runs the shared engine, vendored byte-identical at
  `scripts/lib/woow_app_settings.py` (Woow_cockpit `app-settings/` 2.0.1), as the bot's owner against
  `config/settings.json`. Names and wording follow the HA add-on and PaaS; see `docs/settings-page.md`.
- Settings engine 2.0.2 (byte-identical to Woow_cockpit `app-settings/`, SHA-256 pinned by the tests): numbers beyond 2^53 are refused instead of failing the settings page; a podman failure shows a secret as unknown (`secret-unknown`) instead of not set, and clearing it is refused; apply checks the whole request and every env file it rewrites before the first secret is written, and a later failure says exactly what was stored (`partial`), which 重新套用 then applies; 重新套用 asks the run's confirmations again (`{"confirm": true}`). The tests' fake podman answers a missing secret with podman's own "no such secret" message.
- Server name, timezone, concurrent turns and the output-token ceiling restart the bot. The settings the entry
  point checks against each other or that render the unit (public and published URL, model gateway, sign-in mail
  relay, Android push and the five credentials) re-run `scripts/install.sh --restart`, whose throwaway-container
  check refuses an inconsistent combination before the running container is replaced.
- `scripts/install.sh --restart`: restart the bot even when units and settings look unchanged (a credential
  replaced in its podman secret changes neither). `install.sh` records the checkout in
  `~/.config/woowtechbot/package-dir` (0600) for the Cockpit page; a plain `scripts/uninstall.sh` removes it.
- A podman secret labelled `io.woowtech.placeholder=true` (what the settings page leaves when it clears a
  credential: it never deletes one) counts as unset: no `Secret=` line, not mounted for the settings check,
  `scripts/secret.sh list` shows it as unset.
- Nothing in the image changes, so VERSION and the image tag stay as they are.

## Unreleased: scheduled cold backup holds the application's maintenance gate (VERSION unchanged)

- `scripts/backup-scheduled.sh` is written to run again, but only against an image whose application has the
  maintenance hold (`POST /api/workspace-backup/hold`). After its checks it asks for the hold (300 s) through
  `podman exec` on the loopback API, runs `backup.sh` while the application refuses new work, verifies the backup,
  and on every way out releases the hold and starts the service if it is not running. A busy application (409)
  is a skip, exit 75; an image without the hold (404), an unreadable answer or any refusal exits 1 and nothing is
  stopped. No published image has the hold yet, so today this job refuses; see `docs/scheduled-backup-hold.md`.
- `scripts/backup.sh` refuses to stop the service after the time in `WTB_HOLD_STOP_DEADLINE` (only the scheduled
  job sets it, in seconds since boot), so a slow free-space check cannot let the hold run out before the stop. Manual
  backups are unchanged.
- `backup-schedule/woowtechbot-backup.service` starts the bot again when a signal, a lack of memory or the time limit
  ended the job, which covers a job killed after it had stopped the service.
- The scheduled job compares the running image with this checkout's by ID. It compared names, but `install.sh` starts
  the image by its ID and podman then shows no tag for it, so on an installed host the job would have skipped every day,
  as a success and without a mail. Another image than this checkout's is now a failure (exit 1), not a skip.
- The third skip in a row for a busy bot or application is a failure (exit 1), so that a bot that is busy at 01:20
  every day does not go without backups unnoticed.
- `tests/scheduled-backup.sh` runs the job with real podman and systemd and a stand-in for the application; CI runs it
  when the backup, its units or the scripts change. An unpublished image with the hold went through the job once on a
  throwaway machine, with a restore and a job killed during the copy.
- The scheduled job's idle check required a top-level `busy` on every bot, but the application sends it only for a
  bot that has already run a turn, so a fresh or newly created bot made the check exit 1 on every run. It now reads
  `bots[].tasks[].busy` (always there) and `bots[].waitingForTeammates`, still honours a top-level `busy` when one
  is present, and an answer of any other shape still exits 1.
- Unchanged: `scripts/backup-schedule-install.sh install` still refuses, and the job never deletes backups
  (`backup-retention.py --apply` is still refused). Nothing in the image changes, so VERSION and the image tag stay.

## 0.1.7-rc.27-2

- Use woowtech brand blue #6183FC for the shared bubble helmet web and iPhone icons. Transparent backgrounds and the 25% bubble are preserved; PaaS and HA use the same bytes.
- Add the same transparent icon to the Cockpit page heading and favicon; install it with the page.
- Accept and upgrade the earlier transparent blue icons from HA rc.27, including their content-versioned URLs.

## 0.1.7-rc.27-1 (local candidate)

- Pin the HA rc.27 linux/amd64 GHCR manifest digest. HA rc.27 ships the transparent icons of rc.26-2 byte for byte
  (web manifest included), so `brand.cjs` only checks them (already in place, 7 addresses). Outside /app/dist the
  image equals rc.26. The rc.27 pages and script pieces become test fixtures; rc.25 and rc.26 bases end up with
  the same pages. See `docs/validation/podman-rc27-1-candidate-20261129.json`.
- Installed on the formal instance on 2026-11-29 19:08 +08 (one restart, 5.7 s; no visible change); see
  `docs/validation/podman-rc27-1-deployed-20261129.json`.

## 0.1.7-rc.26-2 (local candidate)

- The web app icons lose their white tile (owner, 2026-11-29: 「favicon圖例都要去用去背的」「像網站上面的」): the
  browser tab, About, settings and web manifest icons are the bubble helmet on a transparent background, as the
  avatars are drawn on the site, scaled to 90 % of the icon. The iPhone home screen icon keeps its white square,
  because iOS fills transparent pixels with black; it is the same file as before.
- `brand.cjs` knows two earlier icon sets and replaces either: the PaaS woowtech bot icons (HA rc.25 and older)
  and the white-tile helmet of HA rc.26 (kept in `tests/fixtures/brand/tile-icons`). On the pinned rc.26 base it
  copies the three transparent icons and moves 7 addresses; the iPhone icon and its address stay.
- Same HA rc.26 base digest. See `docs/validation/podman-rc26-2-transparent-icons-candidate-20261129.json`.
- Installed on the formal instance on 2026-11-29 18:32 +08 (one restart, 6.9 s); see
  `docs/validation/podman-rc26-2-deployed-20261129.json`.

## 0.1.7-rc.26-1 (local candidate)

- Pin the HA rc.26 linux/amd64 GHCR manifest digest. HA rc.26 changes only the web app front end: its four icons
  are the bubble helmet files below, byte for byte, with the same ?v= addresses, so `brand.cjs` only checks them
  (brand: bubble helmet icons already in place). Outside /app/dist the image is the same as rc.25.
- rc.25-2 (below) was a local candidate only and never ran on the formal instance.
- Installed on the formal instance on 2026-11-29 17:10 +08 (one restart, 7.5 s) with `WTB_LLM_GW_ENABLED=false`:
  the in-container model gateway left on since the 2026-11-26 test is off again, as on HA and PaaS. See
  `docs/validation/podman-rc26-1-deployed-20261129.json`.

## 0.1.7-rc.25-2 (local candidate, superseded by rc.26-1)

- The web app's icons are the bubble helmet of the bot avatars (patch 0019): blue #377FE6, circle outline,
  idle face, on a white tile. They show in the browser tab, About, settings, the web manifest (Android home
  screen, splash screen) and the iPhone home screen. The HA rc.25 base still serves the PaaS woowtech bot
  icons (blue tile, robot), so `brand.cjs` checks those four files, copies the bubble helmet icons of
  `image/rootfs/opt/woowtechbot-podman/brand` over them while the image is built, and moves every icon
  address in index.html, the web manifest and the About and settings scripts to `?v=<hash of the new file>`.
  It writes nothing when a base has other icons or asks for them differently, and only checks once a base
  ships the same files.
- `image/brand/make-icons.mjs` draws the icons with the avatar spec. The previous icons are kept in
  `tests/fixtures/brand/paas-icons` for the tests; the rc.14, rc.20 and rc.21 fixtures are replaced by rc.25.
- Same HA rc.25 base digest; no change to the entry, pairing or health layers.
- See `docs/validation/podman-rc25-2-helmet-icons-candidate-20261129.json` for the survey of every picture in the
  web app, the image diff against rc.25-1 and the browser acceptance.

## 0.1.7-rc.25-1 (local candidate)

- Pin the HA rc.25 linux/amd64 GHCR manifest digest. HA rc.25 carries the shared patches 0019 (bubble-helmet
  avatars, the owner's 2026-11-29 decisions) and 0020 (458 Traditional Chinese strings). No Podman code changes:
  the entry, pairing, health and brand layers are the same as rc.23-1.
- See `docs/validation/podman-rc25-bubble-helmet-candidate-20261129.json` for the image, the cold backup, the
  isolated data clone and the browser acceptance against the avatar spec.
- Installed on the formal instance on 2026-11-29 (one restart, 17 s); see
  `docs/validation/podman-rc25-1-deployed-20261129.json`.

## 0.1.7-rc.23-1 (local candidate)

- Pin the authenticated HA rc.23 linux/amd64 GHCR manifest digest and build the Podman entry layer
  directly on it. The Podman derived image is installed locally; registry publication is pending.
- Enable the per-installation Android push relay using a Podman secret. Preserve existing bots,
  sessions and the original phone's registration through a cold backup and image upgrade. The
  server and relay registration have been verified; phone FCM receipt awaits new Android ready.
- See `docs/validation/podman-rc23-digest-deployed-20261126.json` for the exact image, backup,
  isolated data-clone and formal runtime checks.

## 0.1.7-rc.22-2 (unreleased)

- Cold `scripts/backup.sh` stops the bot, exports the data volume and settings into a private,
  checksummed directory, then starts it again. `--age-recipient` encrypts the volume and settings
  and includes encrypted Podman secrets for recovery on another host. No secret plaintext is
  written to a backup file.
- `scripts/restore.sh` checks checksums, the archive paths and the HA image pin before stopping
  anything. It retains a pre-restore backup, imports the saved volume and settings, optionally
  restores age-encrypted secrets, runs the installer and smoke checks, and attempts to roll back
  on failure. `--verify-only` checks an archive without touching the service.
- Real Podman volume round trips with SQLite, symlinks and a synthetic encrypted secret; malformed
  archives and changed checksums are rejected. The live N100 completed a cold backup and full
  restore on the HA rc.22 image, with its existing bots and sessions intact.

## 0.1.7-rc.22-1 (2026-11-26)

- Use the HA rc.22 image pinned by OCI index, bringing PaaS avatar patch 0017 to Podman: ten common
  bodies, ten expressions and black/white face controls, with old festival IDs safely rendered as
  a generic robot. Both editors, saved state and uploaded avatars were checked in a real browser.
- Accept and preserve the HA image's per-file content hashes for icons and the web manifest.
- See `docs/validation/podman-rc22-avatar-20261126.json` for installed-instance acceptance.

## 0.1.7-rc.20-1 (2026-11-26)

- Add the `llm-gw` acceptance suite: the matching HA gateway tests plus the real Podman entry point,
  default-off behavior, configured limits, loopback binding, request forwarding, streaming,
  cancellation, errors, restart, log redaction and container exit on gateway failure. Uses only a
  synthetic upstream in isolated containers. README explains endpoint selection and the remaining
  real-model acceptance; the installed bot's gateway remains off.
- The base is now the HA add-on image 0.1.7-rc.20 (pinned by digest), up from rc.14. rc.19 took over the
  PaaS edition's rebrand: the woowtech bot icons, the name woowtechbot in page titles, the web manifest
  and the texts, and for a new install a chief of staff called woowtechbot instead of MausBot. rc.20 adds
  the PaaS patch 0016: a production build shows none of upstream's promotions (team plan, Grok Bot, MausBot
  Cloud, Product Hunt, Boat and ModelGo offers, GitHub star, the update question, remote announcement cards)
  and no Announcements page or menu entry. The upstream source (0.1.169), the add-on code and the options
  are the same as in rc.14. rc.15 to rc.17 (a built-in Hermes engine, since withdrawn) are not used.
- The icon files are no longer copied into the image: `brand.cjs` checks that the base has them (the
  build stops when it does not) and still gives the icon addresses `?v=<hash>`. `image/brand` keeps
  reference copies for the checks.
- README: how to rename a chief of staff that was already created (its name is stored in the data).
- Left as in PaaS: about a hundred texts that name MausBot on purpose (the phone app, MausBot Cloud,
  accounts, links to upstream), and the phone app's own icon and opening screen.

## 0.1.7-rc.14-5 (unreleased)

- The web app has the woowtech bot icons of the PaaS edition instead of the MausBot ones of the HA
  image: the browser tab, the About dialog, the settings, and the icon and opening screen of the app
  added to a phone's home screen. `image/brand` holds the four files, byte for byte the ones PaaS
  serves. `brand.cjs` checks them at build time, gives iPhone home screens the name woowtechbot and
  asks for the icons with `?v=<hash>`, so Cloudflare and browsers do not keep showing a cached MausBot
  icon. The build stops when a new base changes the lines it edits.
- README: the phone App (MausBot, from the app stores) keeps its own icon and opening screen, which
  cannot be changed here; how to put the web app on a phone's home screen instead, as PaaS advises.
- Tests: `tests/brand.test.cjs`. `tests/smoke.sh` and `scripts/check-public.sh` check that the icons
  arrive, the latter through Cloudflare.
- 0.1.7-rc.14-4 was a test build that was withdrawn; the number is not used again.

## 0.1.7-rc.14-3 (unreleased)

- Cockpit page (`cockpit/`, `sudo scripts/cockpit-page.sh install`): the HA add-on's administrator
  page in Cockpit's Tools, for the members of the administrator group with administrative access on.
  Browser and phone pairing (QR code, server address, code, countdown, copy, cancel), the bot's status
  (container, versions, addresses, AI connections, first administrator and email sign-in settings)
  and the signed-in devices, with sign-out. A root helper runs podman as the bot's account and
  `pair.cjs` inside the container, never restarts or changes the bot, gives each administrator codes
  of their own and logs every change (`journalctl -t woowtech-cockpit-woowtechbot`) without the code.
  Non-administrators get neither the page nor its files.
- `scripts/pair.sh devices` and `signout DEVICE`. `pair.cjs state` (the page's view, never a code) and
  `--by ACCOUNT` (an administrator's own codes).
- A new code that cannot be shown (the QR code cannot be drawn) is cancelled instead of left usable.
- The browser pairing text says to press 「連線」.
- Tests: `tests/test_cockpit_helper.py` (the helper with a fake podman, the real `pair.cjs` and a
  stand-in app), `tests/page.test.cjs` (static checks of the page), and `tests/cockpit-lab.sh` with
  `tests/cockpit-page.cjs`: the page in a real Cockpit 362 with sudo and rootless Podman, in a
  throwaway container, driven by Playwright.

## 0.1.7-rc.14-2 (unreleased)

- Optional Cloudflare Tunnel connectors of the bot's own (`quadlet/optional`): `woowtechbot-tunnel`
  (bot address, and the published site when both are routes of one tunnel) and
  `woowtechbot-apps-tunnel` (the published site on a tunnel of its own). Installed only while their
  token secret is set (`scripts/secret.sh set tunnel-token` / `apps-tunnel-token`) and removed when it
  is cleared. They join the bot's private network, publish nothing on the host, and the token never
  reaches the bot's container. A bad token is reported and leaves the bot running.
- `scripts/check-public.sh`: checks the public addresses from the outside (TLS, no Access login in
  front of the bot, the login boundary and no-store, no pairing codes from outside, the published
  site's isolation); `--pairing` also signs in once with a one-time code over the public address.
- `WTB_SERVER_NAME`: the label of this server in the apps, as `bot.serverName` on PaaS. Without it the
  label is the container's host name, `woowtechbot`, the same as a PaaS service's default.
- `install.sh --dry-run --set` no longer reports a setting as set. Its settings check now sees the `--set`
  values. README: put the sign-in relay token in first, then set the relay URL (the other way round is
  refused half-way); who may sign in with an emailed code.
- `tests/ha-suites.sh`: runs the HA add-on's own suites from a checkout of the matching release
  (tools, published apps in both modes before and after a restart, the email sign-in flow against a
  mail stand-in). `tests/public.sh`: check-public.sh against a TLS stand-in for the tunnel, and
  against a broken set-up that it must reject.

## 0.1.7-rc.14-1 (2026-11-24)

- First Podman edition: the HA add-on image `ghcr.io/woowtech/amd64-woowtechbot:0.1.7-rc.14`,
  pinned by digest, plus an entry point that does what the HA Supervisor does there: it builds
  `/data/options.json` from `~/.config/woowtechbot/woowtechbot.env` and the optional podman
  secrets, checks them against the add-on's `config.yaml` schema and with the add-on's own
  validators (exit 78 and the setting's name on a bad value), and then runs the add-on unchanged.
- Credentials never reach the data volume or the bots: the options live on a private tmpfs
  (`/data/options.json` is a link to it), the podman secrets are mounted root-only, and the add-on
  and the bots it runs get no `WTB_*` variables.
- `scripts/pair.sh` gives the host administrator the HA administrator page's pairing codes: browser
  code and link, phone QR (drawn in the terminal), server address and code, list and cancel. Codes
  last 10 minutes, work once, and a new code replaces this tool's unused code of that kind.
- Rootless Quadlet unit on a private network, only the entrance published (127.0.0.1:18799 by
  default) and the published-apps site when `WTB_PUBLISHED_URL` is set; never 8099 or 8799, never
  host networking. Limits 4 GiB (no swap), 2 CPUs, 4096 pids, 3 turns at once; 512 MiB `/dev/shm`.
- `scripts/install.sh` (idempotent; `--gh-auth` pulls the private base with the gh token without
  writing it to disk), `scripts/uninstall.sh` (`--purge` keeps a final backup), `scripts/secret.sh`.
- Live checks on a host: `tests/smoke.sh` (24 checks: unit, ports, tmpfs options, root-only
  secrets, the app's processes, limits, the owner API not reachable through the entrance, one-time
  pairing, the code in no log) and `tests/runtime.sh` (the HA add-on's runtime verification on the
  Podman path in a throwaway container: Odoo MCP read-only gateways from root-only secret files,
  unpaired and forged-ingress requests refused, engine versions).
