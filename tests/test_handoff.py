"""S-A：執行完讓開、手繼續控制（docs/plans/v040-experience.md 第 3 節；``gesture_toy/handoff.py``＋runtime、kits、actions、
kitsend、外殼的接線；說明在 docs/presence.md「選球 ↔ 游標」）。

- 一條規則：**啟動器展開＝手在選球；收起＝手在控制電腦**（手控電腦開著時）。沒有「切換模式」。
- 執行之後（``after_run``）：每一種、每一個來源；``hide``＝整個藏起來；留著的鍵把焦點還回去才送（dry-run 的呼叫順序）。
- 手的交接（合成的手）：展開＝游標定住、按著的放開、待送的點取消；收起＝0.4 秒內的捏不算、之後從原地相對接續、還捏著的要先放開。
- 失敗、沒送出：啟動器不收、手還在選球、空中滑鼠不接手（網頁那一列的原因在 e2e 的「sa」那一段）。
- 叫回來的路：比 V 向上滑、準備後向上滑（游標那隻手也算）、游標推到右邊停一下；收起之後不會馬上又叫出來（不連發）。

全部用合成的手、DryRunPlatform、DryRunMouse：不碰真的鏡頭、不動真的游標與視窗。焦點真的有沒有回去、手勢叫出時前景有沒有變，
要在 Windows 上看（docs/trial-week.md M8）。
"""

from __future__ import annotations

import math
from types import SimpleNamespace

import pytest

from gesture_toy import config as configmod
from gesture_toy import handoff as hmod
from gesture_toy import kitsend
from gesture_toy.gestures.library.synth import T_FIST, Script, finger_pose, move, still
from gesture_toy.gestures.synthetic import frames2, library_frames
from gesture_toy.platform import PlatformError
from gesture_toy.platform.base import Foreground
from gesture_toy.platform.dryrun import DryRunPlatform
from gesture_toy.runtime import SKIP_WHY, WINDOW_TITLE, Runtime
from gesture_toy.shell import webview

from conftest import PORT, TOKEN, wait_for

R = "right"

CONFIG = """
[kits]
enabled = ["browser", "media"]

[[actions]]
id = "yt"
type = "url"
label = "YouTube"
url = "https://www.youtube.com/"

[[actions]]
id = "deck"
type = "url"
label = "簡報"
url = "https://example.com/deck"
after_run = "hide"

[[actions]]
id = "keep"
type = "url"
label = "留著"
url = "https://example.com/keep"
after_run = "stay"

[[actions]]
id = "copy"
type = "hotkey"
label = "複製"
keys = ["ctrl", "c"]

[[actions]]
id = "blackout"
type = "hotkey"
label = "黑畫面"
keys = ["b"]
after_run = "hide"

[[actions]]
id = "tools"
type = "menu"
label = "工具"
items = ["yt", "copy"]

[launcher]
items = ["yt", "deck", "keep", "copy", "blackout", "tools"]

[air_mouse]
enabled = true

[gestures.bindings]
"motion.swipe_up" = "ui.show"
"fingers.1100.swipe_up" = "ui.show"
"pose.thumbs_up" = "yt"
"""


@pytest.fixture
def make(tmp_path):
    made = []

    def build(text: str = CONFIG, plat: DryRunPlatform | None = None) -> Runtime:
        r = Runtime(configmod.parse(text), plat or DryRunPlatform(), token=TOKEN, port=PORT, home=tmp_path)
        r.camera_state = {"state": "watching", "message": ""}  # 假裝鏡頭開著（測試沒有鏡頭）
        r._showing = lambda: r._launcher_expanded()            # 沒有網頁連上：看 runtime 自己記得的
        r.executor.submit = lambda fn, *a, **k: fn(*a, **k)     # 手勢觸發的動作當場做（不用等執行緒）
        r.dispatcher.hide_delay = 0
        made.append(r)
        return r

    yield build
    for r in made:
        r.shutdown()


def capture(r: Runtime) -> list[dict]:
    got: list[dict] = []
    real = r.hub.publish
    r.hub.publish = lambda ev: (got.append(ev), real(ev))[1]
    return got


def feed(r: Runtime, seq) -> float:
    for t, hs in seq:
        r._on_frame(t, hs)
    return seq[-1][0]


