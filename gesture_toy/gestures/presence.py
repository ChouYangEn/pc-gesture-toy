"""手的狀態：關／暫停／對位／接手中、手在忙、擁有權（**P1** 負責；P0 只放了契約）。

設計：docs/plans/settings-redesign.md §11（一個模型，三個狀態）、docs/plans/v040-experience.md 第 4 節（現實世界的問題）。
約定：docs/plans/v040-contract.md「P1」。

P0 放的（改名字、改預設＝改契約）：

- ``[presence]`` 的設定 :class:`PresenceConfig`（config.py 的 ``_presence`` 讀它；欄位由 P1 加、讀法由 P1 改）。
- 事件 ``presence`` 的形狀：``{"type": "presence", "state", "mode", "hand", "occupied", "edge", "reason"}``，
  值只能是 :data:`STATES`、:data:`MODES`、:data:`EDGES`；網頁的三個地方（狀態球、那條光、橫幅）只讀它（P4）。
- :func:`make`：接進 runtime 的空殼（``hooks.Extension``）。P1 在這裡實作 ``on_frame``（每一格更新狀態機）、
  ``filter_samples``（手在忙、暫停的手不給用手選與空中滑鼠）、``skip_reason``（手在忙的手勢不執行）、``public``。

這支不碰鏡頭影像、不碰平台：只看 21 個點（``HandFrame``）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..hooks import Extension

STATES = ("off", "engaged", "paused")             # 全 app 只有一個指示（§11.2）
MODES = ("", "nav", "mouse", "scroll")            # 接手中是哪一種：選｜滑鼠｜捲
EDGES = ("", "left", "right", "top", "bottom")    # 快出畫面了（§11.6）
HAND_STATES = ("present", "grace", "away", "settling")  # 每一隻手（§11.8）
MAIN_HANDS = ("right", "left")
DISENGAGE = ("fist", "none")


@dataclass(frozen=True)
class PresenceConfig:
    """``[presence]``：手離開、回來，用手選、空中滑鼠、手勢盒共用（v040-experience.md 4.11、settings-redesign.md 11.11）。"""

    main_hand: str = "right"          # right｜left：導覽／校正問一次（空中滑鼠跟它；另一隻是指令手）
    disengage: str = "fist"           # fist｜none：握拳 0.3 秒＝離開（手放下永遠算離開）
    keep_open: float = 20.0           # 手暫停之後，啟動器再開幾秒（0～600）
    edge_warning: bool = True         # 快出畫面了的預警
    face_guard: bool = True           # 手在臉附近不觸發（4.1）
    face_zone: tuple[float, float, float, float] | None = None  # 校正過才有：(x0, y0, x1, y1)，畫面的 0～1
    keyboard_line: float | None = None  # 校正過才有：這條線（畫面高度的 0～1）以下的手不接手（4.4）
    ignore_far_hands: bool = True     # 比你的手小很多的手（後面的人）不算（4.6）
    pause_in_games: bool = True       # 全螢幕遊戲時暫停全部手勢（4.10；P3 看這個）


def idle() -> dict[str, Any]:
    """還沒有手、或功能都關著時的樣子（網頁一開始就有東西可以畫）。"""
    return {"state": "off", "mode": "", "hand": None, "occupied": False, "edge": "", "reason": ""}


class PresenceExt(Extension):
    """P0 的空殼：永遠是「關」。P1 換成真的狀態機。"""

    def public(self) -> dict[str, Any]:
        return idle()


def make(rt: Any) -> Extension:
    return PresenceExt(rt)
