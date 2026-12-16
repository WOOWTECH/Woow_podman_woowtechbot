# Preparing a new base

Run from a clean checkout after the HA image has passed its build and runtime tests.
Use the raw OCI configuration blob of the verified linux/amd64 build and the
configuration digest obtained independently from the approved build receipt.
Do not substitute a manifest digest, a tag, or a digest calculated from an
untrusted file. The script only prints a patch. It cannot authorize a release.

Use the raw manifest and approved release receipt from that same publication. The receipt uses the fields in `config/ha-base.json`. Verify its source commit and publishing run independently.

    python3 scripts/prepare-ha-upgrade.py "$CONFIG_BLOB" --expected-config "$APPROVED_CONFIG_ID" --release "$HA_RELEASE" --manifest "$RAW_MANIFEST" --receipt "$RELEASE_RECEIPT" > /tmp/ha-pins-$$.patch
    git apply --check /tmp/ha-pins-$$.patch

Review the generated version, image ID, layer chain and tests before applying.
Rebuild the derivative, run the real adoption and backup/restore tests, and
confirm that the installed server supports the maintenance hold before enabling
scheduled backups. Retain the old image, matching configuration and pre-upgrade
data together for rollback. Never substitute synthetic pins for a real release.
