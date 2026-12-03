# rc.30 candidate on the owner's Podman host

On 2026-12-03 the owner provided SSH access to the existing Podman host and
requested testing. Rootless Podman 4.9.3 reports the installed rc.27-3 service
healthy, with two idle bots and one writer of its data volume. The configured
public HTTPS health endpoint returned 200 after the backup below. Both bots'
Claude providers reported authenticated/available; no new model message was
sent, so this does not establish quota or successful live-model answers.

## Recovery preparation

The existing installed checkout `42e14277b19a8f9d75dd6e1ef927a9222e1a1402`
performed its cold backup and restarted the original service healthy. The
private backup is retained on the same host (0700 directory, 0600 files),
with a 182,750,208-byte volume archive. Repository `restore.sh --verify-only`
passed. Importing that archive into a new disposable volume then verified
2,661 regular files byte-for-byte, 2,006 links and 2,204 directories. All 49
SQLite databases passed `quick_check`. The verification volume was removed.

This is same-host recovery preparation: the backup did not export Podman
secrets, which remain installed, and the restored application was not started.
The production data volume, settings and original image were retained.

## Exact isolated candidate

- Podman source: `ea4e4c5e11b54c7a1befbde2936a6032e85d881a`.
- HA base config: `sha256:e4e8399d821d0b23343a19cd3e75e6b941231b69d1aa50cfd64de10383359fe4`.
- Rechecked transport archive SHA-256: `e3d3057822af62190180cff44ca4030bb6b97ca6c9ec3e696a8b3d332df23767`.
- The imported server, renderer and managed-MCP launcher hashes matched the
  final HA receipt, including preservation of disabled managed MCPs.
- Candidate config built on this host:
  `sha256:7dc317405c6b0511f28b49310abfe11cd7e9ba8be067dba09dffe5c7e57d1407`.

`tests/runtime.sh` passed real entrypoint startup, both fixture MCP gateways,
unpaired/forged-ingress rejection and disabled-MCP preservation across restart.
`tests/rc30-file-delivery.sh` passed two separate fresh-container cases:
delivery/download of ten existing files, then generation/delivery/download of
CSV, DOCX, HTML, MP4, PDF, PNG, PPTX, SVG, XLSX and ZIP. Downloaded contents were
verified and unauthorized/cross-message requests rejected. These containers
used disposable data, no network and a scripted loopback model.

This was an isolated test on the real host, not a production upgrade,
real-Claude acceptance or rich-files acceptance. The installed service remains
rc.27-3. Rich patch 0032 is separately on hold pending HA's attachment-grant and
view-only-preview corrections; it was not installed in these containers.
