"""內建工具組（P5）：出貨的檔過同一個讀法與驗證器、你的設定只記 [kits]、合併（hide／show／extra／order／外觀）、
升級（少一項、多一項、改名）不會讓設定檔讀不進來、「變成我自己的」「回到內建的樣子」、沒送出（最前面不是瀏覽器、
有後果的要確認、兩次之間 2 秒）、執行之後（after_run）、v0.4.0 的種子與第一次的選擇、0.3.0 的設定檔照舊能用。

設計：docs/plans/v040-experience.md 1.2、1.9、1.10、1.12、3.2、5.5 的 A9／A12／A13；寫法：docs/kits.md。"""

from __future__ import annotations

import re
import time
import tomllib
from pathlib import Path

import pytest

from gesture_toy import config as configmod
from gesture_toy import kits as kitmod
from gesture_toy import packs as packmod
from gesture_toy import paths
from gesture_toy.actions import ActionResult, Dispatcher, NotSent
from gesture_toy.config import BUILTIN_ACTIONS, ConfigError
from gesture_toy.gestures import registry
from gesture_toy.platform import DryRunPlatform
from gesture_toy.platform.base import Foreground
from gesture_toy.settings import SettingsError, Store

from conftest import BASE, PORT, TOKEN, V030, auth, wait_for

ROOT = Path(__file__).resolve().parent.parent
SEED = configmod.CONFIG_DIR / "actions.example.toml"
KITS_DIR = ROOT / "config" / "kits"
HOME_KITS = ["media", "browser", "windows", "capture"]
# 1.9：有後果的鍵（不准出現在預設開著的項目裡）
DANGEROUS_KEYS = [("ctrl", "w"), ("alt", "f4"), ("win", "l"), ("ctrl", "x"), ("ctrl", "win", "f4"), ("ctrl", "shift", "w"),
                  ("ctrl", "s"), ("delete",), ("shift", "delete"), ("ctrl", "q")]


# ================================================================ 一組虛構的工具組（升級前後兩版；不是任何真的東西）

def demo_kit(*, items: str, actions: str, kit: str = "", foreground: str = "", version: str = "0.4.0") -> str:
    return f"""
[pack]
id = "demo"
name = "示範"
summary = "測試用的一組"
menu = "kit.demo"

[pack.suggested_bindings]
"pose.ok" = "kit.demo.a"

[kit]
order = 5
version = "{version}"
{kit}
{foreground}

[launcher]
items = ["kit.demo"]

[[actions]]
id = "kit.demo"
type = "menu"
label = "示範"
icon = "star"
color = "#22d3ee"
items = [{items}]
{actions}
"""


def hotkey(aid: str, label: str, keys: str, extra: str = "") -> str:
    return f"""
[[actions]]
id = "{aid}"
type = "hotkey"
label = "{label}"
icon = "star"
hint = "測試"
keys = [{keys}]
{extra}
"""


DEMO_V1 = demo_kit(
    items='"kit.demo.a", "kit.demo.b", "kit.demo.old", "media.play_pause", "kit.demo.close"',
    kit='danger = ["kit.demo.close"]',
    actions=hotkey("kit.demo.a", "甲", '"ctrl", "f1"') + hotkey("kit.demo.b", "乙", '"ctrl", "f2"')
    + hotkey("kit.demo.old", "舊的", '"ctrl", "f3"') + hotkey("kit.demo.close", "關掉", '"ctrl", "w"'))
# 新版：b 拿掉了、old 改名成 new、多了 c（0.4.x 才加的）
DEMO_V2 = demo_kit(
    items='"kit.demo.a", "kit.demo.new", "kit.demo.c", "media.play_pause", "kit.demo.close"',
    kit='danger = ["kit.demo.close"]\nrenamed = { "kit.demo.old" = "kit.demo.new" }\nsince = { "kit.demo.c" = "0.4.9" }',
    actions=hotkey("kit.demo.a", "甲", '"ctrl", "f1"') + hotkey("kit.demo.new", "新的", '"ctrl", "f3"')
    + hotkey("kit.demo.c", "丙", '"ctrl", "f4"') + hotkey("kit.demo.close", "關掉", '"ctrl", "w"'))
BROWSERISH = demo_kit(
    items='"kit.demo.a", "kit.demo.b"', foreground='[kit.foreground]\napps = ["chrome", "msedge.exe"]\nname = "瀏覽器"\n'
                                                   'skip = ["kit.demo.b"]',
    actions=hotkey("kit.demo.a", "甲", '"ctrl", "t"') + hotkey("kit.demo.b", "乙", '"alt", "left"'))


@pytest.fixture
def use_kits():
    """換一份工具組目錄（只有這幾組），測完換回出貨的那一份。"""
    old = []

    def use(**texts: str) -> kitmod.Catalog:
        cat = kitmod.load_catalog(texts=texts)
        assert cat.problems == (), cat.problems
        old.append(kitmod.set_catalog(cat))
        return cat

    yield use
    if old:
        kitmod.set_catalog(old[0])


def parse(text: str):
    return configmod.parse(text)


def store_with(folder: Path, text: str) -> Store:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "actions.toml"
    path.write_text(text, encoding="utf-8")
    return Store(path)


def apply(store: Store, *ops):
    return store.apply(list(ops), store.rev())


# ================================================================ 出貨的工具組（1.12）

def test_every_shipped_kit_loads_with_the_same_reader_and_validator():
    files = sorted(KITS_DIR.glob("*.toml"))
    assert {f.stem for f in files} >= {"media", "browser", "windows", "capture", "sound", "edit"}
    cat = kitmod.load_catalog(KITS_DIR)
    assert cat.problems == ()
    for f in files:
        pack = packmod.parse(f.read_text(encoding="utf-8"), source=f, expect_id=f.stem, builtin=True, kit=True)
        assert pack.kit is not None and pack.menu == "kit." + f.stem and pack.prefix == "kit." + f.stem
    assert list(kitmod.catalog().kits) == list(cat.kits)  # 出貨的目錄＝config/kits（照 order 排）


