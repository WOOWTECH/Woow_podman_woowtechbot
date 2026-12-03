# Podman rc.30 file-generation candidate

This is preparation for an isolated candidate, not a release or an installed
upgrade. The existing rc.27-3 pin, Containerfile and rollback image are retained.
HA PR #47 commit `2c5fa8122ef77bcec54f205738c6482320a705a0` contains the
shared 0023–0029 source series. Its application artifact and CI are not a
complete HA add-on image. The complete image must first be built and verified
by the HA release procedure; record its exact local image ID and release digest
separately. Do not substitute an app-only overlay for the complete image.

The rc.27 compatibility script only accepts its known bundle hash and must not
be applied to rc.30. The candidate Containerfile therefore does not invoke it
or install the rc.27 file-delivery skill. It uses the generation and attachment
behavior already present in the HA base. It leaves the normal install path alone.

On a suitable isolated Podman builder, after importing the verified complete HA
candidate and checking its image ID, build with that exact local ID (not a tag):

```sh
ha_id=sha256:REPLACE_WITH_VERIFIED_COMPLETE_HA_IMAGE_ID
podman image inspect "$ha_id"
podman build --pull=never --file image/Containerfile.rc30-candidate \
  --build-arg "BASE_IMAGE=$ha_id" --build-arg WTB_VERSION=0.1.7-rc.30-candidate \
  --tag localhost/woowtechbot-podman:rc30-file-candidate image
candidate_id=$(podman image inspect --format '{{.Id}}' localhost/woowtechbot-podman:rc30-file-candidate)
tests/runtime.sh "$candidate_id"
tests/rc30-file-delivery.sh "$candidate_id"
```

The first script starts the real Podman entrypoint with fresh tmpfs data; the
second runs both existing-file and `generate_file` delivery in separate clean,
network-disabled containers with a scripted loopback model. The test fixtures
are copied byte-for-byte from HA PR #47 at the commit above. Record the image
IDs, fixture hashes and complete results. These tests do not establish real-model,
installed-service, browser or phone acceptance. Do not publish, repin or deploy
until the full HA and Podman acceptance and existing release gates are met.
