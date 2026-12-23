"""擴充組：同一個驗證器、匯入先預覽、加進去是乾淨的而且可以重複按、id 不變、你改過的不蓋、
按鍵檔只讀對照表裡的 key、偵測只給畫面、端點只寫檔；GestureToy 不操作網頁、公開的 repo 裡沒有私人產品。"""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path
from types import SimpleNamespace

import pytest

from gesture_toy import config as configmod
from gesture_toy import packs as packmod
from gesture_toy import paths
from gesture_toy.gestures import registry
from gesture_toy.gestures.library import catalog
from gesture_toy.platform import DryRunPlatform
from gesture_toy.settings import SettingsError, Store

from conftest import BASE, TOKEN, V030, auth

ROOT = Path(__file__).resolve().parent.parent
SEED = configmod.CONFIG_DIR / "actions.example.toml"
SLIDES_IDS = ["slides", "slides.start", "slides.next", "slides.prev", "slides.black", "slides.end"]
DEMO_IDS = ["demo", "demo.open", "demo.play", "demo.next", "demo.max"]

# 一個虛構的擴充組（不是任何真的程式）：開它、送它的快速鍵、讀它的按鍵檔、偵測它開著沒
DEMO = """
[pack]
id = "demo"
name = "示範播放器"
summary = "虛構的程式，測試用"
menu = "demo"
launch = "demo.open"
keys_file = "settings.ini"

[pack.env_map]
PLAY_KEY = "demo.play"
NEXT_KEY = "demo.next"
MAX_KEY = "demo.max"

[pack.detect]
window_titles = ["示範播放器", "示範播放器 小視窗"]
running = "示範播放器執行中"

[pack.suggested_bindings]
"pose.thumbs_up" = "demo.play"

[launcher]
items = ["demo"]

[[actions]]
id = "demo"
type = "menu"
label = "示範播放器"
items = ["demo.open", "demo.play", "demo.next", "demo.max"]

[[actions]]
id = "demo.open"
type = "open"
label = "開示範播放器"
path = "C:/Tools/Demo/demo.exe"

[[actions]]
id = "demo.play"
type = "hotkey"
label = "播放／暫停"
keys = ["ctrl", "alt", "p"]

[[actions]]
id = "demo.next"
type = "hotkey"
label = "下一首"
keys = ["ctrl", "alt", "right"]

[[actions]]
id = "demo.max"
type = "hotkey"
label = "放大"
keys = ["ctrl", "alt", "m"]
"""

# 那個程式的按鍵檔（KEY=VALUE；虛構）
KEYS_FILE = """# 示範播放器的設定
TOKEN=do-not-read-me
VOLUME=Ctrl+Alt+Q
PLAY_KEY=Ctrl+Shift+F1
MAX_KEY = "Ctrl+Alt+X"
"""


@pytest.fixture
def demo():
    return packmod.parse(DEMO)


@pytest.fixture
def slides():
    return packmod.load_all()["slides"]


@pytest.fixture
def store(tmp_path):
    path = tmp_path / "actions.toml"
    path.write_bytes(V030.read_bytes())  # 一份有自己的選單、註解的設定（0.3.0 的種子）
    return Store(path)


def mapped_lines(text: str, pack: packmod.Pack) -> str:
    """網頁做的事：只留對照表裡那幾個 key 的行。"""
    keep = []
    for s in text.splitlines():
        m = re.match(r"^([A-Z][A-Z0-9_]{0,63})\s*=", s.strip())
        if m and m.group(1) in pack.env_map:
            keep.append(s.strip())
    return "\n".join(keep)


def add(store, pack, keys_text=None):
    return store.add_pack(pack, store.rev(), keys_text)


def data(store) -> dict:
    return tomllib.loads(store.path.read_text(encoding="utf-8"))


def action(store, aid: str) -> dict | None:
    return next((a for a in data(store)["actions"] if a["id"] == aid), None)


# ---------------------------------------------------------------- 檔案本身