@pytest.mark.parametrize("kid", sorted(f.stem for f in KITS_DIR.glob("*.toml")))
def test_shipped_kit_rules(kid):
    """1.2 的規矩：id 是 kit.<組>.<項>、每一項有名字圖示說明、沒有 command（開發者那一組例外）、
    預設開著的沒有一個有後果（1.9 的鍵）、有後果的一定預設收起、建議的手勢是好比的、預設不綁。"""
    k = kitmod.catalog().kits[kid]
    assert k.ball == f"kit.{kid}" and k.actions[k.ball].type == "menu"
    for aid, a in k.actions.items():
        assert aid == k.ball or re.match(rf"^kit\.{kid}\.[a-z0-9_]+$", aid), aid
        assert a.label.strip() and a.icon, aid
        if aid != k.ball:
            assert a.hint.strip(), f"{aid} 要有一句說明"
        assert a.type != "command" or kid == "dev", aid
    visible = [x for x in k.items() if x not in k.hidden]
    for aid in visible:
        a = BUILTIN_ACTIONS[aid] if aid in BUILTIN_ACTIONS else k.actions[aid]
        if a.type == "hotkey":
            assert tuple(a.keys) not in DANGEROUS_KEYS, f"{aid}：{a.keys} 有後果，要預設收起（1.9）"
    assert k.danger <= k.hidden
    risk = {g["id"]: g["risk"] for g in registry_catalog()}
    for g, aid in k.suggested.items():
        assert registry.why_not(g) == "" and risk[g] != "high" and aid in k.members, (g, aid)  # 照 1.3～1.8 的建議


def registry_catalog():
    from gesture_toy.gestures.library import catalog

    return catalog()


def test_kit_files_cannot_use_another_kits_ids_or_shell_strings():
    bad = demo_kit(items='"kit.demo.a"', actions=hotkey("kit.demo.a", "甲", '"ctrl", "f1"')
                   + '\n[[actions]]\nid = "kit.other.x"\ntype = "url"\nlabel = "x"\nurl = "https://example.com"\n'
                   + '\n[[actions]]\nid = "kit.demo.run"\ntype = "command"\nlabel = "跑"\nargv = "rm -rf /"\n')
    with pytest.raises(packmod.PackError) as exc:
        kitmod.parse_kit(bad)
    text = " ".join(exc.value.problems)
    assert "'kit.other.x'" in text and "kit.demo" in text      # 一組只能有自己的 id
    assert "argv" in text and "shell" in text                  # 跟你的設定檔同一個驗證器：不收一整串字串
    assert "kit-demo" not in text                              # 錯誤訊息裡是真的 id，不是驗證用的別名
    with pytest.raises(packmod.PackError):  # 擴充組（不是 kit 模式）不能造 kit.* 的動作：保留的前綴
        packmod.parse(DEMO_V1)
    with pytest.raises(packmod.PackError) as exc:
        kitmod.parse_kit(demo_kit(items='"kit.demo.a"', actions=hotkey("kit.demo.a", "甲", '"ctrl", "f1"'),
                                  kit='hidden = ["kit.demo.zz"]\nunknown = 1\n'
                                      'renamed = { "kit.demo.a" = "kit.demo.a" }'))
    text = " ".join(exc.value.problems)
    assert "kit.demo.zz" in text and "unknown" in text and "現在還在" in text


def test_kits_are_builtin_actions_but_reserved_for_your_own():
    kitmod.catalog()  # 第一次讀目錄時放進 BUILTIN_ACTIONS（不在 import 的時候讀檔）
    for aid in ("kit.media", "kit.windows.show_desktop", "kit.edit.copy"):
        assert aid in BUILTIN_ACTIONS and BUILTIN_ACTIONS[aid].builtin
    with pytest.raises(ConfigError) as exc:
        parse('[[actions]]\nid = "kit.mine"\ntype = "url"\nlabel = "x"\nurl = "https://example.com"\n')
    assert "保留給內建動作" in str(exc.value)
    # 0.3.0 的設定檔：每一個內建動作（含工具組的）都在，但一組都沒開、首頁沒有它們
    cfg = configmod.load(V030)
    assert set(BUILTIN_ACTIONS) <= set(cfg.actions) and not [x for x in cfg.launcher if x.startswith("kit.")]


# ================================================================ v0.4.0 的種子（1.10）與第一次的選擇

def test_the_seed_has_five_home_orbs_three_gestures_and_asks_once():
    cfg = configmod.load(SEED)
    assert cfg.launcher == ("kit.media", "kit.browser", "kit.windows", "kit.capture", "my")
    assert cfg.bindings == {"motion.swipe_up": "ui.show", "fingers.1100.swipe_up": "ui.show", "two.both_open": "ui.lock"}
    assert not [g for g in cfg.bindings if "left" in g or "right" in g]  # 不再預設綁左右滑（伸懶腰就切桌面）
    assert cfg.kits.choose and cfg.kits.declared and cfg.kits.notes == ()
    assert cfg.kits.enabled == ("media", "browser", "windows", "capture", "sound", "edit")
    default = [k.id for k in kitmod.catalog().kits.values() if k.default]
    assert sorted(cfg.kits.enabled) == sorted(default)  # 種子開的＝每一組的 [kit] default
    assert [k for k in cfg.kits.enabled if kitmod.catalog().kits[k].home] == HOME_KITS  # 首頁 4 組＋我的
    media = cfg.actions["kit.media"]
    assert media.items[0] == "media.play_pause" and media.items[-1] == "kit.sound"  # 媒體（含音量）
    assert not {"media.faster", "media.slower", "media.speed_reset"} & set(media.items)  # 預設收起
    my = cfg.actions["my"]
    assert my.label == "我的" and [cfg.actions[i].type for i in my.items] == ["open", "open", "url", "url"]
    assert all(cfg.actions[i].browser == "default" and not cfg.actions[i].profile for i in my.items
               if cfg.actions[i].type == "url")  # 不指定瀏覽器、不指定帳號
    assert cfg.box_menu() == "kit.media" and cfg.actions["ui.lock"].label == "暫停手勢"
    assert not [a for a in cfg.actions.values() if not a.builtin and a.type == "command"]  # 沒有指令（cwd 不存在＝第一次按就錯）


