Test doubles for the HA add-on modules that image/rootfs/opt/woowtechbot-podman/*.cjs load from
/opt/omb-addon inside the image. They are written for these tests and only mimic each module's
interface and a few refusals; the real modules are exercised by tests/smoke.sh on a host with the
real image.
The doubles of mail-settings.cjs, odoo-mcp-settings.cjs and android-push-settings.cjs went with the
sign-in mail relay, Odoo MCP and Android push settings in 0.1.14-1: entry.cjs no longer loads them.
