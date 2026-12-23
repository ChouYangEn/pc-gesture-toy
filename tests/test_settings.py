"""設定畫面：寫回 TOML（保留註解）、同一個驗證器、樂觀鎖、備份、匯入匯出、圖示、你的設定放在哪裡。"""

from __future__ import annotations

import base64
import json
import os
import tomllib
from pathlib import Path

import pytest

from gesture_toy import config as configmod
from gesture_toy import paths
from gesture_toy.icons import IconError, IconStore, sanitize_svg, sniff
from gesture_toy.settings import MAX_BACKUPS, SettingsError, Store, clean_action, parse_pack

from conftest import BASE, TOKEN, V030, auth, wait_for

SEED = configmod.CONFIG_DIR / "actions.example.toml"
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


@pytest.fixture
def store(tmp_path):
    path = tmp_path / "actions.toml"
    path.write_bytes(V030.read_bytes())  # 一份平常的設定（0.3.0 的種子：有選單、子選單、各種動作）
    return Store(path)


def ops(store, *ops_):
    return store.apply(list(ops_), store.rev())


def text(store):
    return store.path.read_text(encoding="utf-8")


# ---------------------------------------------------------------- 寫回 TOML

def test_edit_keeps_comments_and_layout(store):
    before = text(store)
    lofi = next(a for a in tomllib.loads(before)["actions"] if a["id"] == "lofi")
    cfg = ops(store, {"op": "put_action", "action": {**lofi, "label": "放鬆音樂", "url": "https://example.com/lofi"}})
    after = text(store)
    assert cfg.actions["lofi"].label == "放鬆音樂"
    # 檔頭、行尾註解、分段註解都還在；沒改到的動作一個字都沒變
    for keep in ("# GestureToy 設定檔", "# 本機 port（只綁 127.0.0.1）", "# ---- 桌面 ----", 'id = "snip"'):
        assert keep in after
    assert len(after.splitlines()) == len(before.splitlines())
    changed = [(a, b) for a, b in zip(before.splitlines(), after.splitlines()) if a != b]
    assert changed == [('label = "Lo-fi 音樂"', 'label = "放鬆音樂"'),
                       ('url = "https://www.youtube.com/results?search_query=lofi+hip+hop"',
                        'url = "https://example.com/lofi"')]


def test_new_action_is_appended_with_a_blank_line_and_clean_fields(store):
    cfg = ops(store,
              {"op": "put_action", "action": {"id": "my-cli", "type": "command", "label": "我的工具",
                                              "argv": ["git", "status"], "cwd": "", "mode": "capture",
                                              "timeout": 15, "encoding": "utf-8", "hint": "", "color": "#22d3ee"}},
              {"op": "set_items", "id": "tools", "items": ["notepad", "explorer", "terminal", "dev", "my-cli"]})
    assert cfg.actions["my-cli"].argv == ("git", "status")
    assert cfg.actions["tools"].items[-1] == "my-cli"
    tail = text(store).split("\n\n[[actions]]\nid = \"my-cli\"", 1)[1]
    assert "cwd" not in tail and "timeout" not in tail and "encoding" not in tail and "hint" not in tail  # 空的、預設的不寫


def test_the_same_validator_as_the_loader_rejects_everything_bad(store):
    before = text(store)
    bad = [
        {"id": "x", "type": "command", "label": "X", "argv": "calc.exe & del *"},  # 一整串字串（shell）
        {"id": "x", "type": "url", "label": "X", "url": "javascript:alert(1)"},
        {"id": "x", "type": "url", "label": "X", "url": "https://a", "browser": "chrome", "profile": "--user-data-dir=C:/x"},
        {"id": "x", "type": "hotkey", "label": "X", "keys": ["rigth"]},
        {"id": "ui.evil", "type": "hotkey", "label": "X", "keys": ["a"]},
        {"id": "x", "type": "open", "label": "X", "path": ""},
        {"id": "x", "type": "command", "label": "X", "argv": ["a"], "shell": True},  # 不認得的欄位
        {"id": "x", "type": "command", "label": "X", "argv": ["a"] * 65},
        {"id": "x", "type": "hotkey", "label": "X", "keys": ["a"], "icon": "img:../../etc/passwd"},
    ]
    for action in bad:
        with pytest.raises(SettingsError) as exc:
            ops(store, {"op": "put_action", "action": action})
        assert exc.value.status == 422 and exc.value.problems, action
    assert text(store) == before  # 一個字都沒寫
    assert not store.backups()