def test_a_fresh_install_runs_every_home_item_or_says_why_not(tmp_path):
    """A9：全新的設定資料夾，首頁每一項在 dry-run 平台執行都成功或「沒送出＋原因」，0 個錯誤。"""
    from gesture_toy.runtime import Runtime

    cfg = configmod.load(paths.ensure_user_config().path)
    assert cfg.launcher[:4] == tuple("kit." + k for k in HOME_KITS)
    rt = Runtime(cfg, DryRunPlatform(), token=TOKEN, port=PORT, home=tmp_path)
    try:
        todo, seen = list(cfg.launcher), []
        while todo:
            aid = todo.pop(0)
            if aid in seen:
                continue
            seen.append(aid)
            if cfg.actions[aid].type == "menu":
                todo += list(cfg.actions[aid].items)
        assert len(seen) > 25
        errors = []
        for aid in seen:
            r = rt.run_action(aid, "ui")
            if not (r.ok or (r.skipped and r.message)):
                errors.append((aid, r.message))
        assert errors == []
    finally:
        rt.shutdown()


def test_first_run_choice_writes_enabled_and_the_home_row(tmp_path):
    store = store_with(tmp_path, SEED.read_text(encoding="utf-8"))
    cfg = apply(store, {"op": "kits_choose", "enabled": ["media", "windows", "sound"]})
    assert cfg.kits.enabled == ("media", "windows", "sound") and not cfg.kits.choose
    assert cfg.launcher == ("kit.media", "kit.windows", "my")  # 選的組照順序在前、自己的球留著
    assert "kit.sound" in cfg.actions["kit.media"].items
    cfg = apply(store, {"op": "kits_choose", "enabled": ["capture"]})
    assert cfg.launcher == ("kit.capture", "my") and "kit.sound" not in cfg.actions["kit.media"].items
    store2 = store_with(tmp_path / "b", SEED.read_text(encoding="utf-8"))
    cfg = apply(store2, {"op": "kits_choose"})  # 跳過：照種子的預設，只是不再問
    assert not cfg.kits.choose and cfg.launcher == configmod.load(SEED).launcher
    with pytest.raises(SettingsError):
        apply(store2, {"op": "kits_choose", "enabled": ["nope"]})


# ================================================================ 合併：hide／show／extra／order／外觀

def test_hide_show_extra_order_and_item_overrides(use_kits):
    use_kits(demo=DEMO_V1)
    base = parse('[kits]\nenabled = ["demo"]\n[launcher]\nitems = ["kit.demo"]\n')
    assert base.actions["kit.demo"].items == ("kit.demo.a", "kit.demo.b", "kit.demo.old", "media.play_pause")  # close 收起
    cfg = parse('[kits]\nenabled = ["demo"]\n[launcher]\nitems = ["kit.demo"]\n'
                '[kits.demo]\nhide = ["kit.demo.b"]\nshow = ["kit.demo.close"]\nextra = ["mine", "ui.practice"]\n'
                'order = ["mine", "kit.demo.a"]\n'
                '[kits.item."kit.demo.a"]\nlabel = "我的甲"\nafter_run = "stay"\n'
                '[kits.item."media.play_pause"]\nlabel = "播放鍵"\n'
                '[[actions]]\nid = "mine"\ntype = "url"\nlabel = "我的"\nurl = "https://example.com"\n')
    assert cfg.actions["kit.demo"].items == ("mine", "kit.demo.a", "kit.demo.old", "media.play_pause", "kit.demo.close",
                                             "ui.practice")
    a = cfg.actions["kit.demo.a"]
    assert a.label == "我的甲" and a.after_run == "stay" and a.keys == ("ctrl", "f1")  # 外觀變了、送的鍵沒變
    assert cfg.actions["media.play_pause"].label == "播放鍵" and BUILTIN_ACTIONS["media.play_pause"].label != "播放鍵"
    assert "kit.demo.b" in cfg.actions  # 收起來的還在（手勢照樣可以綁）
    assert cfg.kits.view.hidden["demo"] == ("kit.demo.b",)
    with pytest.raises(ConfigError) as exc:  # 外觀以外的不能改
        parse('[kits.item."kit.demo.a"]\nkeys = ["ctrl", "q"]\n')
    assert "keys" in str(exc.value)
    with pytest.raises(ConfigError) as exc:
        parse('[kits.item."kit.demo.a"]\nlabel = ""\nicon = "' + "x" * 30 + '"\n')
    assert "label" in str(exc.value) and "icon" in str(exc.value)


