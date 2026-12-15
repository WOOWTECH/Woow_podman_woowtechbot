import json
import pathlib
import time
import urllib.error
import urllib.request

base = "http://127.0.0.1:8799"


def request(path, data=None, headers=None):
    headers = dict(headers or {})
    body = None
    if data is not None:
        body = json.dumps(data).encode()
        headers["content-type"] = "application/json"
    req = urllib.request.Request(base + path, data=body, headers=headers)
    with urllib.request.urlopen(req, timeout=10) as response:
        return response.status, {k.lower(): v for k, v in response.headers.items()}, response.read()


for attempt in range(30):
    try:
        request("/api/bots")
        break
    except (OSError, urllib.error.URLError):
        if attempt == 29:
            raise
        time.sleep(1)

_, _, raw = request("/api/bots", {})
bot = json.loads(raw)["bot"]
bot_id, thread = bot["id"], bot["threadId"]
workspace = pathlib.Path("/data/.openmausbot/workspaces") / bot_id
workspace.mkdir(parents=True, exist_ok=True)
_, _, raw = request(
    "/api/testing/internal-capability",
    {"botId": bot_id, "threadId": thread, "kind": "agents", "skillAuthoring": False},
    {"x-openmausbot-test-capability": "isolated-test-only"},
)
token = json.loads(raw)["token"]
payload = b"<script>window.untrusted=true</script>"
for name in ("demo.html", "demo.svg"):
    (workspace / name).write_bytes(payload)
    status, _, _ = request("/api/internal/attach-file", {"path": name}, {"authorization": "Bearer " + token})
    assert status == 200
    _, _, raw = request("/api/threads/" + thread + "/messages?limit=100")
    messages = json.loads(raw)["messages"]
    message = next(m for m in messages if any(a.get("name") == name for a in m.get("attachments", [])))
    attachment = next(a for a in message["attachments"] if a.get("name") == name)
    assert attachment["kind"] == "file"
    assert attachment["path"].endswith("." + name.rsplit(".", 1)[1])
    route = "/api/threads/" + thread + "/messages/" + message["id"] + "/file"
    status, headers, body = request(route, {"path": attachment["path"]})
    assert status == 200 and body == payload
    assert headers.get("content-type") == "application/octet-stream"
    assert headers.get("content-disposition", "").startswith("attachment;")
    assert headers.get("x-content-type-options") == "nosniff"
    status, headers, body = request("/api/attachments/" + pathlib.Path(attachment["path"]).name)
    assert status == 200 and body == payload
    assert headers.get("content-type") == "application/octet-stream"
    assert headers.get("content-disposition", "").startswith("attachment;")
    assert headers.get("x-content-type-options") == "nosniff"
    try:
        request(route, {"path": attachment["path"], "media": True})
        raise AssertionError("active markup must not be streamed as media")
    except urllib.error.HTTPError as error:
        assert error.code == 415
    print(name + ": attached and downloaded unchanged; active rendering refused")

for name, mime in (("user.html", "text/html"), ("user.svg", "image/svg+xml")):
    req = urllib.request.Request(base + "/api/files?name=" + name, data=payload, headers={"content-type": mime})
    with urllib.request.urlopen(req, timeout=10) as response:
        assert response.status == 201
        uploaded = json.load(response)
    assert uploaded["path"].endswith("." + name.rsplit(".", 1)[1])
    status, headers, body = request("/api/attachments/" + pathlib.Path(uploaded["path"]).name)
    assert status == 200 and body == payload
    assert headers.get("content-type") == "application/octet-stream"
    assert headers.get("content-disposition", "").startswith("attachment;")
    assert headers.get("x-content-type-options") == "nosniff"
    print(name + ": uploaded and downloaded unchanged")