def test_rename_updates_every_reference_and_delete_removes_them(store):
    vol = next(a for a in tomllib.loads(text(store))["actions"] if a["id"] == "vol-up")
    cfg = ops(store, {"op": "put_action", "rename_from": "vol-up", "action": {**vol, "id": "louder"}})
    assert "louder" in cfg.actions["media"].items and "vol-up" not in cfg.actions
    cfg = ops(store, {"op": "put_action", "rename_from": "desktop-next",
                      "action": {"id": "next-desk", "type": "hotkey", "label": "下一個", "keys": ["ctrl", "win", "right"]}})
    assert cfg.bindings["motion.swipe_right"] == "next-desk"
    cfg = ops(store, {"op": "delete_action", "id": "next-desk"})
    assert "motion.swipe_right" not in cfg.bindings and "next-desk" not in cfg.actions["desktop"].items
    cfg = ops(store, {"op": "delete_action", "id": "web"})  # 首頁的一顆球
    assert "web" not in cfg.launcher
    assert "wiki" in cfg.actions  # 球裡的東西還在（只是不在任何選單裡了）


def test_new_empty_orb_reorder_and_move_between_orbs(store):
    cfg = ops(store,
              {"op": "put_action", "action": {"id": "music", "type": "menu", "label": "我的音樂", "icon": "music",
                                              "color": "#e879f9", "items": []}},
              {"op": "set_launcher", "items": ["music", "desktop", "media", "tools", "web", "settings", "snip"]})
    assert cfg.launcher[0] == "music" and cfg.actions["music"].items == ()  # 空的球可以先存
    cfg = ops(store, {"op": "set_items", "id": "web", "items": ["wiki", "search-private", "youtube-main"]},
              {"op": "set_items", "id": "music", "items": ["lofi"]})
    assert cfg.actions["music"].items == ("lofi",) and "lofi" not in cfg.actions["web"].items


def test_bindings_and_sections(store):
    # 舊名字也收（swipe_down、right.swipe_left、swipe_up）：寫進檔案的一律是正式名稱
    cfg = ops(store, {"op": "set_bindings", "bindings": {"swipe_down": "media", "right.swipe_left": "snip",
                                                          "swipe_up": None, "pose.thumbs_up": "play-pause"}},
              {"op": "set_section", "section": "gestures", "values": {"arm_hold": 0.4}})
    assert cfg.bindings == {"motion.swipe_left": "desktop-prev", "motion.swipe_right": "desktop-next",
                            "two.both_open": "ui.lock", "fingers.1100.swipe_up": "ui.show", "motion.swipe_down": "media",
                            "right.motion.swipe_left": "snip", "pose.thumbs_up": "play-pause"}
    raw = tomllib.loads(text(store))["gestures"]["bindings"]
    assert raw["right.motion.swipe_left"] == "snip" and not {"swipe_up", "motion.swipe_up"} & set(raw)
    assert cfg.detector.arm_hold == 0.4
    assert cfg.resolve_binding("swipe_left", "right") == "snip"
    assert cfg.resolve_binding("motion.swipe_left", "left") == "desktop-prev"
    for bad in ({"op": "set_bindings", "bindings": {"wave_hello": "snip"}},
                {"op": "set_bindings", "bindings": {"middle.swipe_up": "snip"}},
                {"op": "set_bindings", "bindings": {"left.two.both_open": "snip"}},     # 雙手的不能分左右手
                {"op": "set_bindings", "bindings": {"motion.pinch_drag": "snip"}},      # 連續的沒有「觸發」
                {"op": "set_bindings", "bindings": {"custom.../evil": "snip"}},
                {"op": "set_gesture_params", "gesture": "pose.fist", "values": {"hold": 99}},
                {"op": "set_gesture_params", "gesture": "pose.fist", "values": {"nope": 1}},
                {"op": "set_gesture_params", "gesture": "pose.nope", "values": {"hold": 1}},
                {"op": "set_section", "section": "gestures", "values": {"params": {}}},
                {"op": "set_section", "section": "app", "values": {"port": 80}},
                {"op": "set_section", "section": "evil", "values": {}},
                {"op": "rm -rf"}):
        with pytest.raises(SettingsError):
            ops(store, bad)