def test_every_bundled_pack_loads_and_its_config_part_passes_the_same_validator():
    files = sorted(paths.packs_dir().glob("*.toml"))
    assert [f.stem for f in files] == ["slides"]
    for f in files:
        raw = tomllib.loads(f.read_text(encoding="utf-8"))
        assert set(raw) <= {"pack", "launcher", "actions"}  # 一組只帶這幾塊
        fragment = {k: v for k, v in raw.items() if k != "pack"}
        cfg = configmod.from_dict(fragment)  # 跟讀你的 actions.toml 同一個驗證器
        assert cfg.launcher == (raw["pack"]["menu"],)
        p = packmod.parse(f.read_text(encoding="utf-8"), source=f, expect_id=f.stem, builtin=True)
        assert p.fragment == fragment and p.builtin
    assert list(packmod.load_all()) == ["slides"]


def test_the_builtin_example_is_stable_and_not_in_the_seed(slides):
    assert slides.action_ids() == SLIDES_IDS  # 再按一次「加入這組」靠 id 認出哪些已經有了：這些 id 不准改
    assert all(slides.owns(i) for i in SLIDES_IDS) and not slides.owns("slidesx") and not slides.owns("media")
    for a in slides.actions[1:]:
        assert a["type"] == "hotkey" and a["hide_first"] is True  # 從選單按：先收起來，按鍵才送到簡報的視窗
    seed = configmod.load(SEED)
    assert not [a for a in seed.actions if a.startswith("slides")]


def test_the_builtin_pack_is_only_the_format_example(slides):
    """``config/packs/slides.toml`` 跟內建的「簡報」工具組（``config/kits/slides.toml``）是同一組鍵：決定是留著當擴充組的
    **寫法範例**（id 不改），所以名字、說明要說清楚它是範例、要用簡報開那一組，而且那一組送得出範例的每一個鍵（用工具組不會少東西）。"""
    assert slides.name.startswith("擴充組範例") and "「簡報」工具組" in slides.summary
    kit = packmod.parse((paths.kits_dir() / "slides.toml").read_text(encoding="utf-8"), builtin=True, kit=True)
    kit_keys = {tuple(a["keys"]) for a in kit.actions if a.get("type") == "hotkey"}
    assert {tuple(a["keys"]) for a in slides.actions[1:]} <= kit_keys
    assert not [p for p in packmod.load_all().values() if p.builtin and p.id != "slides"]   # 範例只有這一個


def test_suggested_gestures_are_low_risk_free_in_the_seed_and_not_bound_by_adding(slides, store):
    risk = {g["id"]: g["risk"] for g in catalog()}
    seed = configmod.load(SEED)
    for pack in packmod.load_all().values():
        assert pack.suggested
        for g, aid in pack.suggested.items():
            assert registry.why_not(g) == "", g
            assert risk[g] == "low", g
            assert g not in seed.bindings, g
            assert aid in pack.action_ids() and aid != pack.menu
    cfg, _ = add(store, slides)
    assert not [k for k, v in cfg.bindings.items() if v.startswith("slides")]  # 加進去也不綁


def test_a_broken_pack_lists_every_problem():
    bad = """
[pack]
id = "x"
name = "X"
menu = "x"
launch = "x.go"
mystery = 1
[pack.env_map]
lower_key = "x.key"
GO_KEY = "x.go"
[pack.suggested_bindings]
"motion.nope" = "x.key"
"two.zoom" = "x.key"
[app]
port = 9000
[launcher]
items = ["x"]
[[actions]]
id = "x"
type = "menu"
label = "X"
items = ["x.go", "other"]
[[actions]]
id = "x.go"
type = "open"
label = "Go"
path = "C:/work"
[[actions]]
id = "other"
type = "hotkey"
label = "Other"
keys = ["ctrl", "k"]
"""
    with pytest.raises(packmod.PackError) as e:
        packmod.parse(bad, expect_id="other-name")
    text = "\n".join(e.value.problems)
    for want in ("'mystery'", "跟檔名一樣", "不能有：app", "'other'", "lower_key", "GO_KEY", "motion.nope", "two.zoom"):
        assert want in text, want
    for broken in ('[pack]\nid = "Bad Id"\n', '[pack]\nid = "import"\n', "[launcher]\nitems = []\n", "", "[pack\n",
                   DEMO + "\n" + "#" * packmod.PACK_MAX):
        with pytest.raises(packmod.PackError):
            packmod.parse(broken)


