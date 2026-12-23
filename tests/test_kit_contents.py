"""P6：四組用鍵的內建工具（瀏覽器、視窗與桌面、截圖、常用編輯）＋選配的簡報——每一項是真的、測過的動作。

- 每一項送什麼鍵（dry-run 記下來的按鍵序列）跟這裡的表一模一樣：改了鍵就要改表（＝故意的）；
- 瀏覽器、簡報只送給最前面是那幾個程式的時候（`[kit.foreground]`），不然「沒送出」＋原因；側鍵（上一頁／下一頁）不看前景；
- 有後果的（關分頁、關視窗、關桌面、剪下）預設收起、從啟動器按要再按一次確認、兩次之間 2 秒；
- 從啟動器按：先收起、等它真的不見、把焦點還給叫出之前的視窗，才送（`gesture_toy/kitsend.py`）；還不回去＝沒送出；
- 只有一個桌面時切桌面照送、結果多一句；建議的手勢（給精靈 P8 的資料）好比、預設不綁、貼上復原只給要先準備的；
- 每一項有中文名字、說明、icons.js 認得的圖示。

設計：docs/plans/v040-experience.md 1.5～1.10；每一項是什麼：docs/kits.md「四組用鍵的工具」。"""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from gesture_toy import config as configmod
from gesture_toy import kits as kitmod
from gesture_toy import kitsend
from gesture_toy.config import BUILTIN_ACTIONS, ConfigError
from gesture_toy.gestures import registry
from gesture_toy.platform import DryRunPlatform
from gesture_toy.platform import keys as keymod
from gesture_toy.platform.base import Foreground

from conftest import PORT, TOKEN

ROOT = Path(__file__).resolve().parent.parent
SEED = configmod.CONFIG_DIR / "actions.example.toml"
P6_KITS = ("browser", "windows", "capture", "edit", "slides")

# ================================================================ 規格：每一項送什麼（docs/kits.md 的表；改了鍵就改這裡）