def test_hand_written_dotted_bindings_and_written_ones_are_the_same(store):
    # 手寫的、沒加引號的點（TOML 讀成巢狀的表），而且是舊名字
    store.path.write_text(text(store).replace('"motion.swipe_right" = "desktop-next"',
                                              '"motion.swipe_right" = "desktop-next"\nright.swipe_up = "snip"'),
                          encoding="utf-8")
    cfg = configmod.load(store.path)
    assert cfg.resolve_binding("swipe_up", "right") == "snip" and cfg.resolve_binding("swipe_up", "left") == "ui.show"
    assert store.snapshot()["bindings"]["right.motion.swipe_up"] == "snip"  # 畫面看到的是正式名稱
    cfg = ops(store, {"op": "set_bindings", "bindings": {"right.motion.swipe_up": "media"}})
    assert cfg.bindings["right.motion.swipe_up"] == "media"
    assert "right.swipe_up = \"snip\"" not in text(store)  # 舊的寫法被換掉，不會留兩份
    cfg = ops(store, {"op": "delete_action", "id": "media"})
    assert "right.motion.swipe_up" not in cfg.bindings


def test_stale_revision_is_a_conflict_not_an_overwrite(store):
    rev = store.rev()
    store.path.write_text(text(store) + "\n# 用記事本改了一行\n", encoding="utf-8")
    with pytest.raises(SettingsError) as exc:
        store.apply([{"op": "delete_action", "id": "snip"}], rev)
    assert exc.value.status == 409 and "記事本" in text(store)


def test_backups_are_kept_pruned_and_restorable(store):
    original = text(store)
    for i in range(MAX_BACKUPS + 3):
        ops(store, {"op": "set_section", "section": "gestures", "values": {"cooldown": 0.5 + i / 100}})
    backups = store.backups()
    assert len(backups) == MAX_BACKUPS
    oldest = backups[-1]["name"]
    assert store.path.with_name("actions.toml.tmp").exists() is False
    cfg = store.restore(oldest, store.rev())
    assert cfg.detector.cooldown == pytest.approx(0.5 + 2 / 100)  # 第 4 次寫之前的樣子
    for bad in ("../actions.toml", "actions-1.toml", "C:/x.toml"):
        with pytest.raises(SettingsError):
            store.restore(bad, store.rev())
    assert original != text(store)


def test_the_seed_is_never_written(tmp_path):
    s = Store(SEED)
    ok, why = s.writable()
    assert not ok and "範例" in why
    with pytest.raises(SettingsError) as exc:
        s.apply([{"op": "delete_action", "id": "snip"}], s.rev())
    assert exc.value.status == 409


def test_clean_action_drops_empty_and_default_fields():
    assert clean_action({"id": "a", "type": "url", "label": "A", "url": "https://x", "browser": "default",
                         "private": False, "profile": "", "icon": None}) == \
        {"id": "a", "type": "url", "label": "A", "url": "https://x"}


# ---------------------------------------------------------------- 匯入／匯出