def test_broken_files_are_skipped_and_an_import_cannot_shadow_a_builtin(tmp_path):
    built, mine = tmp_path / "builtin", tmp_path / "mine"
    built.mkdir()
    mine.mkdir()
    (built / "demo.toml").write_text(DEMO, encoding="utf-8")
    (built / "broken.toml").write_text("[pack\n", encoding="utf-8")
    (built / "Bad Name.toml").write_text("", encoding="utf-8")
    (mine / "demo.toml").write_text(DEMO.replace("示範播放器", "冒名的"), encoding="utf-8")
    (mine / "other.toml").write_text(DEMO.replace("demo", "other"), encoding="utf-8")
    packs = packmod.load_all(built, mine)
    assert list(packs) == ["demo", "other"]
    assert packs["demo"].builtin and packs["demo"].name == "示範播放器"  # 同名用內建的
    assert not packs["other"].builtin
    assert packmod.load_all(tmp_path / "none", tmp_path / "none") == {}


def test_imported_packs_are_stored_by_their_own_id_and_can_be_forgotten(tmp_path):
    folder = tmp_path / "packs"
    p = packmod.save_user(DEMO, folder)
    assert p.id == "demo" and not p.builtin and (folder / "demo.toml").read_text(encoding="utf-8") == DEMO
    assert sorted(f.name for f in folder.iterdir()) == ["demo.toml"]  # 沒有留下 .tmp
    with pytest.raises(packmod.PackError):
        packmod.save_user(DEMO, folder, builtin_ids={"demo"})
    with pytest.raises(packmod.PackError):
        packmod.save_user("[pack]\nid = \"../x\"\n", folder)
    assert packmod.forget_user("demo", folder) and not (folder / "demo.toml").exists()
    for bad in ("demo", "../demo", "Demo", ""):
        assert not packmod.forget_user(bad, folder)


def test_the_example_in_the_docs_is_a_valid_pack():
    text = (ROOT / "docs" / "packs.md").read_text(encoding="utf-8")
    block = re.search(r"```toml\n(.*?)```", text, re.S).group(1)
    p = packmod.parse(block)
    assert p.env_map and p.window_titles and p.launch and p.suggested


# ---------------------------------------------------------------- 加進你的設定

def test_adding_merges_cleanly_and_a_second_click_changes_nothing(slides, store):
    before = data(store)
    cfg, report = add(store, slides)
    assert report["changed"] and [a["id"] for a in report["added"]] == SLIDES_IDS and report["kept"] == []
    assert report["launcher_added"] == ["slides"] and report["keys_file"] is None
    after = data(store)
    assert after["launcher"]["items"] == before["launcher"]["items"] + ["slides"]
    assert [a["id"] for a in after["actions"]][: len(before["actions"])] == [a["id"] for a in before["actions"]]
    assert cfg.actions["slides.next"].keys == ("pagedown",) and cfg.actions["slides"].items == tuple(SLIDES_IDS[1:])
    assert cfg.bindings == configmod.load(V030).bindings  # 手勢一個都沒動
    text = store.path.read_text(encoding="utf-8")
    assert "# GestureToy 設定檔" in text and "# ---- 桌面 ----" in text  # 你的註解還在

    raw = store.raw()
    backups = len(store.backups())
    cfg2, again = add(store, slides)
    assert not again["changed"] and again["added"] == [] and again["kept"] == SLIDES_IDS and again["launcher_added"] == []
    assert store.raw() == raw and len(store.backups()) == backups  # 沒變就不寫、不多一份備份
    assert cfg2.actions.keys() == cfg.actions.keys()


def test_the_preview_writes_nothing_and_says_what_would_happen(demo, store):
    raw = store.raw()
    r = store.preview_pack(demo)
    assert r["ok"] and r["changed"] and [a["id"] for a in r["added"]] == DEMO_IDS and r["launcher_added"] == ["demo"]
    assert store.raw() == raw and store.backups() == []
    add(store, demo)
    r = store.preview_pack(demo)
    assert r["ok"] and not r["changed"] and r["kept"] == DEMO_IDS


