"""內建工具組的鍵送到哪裡（**P6**）：從啟動器按的時候怎麼讓開、把焦點還回去；滑鼠側鍵；只有一個桌面時說一聲。

設計：docs/plans/v040-experience.md 1.5～1.8、3.3；工具組的內容在 ``config/kits/``（browser、windows、capture、edit、slides），
每一組每一項是什麼、怎麼驗：docs/kits.md。P5 的機制（``kits.py``：沒送出、有後果的確認、執行之後）不變，這裡補四件事：

| 什麼 | 函式 | 為什麼 |
|---|---|---|
| 讓開、還焦點 | :func:`hand_back` | 從啟動器按、要送給別的視窗的鍵：P5 先叫收起，可是外殼「沉下去」要 0.28 秒才縮成一條，而且縮成一條的視窗**還拿著焦點**——不管的話 F5 會重新載入啟動器自己、Alt+F4 會關掉它、截圖會拍到它。這裡等它真的不見、把焦點還給叫出之前的那個視窗（``system.give_back_focus``）才送；還不回去、GestureToy 還在最前面、而且是對最前面那個視窗做的鍵＝**沒送出**（顯示桌面、截一塊這種殼層的鍵照送，:data:`ANYWHERE`） |
| 鍵送給誰 | :func:`target` | 「最前面是不是瀏覽器」（``kits.KitsExt``）跟「焦點還給誰」是同一個視窗：現在最前面的（不是 GestureToy 自己的）；GestureToy 在最前面＝叫出之前的那一個（P3 的 ``system``） |
| 滑鼠側鍵 | :func:`click` | 內建的 ``mouse.back``／``mouse.forward``（``config.MOUSE_ACTIONS``）：送到**游標底下**的視窗（研究 #8：不用焦點、檔案總管也認）；游標底下是系統管理員的視窗＝沒送出 |
| 只有一個桌面 | :func:`note` | 切虛擬桌面的鍵照送（讀到的桌面數不一定準，按了也沒壞處），結果多一句「只有一個桌面…」（``platform.desktop_count``；讀不到就不說） |
| 留著的鍵還焦點（S-A） | :func:`stay_back` | ``after_run = "stay"`` 的鍵（換分頁、捲頁）從啟動器按：啟動器**不收**；它拿著焦點時（快捷鍵叫出的、用滑鼠點過它）先把焦點還給叫出之前的視窗再送。用手、滑鼠碰邊叫出的本來就沒拿焦點（「顯示但不拿焦點」）：什麼都不用做 |

``actions.Dispatcher`` 送快捷鍵、按側鍵時叫這裡（那幾行是這一包唯一動到 ``actions.py`` 的地方）。這裡不決定「要不要收起」
（``kits.after_run``）、也不決定「這一組送不送給這個程式」（``kits.KitsExt.before_action``）。
"""

from __future__ import annotations

import logging
import time
from typing import Any, Callable, Sequence

from .platform import PlatformError
from .platform import keys as keymod
from .platform import mouse as mousemod

log = logging.getLogger(__name__)

GONE_WAIT = 0.6    # 從啟動器按：最多再等啟動器真的不見多久（Dispatcher 已經先等了 hide_delay；外殼的「沉下去」是 0.28 秒）
GONE_STEP = 0.02
SETTLE = 0.05      # 不見之後再等一下：畫面重畫完（截圖不能拍到殘影）
SIDE = {"x1": "上一頁", "x2": "下一頁"}   # mouse.* 的 op（platform/mouse.py 的側鍵）→ 給人看的
DESKTOP_KEYS = (frozenset({"ctrl", "win", "left"}), frozenset({"ctrl", "win", "right"}))   # 切虛擬桌面
# 不管最前面是哪個視窗都一樣的鍵（Windows 的殼層自己處理）：焦點還不回去也照送——不然剛打開 GestureToy、
# 還不知道「原本的視窗」是哪一個時，顯示桌面、截一塊也會沒送出。其他的（Win+←、Alt+F4、Ctrl+…、F5）是對最前面那個視窗做的
ANYWHERE = frozenset(frozenset(k) for k in (
    ("win", "d"), ("win", "tab"), ("ctrl", "win", "left"), ("ctrl", "win", "right"), ("ctrl", "win", "d"),
    ("ctrl", "win", "f4"), ("win", "shift", "s"), ("printscreen",), ("win", "printscreen"), ("win", "g"),
))