def test_import_preview_shows_the_diff_and_writes_nothing(store):
    pack = """
[launcher]
items = ["music"]

[gestures.bindings]
left.swipe_up = "music"

[[actions]]
id = "music"
type = "menu"
label = "我的音樂"
items = ["lofi", "radio"]

[[actions]]
id = "radio"
type = "url"
label = "電台"
url = "https://radio.example.com/"

[[actions]]
id = "lofi"
type = "url"
label = "Lo-fi（新）"
url = "https://www.youtube.com/results?search_query=lofi+hip+hop"
"""
    before = text(store)
    r = store.preview_import(pack)
    assert r["ok"] and not r["empty"]
    assert [a["id"] for a in r["added"]] == ["music", "radio"]
    # 取代＝整個換掉：包裡沒寫的欄位（icon、color…）也算改了，畫面上要看得到
    assert r["replaced"] == [{"id": "lofi", "label": "Lo-fi（新）", "type": "url",
                              "changes": ["category", "color", "hint", "icon", "label"]}]
    assert r["launcher_added"] == ["music"]
    assert r["bindings"] == [{"gesture": "left.swipe_up", "from": None, "to": "music"}]  # 包裡寫什麼就顯示什麼
    assert text(store) == before
    cfg, _ = store.apply_import(pack, "auto", store.rev())
    assert cfg.launcher[-1] == "music" and cfg.actions["lofi"].label == "Lo-fi（新）"
    assert cfg.resolve_binding("swipe_up", "left") == "music"


def test_import_json_and_invalid_packs(store):
    pack = json.dumps({"actions": [{"id": "j", "type": "hotkey", "label": "J", "keys": ["ctrl", "j"]}]})
    assert store.preview_import(pack)["added"][0]["id"] == "j"
    bad = store.preview_import(json.dumps({"actions": [{"id": "j", "type": "command", "label": "J", "argv": "x y"}]}))
    assert bad["ok"] is False and bad["problems"]
    for t in ("", "not = [toml", json.dumps([1, 2]), json.dumps({"evil": 1}), "x" * (600 * 1024)):
        with pytest.raises(SettingsError):
            parse_pack(t)


def test_export_one_orb_takes_everything_under_it(store):
    name, t = store.export("tools")
    data = tomllib.loads(t)
    assert name.startswith("gesturetoy-tools-") and data["launcher"]["items"] == ["tools"]
    assert {a["id"] for a in data["actions"]} == {"tools", "notepad", "explorer", "terminal", "dev", "repo-status", "repo-log"}
    assert store.export()[1] == store.path.read_bytes().decode("utf-8-sig")  # 整份＝原樣（含註解、含原本的換行）
    fresh = Store(store.path.with_name("other.toml"))
    fresh.path.write_text('[app]\nport = 8765\n', encoding="utf-8")
    cfg, _ = fresh.apply_import(t, "toml", fresh.rev())
    assert cfg.launcher == ("tools",) and cfg.actions["dev"].items == ("repo-status", "repo-log")


# ---------------------------------------------------------------- 圖示

def test_icons_are_sniffed_hashed_and_confined(tmp_path):
    icons = IconStore(tmp_path / "icons")
    name = icons.save(base64.b64encode(PNG).decode())
    assert name.startswith("img:") and name.endswith(".png") and configmod.IMG_ICON_RE.match(name)
    assert icons.path_of(name[4:]) is not None
    for bad in ("../actions.toml", "..\\x.png", "/etc/passwd", "0123456789abcdef.exe", "C:x.png", name[4:].upper()):
        assert icons.path_of(bad) is None
    with pytest.raises(IconError):
        icons.save(base64.b64encode(b"MZ\x90\x00 not an image").decode())
    with pytest.raises(IconError):
        icons.save(base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * (300 * 1024)).decode())
    with pytest.raises(IconError):
        icons.save("not base64 !!!")