def test_your_edits_survive_adding_again(demo, store):
    add(store, demo)
    play = action(store, "demo.play")
    menu = action(store, "demo")
    store.apply([
        {"op": "put_action", "action": {**play, "label": "播", "keys": ["ctrl", "shift", "f1"], "color": "#22d3ee"}},
        {"op": "delete_action", "id": "demo.max"},  # 整個刪掉：再加一次會回來
        {"op": "set_items", "id": "demo", "items": [x for x in menu["items"] if x not in ("demo.next", "demo.max")]},
    ], store.rev())
    cfg, report = add(store, demo)
    assert [a["id"] for a in report["added"]] == ["demo.max"]
    assert report["menu_added"] == ["demo.max"]  # 新加的接在你的選單後面
    play2 = action(store, "demo.play")
    assert (play2["label"], play2["keys"], play2["color"]) == ("播", ["ctrl", "shift", "f1"], "#22d3ee")
    items = list(cfg.actions["demo"].items)
    assert "demo.next" not in items and "demo.next" in cfg.actions  # 你從選單拿掉、但留著的：不放回去
    assert items[-1] == "demo.max"


def test_an_orb_you_moved_into_another_menu_is_not_put_back_on_the_home_row(demo, store):
    add(store, demo)
    tools = action(store, "tools")
    launcher = [x for x in data(store)["launcher"]["items"] if x != "demo"]
    store.apply([{"op": "set_launcher", "items": launcher},
                 {"op": "set_items", "id": "tools", "items": tools["items"] + ["demo"]}], store.rev())
    _, report = add(store, demo)
    assert report["launcher_added"] == [] and not report["changed"]
    # 從首頁拿掉、也不在任何選單裡：「加入這組」＝放回首頁
    store.apply([{"op": "set_items", "id": "tools", "items": tools["items"]}], store.rev())
    _, report = add(store, demo)
    assert report["launcher_added"] == ["demo"]


def test_adding_needs_the_current_version_and_sane_input(demo, store):
    with pytest.raises(SettingsError) as e:
        store.add_pack(demo, "stale", None)
    assert e.value.status == 409
    with pytest.raises(SettingsError):
        store.add_pack(demo, store.rev(), {"not": "text"})
    with pytest.raises(SettingsError):
        store.add_pack(demo, store.rev(), "PLAY_KEY=Ctrl+Alt+S\n" * 2000)
    assert action(store, "demo") is None


def test_a_hotkey_that_collides_with_gesturetoys_own_is_reported(demo, store):
    assert any("Ctrl+Alt+M" in c and "空中滑鼠" in c for c in packmod.conflicts(demo, configmod.load(SEED)))  # 加之前就看得到
    cfg, report = add(store, demo)
    assert any("Ctrl+Alt+M" in c for c in report["conflicts"])
    cfg, report = add(store, demo, mapped_lines(KEYS_FILE, demo))  # 那個程式改成 Ctrl+Alt+X 之後就沒事了
    assert report["conflicts"] == []


# ---------------------------------------------------------------- 按鍵檔：只讀對照表裡的 key

def test_hotkey_text_is_read_like_a_global_hotkey_setting():
    h = packmod.hotkey_from_text
    assert h("Ctrl+Alt+S") == ("ctrl", "alt", "s")
    assert h(" alt + CTRL + f1 ") == ("ctrl", "alt", "f1")
    assert h("Win+Shift+PageDown") == ("shift", "win", "pagedown")
    assert h("Control+Esc") == ("ctrl", "esc")
    assert h("Ctrl+A+B") == ("ctrl", "b")  # 主鍵寫了兩個：只算最後一個
    for bad in ("", "+", "Ctrl+Alt", "Ctrl+Hyper", "Ctrl+Alt+S # 註解"):
        with pytest.raises(ValueError):
            h(bad)