def test_the_settings_ops_change_only_the_kits_section(tmp_path, use_kits):
    use_kits(demo=DEMO_V1)
    store = store_with(tmp_path, '# 我的註解\n[launcher]\nitems = ["mine"]\n\n'
                                 '[[actions]]\nid = "mine"\ntype = "url"\nlabel = "我的"\nurl = "https://example.com"\n')
    cfg = apply(store, {"op": "kits_enable", "kit": "demo"})
    assert cfg.kits.enabled == ("demo",) and cfg.launcher == ("mine", "kit.demo")
    cfg = apply(store, {"op": "kits_hide", "kit": "demo", "item": "kit.demo.b", "hidden": True},
                {"op": "kits_hide", "kit": "demo", "item": "kit.demo.close", "hidden": False},
                {"op": "kits_extra", "kit": "demo", "add": "mine"},
                {"op": "kits_order", "kit": "demo", "items": ["kit.demo.old"]},
                {"op": "kits_item", "id": "kit.demo.a", "values": {"label": "甲甲", "confirm": True}})
    assert cfg.actions["kit.demo"].items == ("kit.demo.old", "kit.demo.a", "media.play_pause", "kit.demo.close", "mine")
    assert cfg.actions["kit.demo.a"].label == "甲甲" and cfg.kits.confirm("kit.demo.a")
    data = tomllib.loads(store.path.read_text(encoding="utf-8"))
    assert data["kits"]["demo"] == {"hide": ["kit.demo.b"], "show": ["kit.demo.close"], "extra": ["mine"],
                                    "order": ["kit.demo.old"]}
    assert data["kits"]["item"] == {"kit.demo.a": {"label": "甲甲", "confirm": True}}
    assert store.path.read_text(encoding="utf-8").startswith("# 我的註解")
    # 回到內建的樣子：拿掉這一組的全部修改，開著的照舊
    cfg = apply(store, {"op": "kits_reset", "kit": "demo"})
    assert cfg.kits.kits == {} and cfg.kits.items == {} and cfg.kits.enabled == ("demo",)
    assert cfg.actions["kit.demo"].items == configmod.parse('[kits]\nenabled = ["demo"]').actions["kit.demo"].items
    # 不要這一組：球從首頁拿掉；綁在它上面的手勢留著（球沒開＝這一次不算，項目照樣能用）
    apply(store, {"op": "set_bindings", "bindings": {"pose.ok": "kit.demo.a", "pose.fist": "kit.demo"}})
    cfg = apply(store, {"op": "kits_disable", "kit": "demo"})
    assert cfg.launcher == ("mine",) and cfg.kits.enabled == ()
    assert cfg.bindings == {"pose.ok": "kit.demo.a"}  # 球的綁定這一次不算（設定檔裡還在）
    assert [n["state"] for n in cfg.kits.notes] == ["off"]
    assert 'pose.fist" = "kit.demo"' in store.path.read_text(encoding="utf-8")
    with pytest.raises(SettingsError):
        apply(store, {"op": "kits_options", "kit": "demo", "values": {"any_app": True}})  # 這一組沒有這個選項
    with pytest.raises(SettingsError):
        apply(store, {"op": "kits_item", "id": "mine", "values": {"label": "x"}})  # 只能改工具組裡的
    with pytest.raises(SettingsError):
        apply(store, {"op": "kits_item", "id": "kit.demo.a", "values": {"keys": ["ctrl", "q"]}})


# ================================================================ 升級：少一項、多一項、改名（A13）

UPGRADE_CONFIG = """
[kits]
enabled = ["demo", "gone"]
[kits.demo]
hide = ["kit.demo.b"]
extra = ["mine", "deleted-later"]
order = ["kit.demo.old", "kit.demo.a"]
[kits.gone]
hide = ["kit.gone.x"]
[kits.item."kit.demo.old"]
label = "我改過的名字"
[kits.item."kit.demo.b"]
label = "沒有了"

[launcher]
items = ["kit.demo", "kit.gone", "mine"]

[gestures.bindings]
"pose.ok" = "kit.demo.old"
"pose.fist" = "kit.demo.b"
"pose.rock" = "kit.gone.x"
"pose.call_me" = "mine"

[gesture_box]
menu = "kit.gone"

[hotkeys]
"kit.demo.b" = ["ctrl", "alt", "b"]

[[actions]]
id = "mine"
type = "menu"
label = "我的"
items = ["kit.demo.old", "kit.demo.b", "kit.gone.x"]
"""


def test_an_upgrade_that_drops_renames_and_adds_items_still_loads(use_kits):
    use_kits(demo=DEMO_V1)
    before = parse(UPGRADE_CONFIG.replace(', "deleted-later"', ""))
    assert before.actions["kit.demo"].items == ("kit.demo.old", "kit.demo.a", "media.play_pause", "mine")
    use_kits(demo=DEMO_V2)
    cfg = parse(UPGRADE_CONFIG)  # 不是錯誤
    # 改名：綁定、選單、順序、外觀都跟過去
    assert cfg.bindings["pose.ok"] == "kit.demo.new" and cfg.actions["kit.demo.new"].label == "我改過的名字"
    assert cfg.actions["mine"].items == ("kit.demo.new",)
    # 少一項（b）、少一組（gone）：拿掉，不是錯誤
    assert "pose.fist" not in cfg.bindings and "pose.rock" not in cfg.bindings and cfg.bindings["pose.call_me"] == "mine"
    assert cfg.launcher == ("kit.demo", "mine") and cfg.kits.active == ("demo",) and cfg.kits.enabled == ("demo", "gone")
    assert cfg.hotkeys.keys == {} and cfg.box_menu() != "kit.gone"
    # 多一項（c）：你排過順序 → 接在最後
    assert cfg.actions["kit.demo"].items == ("kit.demo.new", "kit.demo.a", "kit.demo.c", "media.play_pause", "mine")
    assert kitmod.catalog().kits["demo"].is_new("kit.demo.c", "0.4.9") and \
        not kitmod.catalog().kits["demo"].is_new("kit.demo.a", "0.4.0")
    states = {(n["id"], n["where"]): n["state"] for n in cfg.kits.notes}
    assert states[("kit.demo.old", "bindings")] == "renamed"
    assert states[("kit.demo.b", "bindings")] == "gone" and states[("kit.demo.b", "kits.item")] == "gone"
    assert states[("kit.gone", "launcher")] == "gone" and states[("kit.gone", "kits.enabled")] == "gone"
    assert states[("deleted-later", "kits.demo.extra")] == "gone" and states[("kit.demo.b", "hotkeys")] == "gone"
    # 只有 kit.* 寬鬆：你自己的 id 指到沒有的，照樣整份拒絕
    with pytest.raises(ConfigError):
        parse(UPGRADE_CONFIG.replace('"pose.call_me" = "mine"', '"pose.call_me" = "nope"'))


