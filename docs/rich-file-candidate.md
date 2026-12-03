# Rich candidate preparation

HA owns the common renderer and patch 0032. The initial source `b1f0908b` and
patch SHA-256 `268c725f54b69e8362505efb48fc0240b62cfe3faa6211d351f2004380564067`
are on release hold for attachment authorization and view-only preview fixes.
No rich image has been accepted or installed by this Podman branch.

Once HA delivers the final source/patch, candidate image and matching smoke
script, independently verify all delivered digests and the packaged server,
renderer, frontend and managed-MCP launcher. Keep the disabled-MCP fix from
the final rc.30 base. Build `image/Containerfile.rich-candidate` using the exact
verified local HA config ID and a candidate version, with `--pull=never`,
`--network=none` and `--format docker`. This image only adds the existing
Podman entrypoint and branding; it does not apply the old rc.27 overlay/skill.

Run `tests/runtime.sh IMAGE_CONFIG_ID`, then
`tests/rich-file-delivery.sh IMAGE_CONFIG_ID FINAL_HA_SMOKE_PATH SMOKE_SHA256`.
The latter requires an explicitly pinned smoke input, an `isolated-rich` image
label and fresh network-disabled containers. It checks packaged Mandarin and
English synthesis, existing-file delivery and the final HA rich generation
fixture, including its preview/edit-copy assertions. No production volume,
credentials, port, or browser/device session is passed to the tests.

Passing these scripts establishes packaged behavior with a scripted model.
It does not replace HA's final HTTP attachment-authorization negative tests,
visual/audio review, real-provider testing, web/native client acceptance, or
the deployment owner's backup and release requirements. Retain per-image
test output and digests, and only describe features actually exercised by
the final smoke. The normal installer and release pins remain unchanged.