def mouse_on(r: Runtime, t0: float = 0.0) -> float:
    """開手控電腦、手穩住、動一下游標（啟動器收著：手是游標）。回傳最後一格的時間。"""
    r.air_mouse_set(True)
    return feed(r, frames2([(0.6, {R: ((0.5, 0.5), None, "open")}), (0.6, {R: ((0.5, 0.5), (0.58, 0.46), "open")})],
                           t0=t0))


def ui(got, op=None):
    return [e for e in got if e["type"] == "ui" and (op is None or e["op"] == op)]


def air(got, op=None):
    return [e for e in got if e["type"] == "air_mouse" and (op is None or e.get("op") == op)]


def vswipe(t0: float, at=(0.5, 0.6), mask: str = "1100", size: float = 0.15):
    """比一個組合（預設 V＝食指＋中指）停住、往上滑 2.4 個手掌（手勢庫的合成手）。"""
    p = finger_pose(mask, T_FIST)
    b = (at[0], at[1] - 2.4 * size)
    k = dict(size=size, hand="Right")
    return library_frames(Script(seed=1, noise=0.01, t0=t0).add(0.6, still(p, at, **k)).add(0.22, move(p, at, b, **k))
                          .add(0.4, still(p, b, **k)).build())


def palm_swipe(t0: float, at=(0.5, 0.6), size: float = 0.15):
    """準備後向上滑：張開手掌停住、往上滑。"""
    b = (at[0], at[1] - 2.4 * size)
    k = dict(size=size, hand="Right")
    return library_frames(Script(seed=1, noise=0.01, t0=t0).add(0.8, still("open_palm", at, **k))
                          .add(0.22, move("open_palm", at, b, **k)).add(0.4, still("open_palm", b, **k)).build())


# ================================================================ 一條規則（純 Python 的狀態機）

def test_one_rule_expanded_selects_collapsed_is_the_cursor():
    h = hmod.Handoff()
    assert h.step(0.0, air=False, expanded=True, nav=True) == "nav"     # 手控電腦關著：照 0.3.0 用手選
    assert h.step(0.1, air=False, expanded=False, nav=True) == "nav"    # （收起時捏住展開也是用手選）
    assert h.step(0.2, air=False, expanded=True, nav=False) == ""
    assert h.step(1.0, air=True, expanded=False, nav=True) == "mouse"   # 開著＋收起＝游標（剛開始不用等）
    assert h.step(1.1, air=True, expanded=True, nav=True) == "nav"      # 展開＝選
    assert h.yielded and h.switched == ("mouse", "nav")
    assert h.step(2.0, air=True, expanded=False, nav=True) == "guard"   # 收起的那一下：先等
    assert h.step(2.0 + hmod.GUARD - 0.01, air=True, expanded=False, nav=True) == "guard"
    assert h.step(2.0 + hmod.GUARD, air=True, expanded=False, nav=True) == "mouse"
    assert not h.yielded
    # 展開但不能用手選（設定、練習場開著；[navigation] enabled = false）：手是游標，可以去點設定
    assert h.step(3.0, air=True, expanded=True, nav=False) == "mouse"
    # 正在選的時候打開大畫面：從選換成游標，一樣先等 GUARD
    assert h.step(4.0, air=True, expanded=True, nav=True) == "nav"
    assert h.step(4.1, air=True, expanded=True, nav=False) == "guard"
    assert set(hmod.ROLES) == {"", "nav", "guard", "mouse"}


def test_summon_is_quiet_only_after_a_run_actually_collapsed_the_launcher():
    clock = [100.0]
    h = hmod.Handoff(clock=lambda: clock[0])
    h.step(0.0, air=True, expanded=True, nav=True)
    h.ran()
    h.step(0.1, air=True, expanded=True, nav=True)   # 還在收（外殼沉下去）
    assert not h.summon_quiet(0.1)
    h.step(0.2, air=True, expanded=False, nav=True)  # 收起來了：從這一格開始算
    assert h.summon_quiet(0.2 + hmod.SUMMON_QUIET - 0.01) and not h.summon_quiet(0.2 + hmod.SUMMON_QUIET)
    # 執行了、可是沒收（大畫面開著…）：過了 RAN_KEEP 就不算，之後別的原因收起不會被當成「執行完讓開」
    h.step(5.0, air=True, expanded=True, nav=True)
    h.ran()
    clock[0] += hmod.RAN_KEEP + 0.1
    h.step(5.1, air=True, expanded=True, nav=True)
    h.step(9.0, air=True, expanded=False, nav=True)
    assert not h.summon_quiet(9.1)