KEYS = {
    # 瀏覽器（上一頁／下一頁是內建的 mouse.*：滑鼠側鍵，另外測）
    "kit.browser.refresh": ("f5",),
    "kit.browser.new_tab": ("ctrl", "t"),
    "kit.browser.next_tab": ("ctrl", "tab"),
    "kit.browser.prev_tab": ("ctrl", "shift", "tab"),
    "kit.browser.reopen_tab": ("ctrl", "shift", "t"),
    "kit.browser.zoom_in": ("ctrl", "equal"),
    "kit.browser.zoom_out": ("ctrl", "minus"),
    "kit.browser.zoom_reset": ("ctrl", "0"),
    "kit.browser.address": ("ctrl", "l"),
    "kit.browser.find": ("ctrl", "f"),
    "kit.browser.page_down": ("pagedown",),
    "kit.browser.page_up": ("pageup",),
    "kit.browser.close_tab": ("ctrl", "w"),
    "kit.browser.new_window": ("ctrl", "n"),
    "kit.browser.private": ("ctrl", "shift", "n"),
    "kit.browser.downloads": ("ctrl", "j"),
    "kit.browser.fullscreen": ("f11",),
    # 視窗與桌面
    "kit.windows.show_desktop": ("win", "d"),
    "kit.windows.task_view": ("win", "tab"),
    "kit.windows.switch_app": ("alt", "tab"),
    "kit.windows.snap_left": ("win", "left"),
    "kit.windows.snap_right": ("win", "right"),
    "kit.windows.maximize": ("win", "up"),
    "kit.windows.restore": ("win", "down"),
    "kit.windows.desktop_prev": ("ctrl", "win", "left"),
    "kit.windows.desktop_next": ("ctrl", "win", "right"),
    "kit.windows.other_screen": ("win", "shift", "right"),
    "kit.windows.new_desktop": ("ctrl", "win", "d"),
    "kit.windows.close_desktop": ("ctrl", "win", "f4"),
    "kit.windows.close": ("alt", "f4"),
    # 截圖與錄影
    "kit.capture.snip": ("win", "shift", "s"),
    "kit.capture.clipboard": ("printscreen",),
    "kit.capture.screen": ("win", "printscreen"),
    "kit.capture.window": ("alt", "printscreen"),
    "kit.capture.record": ("win", "alt", "r"),
    "kit.capture.record_last": ("win", "alt", "g"),
    "kit.capture.game_bar": ("win", "g"),
    # 常用編輯
    "kit.edit.copy": ("ctrl", "c"),
    "kit.edit.paste": ("ctrl", "v"),
    "kit.edit.undo": ("ctrl", "z"),
    "kit.edit.redo": ("ctrl", "y"),
    "kit.edit.select_all": ("ctrl", "a"),
    "kit.edit.cut": ("ctrl", "x"),
    "kit.edit.save": ("ctrl", "s"),
    # 簡報
    "kit.slides.start": ("f5",),
    "kit.slides.next": ("pagedown",),
    "kit.slides.prev": ("pageup",),
    "kit.slides.black": ("b",),
    "kit.slides.end": ("esc",),
    "kit.slides.from_here": ("shift", "f5"),
    "kit.slides.white": ("w",),
}
# 球裡的順序（出貨的樣子）、預設收起的、有後果的
BALLS = {
    "browser": ["mouse.back", "mouse.forward", "kit.browser.refresh", "kit.browser.new_tab", "kit.browser.next_tab",
                "kit.browser.prev_tab", "kit.browser.reopen_tab", "kit.browser.zoom_in", "kit.browser.zoom_out",
                "kit.browser.zoom_reset", "kit.browser.address", "kit.browser.find", "kit.browser.page_down",
                "kit.browser.page_up", "kit.browser.close_tab", "kit.browser.new_window", "kit.browser.private",
                "kit.browser.downloads", "kit.browser.fullscreen"],
    "windows": ["kit.windows.show_desktop", "kit.windows.task_view", "kit.windows.switch_app", "kit.windows.snap_left",
                "kit.windows.snap_right", "kit.windows.maximize", "kit.windows.restore", "kit.windows.desktop_prev",
                "kit.windows.desktop_next", "kit.windows.other_screen", "kit.windows.new_desktop",
                "kit.windows.close_desktop", "kit.windows.close"],
    "capture": ["kit.capture.snip", "kit.capture.clipboard", "kit.capture.screen", "kit.capture.window",
                "kit.capture.folder", "kit.capture.record", "kit.capture.record_last", "kit.capture.game_bar"],
    "edit": ["kit.edit.copy", "kit.edit.paste", "kit.edit.undo", "kit.edit.redo", "kit.edit.select_all",
             "kit.edit.cut", "kit.edit.save"],
    "slides": ["kit.slides.start", "kit.slides.next", "kit.slides.prev", "kit.slides.black", "kit.slides.end",
               "kit.slides.from_here", "kit.slides.white"],
}
HIDDEN = {
    "browser": {"kit.browser.close_tab", "kit.browser.new_window", "kit.browser.private", "kit.browser.downloads",
                "kit.browser.fullscreen"},
    "windows": {"kit.windows.new_desktop", "kit.windows.close_desktop", "kit.windows.close"},
    "capture": {"kit.capture.folder", "kit.capture.record", "kit.capture.record_last", "kit.capture.game_bar"},
    "edit": {"kit.edit.cut", "kit.edit.save"},
    "slides": {"kit.slides.from_here", "kit.slides.white"},
}
DANGER = {"kit.browser.close_tab", "kit.windows.close", "kit.windows.close_desktop", "kit.edit.cut"}
# 有後果的鍵（1.9）：預設開著的項目一個都不准有（含 P5 的那張表沒列的：關桌面、存檔、刪除…）
LOSSY = {("ctrl", "w"), ("ctrl", "f4"), ("alt", "f4"), ("ctrl", "win", "f4"), ("ctrl", "x"), ("ctrl", "s"), ("win", "l"),
         ("delete",), ("shift", "delete"), ("ctrl", "q"), ("ctrl", "shift", "w"), ("ctrl", "shift", "delete"),
         ("enter",), ("ctrl", "enter")}