ONE_DESKTOP = "只有一個桌面：「所有視窗」（Win+Tab）上面可以新增"
NOT_BACK = "沒辦法把焦點還給你原本的視窗，沒有送出（不然鍵會送到 GestureToy 自己）"
ELEVATED_UNDER = "游標底下是系統管理員的視窗：Windows 不讓 GestureToy 按它，沒有送出"


def _system(rt: Any) -> Any:
    """P3 的 ``system`` 擴充（叫出之前的前景視窗、還焦點）；測試用的假 ui 沒有＝None。"""
    ext = getattr(rt, "ext", None)
    try:
        return ext["system"] if ext is not None and "system" in ext else None
    except Exception:  # noqa: BLE001 — 假的、壞的 registry：當作沒有
        return None


def target(rt: Any) -> Any:
    """鍵會送到哪個視窗（``platform.base.Foreground``；不知道＝None）：現在最前面的、不是 GestureToy 自己的；
    GestureToy 自己在最前面（啟動器開著）＝叫出之前在最前面的那一個。標題、路徑只在記憶體，不進 log。"""
    pick = getattr(_system(rt), "_target", None)   # P3：system.SystemExt._target（同一條規則，不抄第二份）
    if callable(pick):
        return pick()
    return rt.platform.last_foreground()


def give_back_focus(ui: Any) -> bool:
    """把焦點還給叫出啟動器之前的那個視窗（P3 的 ``system.give_back_focus``）。做到了回 True。"""
    fn = getattr(_system(ui), "give_back_focus", None)
    if not callable(fn):
        return False
    try:
        return bool(fn())
    except Exception:  # noqa: BLE001 — 還不回去：交給下面「GestureToy 還在最前面嗎」決定送不送
        log.exception("把焦點還回去失敗")
        return False


def _ours_in_front(platform: Any) -> bool:
    """GestureToy 自己的視窗還在最前面嗎（只有找得到視窗的平台問得到；dry-run 不問）。"""
    if not getattr(platform, "supports_windows", False):
        return False
    from .runtime import WINDOW_TITLE  # 用到才拿：runtime import actions、actions 用到才 import 這支

    try:
        return bool(platform.is_window_foreground(WINDOW_TITLE))
    except Exception:  # noqa: BLE001 — 問不到：當作不在（照 0.3.0 送）
        return False


def needs_target(keys: Sequence[str]) -> bool:
    """這組鍵是對「最前面那個視窗」做的嗎（不在 :data:`ANYWHERE` 裡的都是；不認得的鍵當作是）。"""
    try:
        return frozenset(keymod.canonical(k) for k in keys) not in ANYWHERE
    except KeyError:
        return True


def hand_back(ui: Any, platform: Any, *, keys: Sequence[str] | None = None,
              sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic) -> bool:
    """從啟動器按、已經叫了收起之後、送之前：**等啟動器真的不見**（最多 :data:`GONE_WAIT` 秒，截圖不能拍到它），
    **把焦點還給叫出之前的那個視窗**。回傳焦點有沒有還回去。

    ``keys``＝要送的鍵：焦點還不回去、GestureToy 還在最前面、而且這組鍵是對最前面那個視窗做的（:func:`needs_target`）
    → 丟 ``actions.NotSent``（沒送出，不送給自己）。``None``＝滑鼠側鍵：看的是游標底下，不看焦點。"""
    from . import kits

    if kits.launcher_showing(ui):
        end = clock() + GONE_WAIT
        while kits.launcher_showing(ui) and clock() < end:
            sleep(GONE_STEP)
        sleep(SETTLE)
    back = give_back_focus(ui)
    if keys is not None and not back and needs_target(keys) and _ours_in_front(platform):
        from .actions import NotSent

        raise NotSent(NOT_BACK)
    return back