def test_the_halo_says_where_the_cursor_is_twice_then_just_the_mode():
    h = hmod.Handoff()
    t = 0.0
    said = []
    for _ in range(3):
        h.step(t, air=True, expanded=True, nav=True)
        said.append(h.halo(t))
        h.step(t + 2, air=True, expanded=False, nav=True)
        said.append(h.halo(t + 2))
        h.step(t + 2 + hmod.GUARD, air=True, expanded=False, nav=True)
        said.append(h.halo(t + 2 + hmod.GUARD))
        t += 10
    notes = [s for s in said if s and s[1] in hmod.NOTES.values()]
    assert said[0] == ("engaged", hmod.NOTES["yield"]) and said[1] == ("engaged", hmod.NOTES["back"])
    assert said[2] == ("engaged", hmod.NOTES["back"])            # 回到游標之後那一句還留一下
    assert len(notes) == 3 * 2 and said[6] == ("engaged", "選") and said[7] == ("engaged", "滑鼠")  # 第三次之後不再寫
    assert said[8] is None                                       # 手是游標：照空中滑鼠自己的樣子畫
    assert hmod.Handoff().halo() is None


def test_what_counts_as_summoning_the_launcher():
    cfg = configmod.parse(CONFIG)
    assert hmod.is_summon(cfg.action("ui.show")) and hmod.is_summon(cfg.action("ui.toggle"))
    assert hmod.is_summon(cfg.action("tools"))                   # 一顆球＝叫出並打開它
    assert not hmod.is_summon(cfg.action("ui.lock")) and not hmod.is_summon(cfg.action("yt"))
    assert not hmod.is_summon(None)


# ================================================================ 執行之後：每一種 × 每一個來源

AFTER = [  # (動作, 從啟動器按之後啟動器怎麼了)
    ("yt", "collapse"), ("deck", "hide"), ("keep", "stay"), ("copy", "collapse"), ("blackout", "hide"),
    ("tools", "stay"), ("media.play_pause", "stay"), ("kit.browser.next_tab", "stay"), ("kit.browser.page_down", "stay"),
    ("kit.browser.refresh", "collapse"),
]


@pytest.mark.parametrize("aid,want", AFTER)
@pytest.mark.parametrize("source", ["ui", "gesture", "hotkey", "simulate"])
def test_after_run_for_every_kind_and_source(make, aid, want, source):
    plat = DryRunPlatform()
    plat.foreground = Foreground("chrome.exe", "新分頁")  # 瀏覽器那一組只送給瀏覽器
    r = make(plat=plat)
    r.ui_show(source="hotkey")
    got = capture(r)
    res = r.run_action(aid, source)
    assert res.ok, res.message
    hides = ui(got, "hide")
    if source != "ui" or want == "stay":
        assert hides == [] and r.ui_visible  # 手勢、全域快捷鍵、設定的「試試」不動啟動器；留著的留著
        return
    assert len(hides) == 1 and not r.ui_visible
    assert hides[0].get("how", "collapse") == want
    assert hides[0]["source"] == ("ui" if r.config.action(aid).type == "hotkey" else "after_run")  # 鍵：先收再送


def test_the_browser_kit_now_stays_for_repeated_tab_and_scroll_keys():
    from gesture_toy import kits

    cfg = configmod.parse('[kits]\nenabled = ["browser"]\n')
    for item in ("next_tab", "prev_tab", "page_down", "page_up"):
        assert kits.after_run(cfg.action(f"kit.browser.{item}"), cfg) == "stay", item
    for item in ("refresh", "new_tab", "address", "find", "zoom_in"):
        assert kits.after_run(cfg.action(f"kit.browser.{item}"), cfg) == "collapse", item