SUGGESTED = {
    "browser": {"fingers.1000.swipe_left": "mouse.back", "fingers.1000.swipe_right": "mouse.forward",
                "motion.v_swipe_right": "kit.browser.next_tab", "motion.v_swipe_left": "kit.browser.prev_tab"},
    "windows": {"motion.swipe_left": "kit.windows.desktop_prev", "motion.swipe_right": "kit.windows.desktop_next",
                "two.spread": "kit.windows.maximize", "two.together": "kit.windows.restore"},
    "capture": {"pose.v_sign": "kit.capture.snip"},
    "edit": {"pose.l_shape": "kit.edit.copy", "motion.push": "kit.edit.paste", "motion.pull": "kit.edit.undo"},
    "slides": {"fingers.1000.swipe_right": "kit.slides.next", "fingers.1000.swipe_left": "kit.slides.prev"},
}
BROWSERS = ("chrome", "msedge", "firefox", "brave", "opera", "vivaldi")
# 每一組要送給哪個程式（dry-run 的前景）：瀏覽器、簡報要對的程式；其他的任何視窗都可以
FRONT = {"browser": "chrome.exe", "slides": "POWERPNT.EXE"}


def cat() -> kitmod.Catalog:
    return kitmod.catalog()


def make_rt(tmp_path, text: str, plat: DryRunPlatform | None = None):
    from gesture_toy.runtime import Runtime

    return Runtime(configmod.parse(text), plat or DryRunPlatform(), token=TOKEN, port=PORT, home=tmp_path)


ALL_ON = '[kits]\nenabled = ["media", "browser", "windows", "capture", "sound", "edit", "slides"]\n'


@pytest.fixture
def rt(tmp_path):
    made = []

    def build(text: str = ALL_ON, plat: DryRunPlatform | None = None):
        r = make_rt(tmp_path, text, plat)
        made.append(r)
        return r

    yield build
    for r in made:
        r.shutdown()


def hotkeys(plat: DryRunPlatform) -> list[tuple]:
    return [c[1] for c in plat.calls if c[0] == "hotkey"]


# ================================================================ 出貨的檔：內容跟規格一樣

def test_every_p6_kit_ships_the_items_in_the_spec():
    for kid in P6_KITS:
        k = cat().kits[kid]
        assert list(k.items()) == BALLS[kid], kid
        assert set(k.hidden) == HIDDEN[kid] | (DANGER & set(BALLS[kid])), kid
        assert k.danger == frozenset(DANGER & set(BALLS[kid])), kid
        assert k.suggested == SUGGESTED[kid], kid
        own = {aid for aid in k.actions if aid != k.ball}
        assert own == {i for i in BALLS[kid] if i.startswith("kit.")}, kid
        for aid in own:
            a = k.actions[aid]
            if a.type == "hotkey":
                assert tuple(keymod.canonical(x) for x in a.keys) == KEYS[aid], aid
    assert set(KEYS) == {aid for kid in P6_KITS for aid, a in cat().kits[kid].actions.items() if a.type == "hotkey"}


def test_what_is_on_by_default_and_where():
    """1.10：瀏覽器、視窗與桌面、截圖、編輯開著（編輯不佔首頁）；簡報要自己開、開了才有一顆球。"""
    c = cat()
    assert [(k, c.kits[k].default, c.kits[k].home) for k in P6_KITS] == [
        ("browser", True, True), ("windows", True, True), ("capture", True, True), ("edit", True, False),
        ("slides", False, True)]
    seed = configmod.load(SEED)
    assert "slides" not in seed.kits.enabled and "kit.slides" not in seed.launcher
    assert "kit.edit" not in seed.launcher and "edit" in seed.kits.active
    assert "kit.slides.next" in seed.actions  # 沒開的組的項目照樣是內建動作（可以綁手勢、放進選單）


@pytest.mark.parametrize("kid", P6_KITS)
def test_nothing_that_loses_work_is_on_by_default(kid):
    """1.9：預設開著的項目沒有一個會弄丟東西；有後果的一定預設收起、要確認。"""
    k = cat().kits[kid]
    for aid in k.items():
        if aid in k.hidden:
            continue
        a = BUILTIN_ACTIONS[aid] if aid in BUILTIN_ACTIONS else k.actions[aid]
        assert a.type != "command", aid
        if a.type == "hotkey":
            assert tuple(keymod.canonical(x) for x in a.keys) not in LOSSY, aid
    assert k.danger <= k.hidden
    cfg = configmod.parse(ALL_ON)
    for aid in k.danger:
        assert cfg.kits.danger(aid) and cfg.kits.confirm(aid)


