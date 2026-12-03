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