def test_hide_takes_even_the_strip_away_until_the_next_summon(make, monkeypatch):
    monkeypatch.setattr(webview, "SINK", 0.0)
    plat = DryRunPlatform()
    r = make(plat=plat)
    sh = webview.WebviewShell(r, r.url)
    sh.window = SimpleNamespace(calls=[], hide=lambda: sh.window.calls.append("hide"),
                                show=lambda: sh.window.calls.append("show"))
    r.shell = sh
    r._showing = lambda: sh.is_visible()
    assert r.run_action("yt", "ui").ok                       # collapse：縮成一條
    assert wait_for(lambda: sh.mode == "strip") and sh.window.calls == []
    r.ui_show(source="gesture")
    assert r.run_action("deck", "ui").ok                     # hide：那一條也不留
    assert wait_for(lambda: sh.mode == "hidden") and sh.window.calls == ["hide"]
    sh.set_fullscreen("video")                               # 全螢幕變來變去也不會把那一條放回來
    sh.set_fullscreen("none")
    assert sh.mode == "hidden"
    r.ui_show(source="gesture")                              # 下次叫出：顯示但不拿焦點
    assert sh.mode == "expanded" and ("show_without_focus", WINDOW_TITLE) in plat.calls
    assert not [c for c in plat.calls if c[0] == "focus"]
    assert r.run_action("blackout", "ui").ok                 # 送鍵的：先藏起來再送
    assert wait_for(lambda: sh.mode == "hidden") and sh.window.calls == ["hide", "hide"]
    assert [c[1] for c in plat.calls if c[0] == "hotkey"] == [("b",)]


# ================================================================ 焦點（dry-run 的呼叫順序；真的焦點要在 Windows 看）

def focused_launcher(make, fg: Foreground | None):
    """瀏覽器視窗版的啟動器、找得到視窗的平台；用快捷鍵叫出（啟動器拿著焦點），叫出之前最前面是 ``fg``。"""
    plat = DryRunPlatform()
    plat.supports_windows = True
    plat.foreground = fg
    r = make(plat=plat)
    r.ui_show(source="hotkey")
    plat.window_visible = True        # 啟動器在最前面
    plat.calls.clear()
    return r, plat


def names(plat) -> list[str]:
    return [c[0] for c in plat.calls]


def test_a_stay_key_gives_focus_back_first_and_keeps_the_launcher(make):
    r, plat = focused_launcher(make, Foreground("chrome.exe", "新分頁"))
    got = capture(r)
    res = r.run_action("kit.browser.next_tab", "ui")
    assert res.ok, res.message
    assert names(plat).index("restore_foreground") < names(plat).index("hotkey")
    assert ("restore_foreground", "chrome.exe") in plat.calls and "minimize" not in names(plat)
    assert ui(got, "hide") == [] and r.ui_visible           # 不收（連按下一個分頁）


def test_a_stay_key_from_a_launcher_without_focus_just_sends(make):
    """用手、滑鼠碰邊叫出的：顯示但不拿焦點，鍵本來就到原本的視窗——不用還、不用收。"""
    plat = DryRunPlatform()
    plat.supports_windows = True
    plat.foreground = Foreground("chrome.exe", "新分頁")
    r = make(plat=plat)
    r.ui_hide("hotkey")
    r.ui_show(source="gesture")
    assert ("show_without_focus", WINDOW_TITLE) in plat.calls and ("focus", WINDOW_TITLE) not in plat.calls
    plat.window_visible = False       # 看得到、但不在前景（WS_EX_NOACTIVATE）
    assert r._showing()               # 還是算看得到（收起之前）
    plat.calls.clear()
    assert r.run_action("kit.browser.page_down", "ui").ok
    assert names(plat) == ["hotkey"] and r.ui_visible


def test_a_stay_key_is_not_sent_to_gesturetoy_itself(make):
    """啟動器拿著焦點、卻不知道叫出之前是哪一個視窗（還不回去）：對最前面那個視窗做的鍵＝沒送出（不送給自己）、不收。"""
    stay = CONFIG.replace('keys = ["ctrl", "c"]\n', 'keys = ["ctrl", "c"]\nafter_run = "stay"\n')
    plat = DryRunPlatform()
    plat.supports_windows = True
    plat.foreground = None
    r = make(stay, plat=plat)
    r.ui_show(source="hotkey")
    plat.window_visible = True
    plat.calls.clear()
    res = r.run_action("copy", "ui")
    assert res.skipped and res.message == kitsend.NOT_BACK and "hotkey" not in names(plat)
    assert r.ui_visible                       # 沒送出：不收
    assert r.run_action("media.play_pause", "ui").ok  # 媒體鍵送到哪都一樣：不用還焦點
    assert "restore_foreground" not in names(plat)