@pytest.mark.parametrize("kid", P6_KITS)
def test_every_item_has_a_chinese_name_a_hint_and_a_known_icon(kid):
    known = set(re.findall(r"^\s+'([a-z0-9-]+)':", (ROOT / "gesture_toy" / "web" / "icons.js").read_text(encoding="utf-8"),
                           re.M))
    k = cat().kits[kid]
    cjk = re.compile(r"[\u4e00-\u9fff]")
    for aid in (k.ball, *k.items()):
        a = BUILTIN_ACTIONS[aid] if aid in BUILTIN_ACTIONS else k.actions[aid]
        assert cjk.search(a.label), aid
        assert cjk.search(a.hint), f"{aid} 要有一句中文說明"
        assert a.icon in known, f"{aid} 的圖示 {a.icon!r} 不在 icons.js"
        assert len(a.label) <= 12, f"{aid}：名字太長（440 px 的一列放不下）"


# ================================================================ 每一項真的會送出（dry-run 的按鍵序列）

@pytest.mark.parametrize("aid", sorted(KEYS))
def test_every_item_sends_its_keys(aid, rt):
    plat = DryRunPlatform()
    kid = aid.split(".")[1]
    plat.foreground = Foreground(FRONT.get(kid, "notepad.exe"), "示範的視窗")
    r = rt(plat=plat)
    res = r.run_action(aid, "gesture")  # 手勢本身就是確認：有後果的也直接送（2 秒的間隔另外測）
    assert res.ok and not res.skipped, (aid, res.message)
    assert hotkeys(plat) == [KEYS[aid]]
    assert res.message.startswith("已送出 ")


def test_zoom_keycaps_read_as_symbols():
    a = BUILTIN_ACTIONS["kit.browser.zoom_in"]
    assert a.public()["keycaps"] == ["Ctrl", "="]
    assert BUILTIN_ACTIONS["kit.browser.zoom_out"].public()["keycaps"] == ["Ctrl", "-"]


def test_the_screenshots_folder_opens_through_the_shell_not_a_path(rt):
    """「打開截圖的資料夾」＝Windows 的已知資料夾（搬到 OneDrive 的也找得到），不寫死 C:\\Users\\…。"""
    a = BUILTIN_ACTIONS["kit.capture.folder"]
    assert a.type == "url" and a.url == "shell:Screenshots" and a.browser == "default"
    plat = DryRunPlatform()
    res = rt(plat=plat).run_action("kit.capture.folder", "gesture")
    assert res.ok and ("url", "shell:Screenshots") in plat.calls


# ================================================================ 只送給瀏覽器（簡報：簡報軟體與瀏覽器）

def test_browser_keys_go_only_to_a_browser(rt):
    plat = DryRunPlatform()
    r = rt(plat=plat)
    checked = [i for i in BALLS["browser"] if i.startswith("kit.")]
    plat.foreground = Foreground("notepad.exe", "機密 - 記事本", "C:/Users/me/notepad.exe")
    for aid in checked:
        res = r.run_action(aid, "gesture")
        assert res.skipped and not res.ok, aid
        assert "瀏覽器" in res.message and "notepad" in res.message and "機密" not in res.message, res.message
    assert hotkeys(plat) == []
    for exe in BROWSERS:
        plat.foreground = Foreground(f"C:\\Program Files\\{exe}\\{exe.upper()}.EXE", "")
        assert r.run_action("kit.browser.refresh", "gesture").ok, exe
    assert len(hotkeys(plat)) == len(BROWSERS)
    plat.foreground = None
    res = r.run_action("kit.browser.find", "gesture")
    assert res.skipped and "不確定" in res.message