def test_tidy_cleans_what_the_upgrade_left_behind(tmp_path, use_kits):
    use_kits(demo=DEMO_V2)
    store = store_with(tmp_path, UPGRADE_CONFIG)
    cfg = apply(store, {"op": "kits_tidy", "id": "kit.demo.old"})
    text = store.path.read_text(encoding="utf-8")
    assert "kit.demo.old" not in text and '"pose.ok" = "kit.demo.new"' in text and "kit.demo.b" in text
    cfg = apply(store, {"op": "kits_tidy"})
    data = tomllib.loads(store.path.read_text(encoding="utf-8"))
    assert data["kits"]["enabled"] == ["demo"] and "gone" not in data["kits"]
    assert data["launcher"]["items"] == ["kit.demo", "mine"] and "pose.fist" not in data["gestures"]["bindings"]
    assert data["actions"][0]["items"] == ["kit.demo.new"] and "kit.demo.b" not in data["kits"].get("item", {})
    assert [n for n in cfg.kits.notes if n["state"] != "off" and n["where"] != "kits.demo.extra"] == []


def test_a_kit_item_renamed_to_a_builtin_action_follows(use_kits):
    """P7 會把 kit.sound.* 換成內建的 sound.*：改名表可以指到這一組的球裡放的內建動作。"""
    v2 = demo_kit(items='"kit.demo.a", "media.next"', kit='renamed = { "kit.demo.next" = "media.next" }',
                  actions=hotkey("kit.demo.a", "甲", '"ctrl", "f1"'))
    use_kits(demo=v2)
    cfg = parse('[kits]\nenabled = ["demo"]\n[gestures.bindings]\n"pose.ok" = "kit.demo.next"\n')
    assert cfg.bindings["pose.ok"] == "media.next"


# ================================================================ 變成我自己的

def test_making_a_kit_your_own_copies_it_and_moves_every_reference(tmp_path):
    store = store_with(tmp_path, SEED.read_text(encoding="utf-8"))
    apply(store, {"op": "kits_hide", "kit": "windows", "item": "kit.windows.task_view", "hidden": True},
          {"op": "kits_item", "id": "kit.windows.show_desktop", "values": {"label": "回桌面"}},
          {"op": "set_bindings", "bindings": {"motion.swipe_left": "kit.windows.desktop_prev"}})
    before = configmod.load(store.path)
    n_kit = len(kitmod.catalog().kits["windows"].actions)
    n_actions = len([a for a in before.actions.values() if not a.builtin])
    cfg = apply(store, {"op": "kits_own", "kit": "windows"})
    assert "windows" not in cfg.kits.enabled and "windows" not in cfg.kits.kits
    assert len([a for a in cfg.actions.values() if not a.builtin]) == n_actions + n_kit
    assert cfg.launcher == ("kit.media", "kit.browser", "my-windows", "kit.capture", "my")  # 同一個位置
    assert cfg.bindings["motion.swipe_left"] == "my-windows.desktop_prev"
    mine = cfg.actions["my-windows"]
    assert mine.type == "menu" and mine.items == tuple("my-windows." + x.split(".")[-1]
                                                      for x in before.actions["kit.windows"].items)
    assert cfg.actions["my-windows.show_desktop"].label == "回桌面"  # 你改過的名字跟著
    assert "my-windows.task_view" in cfg.actions  # 收起來的也複製（手勢可能綁著它）
    for aid in before.actions["kit.windows"].items:  # 行為相同：送一樣的鍵
        assert cfg.actions["my-" + aid[4:]].keys == before.actions[aid].keys
    text = store.path.read_text(encoding="utf-8")
    lines = [x for x in text.splitlines() if not x.lstrip().startswith("#")]
    assert 'id = "my-windows.desktop_prev"' in lines and not [x for x in lines if "kit.windows" in x]
    cfg = apply(store, {"op": "kits_enable", "kit": "windows"}, {"op": "kits_own", "kit": "windows"})  # 再做一次：不撞名
    assert "my-windows-2" in cfg.actions and "my-windows" in cfg.actions and cfg.launcher.count("my-windows-2") == 1
    cfg = apply(store, {"op": "kits_own", "kit": "edit"})  # 不放首頁的組（編輯）：變成你的也不會多一顆球
    assert "my-edit" in cfg.actions and "my-edit" not in cfg.launcher and "edit" not in cfg.kits.enabled


# ================================================================ 沒送出：最前面不是瀏覽器、有後果的要確認、2 秒

@pytest.fixture
def rt_with(tmp_path, use_kits):
    from gesture_toy.runtime import Runtime

    made = []

    def make(text: str, platform: DryRunPlatform | None = None, **kits: str):
        if kits:
            use_kits(**kits)
        r = Runtime(parse(text), platform or DryRunPlatform(), token=TOKEN, port=PORT, home=tmp_path)
        made.append(r)
        return r

    yield make
    for r in made:
        r.shutdown()


def test_keys_for_a_browser_are_not_sent_to_notepad(rt_with):
    plat = DryRunPlatform()
    rt = rt_with('[kits]\nenabled = ["demo"]\n', plat, demo=BROWSERISH)
    plat.foreground = Foreground("notepad.exe", "機密的文件標題 - 記事本", "C:/Users/me/secret/notepad.exe")
    r = rt.run_action("kit.demo.a", "ui")
    assert not r.ok and r.skipped and "瀏覽器" in r.message and "notepad" in r.message
    assert "機密" not in r.message and "secret" not in r.message  # 標題、路徑不進訊息（會進 log）
    assert not [c for c in plat.calls if c[0] == "hotkey"]
    assert rt.run_action("kit.demo.b", "ui").ok  # skip 的那一項不檢查（滑鼠側鍵：送到游標底下的視窗）
    assert rt.run_action("kit.demo", "ui").ok    # 打開那一顆球不是送鍵
    plat.foreground = None
    r = rt.run_action("kit.demo.a", "gesture")
    assert r.skipped and "不確定" in r.message
    plat.foreground = Foreground("C:\\Program Files\\Google\\Chrome.EXE", "")
    assert rt.run_action("kit.demo.a", "gesture").ok and ("hotkey", ("ctrl", "t")) in plat.calls