def test_svg_is_sanitized():
    evil = b"""<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" onload="alert(1)" viewBox="0 0 24 24">
      <script>alert(document.cookie)</script>
      <foreignObject><iframe src="javascript:alert(1)"/></foreignObject>
      <a href="javascript:alert(1)"><circle cx="12" cy="12" r="9" fill="url(https://evil.example/x)"/></a>
      <circle cx="12" cy="12" r="4" fill="#f0f" onclick="x()"/>
      <use xlink:href="https://evil.example/a.svg#x"/><use href="#ok"/>
    </svg>"""
    out = sanitize_svg(evil).decode()
    low = out.lower()
    for gone in ("script", "foreignobject", "onload", "onclick", "javascript", "evil.example", "<a "):
        assert gone not in low, gone
    assert 'r="4"' in out and 'href="#ok"' in out
    for bomb in (b'<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY a "aaaa">]><svg>&a;</svg>',
                 b"<html><script/></html>"):
        with pytest.raises(IconError):
            sanitize_svg(bomb)
    assert sniff(b"<svg/>") == "svg" and sniff(PNG) == "png" and sniff(b"hello") is None


# ---------------------------------------------------------------- 你的設定放在哪裡

def test_config_dir_per_system():
    assert paths.config_dir({"APPDATA": "C:/Users/me/AppData/Roaming"}, "nt") == Path("C:/Users/me/AppData/Roaming/GestureToy")
    assert paths.config_dir({"XDG_CONFIG_HOME": "/home/me/.cfg"}, "posix", "linux") == Path("/home/me/.cfg/gesture-toy")
    assert paths.config_dir({}, "posix", "darwin").parts[-3:] == ("Library", "Application Support", "GestureToy")
    assert paths.config_dir({"GESTURE_TOY_HOME": "/tmp/gt", "APPDATA": "C:/x"}, "nt") == Path("/tmp/gt")
    assert paths.display(Path("C:/Users/me/AppData/Roaming/GestureToy/actions.toml"),
                         {"APPDATA": "C:/Users/me/AppData/Roaming"}).startswith("%APPDATA%")
    assert paths.display(Path("C:/Users/me/AppData/Roaming/GestureToy/actions.toml"),
                         {"APPDATA": r"C:\Users\me\AppData\Roaming" + "\\"}).startswith("%APPDATA%")
    # 只換在資料夾邊界上：Roaming2 不是 Roaming 底下
    assert not paths.display(Path("C:/Users/me/AppData/Roaming2/x.toml"),
                             {"APPDATA": "C:/Users/me/AppData/Roaming"}).startswith("%APPDATA%")


def test_first_run_copies_the_seed_then_leaves_it_alone(isolated_home):
    setup = paths.ensure_user_config()
    assert setup.created and setup.path == isolated_home / "actions.toml" and "第一次" in setup.note
    assert setup.path.read_bytes() == SEED.read_bytes()
    setup.path.write_text(setup.path.read_text(encoding="utf-8") + "# mine\n", encoding="utf-8")
    again = paths.ensure_user_config()
    assert not again.created and again.note == "" and "# mine" in again.path.read_text(encoding="utf-8")
    assert configmod.default_config_path() == setup.path


def test_old_repo_config_is_migrated_and_kept_as_moved(isolated_home, tmp_path, monkeypatch):
    legacy = tmp_path / "repo" / "config" / "actions.toml"
    legacy.parent.mkdir(parents=True)
    legacy.write_text('[app]\nport = 8799\n', encoding="utf-8")
    monkeypatch.setattr(paths, "legacy_config", lambda: legacy)
    setup = paths.ensure_user_config()
    assert setup.migrated_from == legacy and "搬到了" in setup.note
    assert "8799" in setup.path.read_text(encoding="utf-8")
    assert not legacy.exists() and legacy.with_name("actions.toml.moved").exists()


# ---------------------------------------------------------------- HTTP