def test_the_launcher_itself_is_not_the_browser_it_checks(rt):
    """啟動器自己（瀏覽器外殼也是 chrome／msedge）在最前面：看的是叫出它之前的那個視窗（跟焦點還給誰同一個）。"""
    from gesture_toy.runtime import WINDOW_TITLE

    plat = DryRunPlatform()
    r = rt(plat=plat)
    plat.foreground = Foreground("notepad.exe", "未命名 - 記事本")
    r.ui_show(source="hotkey")                               # 叫出之前是記事本
    plat.foreground = Foreground("msedge.exe", WINDOW_TITLE)   # 現在最前面是啟動器（Edge 的 app 視窗）
    res = r.run_action("kit.browser.refresh", "ui")
    assert res.skipped and "notepad" in res.message
    plat.foreground = Foreground("chrome.exe", "新分頁")
    r.ui_show(source="hotkey")
    plat.foreground = Foreground("msedge.exe", WINDOW_TITLE)
    assert kitsend.target(r).exe == "chrome.exe"
    assert r.run_action("kit.browser.refresh", "gesture").ok


def test_kitsend_asks_the_system_package_through_its_public_method():
    """送給誰只有一條規則（P3 的 ``SystemExt.target``）：kitsend 叫的是公開的方法，不是 P3 的私有 ``_target``
    （私有的改名就默默退回「現在最前面的」——啟動器自己在最前面時會看錯視窗）。"""
    import inspect

    from gesture_toy.system import SystemExt

    assert callable(getattr(SystemExt, "target", None))
    assert not re.search(r"[\"'.]_target\b", inspect.getsource(kitsend))
    fg = Foreground("chrome.exe", "新分頁")
    picked = []

    class Ext:
        def target(self):
            picked.append(True)
            return fg

    class Platform:
        def last_foreground(self):
            raise AssertionError("有 system 這一包就不自己讀")
    r = SimpleNamespace(ext={"system": Ext()}, platform=Platform())
    assert kitsend.target(r) is fg and picked == [True]


def test_any_app_turns_the_check_off_for_browser_and_slides(rt):
    plat = DryRunPlatform()
    r = rt('[kits]\nenabled = ["browser", "slides"]\n[kits.browser]\nany_app = true\n[kits.slides]\nany_app = true\n',
           plat)
    assert r.run_action("kit.browser.refresh", "gesture").ok
    assert r.run_action("kit.slides.next", "gesture").ok
    assert "slides" in kitmod.KIT_OPTIONS and kitmod.KIT_OPTIONS["slides"] == {"any_app": bool}
    with pytest.raises(ConfigError):
        configmod.parse('[kits]\nenabled = ["slides"]\n[kits.slides]\nany_app = "yes"\n')


def test_slide_keys_go_only_to_slides_or_a_browser(rt):
    plat = DryRunPlatform()
    r = rt(plat=plat)
    for exe, sent in (("notepad.exe", False), ("POWERPNT.EXE", True), ("soffice.bin", True), ("wpp.exe", True),
                      ("chrome.exe", True), ("SumatraPDF.exe", True), ("Code.exe", False)):
        plat.foreground = Foreground(exe, "")
        res = r.run_action("kit.slides.next", "gesture")
        assert res.ok is sent and res.skipped is (not sent), exe
        if not sent:
            assert "簡報軟體或瀏覽器" in res.message


def test_windows_capture_and_edit_keys_go_to_whatever_is_in_front(rt):
    """視窗、截圖、編輯是對「你原本在用的那個視窗」做：不挑程式。"""
    plat = DryRunPlatform()
    r = rt(plat=plat)
    for exe in ("notepad.exe", "explorer.exe", "EXCEL.EXE"):
        plat.foreground = Foreground(exe, "")
        for aid in ("kit.windows.snap_left", "kit.capture.window", "kit.edit.copy"):
            assert r.run_action(aid, "gesture").ok, (exe, aid)


# ================================================================ 上一頁／下一頁＝滑鼠側鍵（mouse.*）

def test_back_and_forward_are_side_buttons_sent_under_the_cursor(rt):
    plat = DryRunPlatform()
    plat.foreground = Foreground("notepad.exe", "")  # 不看前景：檔案總管、任何程式都送
    r = rt(plat=plat)
    mouse = r.air.mouse
    assert r.run_action("mouse.back", "gesture").ok
    res = r.run_action("mouse.forward", "gesture")
    assert res.ok and "下一頁" in res.message and res.action_type == "mouse"
    assert [c for c in mouse.calls if c[0] in ("down", "up")] == [("down", "x1"), ("up", "x1"), ("down", "x2"),
                                                                 ("up", "x2")]
    assert not mouse.down and hotkeys(plat) == []  # 沒有按著的鍵、也不是鍵盤