def test_the_any_app_option_turns_the_check_off(rt_with):
    if "browser" not in kitmod.catalog().kits:
        pytest.skip("沒有瀏覽器那一組")
    plat = DryRunPlatform()
    rt = rt_with('[kits]\nenabled = ["browser"]\n', plat)
    rule = kitmod.catalog().kits["browser"].foreground
    item = next(i for i in rt.config.actions["kit.browser"].items if i not in rule.skip)  # 側鍵不檢查（P6）
    assert rt.run_action(item, "ui").skipped
    rt.config = parse('[kits]\nenabled = ["browser"]\n[kits.browser]\nany_app = true\n')
    assert rt.run_action(item, "ui").ok


def test_dangerous_items_ask_again_from_the_launcher_and_wait_two_seconds(rt_with):
    plat = DryRunPlatform()
    rt = rt_with('[kits]\nenabled = ["demo"]\n[kits.demo]\nshow = ["kit.demo.close"]\n', plat, demo=DEMO_V1)
    ext = rt.ext["kits"]
    now = [100.0]
    ext.clock = lambda: now[0]
    assert "kit.demo.close" in rt.config.actions["kit.demo"].items  # 自己勾出來的
    r = rt.run_action("kit.demo.close", "ui")
    assert r.skipped and "再按一次確認" in r.message and not [c for c in plat.calls if c[0] == "hotkey"]
    now[0] += 1.0
    assert rt.run_action("kit.demo.close", "ui").ok  # 3 秒內再按一次
    now[0] += 1.0
    r = rt.run_action("kit.demo.close", "gesture")
    assert r.skipped and "2 秒" in r.message      # 兩次之間至少 2 秒（不會一路關下去）
    now[0] += 2.5
    assert rt.run_action("kit.demo.close", "gesture").ok  # 手勢本身就是確認：不問第二次
    now[0] += 3.0
    assert rt.run_action("kit.demo.close", "ui").skipped
    now[0] += 3.5                                         # 3 秒沒按：要重新確認
    assert rt.run_action("kit.demo.close", "ui").skipped
    rt.config = parse('[kits]\nenabled = ["demo"]\n[kits.item."kit.demo.close"]\nconfirm = false\n')
    now[0] += 5
    assert rt.run_action("kit.demo.close", "ui").ok  # 這一項不要確認
    rt.config = parse('[kits]\nenabled = ["demo"]\n[kits.item."kit.demo.a"]\nconfirm = true\n')
    assert rt.run_action("kit.demo.a", "ui").skipped and rt.run_action("kit.demo.a", "ui").ok


def test_a_not_sent_exception_anywhere_on_the_way_is_a_skipped_result(example_config):
    from types import SimpleNamespace

    plat = DryRunPlatform()

    def refuse(keys):
        raise NotSent("這個播放器不讓外面調時間")

    plat.send_hotkey = refuse
    ui = SimpleNamespace(ui_hide=lambda s: None, ui_show=lambda **k: None, panel="none", ui_visible=False)
    d = Dispatcher(plat, ui, lambda: example_config, hide_delay=0)
    r = d.run("desktop-next", "ui")
    assert isinstance(r, ActionResult) and not r.ok and r.skipped and r.message == "這個播放器不讓外面調時間"


# ================================================================ 執行之後（3.2）

AFTER = """
[launcher]
items = ["u", "o", "cap", "det", "hk", "media-key", "first", "stay-url", "m"]

[[actions]]
id = "u"
type = "url"
label = "u"
url = "https://example.com"

[[actions]]
id = "o"
type = "open"
label = "o"
path = "~"

[[actions]]
id = "cap"
type = "command"
label = "cap"
argv = ["git", "status"]

[[actions]]
id = "det"
type = "command"
label = "det"
argv = ["notepad.exe"]
mode = "detach"

[[actions]]
id = "hk"
type = "hotkey"
label = "hk"
keys = ["ctrl", "c"]

[[actions]]
id = "media-key"
type = "hotkey"
label = "mk"
keys = ["volumeup"]

[[actions]]
id = "first"
type = "hotkey"
label = "first"
keys = ["win", "tab"]
hide_first = true
after_run = "auto"

[[actions]]
id = "stay-url"
type = "url"
label = "s"
url = "https://example.com"
after_run = "stay"

[[actions]]
id = "m"
type = "menu"
label = "m"
items = ["u"]
after_run = "collapse"
"""


def test_after_run_defaults_by_type_and_what_wins():
    cfg = parse(AFTER)
    got = {aid: kitmod.after_run(cfg.actions[aid], cfg) for aid in cfg.launcher}
    assert got == {"u": "collapse", "o": "collapse", "cap": "stay", "det": "collapse", "hk": "collapse",
                   "media-key": "stay", "first": "collapse", "stay-url": "stay", "m": "stay"}
    assert kitmod.after_run(cfg.actions["media.next"], cfg) == "stay" and kitmod.after_run(cfg.actions["ui.show"], cfg) == "stay"
    every = parse(AFTER.replace('[launcher]\n', '[launcher]\nafter_run = "stay"\n'))
    got = {aid: kitmod.after_run(every.actions[aid], every) for aid in every.launcher}
    assert got["u"] == "stay" and got["first"] == "collapse"  # 全域的 stay 不蓋過動作自己的（hide_first＝先收）
    kit = parse('[kits]\nenabled = ["media"]\n[kits.item."media.next"]\nafter_run = "collapse"\n')
    assert kitmod.after_run(kit.actions["media.next"], kit) == "collapse"  # [kits.item.*] 改得到