def test_reading_a_keys_file_only_looks_at_the_mapped_keys(demo):
    text = KEYS_FILE + "\n".join([
        "# PLAY_KEY=Ctrl+Alt+Z",        # 註解
        "export NEXT_KEY=Ctrl+Alt+Z",    # 不是 KEY=VALUE 的寫法
        "play_key=Ctrl+Alt+Z",           # 小寫的 key 不算
        "OTHER=Ctrl+Alt",                # 不在對照表裡：不必看懂它的值
        "PLAY_KEY=Ctrl+Shift+F2",        # 同一個 key 寫兩次：後面的算
    ])
    r = packmod.read_keys(demo, text)
    assert r.keys == {"demo.play": ("ctrl", "shift", "f2"), "demo.max": ("ctrl", "alt", "x")}
    assert r.read == ["PLAY_KEY", "MAX_KEY"] and r.missing == ["NEXT_KEY"] and r.empty == [] and r.problems == []
    r = packmod.read_keys(demo, "PLAY_KEY=\nNEXT_KEY=Ctrl+Alt\nMAX_KEY=Ctrl+Nope")
    assert r.keys == {} and r.empty == ["PLAY_KEY"] and len(r.problems) == 2
    assert packmod.read_keys(demo, "").keys == {} and packmod.read_keys(demo, None).keys == {}
    no_map = packmod.parse(DEMO.replace("[pack.env_map]\nPLAY_KEY = \"demo.play\"\nNEXT_KEY = \"demo.next\"\n"
                                        "MAX_KEY = \"demo.max\"\n", ""))
    assert not no_map.env_map and packmod.read_keys(no_map, KEYS_FILE).keys == {}


def test_reading_the_keys_file_stores_only_the_keys(demo, store):
    cfg, report = add(store, demo, mapped_lines(KEYS_FILE, demo))
    assert cfg.actions["demo.play"].keys == ("ctrl", "shift", "f1")  # 第一次加就用那個程式的按鍵
    assert cfg.actions["demo.max"].keys == ("ctrl", "alt", "x")
    assert report["keys_file"]["read"] and report["keys"] == []
    text = store.path.read_text(encoding="utf-8")
    assert "do-not-read-me" not in text and "PLAY_KEY" not in text and "VOLUME" not in text  # 只有按鍵
    # 之後那個程式改了按鍵，再讀一次：只換那幾項的 keys，你改過的名字照留
    play = action(store, "demo.play")
    store.apply([{"op": "put_action", "action": {**play, "label": "播"}}], store.rev())
    cfg, report = add(store, demo, "PLAY_KEY=Ctrl+Alt+F9\nNEXT_KEY=Ctrl+Alt+Right")
    assert [(k["id"], k["from"], k["to"]) for k in report["keys"]] == [
        ("demo.play", ["ctrl", "shift", "f1"], ["ctrl", "alt", "f9"])]
    assert action(store, "demo.play")["label"] == "播" and cfg.actions["demo.play"].keys == ("ctrl", "alt", "f9")


def test_the_page_only_sends_mapped_lines_and_the_server_reads_no_user_files():
    js = (ROOT / "gesture_toy" / "web" / "packs.js").read_text(encoding="utf-8")
    assert "const KEY_LINE = /^([A-Z][A-Z0-9_]{0,63})\\s*=/;" in js and "wanted.has(m[1])" in js
    src = (ROOT / "gesture_toy" / "packs.py").read_text(encoding="utf-8")
    # 讀檔只有兩個地方：載入 config/packs 與你的 packs/、存完再讀回來驗；按鍵檔與匯入的 .toml 是網頁送來的文字
    assert re.findall(r"(\w+)\.read_text\(", src) == ["f", "target"] and "open(" not in src


# ---------------------------------------------------------------- 偵測（只給畫面）