def test_a_side_button_over_an_admin_window_is_not_sent(rt):
    plat = DryRunPlatform()
    plat.cursor, plat.elevated = (300, 200), True
    r = rt(plat=plat)
    res = r.run_action("mouse.back", "gesture")
    assert res.skipped and "系統管理員" in res.message
    assert not [c for c in r.air.mouse.calls if c[0] == "down"]
    plat.elevated = None  # 不知道：照按（跟快捷鍵一樣）
    assert r.run_action("mouse.back", "gesture").ok


def test_side_buttons_are_builtin_and_reserved():
    for aid, op in (("mouse.back", "x1"), ("mouse.forward", "x2")):
        a = BUILTIN_ACTIONS[aid]
        assert a.type == "mouse" and a.op == op and a.builtin
        assert kitmod.after_run(a, configmod.parse("")) == "collapse"  # 從啟動器按一定先收起：設定畫面照實寫
    assert cat().owner["mouse.back"] == "browser"
    with pytest.raises(ConfigError) as exc:
        configmod.parse('[[actions]]\nid = "mouse.mine"\ntype = "url"\nlabel = "x"\nurl = "https://example.com"\n')
    assert "保留給內建動作" in str(exc.value)
    with pytest.raises(ConfigError):  # type = "mouse" 只有內建的有
        configmod.parse('[[actions]]\nid = "side"\ntype = "mouse"\nlabel = "x"\n')
    cfg = configmod.parse('[[actions]]\nid = "m"\ntype = "menu"\nlabel = "我的"\nitems = ["mouse.back"]\n'
                          '[gestures.bindings]\n"pose.rock" = "mouse.forward"\n')
    assert cfg.actions["m"].items == ("mouse.back",) and cfg.bindings["pose.rock"] == "mouse.forward"


# ================================================================ 有後果的：預設收起、從啟動器按要再按一次、兩次之間 2 秒

@pytest.mark.parametrize("aid", sorted(DANGER))
def test_dangerous_items_confirm_from_the_launcher_and_wait_two_seconds(aid, rt):
    plat = DryRunPlatform()
    kid = aid.split(".")[1]
    plat.foreground = Foreground(FRONT.get(kid, "notepad.exe"), "")
    r = rt(ALL_ON + f'[kits.{kid}]\nshow = ["{aid}"]\n', plat)
    assert aid in r.config.actions[f"kit.{kid}"].items  # 自己勾出來才在球裡
    now = [100.0]
    r.ext["kits"].clock = lambda: now[0]
    first = r.run_action(aid, "ui")
    assert first.skipped and "再按一次確認" in first.message and hotkeys(plat) == []
    now[0] += 1.0
    assert r.run_action(aid, "ui").ok and hotkeys(plat) == [KEYS[aid]]
    now[0] += 0.5
    again = r.run_action(aid, "gesture")
    assert again.skipped and "2 秒" in again.message  # 不會一路關下去
    now[0] += 2.0
    assert r.run_action(aid, "gesture").ok           # 手勢不問第二次
    assert len(hotkeys(plat)) == 2


def test_dangerous_items_stay_hidden_for_someone_who_only_hid_other_things(rt):
    r = rt(ALL_ON + '[kits.browser]\nhide = ["kit.browser.find"]\n')
    items = r.config.actions["kit.browser"].items
    assert "kit.browser.find" not in items and "kit.browser.close_tab" not in items


# ================================================================ 從啟動器按：讓開、還焦點、才送

def showing(r, frames: int = 0):
    """假裝啟動器看得到；收起之後再「看得到」frames 次才真的不見（外殼的「沉下去」）。"""
    state = {"left": None}
    real = r.ui_hide

    def hide(source="ui"):
        real(source)
        state["left"] = frames

    def visible():
        if state["left"] is None:
            return True
        if state["left"] > 0:
            state["left"] -= 1
            return True
        return False

    r.ui_hide = hide
    r._showing = visible
    r.dispatcher.hide_delay = 0
    return state