def test_the_launcher_collapses_after_a_success_only_when_it_is_showing(rt_with):
    plat = DryRunPlatform()
    rt = rt_with(AFTER, plat)
    hides = []
    real = rt.hub.publish
    rt.hub.publish = lambda ev: (hides.append(ev) if ev.get("type") == "ui" else None, real(ev))[1]
    rt._showing = lambda: True
    assert rt.run_action("u", "ui").ok
    assert [e["source"] for e in hides if e["op"] == "hide"] == ["after_run"]
    rt.ui_visible = True
    for aid in ("cap", "media-key", "stay-url", "m"):  # 留著的
        rt.run_action(aid, "ui")
    assert len([e for e in hides if e["op"] == "hide"]) == 1
    rt.set_panel("settings")  # 設定畫面的「存檔並試跑」也是 ui：不收
    rt.run_action("o", "ui")
    rt.set_panel("none")
    rt.run_action("o", "simulate")  # 設定的「試試」：不收
    assert len([e for e in hides if e["op"] == "hide"]) == 1
    rt.run_action("o", "gesture")   # 手勢、全域快捷鍵直接觸發的：不管啟動器
    rt.run_action("o", "hotkey")
    assert len([e for e in hides if e["op"] == "hide"]) == 1
    rt._showing = lambda: False    # 本來就看不到：不動
    rt.run_action("o", "ui")
    assert len([e for e in hides if e["op"] == "hide"]) == 1
    rt._showing = lambda: True
    # 送給別的視窗的快捷鍵：先收再送（hide 在 hotkey 之前），做完不再收一次
    plat.calls.clear()
    hides.clear()
    rt.dispatcher.hide_delay = 0
    real_hide = rt.ui_hide

    def hide(source="ui"):
        real_hide(source)
        rt._showing = lambda: False

    rt.ui_hide = hide
    assert rt.run_action("hk", "ui").ok
    names = [c[0] for c in plat.calls]
    assert names.index("minimize") < names.index("hotkey")
    assert [e["source"] for e in hides if e["op"] == "hide"] == ["ui"]


def test_a_failed_or_skipped_action_never_collapses(rt_with):
    plat = DryRunPlatform()
    rt = rt_with('[kits]\nenabled = ["demo"]\n', plat, demo=BROWSERISH)
    rt._showing = lambda: True
    calls = []
    rt.ui_hide = lambda source="ui": calls.append(source)
    assert rt.run_action("kit.demo.a", "ui").skipped
    assert calls == []


# ================================================================ 0.3.0 的設定檔（A12）：不改一個字，讀得進來、行為相同

# 一份「加料過」的 0.3.0 設定：舊名字、巢狀的左右手綁定、逐個手勢的參數、退休的欄位、指定瀏覽器與帳號、子選單、
# 內建的 media.*、hide_first、沒放在任何球裡的動作。全部是虛構的（C:/work/sandbox-app、example.com）。
SEASONED_V030 = """
# 我的設定（0.3.0）
[app]
port = 8765
dock = "tray"
summon_hotkey = ["ctrl", "alt", "space"]

[camera]
enabled = true
width = 640
height = 480

[gestures]
sensitivity = "normal"
arm_hold = 0.6

[gestures.bindings]
swipe_up = "ui.show"
swipe_left = "desktop-prev"
swipe_right = "desktop-next"
both_palms = "ui.lock"
"pose.thumbs_up" = "media.play_pause"
right.fingers.1000.swipe_right = "media.next"
"left.motion.swipe_down" = "media"
"pose.rock" = "loose"

[gestures.params]
"pose.thumbs_up" = { hold = 0.8 }

[navigation]
enabled = true
hand = "right"
cancel_hold = 0.5

[air_mouse]
enabled = false
lost_stop = 3.0

[media]
fallback_keys = ["faster", "slower"]

[gesture_box]
menu = "media"

[launcher]
items = ["desktop", "media", "work", "snip"]

[[actions]]
id = "desktop"
type = "menu"
label = "桌面"
icon = "desktop"
items = ["desktop-prev", "desktop-next", "task-view"]

[[actions]]
id = "desktop-prev"
type = "hotkey"
label = "上一個桌面"
keys = ["ctrl", "win", "left"]

[[actions]]
id = "desktop-next"
type = "hotkey"
label = "下一個桌面"
keys = ["ctrl", "win", "right"]

[[actions]]
id = "task-view"
type = "hotkey"
label = "工作檢視"
keys = ["win", "tab"]
hide_first = true

[[actions]]
id = "media"
type = "menu"
label = "媒體"
items = ["media.play_pause", "media.next", "vol-up"]

[[actions]]
id = "vol-up"
type = "hotkey"
label = "大聲一點"
keys = ["volumeup"]

[[actions]]
id = "work"
type = "menu"
label = "工作"
items = ["repo", "docs-site", "notes", "deeper"]

[[actions]]
id = "repo"
type = "command"
label = "git status"
argv = ["git", "status", "--short"]
cwd = "C:/work/sandbox-app"
timeout = 10

[[actions]]
id = "docs-site"
type = "url"
label = "文件"
url = "https://example.com/docs"
browser = "edge"
profile = "Default"

[[actions]]
id = "notes"
type = "open"
label = "筆記"
path = "C:/work/notes"

[[actions]]
id = "deeper"
type = "menu"
label = "更多"
items = ["snip"]

[[actions]]
id = "snip"
type = "hotkey"
label = "截圖"
keys = ["win", "shift", "s"]
hide_first = true

[[actions]]
id = "loose"
type = "url"
label = "沒放進球的"
url = "https://example.com/loose"
"""