@pytest.fixture
def user_client(isolated_home, platform):
    """跟真的啟動一樣：讀你自己的設定檔（從範例複製來的）。"""
    from fastapi.testclient import TestClient

    from gesture_toy.runtime import Runtime
    from gesture_toy.server import create_app

    paths.user_config().parent.mkdir(parents=True, exist_ok=True)
    paths.user_config().write_bytes(V030.read_bytes())  # 0.3.0 的使用者：已經有自己的設定檔（0.4.0 的種子在 test_kits）
    cfg = configmod.load(paths.ensure_user_config().path)
    rt = Runtime(cfg, platform, token=TOKEN, port=8765, home=isolated_home)
    with TestClient(create_app(rt, reload_interval=0), base_url=BASE) as c:
        c.rt = rt
        yield c
    rt.shutdown()


def test_settings_endpoints_need_the_token(user_client):
    for method, path in (("GET", "/api/settings"), ("POST", "/api/settings/apply"), ("GET", "/api/settings/export"),
                         ("POST", "/api/settings/icons"), ("GET", "/api/icons/0123456789abcdef.png"),
                         ("POST", "/api/settings/import/apply"), ("POST", "/api/settings/backups/restore"),
                         ("POST", "/api/settings/browse"), ("GET", "/api/gestures")):
        r = user_client.request(method, path, headers={"Content-Type": "application/json"}, content=b"{}")
        assert r.status_code == 403, path
    r = user_client.post("/api/settings/apply", headers=auth({"Origin": "https://evil.example"}), content=b"{}")
    assert r.status_code == 403


def test_save_then_test_run_by_id_and_saving_never_runs_anything(user_client, platform):
    snap = user_client.get("/api/settings", headers=auth()).json()
    assert snap["writable"] and snap["path"].endswith("actions.toml") and "motion.swipe_up" in snap["bindings"]
    calls_before = list(platform.calls)
    body = {"rev": snap["rev"], "ops": [{"op": "put_action", "action": {
        "id": "try-me", "type": "command", "label": "試跑", "argv": ["git", "--version"], "mode": "capture"}}]}
    r = user_client.post("/api/settings/apply", headers=auth(), content=json.dumps(body))
    assert r.status_code == 200 and r.json()["settings"]["rev"] != snap["rev"]
    assert platform.calls == calls_before  # 存檔不執行任何東西
    assert "try-me" in user_client.get("/api/state", headers=auth()).json()["config"]["actions"]  # 馬上套用
    r = user_client.post("/api/actions/try-me", headers=auth(), content=b"{}")  # 「存檔並試跑」＝用 id 跑
    assert r.status_code == 200 and platform.calls[-1][:2] == ("command", ("git", "--version"))


def test_bad_save_returns_the_problems(user_client):
    snap = user_client.get("/api/settings", headers=auth()).json()
    body = {"rev": snap["rev"], "ops": [{"op": "put_action", "action": {"id": "x", "type": "url", "label": "X",
                                                                         "url": "file:///C:/"}}]}
    r = user_client.post("/api/settings/apply", headers=auth(), content=json.dumps(body))
    assert r.status_code == 422 and any("file" in p for p in r.json()["problems"])
    body["rev"] = "0" * 64
    assert user_client.post("/api/settings/apply", headers=auth(), content=json.dumps(body)).status_code == 409


def test_icon_upload_and_serving(user_client):
    r = user_client.post("/api/settings/icons", headers=auth(),
                         content=json.dumps({"data": base64.b64encode(PNG).decode()}))
    icon = r.json()["icon"]
    got = user_client.get("/api/icons/" + icon[4:], headers=auth())
    assert got.status_code == 200 and got.content == PNG and got.headers["content-type"] == "image/png"
    assert "sandbox" in got.headers["content-security-policy"]
    svg = user_client.post("/api/settings/icons", headers=auth(), content=json.dumps(
        {"data": base64.b64encode(b'<svg xmlns="http://www.w3.org/2000/svg"><script>x</script><rect width="2" height="2"/></svg>').decode()}))
    got = user_client.get("/api/icons/" + svg.json()["icon"][4:], headers=auth())
    assert b"script" not in got.content and got.headers["content-type"].startswith("image/svg+xml")
    for bad in ("..%2Factions.toml", "x.png", "0123456789abcdef.png"):
        assert user_client.get("/api/icons/" + bad, headers=auth()).status_code == 404