def test_from_the_launcher_it_hides_waits_gives_focus_back_then_sends(rt):
    plat = DryRunPlatform()
    plat.foreground = Foreground("chrome.exe", "新分頁")
    r = rt(plat=plat)
    r.ui_show(source="hotkey")                       # 記下叫出之前的（Chrome）
    showing(r, frames=3)
    plat.calls.clear()
    res = r.run_action("kit.browser.refresh", "ui")
    assert res.ok, res.message
    names = [c[0] for c in plat.calls]
    assert names.index("minimize") < names.index("restore_foreground") < names.index("hotkey")
    assert ("restore_foreground", "chrome.exe") in plat.calls


def test_hand_back_waits_until_the_launcher_is_really_gone_and_no_longer(rt):
    plat = DryRunPlatform()
    r = rt(plat=plat)
    state = showing(r, frames=5)
    state["left"] = 5
    t, slept = [0.0], []

    def sleep(s):
        slept.append(s)
        t[0] += s

    kitsend.hand_back(r, plat, sleep=sleep, clock=lambda: t[0])
    assert slept.count(kitsend.GONE_STEP) == 4 and slept[-1] == kitsend.SETTLE  # 看了 5 次還在（第一次不用等）
    state["left"] = 10_000                            # 一直不見不了：最多等 GONE_WAIT
    slept.clear()
    t[0] = 0.0
    kitsend.hand_back(r, plat, sleep=sleep, clock=lambda: t[0])
    assert kitsend.GONE_WAIT <= sum(slept) <= kitsend.GONE_WAIT + kitsend.GONE_STEP + kitsend.SETTLE + 1e-9


def test_capture_never_shoots_the_launcher(rt):
    """截圖：收起 → 等到啟動器真的不見 → 才送 Win+Shift+S（啟動器不能出現在截圖裡）。"""
    plat = DryRunPlatform()
    r = rt(plat=plat)
    r.ui_show(source="hotkey")
    showing(r, frames=4)
    seen = []
    real = plat.send_hotkey
    plat.send_hotkey = lambda keys: (seen.append(r._showing()), real(keys))[1]
    assert r.run_action("kit.capture.snip", "ui").ok
    assert seen == [False] and hotkeys(plat) == [("win", "shift", "s")]


def test_keys_are_not_sent_to_gesturetoy_itself_when_focus_cannot_go_back(rt):
    plat = DryRunPlatform()
    plat.supports_windows = True                     # 找得到視窗的平台才問得到「誰在最前面」
    r = rt(plat=plat)
    showing(r)
    plat.window_visible = True                       # 收起了，可是那一條還拿著焦點
    plat.minimize_window = lambda title: plat._record("minimize", title)
    res = r.run_action("kit.windows.close", "gesture")  # 手勢：不經過啟動器，照送
    assert res.ok
    plat.calls.clear()
    res = r.run_action("kit.windows.snap_left", "ui")     # 叫出之前的視窗不知道 → 還不回去：Win+← 會搬到啟動器自己
    assert res.skipped and "GestureToy 自己" in res.message and hotkeys(plat) == []
    showing(r)
    plat.window_visible = True
    assert r.run_action("kit.windows.show_desktop", "ui").ok  # 顯示桌面不管最前面是誰（殼層的鍵）：照送
    assert hotkeys(plat) == [("win", "d")]
    plat.foreground = Foreground("notepad.exe", "")
    r.ui_show(source="hotkey")
    showing(r)
    plat.window_visible = True
    assert r.run_action("kit.windows.snap_left", "ui").ok    # 還得回去：送
    assert kitsend.needs_target(["alt", "f4"]) and kitsend.needs_target(["ctrl", "v"])
    assert not kitsend.needs_target(["win", "shift", "s"]) and not kitsend.needs_target(["printscreen"])


def test_a_side_button_from_the_launcher_hides_it_first(rt):
    plat = DryRunPlatform()
    r = rt(plat=plat)
    showing(r)
    order = []
    real = r.air.mouse.button
    r.air.mouse.button = lambda which, down: (order.append(("button", which, down)), real(which, down))[1]
    hide = r.ui_hide
    r.ui_hide = lambda source="ui": (order.append(("hide", source)), hide(source))[1]
    assert r.run_action("mouse.back", "ui").ok
    assert order[0] == ("hide", "ui") and order[1:] == [("button", "x1", True), ("button", "x1", False)]