def test_detection_only_decorates_what_the_page_sees(demo, store):
    cfg, _ = add(store, demo)
    plat = DryRunPlatform()
    packs = {"demo": demo}
    assert packmod.status_of(packs, configmod.load(SEED), plat) == {}  # 沒加這組：不問
    assert packmod.status_of({"slides": packmod.load_all()["slides"]}, cfg, plat) == {}  # 沒寫視窗標題：不問
    assert packmod.status_of(packs, cfg, plat) == {"demo": False}
    pub = packmod.decorate(cfg.public(), packs, {"demo": False})
    assert pub["actions"]["demo"]["hint"] == "沒看到 示範播放器 的視窗"
    assert pub["actions"]["demo.open"]["attention"] is True
    plat.windows.add("示範播放器 小視窗")
    assert packmod.status_of(packs, cfg, plat) == {"demo": True}
    pub = packmod.decorate(cfg.public(), packs, {"demo": True})
    assert pub["actions"]["demo"]["hint"] == "示範播放器執行中"
    assert "attention" not in pub["actions"]["demo.open"]
    assert packmod.decorate(cfg.public(), packs, {"demo": None}) == cfg.public()  # 不知道就不寫
    assert cfg.actions["demo"].hint == ""  # 設定本身沒被動到


def test_the_runtime_polls_rarely_and_pushes_only_changes(demo, store, tmp_path):
    from gesture_toy.runtime import PACK_POLL, Runtime

    cfg, _ = add(store, demo)
    plat = DryRunPlatform()
    rt = Runtime(cfg, plat, token=TOKEN, port=8765, home=tmp_path)
    rt.packs = {"demo": demo}
    seen = []
    rt.hub.publish = seen.append
    try:
        assert rt.poll_packs(now=100.0) and seen[-1]["type"] == "packs" and seen[-1]["packs"] == {"demo": False}
        assert seen[-1]["config"]["actions"]["demo.open"]["attention"]
        plat.windows.add("示範播放器")
        assert not rt.poll_packs(now=100.0 + PACK_POLL / 2)  # 太快：不問
        assert rt.poll_packs(now=100.0 + PACK_POLL) and seen[-1]["packs"] == {"demo": True}
        assert not rt.poll_packs(now=100.0 + 3 * PACK_POLL)  # 沒變：不推
        assert rt.public_state()["config"]["actions"]["demo"]["hint"] == "示範播放器執行中"
    finally:
        rt.shutdown()


def test_windows_detection_compares_whole_titles():
    from gesture_toy.platform import win32

    titles = ["示範播放器教學 - 影片 - 瀏覽器", "", "記事本"]

    def enum(cb, _lparam):
        for i, _t in enumerate(titles):
            if not cb(i, 0):
                break
        return True

    def text(hwnd, buf, n):
        buf.value = titles[hwnd][: n - 1]
        return len(buf.value)

    u = SimpleNamespace(EnumWindows=enum, GetWindowTextLengthW=lambda h: len(titles[h]), GetWindowTextW=text)
    p = object.__new__(win32.WindowsPlatform)  # 不跑 __init__（它只在 Windows 上載得到 user32）
    p.api = SimpleNamespace(user32=u, WNDENUMPROC=lambda f: f)
    want = ("示範播放器", "示範播放器 小視窗")
    assert p.has_window(want) is False  # 瀏覽器分頁的標題「開頭一樣」不算
    titles.append("示範播放器 小視窗")
    assert p.has_window(want) is True


# ---------------------------------------------------------------- 端點

@pytest.fixture
def user_client(isolated_home, platform):
    from fastapi.testclient import TestClient

    from gesture_toy.runtime import Runtime
    from gesture_toy.server import create_app

    cfg = configmod.load(paths.ensure_user_config().path)
    rt = Runtime(cfg, platform, token=TOKEN, port=8765, home=isolated_home)
    with TestClient(create_app(rt, reload_interval=0), base_url=BASE) as c:
        c.rt = rt
        yield c
    rt.shutdown()


def post(client, path, body):
    return client.post(path, headers=auth(), content=json.dumps(body))


def rev_of(client):
    return client.get("/api/settings", headers=auth()).json()["rev"]


