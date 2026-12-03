# Podman rc.30 file-generation candidate

This is preparation for an isolated candidate, not a release or an installed
upgrade. The existing rc.27-3 pin, Containerfile and rollback image are retained.
The installed HA final image is `sha256:e4e8399d821d0b23343a19cd3e75e6b941231b69d1aa50cfd64de10383359fe4`
(local image ID). It includes source 0030 and commit `3aa1f08` preserving
owner-disabled managed MCP entries. HA's local registry push recorded manifest
digest `sha256:b37981771de8686f6a86cbcfdd53e2d1bac60aae2340a6dc771d061cdb194dee`;
this is distinct from the image ID and is not a GHCR publication. Obtain the
exact final image from an approved portable artifact or registry, then verify
the config image ID and launcher contents before testing. Do not use the older
`992f8ff0` image as the final base.

The rc.27 compatibility script only accepts its known bundle hash and must not
be applied to rc.30. The candidate Containerfile therefore does not invoke it
or install the rc.27 file-delivery skill. It uses the generation and attachment
behavior already present in the HA base. It leaves the normal install path alone.

On a suitable isolated Podman builder, after importing the verified complete HA
candidate and checking its image ID, build with that exact local ID (not a tag):

```sh
ha_id=sha256:REPLACE_WITH_VERIFIED_COMPLETE_HA_IMAGE_ID
podman image inspect "$ha_id"
podman build --pull=never --format docker --file image/Containerfile.rc30-candidate \
  --build-arg "BASE_IMAGE=$ha_id" --build-arg WTB_VERSION=0.1.7-rc.30-candidate \
  --tag localhost/woowtechbot-podman:rc30-file-candidate image
candidate_id=$(podman image inspect --format '{{.Id}}' localhost/woowtechbot-podman:rc30-file-candidate)
tests/runtime.sh "$candidate_id"
tests/rc30-file-delivery.sh "$candidate_id"
```

The first script starts the real Podman entrypoint with a disposable data volume and
checks that disabled managed MCP entries remain disabled after restart; the
second runs both existing-file and `generate_file` delivery in separate clean,
network-disabled containers with a scripted loopback model. The test fixtures
are copied byte-for-byte from HA PR #47 commit
`2c5fa8122ef77bcec54f205738c6482320a705a0`. Record the image
IDs, fixture hashes and complete results. These tests do not establish real-model,
installed-service, browser or phone acceptance. Do not publish, repin or deploy
until the full HA and Podman acceptance and existing release gates are met.

## Release integration still required

This preparation is stacked on Podman PR #23 (`42e1427`); it is not an
installable rc.30 release. `VERSION`, `scripts/common.sh`, and the normal
`image/Containerfile` still describe rc.27-3. In particular, the normal
Containerfile still applies the rc.27-only attachment overlay. Do not invoke
the normal installer to test or deploy this candidate.

Once the HA upstream publishes a pullable rc.30 image, resolve its registry
manifest digest and verify its config ID and content against the final HA image
above. Only then set the release pin and version together, replace the normal
Containerfile's rc.27 overlay and skill with the already-tested rc.30 path,
and reconcile the old overlay tests and #23 history. Build the resulting exact
release image and repeat the isolated runtime and ten-format tests; an OCI
transport archive digest is not a registry pin. The separate HA incremental
features remain owned by the HA source team and are not part of this candidate.

Before any production upgrade, establish current Podman service, data,
backups, logins, managed MCP settings, capacity and sole writer; verify a
recoverable backup and rollback image under the existing release procedure.
Stop on unknown state. Nothing in these isolated results establishes those
production prerequisites.