def test_gesture_and_edge_summons_do_not_take_focus_in_the_browser_window(make):
    """P3 留的：瀏覽器視窗版（沒有原生外殼）叫出時也是「顯示但不拿焦點」，只有快捷鍵、系統匣、點的才搶。"""
    plat = DryRunPlatform()
    plat.supports_windows = True
    r = make(plat=plat)
    for source in ("gesture", "edge", "air_mouse", "after_run"):
        r.ui_hide("hotkey")
        plat.calls.clear()
        r.ui_show(source=source)
        assert names(plat)[:1] == ["show_without_focus"] and "focus" not in names(plat), source
    r.ui_hide("hotkey")
    plat.calls.clear()
    r.ui_show(source="hotkey")
    assert "focus" in names(plat) and "show_without_focus" not in names(plat)
    r.ui_hide("hotkey")
    r.ui_show(source="gesture")
    plat.window_visible = False
    r._showing = Runtime._showing.__get__(r)
    r.ui_toggle("hotkey")                    # 不在前景但看得到：切換＝收起（不是再叫一次）
    assert not r.ui_visible and names(plat)[-1] == "minimize"


def test_a_key_that_was_not_sent_after_hiding_first_brings_the_launcher_back(make):
    """3.6：沒送出＝啟動器不收。先收再送的鍵送不出去（焦點還不回去）：叫回來（不拿焦點），手還在選球、看得到原因。"""
    plat = DryRunPlatform()
    plat.supports_windows = True
    plat.foreground = None
    r = make(plat=plat)
    r.ui_show(source="hotkey")
    plat.window_visible = True               # 收起之後那一條還拿著焦點
    plat.minimize_window = lambda title: plat._record("minimize", title)
    got = capture(r)
    res = r.run_action("copy", "ui")
    assert res.skipped and res.message == kitsend.NOT_BACK
    assert [e["op"] for e in ui(got)] == ["hide", "show"] and ui(got, "show")[0]["source"] == "after_run"
    assert r.ui_visible and ("show_without_focus", WINDOW_TITLE) in plat.calls


# ================================================================ 手：選球 ↔ 游標（合成的手）

def test_expanding_parks_the_cursor_and_the_same_hand_selects(make):
    r = make()
    got = capture(r)
    t = mouse_on(r)
    assert r.handoff.role == "mouse" and r.air.status == "active"
    assert ui(got, "hide")[0]["source"] == "air_mouse"     # 開手控電腦：展開著的啟動器讓開
    r.ui_show(source="gesture")                            # 比 V 向上滑叫出來（下面另外用真的手勢測）
    parked = r.air.mouse.pos
    n = len(r.air.mouse.calls)
    t = feed(r, frames2([(0.6, {R: ((0.58, 0.46), (0.5, 0.5), "open")}), (0.2, {R: ((0.5, 0.5), None, "pinch")}),
                         (0.8, {R: ((0.5, 0.5), (0.5, 0.72), "pinch")}), (0.3, {R: ((0.5, 0.72), None, "open")})],
                        t0=t + 0.05))
    assert r.handoff.role == "nav" and r.air.active and r.air.paused     # 讓位＝暫停，不是停止
    assert r.air.mouse.pos == parked and not [c for c in r.air.mouse.calls[n:] if c[0] in ("move", "down")]
    nav = [e for e in got if e["type"] == "nav"]
    assert [e["op"] for e in nav][0] == "start" and sum(e.get("delta", 0) for e in nav) >= 2  # 同一隻手在選球
    assert r.ext["presence"].public()["mode"] == "nav" and r.ext["presence"].public()["state"] == "engaged"
    assert air(got, "yield") and air(got, "yield")[0]["yielded"] and r.air_public()["yielded"]
    assert r.ext["system"].halo_want() in (("engaged", "選"), ("engaged", hmod.NOTES["yield"]))
    assert not [e for e in got if e["type"] == "air_mouse" and e.get("op") == "stop"]


def test_expanding_mid_drag_lets_go_of_the_button(make):
    r = make()
    got = capture(r)
    t = mouse_on(r)
    r.air.mouse.button("left", True)          # 正拿空中滑鼠拖著東西（按著左鍵）
    r.air.dragging = True
    r.ui_show(source="edge")                  # 游標推到右邊叫出
    feed(r, frames2([(0.2, {R: ((0.58, 0.46), None, "pinch")})], t0=t + 0.05))
    assert r.air.mouse.down == set() and r.handoff.role == "nav"
    assert air(got, "up") or ("up", "left") in r.air.mouse.calls
    # 叫出的那一刻還捏著（例如正用空中滑鼠點那一條光）：這一次捏不算導覽，放開再捏才算
    assert not [e for e in got if e["type"] == "nav" and e["op"] in ("move", "activate")]