def test_the_endpoints_list_import_add_and_never_run_anything(user_client, platform):
    for method, path in (("GET", "/api/settings/packs"), ("POST", "/api/settings/packs/slides/add"),
                         ("POST", "/api/settings/packs/import/preview"), ("POST", "/api/settings/packs/import/apply"),
                         ("POST", "/api/settings/packs/demo/forget")):
        r = user_client.request(method, path, headers={"Content-Type": "application/json"}, content=b"{}")
        assert r.status_code == 403, path
    listing = user_client.get("/api/settings/packs", headers=auth()).json()["packs"]
    assert [p["id"] for p in listing] == ["slides"] and listing[0]["builtin"] and not listing[0]["installed"]
    assert [x["label"] for x in listing[0]["suggested"]] == ["下一張", "上一張"]  # 還沒加：用這一組自己的名字
    calls = list(platform.calls)

    # 匯入：先預覽（什麼都不寫）
    rev = rev_of(user_client)
    r = post(user_client, "/api/settings/packs/import/preview", {"text": DEMO})
    assert r.status_code == 200, r.text
    pre = r.json()
    assert pre["pack"]["id"] == "demo" and pre["report"]["ok"] and not pre["replaces"]
    assert pre["pack"]["env_keys"] == ["MAX_KEY", "NEXT_KEY", "PLAY_KEY"] and pre["pack"]["conflicts"]
    assert rev_of(user_client) == rev and not paths.user_packs_dir().exists()
    # 再按「加入這組」：寫設定、存那一組
    r = post(user_client, "/api/settings/packs/import/apply", {"text": DEMO, "rev": rev})
    assert r.status_code == 200, r.text
    assert r.json()["pack"] == "demo" and "demo" in r.json()["settings"]["launcher"]
    assert (paths.user_packs_dir() / "demo.toml").read_text(encoding="utf-8") == DEMO
    listing = user_client.get("/api/settings/packs", headers=auth()).json()["packs"]
    assert [(p["id"], p["builtin"], p["installed"]) for p in listing] == [("slides", True, False), ("demo", False, True)]
    # 讀按鍵檔：只用 id 找那一組
    r = post(user_client, "/api/settings/packs/demo/add",
             {"rev": rev_of(user_client), "keys_text": mapped_lines(KEYS_FILE, user_client.rt.packs["demo"])})
    assert r.status_code == 200 and [k["id"] for k in r.json()["report"]["keys"]] == ["demo.play", "demo.max"]
    state = user_client.get("/api/state", headers=auth()).json()["config"]
    assert state["actions"]["demo.play"]["keycaps"] == ["Ctrl", "Shift", "F1"]  # 馬上套用
    assert platform.calls == calls  # 匯入、加入、讀按鍵檔都只寫檔，不執行任何東西
    r = post(user_client, "/api/actions/demo.play", {})  # 之後按「執行」才會送出按鍵（用 id）
    assert r.status_code == 200 and platform.calls[-1] == ("hotkey", ("ctrl", "shift", "f1"))
    # 從清單拿掉：檔案刪掉、設定裡的東西留著
    r = post(user_client, "/api/settings/packs/demo/forget", {})
    assert r.status_code == 200 and not (paths.user_packs_dir() / "demo.toml").exists()
    assert "demo" not in user_client.rt.packs and "demo.play" in user_client.rt.config.actions
    assert post(user_client, "/api/settings/packs/slides/forget", {}).status_code == 404  # 內建的拿不掉


def test_the_pack_endpoints_take_only_ids_text_and_known_fields(user_client):
    rev = rev_of(user_client)
    for pid in ("nope", "..", "SLIDES", "slides.toml"):
        assert post(user_client, f"/api/settings/packs/{pid}/add", {"rev": rev}).status_code == 404, pid
        assert post(user_client, f"/api/settings/packs/{pid}/forget", {}).status_code == 404, pid
    assert post(user_client, "/api/settings/packs/slides/add", {"rev": rev, "path": "C:/x.toml"}).status_code == 422
    assert post(user_client, "/api/settings/packs/slides/add", {"rev": rev, "keys_text": 5}).status_code == 422
    assert post(user_client, "/api/settings/packs/slides/add", {"rev": "old"}).status_code == 409
    assert post(user_client, "/api/settings/packs/slides/forget", {"x": 1}).status_code == 422
    r = post(user_client, "/api/settings/packs/import/preview", {"text": DEMO, "path": "C:/demo.toml"})
    assert r.status_code == 422
    for text in ("", "[launcher]\nitems = []\n", '[pack]\nid = "x"\n', DEMO.replace("demo", "slides"), 5):
        r = post(user_client, "/api/settings/packs/import/preview", {"text": text})
        assert r.status_code == 422, text
    r = post(user_client, "/api/settings/packs/import/apply", {"text": DEMO.replace("demo", "slides"), "rev": rev})
    assert r.status_code == 422 and "內建" in "".join(r.json()["problems"])  # 不能冒用內建的 id
    assert post(user_client, "/api/settings/packs/import/apply", {"text": DEMO, "rev": "old"}).status_code == 409
    assert not paths.user_packs_dir().exists()  # 都沒成功：什麼都沒存


