# rc.30 isolated Podman candidate, 2026-12-03

The candidate was built and tested in a disposable Ubuntu 24.04.5 KVM guest
with rootless Podman 4.9.3, no guest network and no production data.

- HA final image config ID: `sha256:e4e8399d821d0b23343a19cd3e75e6b941231b69d1aa50cfd64de10383359fe4`.
- Source local registry Docker manifest: `sha256:b37981771de8686f6a86cbcfdd53e2d1bac60aae2340a6dc771d061cdb194dee`; its config descriptor matches the image ID above.
- The local transport archive has SHA-256 `e3d3057822af62190180cff44ca4030bb6b97ca6c9ec3e696a8b3d332df23767`. Its OCI manifest `sha256:917ba05ea37d125432d3a2a42ff5b11e991c72215cf648aba19aaf6571d7f289` changes media types only; the original config and all 82 layer digests are retained. Podman confirmed the exact HA image ID after import.
- The imported server index, renderer and managed MCP launcher hashes matched the HA deployment evidence, including the disabled-MCP fix.
- Podman candidate image ID: `sha256:0fb221981d2768dbf9402d746fd917432bea865a66aff543de6d06f9e578b04b`, built using `--format docker` from test source `2e227bcad5ad943303f8232be5417bc0dc5adf1f`.
- Isolated entrypoint startup, two fixture MCP gateways, OSS edition, rejection of unpaired and forged ingress requests, secret protections, and restart preservation of both disabled managed MCP entries passed; no OOM.
- Scripted loopback model: existing-file delivery and `generate_file` separately attached and downloaded all ten formats (CSV, DOCX, HTML, MP4, PDF, PNG, PPTX, SVG, XLSX, ZIP), with tool receipts and download hashes checked. Cross-message access denial passed. The suite returned zero and the disposable containers and data volume were removed.

This is an isolated candidate result, not a production Podman upgrade or a
live-model, browser or native-device acceptance. The rc.30 HA manifest above
is available in the HA local registry; GHCR did not yet expose rc.30 at the
last check. A future publishable registry digest must be resolved from the
chosen registry and its config verified against the HA final image before
pinning or installation.