def test_running_a_tool_collapses_and_the_cursor_continues_from_where_it_was(make):
    """3.4：執行成功 → 收起 → 0.4 秒保護期之後從原地**相對**接續（第一步離定住的地方很近，不會跳到手指的地方）。"""
    r = make()
    got = capture(r)
    t = mouse_on(r)
    r.ui_show(source="gesture")
    t = feed(r, frames2([(0.6, {R: ((0.58, 0.46), (0.3, 0.7), "open")})], t0=t + 0.05))  # 手在選球時走得很遠
    parked = r.air.mouse.pos
    assert r.handoff.role == "nav"
    res = r.run_action("yt", "ui")            # 快捏快放進入「YouTube」＝網頁用同一條路執行（來源 ui）
    assert res.ok and ui(got, "hide")[-1]["source"] == "after_run" and not r.ui_visible
    n = len(r.air.mouse.calls)
    t = feed(r, frames2([(hmod.GUARD, {R: ((0.3, 0.7), None, "open")})], t0=t + 0.03))
    assert not [c for c in r.air.mouse.calls[n:] if c[0] == "move" and (c[1], c[2]) != tuple(round(x, 4) for x in parked)]
    t = feed(r, frames2([(0.6, {R: ((0.3, 0.7), None, "open")}), (0.6, {R: ((0.3, 0.7), (0.38, 0.64), "open")})],
                        t0=t + 0.03))
    assert r.handoff.role == "mouse" and air(got, "back") and air(got, "resume")
    moves = [c for c in r.air.mouse.calls[n:] if c[0] == "move"]
    assert moves, "回到游標之後要會動（同一隻手，不用重新比什麼）"
    assert math.hypot(moves[0][1] - parked[0], moves[0][2] - parked[1]) < 0.02   # 沒有跳
    assert r.air.mouse.pos[0] > parked[0] + 0.02 and r.air.mouse.pos[1] < parked[1] - 0.01  # 往右上走了
    assert r.ext["presence"].public()["mode"] == "mouse" and not r.air_public()["yielded"]
    # 停一下、捏一下＝點
    feed(r, frames2([(0.4, {R: ((0.38, 0.64), None, "open")}), (0.15, {R: ((0.38, 0.64), None, "pinch")}),
                     (0.5, {R: ((0.38, 0.64), None, "open")})], t0=t + 0.03))
    assert [c for c in r.air.mouse.calls[n:] if c[0] == "down"] == [("down", "left")]


def test_still_pinching_when_it_collapses_does_not_click_until_released(make):
    """3.4、3.8：收起的那一下手還捏著（選球的最後一下），一直捏到保護期之後：沒有 down；放開再捏才算。"""
    r = make()
    got = capture(r)
    t = mouse_on(r)
    r.ui_show(source="gesture")
    t = feed(r, frames2([(0.6, {R: ((0.58, 0.46), None, "open")})], t0=t + 0.05))
    assert r.run_action("yt", "ui").ok
    n = len(r.air.mouse.calls)
    t = feed(r, frames2([(hmod.GUARD + 0.6, {R: ((0.58, 0.46), None, "pinch")}),
                         (0.4, {R: ((0.58, 0.46), None, "open")})], t0=t + 0.03))
    assert r.handoff.role == "mouse" and air(got, "back")
    assert not [c for c in r.air.mouse.calls[n:] if c[0] == "down"]
    assert r.air.mouse.down == set()
    assert not [e for e in got if e["type"] == "nav" and e["op"] == "activate"]
    feed(r, frames2([(0.4, {R: ((0.58, 0.46), None, "open")}), (0.15, {R: ((0.58, 0.46), None, "pinch")}),
                     (0.5, {R: ((0.58, 0.46), None, "open")})], t0=t + 0.03))
    assert [c for c in r.air.mouse.calls[n:] if c[0] == "down"] == [("down", "left")]


def test_a_pinch_that_starts_inside_the_guard_never_clicks(make):
    r = make()
    t = mouse_on(r)
    r.ui_show(source="gesture")
    t = feed(r, frames2([(0.5, {R: ((0.58, 0.46), None, "open")})], t0=t + 0.05))
    assert r.run_action("yt", "ui").ok
    n = len(r.air.mouse.calls)
    t = feed(r, frames2([(0.1, {R: ((0.58, 0.46), None, "open")}), (0.15, {R: ((0.58, 0.46), None, "pinch")}),
                         (0.6, {R: ((0.58, 0.46), None, "open")})], t0=t + 0.03))
    assert not [c for c in r.air.mouse.calls[n:] if c[0] == "down"]


