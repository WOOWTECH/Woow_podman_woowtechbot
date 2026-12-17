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

For the current 0.1.169 base the legacy runtime stays in place. The 0.1.207 path
uses the verified native Linux amd64 CLI from scripts/native/release.json and an
isolated ACP initialize probe. The optional offline archive for this version is the
pinned tar.gz. A fresh Google sign-in may be required.

Before first start on 0.1.207, stop writes and verify an independent backup and a
restore with the old version. Format 2 workspaces require that restore to roll back.

To test on a disposable amd64 runner, import a locally built development image
into rootless Podman and run `python3 -B scripts/test-local-core.py "$CONFIG_ID"`.
It verifies the source labels, builds without a network from the loaded base,
checks the derivative layer chain, initializes the native CLI and validates settings.
The trial does not write a release receipt or change any installed image tag.