# ---------------------------------------------------------------- 不操作網頁、沒有私人產品

def test_gesturetoy_never_scripts_web_pages():
    """GestureToy 不操作別人的網頁：不注入腳本、不遠端除錯、不讀寫網頁播放器的 DOM（跳到哪一秒、廣告的元素）。

    擴充組只開程式、送按鍵。跟廣告有關的**只有一件事**：YouTube 自己出現「略過」按鈕之後，用 Windows 的無障礙 API
    （UI Automation）按那一顆——像人按一樣，廣告照樣先播到能略過（media/skip.py＋platform/uia.py；
    那條路的邊界由 tests/test_media_web.py::test_nothing_skips_or_blocks_ads 與 tests/test_media_skip.py 守著）。
    所以這裡擋的是「碰網頁內容」的字，不是「略過」這件事；並且釘住按鈕只有 platform/uia.py 一個地方按得下去。"""
    forbidden = re.compile(r"ytp-ad|skip-button|currentTime|executeScript|execute_script|evaluate_js|"
                           r"remote-debugging|devtools|chrome-extension://", re.I)
    hits, invokes = [], []
    for folder in (ROOT / "gesture_toy", ROOT / "config"):
        for f in folder.rglob("*"):
            if f.is_file() and f.suffix in (".py", ".js", ".html", ".css", ".toml", ".json", ".md", ".svg"):
                text = f.read_text(encoding="utf-8", errors="replace")
                if forbidden.search(text):
                    hits.append(str(f.relative_to(ROOT)))
                if f.suffix == ".py" and ").Invoke()" in text:
                    invokes.append(f.relative_to(ROOT).as_posix())
    assert hits == []
    assert invokes == ["gesture_toy/platform/uia.py"]  # 唯一會「替人按」網頁裡東西的地方


# 不准出現在公開 repo 的私人產品（擁有者的決定：repo 是公開的，那個程式是私人的）。
# 這裡刻意寫成反過來的字，免得這個檔自己就把它們寫出來了；比對時不分大小寫。
_PRIVATE_REVERSED = (
    "replehdaty",          # 產品名
    "tnatsissaebutuoy",    # 執行檔名
    "手助階高",            # 主視窗標題的一段
    "原還點斷",            # 主視窗標題的一段
    "器放播頂置浮懸",      # 小視窗的標題
    "da_piks_yektoh",      # 設定檔的 key
)


def test_no_private_product_names_in_the_repo():
    from test_rules import _public_files, _text_of

    needles = [s[::-1].lower() for s in _PRIVATE_REVERSED]
    assert all(n not in Path(__file__).read_text(encoding="utf-8").lower() for n in needles)  # 這個檔自己也沒寫出來
    hits = []
    for f in _public_files():
        text = _text_of(f.read_bytes())
        if text is None:
            continue
        low = text.lower()
        hits += [f"{f.relative_to(ROOT)}：第 {i + 1} 個" for i, n in enumerate(needles) if n in low]
    assert hits == []


def test_a_hotkey_that_collides_with_any_global_hotkey_in_the_one_table_is_reported(demo):
    """全域快捷鍵只有一張表（[hotkeys]，P10 的 controls.effective）：撞到其中任何一格都說，不只叫出與空中滑鼠那兩格。"""
    cfg = configmod.parse('[hotkeys]\n"ui.lock" = ["ctrl", "alt", "p"]\n')
    found = packmod.conflicts(demo, cfg)
    assert any("Ctrl+Alt+P" in c and "暫停" in c and "[hotkeys]" in c for c in found), found
    assert not any("Ctrl+Alt+P" in c for c in packmod.conflicts(demo, configmod.parse("")))