def test_a_failed_or_skipped_run_keeps_the_launcher_and_the_hand_selecting(make):
    plat = DryRunPlatform()
    plat.foreground = Foreground("notepad.exe", "")
    r = make(plat=plat)
    got = capture(r)
    t = mouse_on(r)
    r.ui_show(source="gesture")
    t = feed(r, frames2([(0.4, {R: ((0.58, 0.46), None, "open")})], t0=t + 0.05))

    def broken(*_a, **_k):
        raise PlatformError("找不到瀏覽器")

    plat.open_url = broken
    res = r.run_action("yt", "ui")                               # 失敗
    assert not res.ok and not res.skipped and "找不到瀏覽器" in res.message
    skipped = r.run_action("kit.browser.refresh", "ui")          # 沒送出：記事本在最前面
    assert skipped.skipped
    n = len(r.air.mouse.calls)
    feed(r, frames2([(1.0, {R: ((0.58, 0.46), (0.5, 0.6), "open")})], t0=t + 0.03))
    assert ui(got, "hide")[-1]["source"] == "air_mouse" and r.ui_visible   # 沒有收起事件
    assert r.handoff.role == "nav" and r.air.paused and not air(got, "back")  # 空中滑鼠沒有接手
    assert not [c for c in r.air.mouse.calls[n:] if c[0] == "move"]       # 游標沒動
    assert not r.handoff.summon_quiet(t + 1.0)


# ================================================================ 叫回來的路、不連發

def test_v_swipe_up_from_the_cursor_hand_brings_the_launcher_back(make):
    r = make()
    got = capture(r)
    t = mouse_on(r)
    assert r.handoff.role == "mouse" and r.air.owner == R
    feed(r, vswipe(t0=t + 0.05))
    shows = ui(got, "show")
    assert shows and shows[-1]["source"] == "gesture" and r.ui_visible and r.handoff.role == "nav"
    assert [e["gesture"] for e in got if e["type"] == "gesture"] == ["fingers.1100.swipe_up"]


def test_an_open_palm_swipe_up_also_works_but_other_cursor_hand_gestures_do_not(make):
    r = make()
    got = capture(r)
    t = mouse_on(r)
    t = feed(r, palm_swipe(t0=t + 0.05))
    assert ui(got, "show") and r.handoff.role == "nav"
    # 游標那隻手的其他手勢（比讚綁了 YouTube）不執行：捏＝點、張開＝移動，它的手勢本來就不是手勢
    r.ui_hide("hotkey")
    t = feed(r, frames2([(hmod.GUARD + 0.1, {R: ((0.5, 0.5), None, "open")})], t0=t + 0.05))
    assert r.handoff.role == "mouse"
    ev = SimpleNamespace(name="pose.thumbs_up", hand=R, data={}, phase="fire")
    kept, skipped = r._hands_ui(t + 0.05, {}, False, [ev], False, {}, set())
    assert kept == [] and skipped == []


def test_the_summon_does_not_fire_again_right_after_running_a_tool(make):
    r = make()
    got = capture(r)
    t = mouse_on(r)
    r.ui_show(source="gesture")
    t = feed(r, frames2([(0.3, {R: ((0.58, 0.46), None, "open")})], t0=t + 0.05))
    assert r.run_action("yt", "ui").ok
    t = feed(r, frames2([(0.1, {R: ((0.58, 0.46), None, "open")})], t0=t + 0.03))
    collapsed = t
    other = SimpleNamespace(name="motion.swipe_up", hand="left", data={}, phase="fire")
    kept, skipped = r._hands_ui(collapsed + 0.5, {}, False, [other], False, {}, set())
    assert kept == [] and skipped == [(other, "just_hid")]  # 另一隻手也一樣：剛執行完，先不叫出
    assert "剛執行完" in SKIP_WHY["just_hid"]
    r.handle_gesture("motion.swipe_up", "gesture", hand="left", skip="just_hid")
    g = [e for e in got if e["type"] == "gesture"][-1]
    assert g["suppressed"] == "just_hid" and g["why"] == SKIP_WHY["just_hid"]
    kept, skipped = r._hands_ui(collapsed + hmod.SUMMON_QUIET + 0.1, {}, False, [other], False, {}, set())
    assert kept == [other]                                 # 過了就照常
    assert not r.ui_visible