def test_gestures_never_touch_the_launcher(rt):
    plat = DryRunPlatform()
    r = rt(plat=plat)
    r._showing = lambda: True
    hides = []
    r.ui_hide = lambda source="ui": hides.append(source)
    for aid in ("kit.windows.snap_left", "kit.capture.snip", "kit.edit.paste", "mouse.back"):
        assert r.run_action(aid, "gesture").ok
    assert hides == [] and not [c for c in plat.calls if c[0] == "restore_foreground"]


# ================================================================ 虛擬桌面：只有一個時說一聲

def test_switching_desktops_says_when_there_is_only_one(rt):
    plat = DryRunPlatform()
    r = rt(plat=plat)
    for count, said in ((1, True), (2, False), (None, False)):
        plat.desktops = count
        res = r.run_action("kit.windows.desktop_next", "gesture")
        assert res.ok and ("只有一個桌面" in res.message) is said, (count, res.message)
    plat.desktops = 1
    assert "只有一個桌面" in r.run_action("kit.windows.desktop_prev", "gesture").message
    assert "只有一個桌面" not in r.run_action("kit.windows.snap_left", "gesture").message
    assert hotkeys(plat).count(("ctrl", "win", "right")) == 3  # 照送（讀到的數字不一定準，按了也沒壞處）


def test_a_broken_desktop_count_is_silence(rt):
    plat = DryRunPlatform()

    def boom():
        raise OSError("登錄讀不到")

    plat.desktop_count = boom
    res = rt(plat=plat).run_action("kit.windows.desktop_next", "gesture")
    assert res.ok and "桌面" not in res.message.replace("已送出", "")


# ================================================================ 建議的手勢（給精靈 P8 的資料）：好比、預設不綁、貼上復原要先準備

def test_suggested_gestures_are_safe_unbound_and_careful_for_paste_and_undo():
    from gesture_toy.gestures.library import catalog

    info = {g["id"]: g for g in catalog()}
    seed = configmod.load(SEED)
    for kid in P6_KITS:
        for g, aid in cat().kits[kid].suggested.items():
            assert registry.why_not(g) == "" and info[g]["risk"] != "high", g
            assert g not in seed.bindings, f"{g}：建議的手勢預設不綁（1.10）"
            assert aid not in cat().kits[kid].danger
    for g, aid in cat().kits["edit"].suggested.items():
        if aid in ("kit.edit.paste", "kit.edit.undo"):  # 2.2 第 4 條：要先準備的、或要停 ≥ 0.8 秒的
            assert info[g]["clutch"] or info[g]["params"].get("hold", 0) >= 0.8, g
        assert g != "motion.swipe_down"                 # 放下手很像下滑


def test_the_settings_page_offers_the_suggestions_and_binds_nothing(rt):
    r = rt()
    d = kitmod.describe(r.config)
    by = {k["id"]: k for k in d["kits"]}
    for kid in P6_KITS:
        rows = {s["gesture"]: (s["action"], s["can_bind"]) for s in by[kid]["suggested"]}
        assert rows == {g: (aid, True) for g, aid in SUGGESTED[kid].items()}, kid
    assert by["browser"]["foreground"] == {"name": "瀏覽器", "option": "any_app", "off": False}
    assert by["slides"]["foreground"]["name"] == "簡報軟體或瀏覽器"


# ================================================================ 全部開著、每一項（含收起的）：成功或「沒送出＋原因」，0 個錯誤

@pytest.mark.parametrize("source", ["ui", "gesture"])
def test_every_item_of_every_p6_kit_runs_or_says_why_not(source, rt):
    plat = DryRunPlatform()
    r = rt(plat=plat)
    errors = []
    for kid in P6_KITS:
        for aid in cat().kits[kid].items():
            res = r.run_action(aid, source)
            if not (res.ok or (res.skipped and res.message)):
                errors.append((aid, res.message))
    assert errors == []