def test_body_size_limit(user_client):
    r = user_client.post("/api/settings/import/preview", headers=auth(), content=b'{"text": "' + b"a" * (1100 * 1024) + b'"}')
    assert r.status_code == 413


def test_browse_has_a_fixed_set_of_kinds(user_client, monkeypatch):
    picked = []
    user_client.rt.pick_path = lambda kind: (picked.append(kind), "C:/work/sandbox-app")[1]
    r = user_client.post("/api/settings/browse", headers=auth(), content=b'{"kind": "folder"}')
    assert r.json() == {"path": "C:/work/sandbox-app"} and picked == ["folder"]
    assert user_client.post("/api/settings/browse", headers=auth(), content=b'{"kind": "C:/"}').status_code == 422
    user_client.rt.pick_path = None
    from gesture_toy.platform import dialogs
    monkeypatch.setattr(dialogs, "tk_available", lambda: False)
    assert user_client.post("/api/settings/browse", headers=auth(), content=b'{"kind": "file"}').status_code == 501


def test_profiles_endpoint_never_sends_emails(user_client, monkeypatch):
    from gesture_toy.platform import browsers

    monkeypatch.setattr(browsers, "list_profiles", lambda env=None: [browsers.ProfileListing(
        "chrome", "x", [browsers.BrowserProfile("chrome", "Profile 1", "工作", account="me@example.com")])])
    r = user_client.get("/api/settings/profiles", headers=auth())
    assert r.json()["browsers"]["chrome"]["profiles"] == [{"profile": "Profile 1", "name": "工作", "note": ""}]
    assert "@" not in r.text


def test_gesture_registry_endpoint(user_client):
    data = user_client.get("/api/gestures", headers=auth()).json()
    ids = [g["id"] for g in data["gestures"]]
    assert len(ids) == 30 + 40 and ids[0] == "pose.open_palm" and data["hands"] == ["left", "right"]
    assert data["aliases"]["swipe_left"] == "motion.swipe_left"
    r = user_client.post("/api/gestures/right.swipe_left/simulate", headers=auth())  # 舊名字也能模擬
    assert r.json() == {"gesture": "motion.swipe_left", "hand": "right", "action": "desktop-prev"}


def test_import_and_restore_over_http(user_client):
    snap = user_client.get("/api/settings", headers=auth()).json()
    pack = '[[actions]]\nid = "radio"\ntype = "url"\nlabel = "電台"\nurl = "https://radio.example.com/"\n'
    pre = user_client.post("/api/settings/import/preview", headers=auth(), content=json.dumps({"text": pack})).json()
    assert pre["ok"] and pre["added"][0]["id"] == "radio"
    r = user_client.post("/api/settings/import/apply", headers=auth(),
                         content=json.dumps({"text": pack, "rev": snap["rev"]}))
    assert r.status_code == 200
    snap2 = r.json()["settings"]
    assert snap2["backups"] and any(a["id"] == "radio" for a in snap2["actions"])
    r = user_client.post("/api/settings/backups/restore", headers=auth(),
                         content=json.dumps({"name": snap2["backups"][0]["name"], "rev": snap2["rev"]}))
    assert r.status_code == 200 and not any(a["id"] == "radio" for a in r.json()["settings"]["actions"])
    exp = user_client.get("/api/settings/export?orb=media", headers=auth()).json()
    assert exp["filename"].startswith("gesturetoy-media-") and 'id = "mute"' in exp["text"]