def hide(ui: Any, source: str, how: str = "collapse") -> None:
    """從啟動器按、送鍵之前先收起：``collapse``（縮成一條／系統匣）或 ``hide``（整個藏起來，S-A）。
    ``how`` 是 collapse 時照舊只傳來源（測試的假 ui 只收一個參數）。"""
    if how == "hide":
        ui.ui_hide(source, how="hide")
    else:
        ui.ui_hide(source)


def stay_back(ui: Any, platform: Any, keys: Sequence[str]) -> bool:
    """留著的鍵（``after_run = "stay"``）從啟動器按、要送給別的視窗（S-A，3.2、3.3）：啟動器不收。
    **GestureToy 自己拿著焦點**（快捷鍵叫出的、用滑鼠點過它）→ 先把焦點還給叫出之前的視窗；還不回去而且這組鍵是對最前面
    那個視窗做的 → 丟 ``NotSent``（不送給自己）。用手勢、滑鼠碰邊叫出的本來就沒拿焦點（「顯示但不拿焦點」）、
    媒體鍵與音量鍵（系統處理的，送到哪都一樣）、啟動器看不到：什麼都不做。回傳有沒有還焦點。"""
    from . import kits

    try:
        names = [keymod.canonical(k) for k in keys]
    except KeyError:
        names = list(keys)
    if not names or all(k in kits.MEDIA_KEYS for k in names) or not kits.launcher_showing(ui):
        return False
    if not _ours_in_front(platform):
        return False
    if give_back_focus(ui):
        return True
    if needs_target(keys):
        from .actions import NotSent

        raise NotSent(NOT_BACK)
    return False


def note(platform: Any, keys: Sequence[str]) -> str:
    """送出之後結果多一句話（沒有就是空字串）：切虛擬桌面、可是只有一個桌面。讀不到桌面數就不說。"""
    try:
        names = frozenset(keymod.canonical(k) for k in keys)
    except KeyError:
        return ""
    if names not in DESKTOP_KEYS:
        return ""
    try:
        count = platform.desktop_count()
    except Exception:  # noqa: BLE001 — 讀不到＝不知道，不說
        return ""
    return f"（{ONE_DESKTOP}）" if count == 1 else ""


def _mouse(d: Any) -> mousemod.Mouse:
    """跟空中滑鼠同一個滑鼠（runtime 的 ``air.mouse``；一台電腦一個游標）；沒有（測試的假 ui）就照平台建一個。"""
    m = getattr(getattr(d.ui, "air", None), "mouse", None)
    return m if m is not None else mousemod.for_platform(d.platform)


def _elevated_under(platform: Any) -> bool:
    try:
        pos = platform.cursor_pos()
        return bool(pos is not None and platform.elevated_at(*pos))
    except Exception:  # noqa: BLE001 — 問不到＝不知道：照按（跟快捷鍵一樣，不能因為讀不到就全部不送）
        return False


def click(d: Any, action: Any, source: str) -> str:
    """``mouse.*``（``type = "mouse"``）：按一下滑鼠的側鍵，回傳給人看的結果。``d``＝``actions.Dispatcher``。

    從啟動器按（``source == "ui"``）而且它看得到：先收起、等它不見（游標可能就在啟動器上：側鍵會送到游標底下的
    GestureToy 自己）。游標底下是系統管理員的視窗＝沒送出（Windows 會默默丟掉，不能假裝成功）。"""
    from . import kits
    from .actions import NotSent

    which = getattr(action, "op", "")
    if which not in SIDE:
        raise PlatformError(f"不認得的滑鼠鍵：{which!r}")
    if source == "ui" and kits.launcher_showing(d.ui):
        how = kits.after_run(action, d.get_config()) if hasattr(d, "get_config") else "collapse"
        hid = getattr(d, "_hid", None)
        if hid is not None:
            hid.add(action.id)  # 沒送出（游標底下是系統管理員的視窗）：Dispatcher 叫回來（S-A，3.6）
        hide(d.ui, source, "hide" if how == "hide" else "collapse")
        time.sleep(d.hide_delay)
        hand_back(d.ui, d.platform)
    if _elevated_under(d.platform):
        raise NotSent(ELEVATED_UNDER)
    _mouse(d).click(which)
    return f"已按下滑鼠的「{SIDE[which]}」側鍵（送到游標底下的視窗）"
