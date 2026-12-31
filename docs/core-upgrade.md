# Adopting the shared application core

The desired application source is in config/core.lock.json. The installed release
still follows VERSION and config/ha-base.json. Updating the target alone cannot
replace the installed image.

Use scripts/prepare-ha-upgrade.py with the raw amd64 manifest, the raw configuration
blob and the approved HA receipt as documented in docs/rc33-base.md. It checks the
HA release revision and the three io.woowtech.core labels, then proposes one diff
for the new HA layer chain, native runtime and package version. Missing labels,
a mismatched source lock and reused layers stop the update. Review that diff before
building. Never substitute example digests or a mutable tag.

Package 0.1.13-1 pins the HA 0.1.13 amd64 image (42 layers) with core 0.1.219,
the shared LINE channel patch 0039 (sixth revision), the LINE channel fixes patch
0049 and the guest turn confinement patch 0051 (port 42311632). This release
uses the verified native Linux amd64 CLI from scripts/native/release.json and an
isolated ACP initialize probe. The optional offline archive for this version is the
pinned tar.gz. A fresh Google sign-in may be required.

When the next HA release carries a newer shared core, first copy its core.lock.json
byte for byte to config/core.lock.json, then run scripts/prepare-ha-upgrade.py. While
the two disagree, only that script and scripts/test-local-core.py may load the old pins
(they pass WTB_PIN_UPDATE); every other caller still refuses a lock that does not match
CORE_SHA256. Packages 0.1.8-1 (HA 0.1.8), 0.1.10-1 (HA 0.1.10, the same core 0.1.219 with
patch 0039 added to the lock), 0.1.11-1 (HA 0.1.11, patch 0039 revision 6; not released on
its own), 0.1.12-1 (HA 0.1.12, patch 0049 added; not released on its own) and 0.1.13-1
(HA 0.1.13, patch 0051 added) were prepared this way.

Before first start on 0.1.219, stop writes and verify an independent backup and a
restore with the old version. Format 2 workspaces require that restore to roll back.

To test on a disposable amd64 runner, import a locally built development image
into rootless Podman and run `python3 -B scripts/test-local-core.py "$CONFIG_ID"`.
It verifies the source labels, builds without a network from the loaded base,
checks the derivative layer chain, initializes the native CLI and validates settings.
The trial does not write a release receipt or change any installed image tag.