@pytest.mark.parametrize("name", ["v030-seed", "seasoned"])
def test_a_v030_config_loads_unchanged_and_keeps_everything(name, tmp_path):
    text = V030.read_text(encoding="utf-8") if name == "v030-seed" else SEASONED_V030
    path = tmp_path / "actions.toml"
    path.write_text(text, encoding="utf-8")
    raw = path.read_bytes()
    cfg = configmod.load(path)
    user = {aid: a for aid, a in cfg.actions.items() if not a.builtin}
    data = tomllib.loads(text)
    assert list(user) == [a["id"] for a in data["actions"]]  # 每一個動作都在、照原本的順序
    for a in data["actions"]:  # 每一個欄位都跟寫的一樣
        got = user[a["id"]]
        for k, v in a.items():
            if k in ("id",):
                continue
            want = tuple(v) if isinstance(v, list) else v
            assert getattr(got, k) == want or (k == "keys" and got.keys == want), (a["id"], k)
    assert cfg.launcher == tuple(data["launcher"]["items"])
    assert len(cfg.bindings) == len(configmod.flatten_bindings(data["gestures"]["bindings"]))
    assert all(v in cfg.actions and not v.startswith("kit.") for v in cfg.bindings.values())
    assert not cfg.kits.declared and cfg.kits.enabled == () and cfg.kits.notes == ()
    assert not [x for x in cfg.launcher if x.startswith("kit.")]
    if name == "seasoned":
        assert cfg.bindings["motion.swipe_left"] == "desktop-prev" and cfg.bindings["two.both_open"] == "ui.lock"
        assert cfg.bindings["right.fingers.1000.swipe_right"] == "media.next" and cfg.box_menu() == "media"
        assert cfg.gesture_params == {"pose.thumbs_up": {"hold": 0.8}} and cfg.app.dock == "tray"
    # 讀檔、起來、設定畫面讀一次：檔案一個位元組都沒變
    from gesture_toy.runtime import Runtime

    rt = Runtime(cfg, DryRunPlatform(), token=TOKEN, port=PORT, home=tmp_path / "home")
    try:
        assert rt.store.snapshot(cfg)["writable"]
        assert rt.run_action("desktop-next", "gesture").ok
        assert ("hotkey", ("ctrl", "win", "right")) in rt.platform.calls
        assert rt.ext["kits"].public() == {"declared": False, "choose": False, "enabled": [], "active": [], "notes": 0}
    finally:
        rt.shutdown()
    assert path.read_bytes() == raw


def test_a_v030_user_can_add_kits_later_and_nothing_of_theirs_moves(tmp_path):
    """設定首頁的「0.4.0 有做好的工具組：[看看]」：一組一組加；只多 [kits] 與首頁最後一顆，你寫的每一行都還在。"""
    store = store_with(tmp_path, SEASONED_V030)
    before = configmod.load(store.path)
    cfg = apply(store, {"op": "kits_enable", "kit": "media"}, {"op": "kits_enable", "kit": "edit"})
    assert cfg.kits.declared and cfg.kits.enabled == ("media", "edit")
    assert cfg.launcher == before.launcher + ("kit.media",)  # 編輯不放首頁（[kit] home = false）
    assert cfg.bindings == before.bindings and cfg.actions["media"] == before.actions["media"]
    new_text = store.path.read_text(encoding="utf-8")
    for line in SEASONED_V030.splitlines():
        if line.strip() and not line.startswith("items = [\"desktop\""):
            assert line in new_text, line
    # 「不用了」：寫下 enabled = []（之後不再問），首頁不變
    store2 = store_with(tmp_path / "x", SEASONED_V030)
    cfg = apply(store2, {"op": "kits_choose", "enabled": []})
    assert cfg.kits.declared and cfg.kits.enabled == () and cfg.launcher == before.launcher


# ================================================================ 網頁：/api/kits/list、狀態

def test_the_kits_endpoint_reads_and_needs_the_token(client):
    assert client.get("/api/kits/list").status_code == 403
    r = client.get("/api/kits/list", headers=auth())
    assert r.status_code == 200
    body = r.json()
    assert [k["id"] for k in body["kits"]] == list(kitmod.catalog().kits)
    assert body["declared"] is False and body["notes"] == [] and body["problems"] == []
    media = next(k for k in body["kits"] if k["id"] == "media")
    assert media["ball"] == "kit.media" and not media["enabled"] and media["home"] and media["suggested"]
    hidden = [i["id"] for i in media["items"] if i["hidden"]]
    assert hidden == ["media.faster", "media.slower", "media.speed_reset"]
    assert client.post("/api/kits/list", headers=auth(), json={}).status_code in (404, 405)
    state = client.get("/api/state", headers=auth()).json()
    assert state["kits"] == {"declared": False, "choose": False, "enabled": [], "active": [], "notes": 0}


def test_describe_marks_new_dangerous_and_changed_items(use_kits):
    use_kits(demo=DEMO_V2)
    cfg = parse('[kits]\nenabled = ["demo"]\n[kits.item."kit.demo.a"]\nlabel = "改過"\n')
    d = kitmod.describe(cfg)
    demo = d["kits"][0]
    items = {i["id"]: i for i in demo["items"]}
    assert items["kit.demo.a"]["changed"] == ["label"] and demo["customized"]
    assert items["kit.demo.close"]["hidden"] and items["kit.demo.close"]["danger"] and items["kit.demo.close"]["confirm"]
    assert items["media.play_pause"]["type"] == "media" and items["kit.demo.a"]["after_run"] == "collapse"
    assert demo["suggested"] == [{"gesture": "pose.ok", "name": registry.get("pose.ok").label, "action": "kit.demo.a",
                                  "label": "改過", "bound": "", "bound_label": "", "can_bind": True}]


def test_the_web_part_only_uses_its_own_routes_and_ops():
    js = (ROOT / "gesture_toy" / "web" / "kits.js").read_text(encoding="utf-8")
    routes = set(re.findall(r"['\"](/api/[a-z/]+)", js))
    assert routes <= {"/api/kits/list", "/api/settings", "/api/settings/apply"}, routes
    ops = set(re.findall(r"op: '(kits_[a-z]+|set_bindings)'", js))
    assert ops and ops <= {f"kits_{n}" for n in ("enable", "disable", "choose", "hide", "extra", "order", "options", "item",
                                                 "reset", "tidy", "own")} | {"set_bindings"}
    from gesture_toy import hooks

    assert ops - {"set_bindings"} <= set(hooks.SETTINGS_OPS)


def test_selftest_fails_when_the_bundled_kits_are_missing(monkeypatch, tmp_path):
    """exe 建完一定跑 --selftest：種子開的組少了（spec 沒帶 config/kits）就是失敗，不是安靜地少幾顆球。"""
    from gesture_toy import doctor, selftest

    lines: list[str] = []
    r = doctor.Report(say=lines.append)
    selftest.check_kits(r)
    assert not r.failed and any("Kits: " in x and "media" in x for x in lines)
    monkeypatch.setattr(paths, "kits_dir", lambda: tmp_path / "nothing")
    r = doctor.Report(say=lines.append)
    selftest.check_kits(r)
    assert r.failed and any("'media'" in x for x in lines)
