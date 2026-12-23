"""本機 server 的安全：Host、token、Origin、Content-Type、只能用 id、沒有任意指令的端點。"""

from __future__ import annotations

import json

import pytest

from conftest import BASE, PORT, TOKEN, auth, wait_for


def test_index_is_served_without_token(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "GestureToy ✦ Launcher" in r.text
    assert client.get("/static/app.js").status_code == 200


def test_security_headers(client):
    r = client.get("/")
    csp = r.headers["content-security-policy"]
    assert "default-src 'self'" in csp and "frame-ancestors 'none'" in csp
    assert "unsafe-inline" not in csp
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["referrer-policy"] == "no-referrer"


@pytest.mark.parametrize("headers", [
    {},
    {"X-GestureToy-Token": "wrong"},
    {"X-GestureToy-Token": TOKEN + "x"},
    {"X-GestureToy-Token": ""},
])
def test_state_needs_the_right_token(client, headers):
    assert client.get("/api/state", headers=headers).status_code == 403


def test_state_with_token(client):
    r = client.get("/api/state", headers=auth())
    assert r.status_code == 200
    body = r.json()
    assert body["platform"]["dry_run"] is True
    assert "desktop-next" in body["config"]["actions"]


@pytest.mark.parametrize("host", [
    "evil.example:8765",            # DNS rebinding：網域指到 127.0.0.1，但 Host 還是攻擊者的
    "127.0.0.1.nip.io:8765",
    "localhost.evil.example:8765",
    "127.0.0.1",                     # 少了 port
    "127.0.0.1:9999",
    "",
])
def test_bad_host_is_rejected_everywhere(client, host):
    for method, path in (("GET", "/"), ("GET", "/api/state"), ("POST", "/api/actions/desktop-next")):
        r = client.request(method, path, headers=auth({"Host": host}))
        assert r.status_code == 403, (host, path)


def test_localhost_host_is_fine(client):
    r = client.get("/api/state", headers=auth({"Host": f"localhost:{PORT}"}))
    assert r.status_code == 200


def test_foreign_origin_is_rejected_even_with_token(client, platform):
    r = client.post("/api/actions/desktop-next", headers=auth({"Origin": "https://evil.example"}))
    assert r.status_code == 403
    assert not any(c[0] == "hotkey" for c in platform.calls)


def test_same_origin_is_fine_and_no_cors_headers(client):
    r = client.post("/api/actions/desktop-next", headers=auth({"Origin": BASE}))
    assert r.status_code == 200
    assert "access-control-allow-origin" not in {k.lower() for k in r.headers}


def test_cors_preflight_is_not_answered(client):
    r = client.options("/api/actions/desktop-next", headers={
        "Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})
    assert r.status_code == 403
    assert "access-control-allow-origin" not in {k.lower() for k in r.headers}


def test_cross_site_fetch_metadata_is_rejected(client):
    r = client.get("/api/state", headers=auth({"Sec-Fetch-Site": "cross-site"}))
    assert r.status_code == 403


def test_post_requires_json_content_type(client, platform):
    # 跨站的「簡單請求」（form、text/plain）送不出 application/json
    for ctype in ("text/plain", "application/x-www-form-urlencoded", "multipart/form-data", None):
        h = {"X-GestureToy-Token": TOKEN}
        if ctype:
            h["Content-Type"] = ctype
        r = client.post("/api/actions/desktop-next", headers=h, content=b"{}")
        assert r.status_code == 415, ctype
    assert not any(c[0] == "hotkey" for c in platform.calls)


def test_token_in_query_is_not_enough_for_actions(client, platform):
    r = client.post(f"/api/actions/desktop-next?token={TOKEN}", headers={"Content-Type": "application/json"})
    assert r.status_code == 403
    assert not any(c[0] == "hotkey" for c in platform.calls)


def test_known_action_runs(client, platform):
    r = client.post("/api/actions/desktop-next", headers=auth(), content=b"{}")
    assert r.status_code == 200
    assert r.json()["ok"] is True
    assert ("hotkey", ("ctrl", "win", "right")) in platform.calls


@pytest.mark.parametrize("aid", ["nope", "rm -rf", "..%2F..%2Fetc", "ui.nope", "DESKTOP-NEXT"])
def test_unknown_action_is_404(client, platform, aid):
    r = client.post(f"/api/actions/{aid}", headers=auth())
    assert r.status_code == 404
    assert platform.calls == [("hotkey_listener", ("ctrl", "alt", "space"))]


def test_request_body_cannot_smuggle_a_command(client, platform):
    body = json.dumps({"argv": ["calc.exe"], "url": "https://evil.example", "path": "C:/"})
    r = client.post("/api/actions/repo-status", headers=auth(), content=body)
    assert r.status_code == 200
    kind, argv, *_ = platform.calls[-1]
    assert kind == "command" and argv == ("git", "status", "--short", "--branch")


def test_there_is_no_arbitrary_command_endpoint(client, runtime):
    # 白名單：多一個端點這個測試就會失敗，逼你回頭想安全。
    # v0.4.0 各包的路由（/api/<prefix>/…，gesture_toy/hooks.py）的白名單是那一包自己的 ROUTES：
    # 每一條要寫「為什麼安全」、要在 docs/security.md 寫一行（tests/test_contract.py 比對真的掛上去的）
    from gesture_toy.server import create_app

    app = client.app.app  # GuardMiddleware 包著的 FastAPI
    routes = {(tuple(sorted(getattr(r, "methods", None) or [])), r.path) for r in app.routes}
    ext_routes = {(tuple(sorted(m)), f"/api/{e.prefix}{path}") for e in runtime.ext.values() for m, path, _why in e.ROUTES}
    assert ext_routes <= routes
    assert routes - ext_routes == {
        (("GET",), "/"),
        (("GET",), "/api/state"),
        (("POST",), "/api/actions/{action_id}"),
        (("POST",), "/api/gestures/{gesture}/simulate"),
        (("POST",), "/api/camera"),
        (("POST",), "/api/camera/install"),
        # 實驗室的空中滑鼠：只收 {"on": bool}，要先在設定裡打開（→ docs/security.md「實驗室：空中滑鼠」）
        (("POST",), "/api/lab/air-mouse"),
        (("POST",), "/api/ui/hide"),
        (("POST",), "/api/ui/panel"),
        (("POST",), "/api/ui/show"),
        (("GET",), "/api/events"),
        # 效能的數字：唯讀＋清數字，沒有參數（→ docs/security.md）
        (("GET",), "/api/perf"),
        (("POST",), "/api/perf/reset"),
        (("GET",), "/api/gestures"),
        # 錄自訂手勢：只寫 gestures 資料夾裡的數字檔（<id>.json）、不執行任何東西（→ docs/security.md「自訂手勢」）
        (("POST",), "/api/gestures/record/start"),
        (("POST",), "/api/gestures/record/discard"),
        (("POST",), "/api/gestures/record/cancel"),
        (("POST",), "/api/gestures/record/finish"),
        (("POST",), "/api/gestures/custom/{gid}/rename"),
        (("POST",), "/api/gestures/custom/{gid}/delete"),
        # 設定畫面：只寫設定檔（同一個驗證器）、不執行任何東西（→ docs/security.md「設定畫面」）
        (("GET",), "/api/settings"),
        (("POST",), "/api/settings/apply"),
        (("GET",), "/api/settings/profiles"),
        (("POST",), "/api/settings/icons"),
        (("GET",), "/api/icons/{name}"),
        (("GET",), "/api/settings/export"),
        (("POST",), "/api/settings/import/preview"),
        (("POST",), "/api/settings/import/apply"),
        (("POST",), "/api/settings/backups/restore"),
        (("POST",), "/api/settings/browse"),
        # 媒體控制：只收固定的 op／數字、清單上的播放器；縮圖只從記憶體送（→ docs/security.md「媒體控制」）
        (("GET",), "/api/media"),
        (("POST",), "/api/media/command"),
        (("POST",), "/api/media/target"),
        (("GET",), "/api/media/thumbnail"),
        # YouTube 的「略過」：只看有沒有（按是 /api/media/command 的 press_skip，或內建動作 media.press_skip）
        (("GET",), "/api/media/skip"),
        # 擴充組：只收 id（已經載入的那一組）或人選的 .toml 的內容（沒有路徑）；只寫設定檔與 packs/<id>.toml、不執行
        # （→ docs/security.md「擴充組」）
        (("GET",), "/api/settings/packs"),
        (("POST",), "/api/settings/packs/import/preview"),
        (("POST",), "/api/settings/packs/import/apply"),
        (("POST",), "/api/settings/packs/{pack_id}/add"),
        (("POST",), "/api/settings/packs/{pack_id}/forget"),
        ((), "/static"),
    }
    for path in ("/docs", "/redoc", "/openapi.json", "/api/run", "/api/exec", "/api/open"):
        assert client.get(path, headers=auth()).status_code == 404
    assert create_app  # 只是確認 import 得到


def test_simulate_gesture_runs_the_bound_action(client, platform):
    r = client.post("/api/gestures/swipe_right/simulate", headers=auth())
    assert r.status_code == 200 and r.json()["action"] == "desktop-next"
    assert wait_for(lambda: ("hotkey", ("ctrl", "win", "right")) in platform.calls)
    for bad in ("wave", "nope", "motion.pinch_drag", "left.two.both_open", "custom.../x", "rm -rf"):
        assert client.post(f"/api/gestures/{bad}/simulate", headers=auth()).status_code == 404, bad


def test_simulate_unbound_gesture_does_nothing(client, platform):
    r = client.post("/api/gestures/swipe_down/simulate", headers=auth())
    assert r.status_code == 200 and r.json()["action"] is None


def test_camera_endpoint_validates_body(client):
    for body in (b"{}", b'{"on": "yes"}', b"[]", b"not json"):
        r = client.post("/api/camera", headers=auth(), content=body)
        assert r.status_code in (400, 422), body
    r = client.post("/api/camera", headers=auth(), content=b'{"on": false}')
    assert r.status_code == 200 and r.json()["camera"]["state"] == "off"


def test_ui_hide_minimizes(client, platform):
    r = client.post("/api/ui/hide", headers=auth())
    assert r.status_code == 200
    assert ("minimize", "GestureToy ✦ Launcher") in platform.calls


def test_events_stream_needs_token(client):
    assert client.get("/api/events").status_code == 403
    assert client.get("/api/events?token=wrong").status_code == 403


def test_events_stream_starts_with_hello(client, runtime):
    with client.stream("GET", f"/api/events?token={TOKEN}") as r:
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/event-stream")
        for line in r.iter_lines():
            if line.startswith("data: "):
                ev = json.loads(line[6:])
                assert ev["type"] == "hello"
                assert ev["state"]["title"] == "GestureToy ✦ Launcher"
                break
        runtime.hub.close()  # 讓串流結束，測試才收得了尾