def test_a_full_swipe_right_after_a_run_is_quiet_then_works_again(make):
    """真的手勢走一次：執行完一收起就往上滑＝不叫出（記原因）；等一下再滑＝叫出。"""
    r = make()
    got = capture(r)
    t = mouse_on(r)
    r.ui_show(source="gesture")
    t = feed(r, frames2([(0.3, {R: ((0.5, 0.6), None, "open")})], t0=t + 0.05))
    assert r.run_action("yt", "ui").ok
    t = feed(r, vswipe(t0=t + 0.03))           # 一收起就比 V 往上滑（滑成在收起後 1 秒內）
    swipes = [e for e in got if e["type"] == "gesture" and e["gesture"] == "fingers.1100.swipe_up"]
    assert [e["suppressed"] for e in swipes] == ["just_hid"] and not r.ui_visible
    t = feed(r, vswipe(t0=t + 0.6))            # 等一下再滑：照常叫出
    swipes = [e for e in got if e["type"] == "gesture" and e["gesture"] == "fingers.1100.swipe_up"]
    assert [e["suppressed"] for e in swipes] == ["just_hid", None]
    assert r.ui_visible and ui(got, "show")[-1]["source"] == "gesture"


def test_the_edge_brings_it_back_but_not_while_the_cursor_is_still_parked_there(make, monkeypatch):
    """游標推到右邊停一下＝叫出（空中滑鼠動的是真的游標，不用寫新東西）；選完一個工具收起時游標還定在邊上：
    要先離開右邊一次才會再展開（不然 0.25 秒後又自己打開）。"""
    monkeypatch.setattr(webview, "SINK", 0.0)
    plat = DryRunPlatform()
    r = make(plat=plat)
    sh = webview.WebviewShell(r, r.url)
    sh.window = SimpleNamespace(hide=lambda: None, show=lambda: None)
    r.shell = sh
    r._showing = lambda: sh.is_visible()
    clock = [0.0]
    sh.clock = lambda: clock[0]
    t = mouse_on(r)
    assert wait_for(lambda: sh.mode == "strip") and r.handoff.role == "mouse"
    edge = (1919, 500)

    def tick(at, cursor):
        clock[0] = at
        plat.cursor = cursor
        return sh.tick()

    assert tick(10.0, edge) is None and tick(10.3, edge) == "expand"   # 空中滑鼠把游標推到右邊停一下
    assert sh.mode == "expanded" and not [c for c in plat.calls if c[0] == "focus"]
    t = feed(r, frames2([(0.2, {R: ((0.58, 0.46), None, "open")})], t0=t + 0.05))
    assert r.handoff.role == "nav"                                     # 手在選球、游標定在右邊
    assert r.run_action("yt", "ui").ok
    assert wait_for(lambda: sh.mode == "strip")
    assert [tick(11.0 + 0.1 * i, edge) for i in range(10)] == [None] * 10  # 游標還在邊上：不再展開
    assert tick(13.0, (1700, 500)) is None                             # 離開過了
    assert tick(13.1, edge) is None and tick(13.4, edge) == "expand"   # 再推過去：照常展開


def test_starting_hand_control_from_settings_keeps_the_settings_open(make):
    """設定、練習場開著時手本來就是游標（可以去點設定），開手控電腦不收它。"""
    r = make()
    got = capture(r)
    r.set_panel("settings")
    r.air_mouse_set(True)
    feed(r, frames2([(0.6, {R: ((0.5, 0.5), None, "open")})]))
    assert ui(got, "hide") == [] and r.ui_visible and r.handoff.role == "mouse"
    r.set_panel("none")
    feed(r, frames2([(0.2, {R: ((0.5, 0.5), None, "open")})], t0=1.0))
    assert r.handoff.role == "nav"                         # 關掉設定、啟動器還開著：手回到選球


def test_turning_hand_control_on_while_collapsed_does_not_open_the_launcher(make):
    r = make()
    r.ui_hide("hotkey")
    got = capture(r)
    r.air_mouse_set(True)
    feed(r, frames2([(0.6, {R: ((0.5, 0.5), None, "open")})]))
    assert ui(got) == [] and not r.ui_visible and r.handoff.role == "mouse"
