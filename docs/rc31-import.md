# HA rc.31 imported base

This deployment uses the owner-authorized HA image exported from the existing
HA host and loaded into the Podman host. Its immutable image config is
`sha256:d4bd5e29832ea6b140bbf73ef970021bc7a65c585004780f8f0d0f9839fa903c`.
The common source is `49c44f1e7ca509d6d540a5401501bbd6c4a920e2`.
The canonical SHA-256 of the 2,143 compiled file hashes is
`ae9578bef81ea1e4e7c05588c72f787ce0f69a387ed61b9cbd965c11c849bfda`.

The normal installer requires that exact config ID in the local image store.
It refuses a missing base instead of resolving an unverified tag. This checkout
does not claim that rc.31 is published on GHCR and is not a registry-only fresh
installation release. An additional host needs the same trusted HA export,
`podman load`, exact config verification and compiled-manifest verification.
No credentials belong in the image transfer receipt or repository.

A host can instead adopt a prebuilt wrapper image (`scripts/install.sh
--adopt-image`, see the README). That image carries the base layers, so the base
is not imported on that host; the installer requires them to be exactly the
layers of the pinned base above, and it still checks the Google files, the
Podman files and the offline ACP probe there. The base itself must still come
from the owner-authorized export.

The Podman wrapper preserves the compiled HA frontend, server and file skills.
The rc.27 file-attachment server overlay and old file-delivery skill are no
longer applied. Runtime uses the Podman entrypoint, not the HA Supervisor CMD.

Cold backup manifests can record either the established GHCR manifest digest
or this exact imported config digest. Restore still requires the matching
checkout version and base pin. Retain the old checkout, old image and complete
backup for rollback. The import changes neither stored user data nor secrets.

Before changing the installed service, require a complete cold backup, isolated
restore and startup verification, capacity checks, final wrapper runtime tests
and the exclusive production window. Afterward verify existing data, public
access controls, a dedicated live-model file conversation and actual browser
downloads. Scripted model smoke is not live-model acceptance.

The authorized host is now running `0.1.7-rc.31-1`, wrapper image config
`sha256:924b3e48e9c38f649d7a0172ebc280f85cb84719fd6166c9cc395c10c046c953`.
The retained cold backup was restored and started with the old image before
upgrade. All 49 SQLite logical inventories matched after upgrade; the original
320 message rows, 22 attachments, settings and identities were retained after
acceptance. An original conversation advanced during the acceptance period;
its old rows remained exact, so the final receipt does not claim no new activity.

An existing second Claude account completed three turns and 13 attachments:
12 generated file receipts and one synthetic music fixture. Rich document/media
content, the 12-entry original-byte ZIP, 13 actual HTTPS browser downloads with
Chinese filenames, 10 previews plus visible Chinese PNG, and CSV copy editing
passed. The copy preserved its original and did not invoke the model. The first
account's quota-blocked request was cancelled and retained. Both dedicated test
bots remain; the acceptance session and private browser profile were removed.

One live-update observation remains open: a page opened during generation did
not show the later five attachments until cookie reapplication and navigation.
The original SSE/store state was not captured. A later separate SSE probe cannot
establish the earlier cause. The successful file checks do not close this issue.
See `validation/podman-rc31-rich-files-20261203.json` for scoped results and hashes.
