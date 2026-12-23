"""手的狀態：關／暫停／對位／接手中／讓位、握拳離合器、邊緣預警、擁有權、「手在忙」、拖曳寬限（**P1**）。

設計：docs/plans/settings-redesign.md §11（一個模型，三個狀態）、docs/plans/v040-experience.md 第 4 節（現實世界的問題）、
docs/plans/camera-controller.md 4.1（讓位、鍵盤帶、主手）。約定：docs/plans/v040-contract.md「P1」。

**一個模型、一個地方數「手不見多久」**：用手選（``navigator``）、空中滑鼠（``lab/air_mouse``）、手勢盒的捏、手勢都問這裡，
不再各自數。這支不碰鏡頭影像、不碰平台：只看 21 個點（:class:`HandFrame`）與 runtime 這一格的樣子（:class:`Ctx`）。

每一隻手（:class:`_Track`，:data:`HAND_STATES`）::

    away ──看到手──▶ settling ──穩 SETTLE 秒（用手選 SETTLE_NAV；不是握拳、不在最邊上、不在鍵盤帶、不是遠的手）──▶ present
      ▲                ▲   ▲                                                                  │
      │                │   └──握拳 FIST_HOLD 秒／鍵盤帶／實體滑鼠（讓位）結束了：重新對位──────┤
      └──超過寬限──── grace ◀──看不到手──────────────────────────────────────────────────────┘
                       └──寬限內回來：不重新對位（抓著東西的：接著抓／放開／太遠，見 :class:`Grace`）

整個 app 只有一個指示（``presence`` 事件，P4 畫；形狀是契約）：``state``＝off｜engaged｜paused，``mode``＝接手中的是哪一種，
``hand``＝擁有者（接手中的那隻手；別的手不能接走，:data:`OWNER_GRACE`），``occupied``＝手在忙（碰臉、大小不對、看不清楚、
快速伸手拿東西：**不觸發、游標定住，但不進暫停**），``edge``＝快出畫面了（往哪邊），``reason``＝為什麼暫停／在忙。
多的欄位：``phase``（細一點的狀態，:data:`PHASES`）、``hold``（拖曳寬限中：按著的鍵還按著，橫幅「找不到手…拖曳先停在這裡」）、
``keep_open``（暫停後 ``keep_open`` 秒內啟動器先別自己收）。

接進 runtime（:class:`PresenceExt`，``hooks.Extension``）：

- ``on_frame``：每一格更新、狀態變了才推 ``presence`` 事件；手不算數時告訴 ``HandTracker.veto``（手勢盒的捏不算「快速捏一下」）。
- ``filter_samples``：用手選、空中滑鼠拿到的手（:meth:`Presence.view`）——暫停的手拿掉、剛回來還捏著的「捏」拿掉
  （**回來絕不點**）；空中滑鼠在畫面中間跟丟時補上凍住的手（**拖曳寬限**）。
- ``skip_reason``：手在忙（碰臉、大小不對、看不清楚）、鍵盤帶、遠的手的手勢不執行（:attr:`PresenceExt.SKIP_WHY`）。

寫死、不給調（安全；跟空中滑鼠的規矩一樣）：下面「寫死的數字」那一段。
"""

from __future__ import annotations

import logging
import math
import threading
import time
from collections import deque
from dataclasses import dataclass, field, replace
from typing import Any, Mapping

from ..hooks import Extension
from .landmarks import FINGERS, INDEX_TIP, WRIST, HandFrame
from .library.poses import FIST_MAX_REACH
from .strokes import ema_weight

log = logging.getLogger(__name__)

STATES = ("off", "engaged", "paused")             # 全 app 只有一個指示（§11.2）
MODES = ("", "nav", "mouse", "scroll")            # 接手中是哪一種：選｜滑鼠｜捲
EDGES = ("", "left", "right", "top", "bottom")    # 快出畫面了（§11.6）
HAND_STATES = ("present", "grace", "away", "settling")  # 每一隻手（§11.8）
MAIN_HANDS = ("right", "left")
DISENGAGE = ("fist", "none")
HANDS = ("left", "right")
# 事件的 phase（細一點的狀態；畫面要說「對位中」「握拳了」「你在用滑鼠」時看它）
PHASES = ("off", "locked", "system", "wait", "away", "grace", "settling", "engaged", "fist", "keyboard", "far", "yield")
OCCUPIED = ("face", "size", "unsure", "reach", "jump")  # 手在忙的原因（4.1～4.4；jump＝追蹤跳走、鏡頭被動到，4.2）

# ---------------------------------------------------------------- 寫死的數字（安全；量過才改，改了測試一起改）
LOST_GRACE = 0.3      # 看不到手這麼久之內當作沒離開（追蹤閃一下）；用手選、捏的試用期也用這個
SETTLE = 0.4          # 回來要穩多久才接手（對位）：空中滑鼠（會點；打字、講話的手要靠它不點）
SETTLE_NAV = 0.25     # 用手選（工具列）的對位：0.4 時「手舉起來、停一下、捏」常常還沒對位完就捏了（那一下不算）；
                      # 回來絕不進入的是 need_release（帶著捏回來要先放開），不是這個時間（2026-12-23 偵測範圍與效能）
FIST_HOLD = 0.3       # 握拳多久算離開（離合器）
DRAG_GRACE = 1.0      # 抓著東西（拖曳、用手選的一次捏）時在畫面中間跟丟：按著、定住，最多這麼久（4.3；量過再定 0.5～1.0）
EDGE_EXIT = 0.3       # 從邊緣出去（不見之前在邊緣帶而且往外）：這麼久之後放開
REGRAB = 1.5          # 跟丟之後回來的手離不見的地方幾個手掌以內＝同一隻手、接著抓
DRAG_MAX = 30.0       # 拖曳最久按著多久（之後一定放開；研究 4.10）
EDGE_WARN = 0.08      # 畫面四周這麼寬（比例）＝快出畫面了（**只預警**：手在這一圈裡照樣對位、照樣能用；2026-12-23 以前
                      # 在這裡面不對位，畫面四周 8% 一圈的用手選、空中滑鼠都不能用＝擁有者說的「範圍越改越小」）
EDGE_BLOCK = 0.04     # 這麼寬＝已經在最邊上：不點（在這裡開始的捏不算）、還在進來（不對位）；空中滑鼠的 EDGE_BAND 是同一個數字
EDGE_HOLD = 0.4       # 預警出現後至少留這麼久（在邊上晃不要一直閃）
OUTWARD = 0.05        # 往外的速度（畫面比例／秒）至少這麼快才算「往外」
OWNER_GRACE = 0.5     # 擁有者的手離開多久，別的手才能接手（還要穩 SETTLE 秒）
OCCUPIED_CLEAR = 0.3  # 「手在忙」要連續這麼久都不成立才解除
FACE_ZONE = (0.30, 0.00, 0.70, 0.45)  # 頭的區域（畫面比例：左、上、右、下）；校正過用 [presence] face_zone
FACE_SMALL = 0.75     # 在頭的區域裡、手掌小於平常的這麼多倍＝碰臉、抓頭（手離鏡頭比操作時遠）
SIZE_BAND = (0.4, 2.5)  # 手掌超出平常的這個範圍＝太近（拿東西靠近鏡頭）或太遠；0.6～1.6 連往後靠、往前傾都擋（2026-12-23）
SLOW = 2.0            # 手掌／秒：碰臉、大小不對只在手慢的時候算（滑動經過頭的區域、往上滑時手掌變扁都很快，不是碰臉）
TELEPORT = 40.0       # 手掌／秒：一格之間手掌中心快過這個（30 fps 時一格跳 1.3 個手掌以上）＝追蹤跳到別的地方或鏡頭被動到（4.2）
LOW_SCORE = 0.35      # 模型（左右手）的可信度低於這個＝看不清楚；0.6 會把側著的手、畫面邊上的手都當成看不清楚而擋掉（2026-12-23）
FLIP_WINDOW = 1.0     # 這麼久之內左右手說反 FLIP_COUNT 次＝看不清楚
FLIP_COUNT = 2
REACH_SPEED = 4.0     # 手掌／秒：快過這個、抓握的手型、往外或往下＝伸手拿東西
FAR_HAND = 0.45       # 比你的手（現在、或 FAR_RECENT 秒內看到的）小這麼多倍＝遠的手（後面的人）；0.6 會擋到往後靠的自己（2026-12-23）
FAR_RECENT = 1.5      # 你的手離開多久之內還拿它比（擁有者離開 0.5 秒＋新的手對位 0.4 秒都在裡面）；更久＝重新認
                      # （計畫寫 30 秒；量過：每個人的手掌大小差到 2 倍、往後靠也會變小，30 秒會把你自己當成後面的人）
MEDIAN_WINDOW = 10.0  # 「這隻手平常的大小」用這一次進畫面最近多久算（姿勢慢慢變會跟上，突然變大變小才算）
STAT_EVERY = 0.2      # 手掌大小多久記一筆
STAT_MIN = 10         # 至少幾筆才拿平常的大小來比
# 講話比手畫腳（4.5）：只擋一下的手勢（不凍游標、不擋用手選——空中滑鼠一直點來點去的手跟講話的手分不開）
TALK_WINDOW = 2.5     # 一隻手：最近這麼久裡……
TALK_BEATS = 4        # ……一拍一拍動了這麼多次（慢 → 快）……
TALK_SHAPES = 3       # ……而且手型（中指、無名指、小指）換了這麼多次＝在講話，它的手勢不執行
                      # 量過（P14 的合成資料）：200 次往上滑（舉手、停住、滑）最多 3 拍或 3 次換手型，沒有兩個都到
TALK_TWO = 4.5        # 兩隻手：最近這麼久裡……
TALK_TWO_BEATS = 4    # ……兩隻都動了這麼多拍＝講話時兩手攤開停一下，不是「暫停全部手勢」
BEAT_FAST, BEAT_SLOW = 1.6, 0.8  # 手掌／秒：快過 BEAT_FAST 算一拍；要先慢到 BEAT_SLOW 以下，下一次快才算新的一拍
SHAPE_HOLD = 3        # 手型要連續這麼多格才算換了（抖一格不算）
YIELD_PX = 8.0        # 游標跟我們送的位置差超過這麼多像素＝你自己動了滑鼠（讓位）
YIELD_QUIET = 1.0     # 實體滑鼠停這麼久才接回（之後手還要穩 SETTLE 秒）
SENT_KEEP = 0.5       # 我們送出的游標位置留多久（Windows 處理 SendInput 不是同步的）
PINCH_ON = 0.35       # 握拳的判斷：拇指尖到食指尖比這個近＝捏住，不算握拳（跟 [gestures] pinch_on 的預設一樣）
# 握拳還要四個指尖都收回手掌附近（手腕到指尖 ≤ FIST_MAX_REACH 個手掌，跟手勢庫的「握拳」同一個數字）：只看「手指沒伸直」的話，
# 放鬆、半彎的手（捏之前、講話時最常見的手）也算握拳，0.3 秒就把用手選暫停（2026-12-23：快速捏一下的範圍 86% → 4%）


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
    palm: float | None = None         # 校正過才有（P12）：你平常的手掌多大（畫面高度）；一隻手剛進畫面、還沒有自己的中位數時，
                                      # 「碰臉」拿它比（手直接伸到下巴、托腮的那一下）
    ignore_far_hands: bool = True     # 比你的手小很多的手（後面的人）不算（4.6）
    pause_in_games: bool = True       # 全螢幕遊戲時暫停全部手勢（4.10；P3 看這個）


def idle() -> dict[str, Any]:
    """還沒有手、或功能都關著時的樣子（網頁一開始就有東西可以畫）。"""
    return {"state": "off", "mode": "", "hand": None, "occupied": False, "edge": "", "reason": ""}


# ---------------------------------------------------------------- 小工具（navigator 也用：同一套數字、同一個判斷）

def leaving(points: tuple[tuple[float, float], ...], vel: tuple[float, float]) -> str:
    """快出畫面了嗎？``points``＝手上要看的點（正規化座標：手掌中心、食指尖）、``vel``＝手掌中心的速度（畫面比例／秒）。
    回傳哪一邊（:data:`EDGES`）：在 :data:`EDGE_BLOCK` 以內＝已經在最邊上；在 :data:`EDGE_WARN` 以內而且正在往那邊走。"""
    best = ("", math.inf, 0.0)
    for x, y in points:
        for name, dist, out in (("left", x, -vel[0]), ("right", 1.0 - x, vel[0]),
                                ("top", y, -vel[1]), ("bottom", 1.0 - y, vel[1])):
            if dist < best[1]:
                best = (name, dist, out)
    name, dist, out = best
    if dist < EDGE_BLOCK or (dist < EDGE_WARN and out > OUTWARD):
        return name
    return ""


def fist_reach(f: HandFrame) -> float:
    """四個指尖離手腕最遠的那一個（手掌的倍數）：握拳約 0.7～0.9、放鬆半彎的手 1.2～1.6、張開 1.7～2.0。"""
    w = f.p(WRIST)
    size = max(f.palm_size, 1e-4)
    return max(math.dist(w, f.p(FINGERS[n][3])) for n in FINGERS) / size


def nearest_edge(points: tuple[tuple[float, float], ...]) -> str:
    """這幾個點最靠近畫面的哪一邊（:data:`EDGES` 之一，不含 ""）。"""
    best = ("", math.inf)
    for x, y in points:
        for name, dist in (("left", x), ("right", 1.0 - x), ("top", y), ("bottom", 1.0 - y)):
            if dist < best[1]:
                best = (name, dist)
    return best[0]


def edge_distance(points: tuple[tuple[float, float], ...]) -> float:
    """這幾個點離畫面邊最近多少（比例）。"""
    return min(min(x, y, 1.0 - x, 1.0 - y) for x, y in points)


@dataclass
class Grace:
    """一隻手跟丟（或在忙）的這一段：從什麼時候、在哪裡、多大、是不是從邊緣出去的、這一段裡有沒有抓著東西（4.3）。

    抓著東西（拖曳、用手選的一次捏）時：在畫面中間跟丟＝按著、定住，最多 :data:`DRAG_GRACE` 秒；從邊緣出去＝:data:`EDGE_EXIT` 秒；
    沒抓著東西＝:data:`LOST_GRACE`。回來的時候 :meth:`back` 說接著抓、放開、還是太遠。"""

    since: float
    at: tuple[float, float]           # 不見之前最後的手掌中心（畫面高度單位）
    palm: float
    out: bool = False                 # 不見之前在邊緣帶而且往外＝手走了
    held: bool = False                # 現在還抓著東西（放開了——例如 Esc——就回到 LOST_GRACE）
    grabbed: bool = False             # 這一段裡抓過東西（寬限到了才放開的：畫面說「在這裡放開了」）

    @property
    def limit(self) -> float:
        if not self.held:
            return LOST_GRACE
        return EDGE_EXIT if self.out else DRAG_GRACE

    def expired(self, t: float) -> bool:
        return t - self.since > self.limit

    def back(self, at: tuple[float, float], palm: float, pinching: bool) -> str:
        """回來了：``regrab``＝還捏著、離不見的地方 ≤ :data:`REGRAB` 個手掌（接著抓，不跳）；``release``＝沒捏著
        （在定住的地方放開＝拖到那裡放下）；``far``＝離太遠（可能是另一隻手：先在定住的地方放開，再照一般的回來流程對位）。"""
        d = math.hypot(at[0] - self.at[0], at[1] - self.at[1]) / max(self.palm, palm, 1e-3)
        if d > REGRAB:
            return "far"
        return "regrab" if pinching else "release"


@dataclass(frozen=True)
class Ctx:
    """runtime 這一格的樣子（presence 不 import runtime：:class:`PresenceExt` 每一格填這個；測試直接造）。"""

    mode: str = ""                    # 對外的 mode（MODES）：接手中是哪一種；"" ＝沒有連續的控制開著（指示是「關」）
    consumer: str = ""                # 誰拿手的樣子：mouse（空中滑鼠）｜nav（用手選，含收起時捏住展開）｜""
    camera: bool = True
    locked: bool = False              # 暫停全部手勢（手勢鎖）
    holding: str | None = None        # 哪隻手正抓著東西：空中滑鼠拖曳中、用手選的一次捏進行中
    pressing: str | None = None       # 空中滑鼠：哪隻手的點擊還沒送出（捏著還沒變成拖曳、或等 0.1 秒的那一下）
    allowed: tuple[str, ...] = HANDS  # 連續的控制可以用哪幾隻手（[air_mouse] hand／[navigation] hand）
    switchable: bool = True           # 擁有者離開之後別的手可以接手（空中滑鼠 hand = "any"；用手選永遠可以）
    pinching: frozenset = frozenset()  # 這一格捏著的手（HandTracker 的判斷：跟畫面上畫的一樣）
    armed: frozenset = frozenset()    # 準備好了（武裝、剛滑完在冷卻）的手：快速移動是滑動，不是伸手拿東西
    ready: frozenset = frozenset()    # 準備好了、還沒滑的手（走掉的時候要叫手勢庫把它丟掉）
    flips: Mapping[str, int] = field(default_factory=dict)  # 最近 FLIP_WINDOW 秒左右手說反幾次
    physical: bool = False            # 這一格看到你自己動了滑鼠（只有空中滑鼠開著時量）
    stopped: str = ""                 # 剛剛被明確停掉的原因（Esc、雙手張開…）：off 的 reason
    system: str = ""                  # 系統暫停了全部（P3：session｜secure｜game）：不是手離開——不寬限、不算「放開了」


@dataclass
class _Track:
    """一隻手。"""

    name: str
    phase: str = "away"               # HAND_STATES
    prev: str = "settling"            # 進 grace 之前是哪一個（寬限內回來就回到它）
    since: float = 0.0                # settling：從什麼時候開始穩
    last_t: float = -math.inf         # 最後看到的時間
    at: tuple[float, float] = (0.0, 0.0)    # 手掌中心（畫面高度單位）
    norm: tuple[float, float] = (0.5, 0.5)  # 手掌中心（正規化座標）
    tip: tuple[float, float] = (0.5, 0.5)   # 食指尖（正規化座標）
    palm: float = 0.0
    vel: tuple[float, float] = (0.0, 0.0)   # 手掌中心的速度（畫面比例／秒）
    speed: float = 0.0                # 手掌／秒
    lapse: Grace | None = None        # 跟丟（或在忙）的這一段
    verdict: str = ""                 # 這一格剛回來：regrab｜release｜far（給 view）
    fist_since: float | None = None
    clutched: bool = False            # 握拳離開了
    keyboard: bool = False            # 在鍵盤帶以下
    far: bool = False                 # 遠的手（後面的人）
    far_ref: float | None = None      # 這隻手進畫面的時候，你的手（FAR_RECENT 秒內）最大多大
    accepted: bool = False            # 這一次進畫面已經認定是你的手（之後變小也不算遠的手：往後靠）
    occupied: str = ""                # 手在忙（OCCUPIED 之一；有遲滯）
    clear_since: float | None = None  # 原因都不成立從什麼時候開始（滿 OCCUPIED_CLEAR 才解除）
    need_release: bool = False        # 剛回來還捏著（或在最邊上開始捏）：放開之前「捏」都不算
    reanchor: bool = False            # 拖曳中跟丟、回來離太遠：空中滑鼠要整個重新對位（對位期間不給它這隻手）
    released: bool = False            # 寬限到了才放開的（畫面說「拖曳在這裡放開了」）
    pinching: bool = False            # 上一格捏著嗎
    drag_since: float | None = None   # 這一次拖曳從什麼時候開始（DRAG_MAX）
    good: Any = None                  # 最後一個能用的樣子（HandSample；凍住的手用它）
    beats: deque = field(default_factory=deque)   # 最近一拍一拍的時間（講話）
    shapes: deque = field(default_factory=deque)  # 最近手型換了的時間
    slow: bool = True                 # 上一拍之後慢下來了（下一次快＝新的一拍）
    shape: int = -1                   # 現在的手型（伸直的手指數；穩住 SHAPE_HOLD 格才換）
    shape_new: int = -1
    shape_n: int = 0
    ready: bool = False               # 最後看到的時候準備好了（武裝）
    jump: float = 0.0                 # 這一格手掌中心跳多快（手掌／秒，跟上一格比）
    rebase: bool = False              # 在忙的那一段剛結束：空中滑鼠從這裡重新算相對位移（游標定在原地，不追手在忙時走的路）
    palms: deque = field(default_factory=deque)  # 這一次進畫面的手掌大小（t, 手掌）：「這隻手平常多大」
    stat_t: float = -math.inf
    median: float | None = None

    @property
    def blocked(self) -> str:
        """這隻手現在不能接手的原因（握拳、鍵盤帶、遠的手）；"" ＝可以。"""
        return "fist" if self.clutched else "keyboard" if self.keyboard else "far" if self.far else ""


class Presence:
    """純 Python 的狀態機（``tests/test_presence.py`` 用合成的手測）。執行緒：呼叫的人負責（:class:`PresenceExt` 拿自己的鎖）。"""

    def __init__(self, cfg: PresenceConfig | None = None) -> None:
        self.cfg = cfg or PresenceConfig()
        self.tracks = {h: _Track(h) for h in HANDS}
        self.owner: str | None = None
        self.mode = ""
        self.consumer = ""
        self.state = "off"
        self.phase = "off"
        self.reason = ""
        self.edge = ""
        self.hold = False
        self._edge_until = -math.inf
        self.engaged_once = False          # 這個 mode 裡接手過了（之後手不見＝lost；還沒＝wait）
        self.paused_at: float | None = None
        self.yielded = False
        self._quiet_since: float | None = None
        self._stats: deque[tuple[float, float]] = deque()  # (t, 手掌)：認定是你的、在畫面裡、不在忙的手
        self.ref: float | None = None      # 最近 FAR_RECENT 秒你的手最大多大（遠的手跟它比）
        self.drop_arming: list[str] = []   # 這一格要丟掉準備（武裝）的手：準備好了才走掉、開始在忙
        self.system = ""                   # 上一格系統暫停的原因（P3）
        self.t = 0.0

    def set_config(self, cfg: PresenceConfig) -> None:
        self.cfg = cfg

    # ------------------------------------------------------------ 每一格

    def update(self, t: float, frames: Mapping[str, HandFrame], ctx: Ctx) -> None:
        """一格：每隻手的狀態、擁有者、讓位、整體的狀態。``frames``＝看到的手（沒看到的不放）。"""
        self.t = t
        self.drop_arming = []
        if ctx.mode != self.mode:
            self.engaged_once = False
        self.mode, self.consumer = ctx.mode, ctx.consumer
        for h in HANDS:
            self._step(t, self.tracks[h], frames.get(h), ctx)
        if self.system and not ctx.system:  # 系統的暫停結束了（遊戲關了、安全畫面走了、解鎖）：還在的手重新對位
            for tr in self.tracks.values():
                if tr.phase in ("present", "settling", "grace"):
                    self._enter(t, tr, tr.pinching)
        self.system = ctx.system
        self._stat(t)
        self._yield(t, ctx)
        self._pick_owner(t, ctx)
        self._derive(t, ctx)

    def _step(self, t: float, tr: _Track, f: HandFrame | None, ctx: Ctx) -> None:
        tr.verdict = ""
        holding = ctx.holding == tr.name and not ctx.system  # 系統暫停時沒有東西抓著（P3 已經拿掉了手）
        if f is None:
            self._missing(t, tr, holding)
            return
        # ---- 幾何（一格只算一次）
        cx, cy = f.palm_center
        palm = max(f.palm_size, 1e-4)
        dt = t - tr.last_t
        tr.jump = math.hypot(cx - tr.at[0], cy - tr.at[1]) / palm / dt if 0 < dt <= 0.1 and tr.palm > 0 else 0.0
        if 0 < dt <= LOST_GRACE and tr.palm > 0:
            k = ema_weight(0.5, dt)
            vx, vy = (cx / f.aspect - tr.norm[0]) / dt, (cy - tr.norm[1]) / dt
            tr.vel = (k * vx + (1 - k) * tr.vel[0], k * vy + (1 - k) * tr.vel[1])
            tr.speed = k * (math.hypot(cx - tr.at[0], cy - tr.at[1]) / dt / palm) + (1 - k) * tr.speed
        else:
            tr.vel, tr.speed = (0.0, 0.0), 0.0
        tr.at, tr.norm, tr.palm = (cx, cy), (cx / f.aspect, cy), palm
        tr.tip = f.points[INDEX_TIP]
        tr.last_t = t
        tr.ready = tr.name in ctx.ready
        pinching = tr.name in ctx.pinching
        started = pinching and not tr.pinching
        tr.pinching = pinching
        if not pinching:
            tr.need_release = False
        ext = {n: f.finger_extended(n) for n in FINGERS}
        curled = sum(not v for v in ext.values())
        self._rhythm(t, tr, ext["middle"] + ext["ring"] + ext["pinky"])  # 手型不看食指：捏一下、指一下不算換手型
        # ---- 握拳（四指全收、不是捏住；捏的時候另外三指是鬆的）、鍵盤帶、遠的手
        # 握拳：四指收起、不是捏。用手選另外要指尖都收回手掌附近（真的拳頭）：放鬆半彎的手是捏之前最常見的手，
        # 2026-12-23 以前它也算握拳，快速捏一下的範圍 86% → 4%。空中滑鼠照舊（四指收起就算）：打字、講話、拿東西的手
        # 都是四指收起，算「離開」才不會點（tests/test_everyday.py 的 A4）
        fist_like = curled == 4 and not pinching and f.pinch_ratio > PINCH_ON
        if fist_like and (ctx.consumer == "mouse" or fist_reach(f) <= FIST_MAX_REACH):
            tr.fist_since = t if tr.fist_since is None else tr.fist_since
        else:
            tr.fist_since = None
        was_blocked = tr.blocked if tr.phase != "away" else ""
        tr.clutched = (self.cfg.disengage == "fist" and tr.fist_since is not None
                       and (tr.clutched or t - tr.fist_since >= FIST_HOLD))
        line = self.cfg.keyboard_line
        tr.keyboard = line is not None and tr.norm[1] > line
        if tr.phase == "away":
            tr.far_ref = self.ref  # 進畫面那一刻你的手多大（之後不變：你的手走了，它還是那隻小手）
        if not tr.accepted:
            tr.far = bool(self.cfg.ignore_far_hands and tr.far_ref and palm < FAR_HAND * tr.far_ref)
        # ---- 狀態
        if tr.phase == "away":
            self._enter(t, tr, pinching)
        elif tr.phase == "grace":
            tr.phase = tr.prev
            if not tr.occupied:
                self._available_again(t, tr, holding, pinching, busy=False)
        # ---- 手在忙（有遲滯：原因都不成立 OCCUPIED_CLEAR 秒才解除；這一段跟跟丟一樣算一段 Grace）
        raw = self._busy(tr, f, ctx, curled)
        if raw:
            if not tr.occupied and tr.lapse is None:
                tr.lapse = Grace(t, tr.at, tr.palm, False, holding, holding)
            if not tr.occupied and tr.ready:
                self.drop_arming.append(tr.name)  # 在忙：準備好的滑動丟掉（4.1）
            tr.occupied, tr.clear_since = raw, None
        elif tr.occupied:
            tr.clear_since = t if tr.clear_since is None else tr.clear_since
            if t - tr.clear_since >= OCCUPIED_CLEAR:
                tr.occupied, tr.clear_since = "", None
                self._available_again(t, tr, holding, pinching, busy=True)
        if tr.occupied and tr.lapse is not None:
            tr.lapse.held = holding
            tr.lapse.grabbed = tr.lapse.grabbed or holding
        if tr.blocked:
            if tr.phase in ("present", "settling"):
                tr.phase, tr.since = "settling", t
            tr.lapse, tr.occupied, tr.clear_since = None, "", None
        elif was_blocked:
            self._enter(t, tr, pinching)  # 張開了、離開鍵盤帶了：重新對位（還捏著的要先放開）
        if tr.phase == "settling":
            if edge_distance((tr.norm,)) < EDGE_BLOCK and (ctx.consumer == "mouse" or nearest_edge((tr.norm,)) == "bottom"):
                # 手掌中心在最邊上：還在進來（或要出去），不對位——空中滑鼠四邊都這樣；用手選只有下緣（鍵盤、桌上的手），
                # 左、右、上的最邊上照常對位（2026-12-23：左右兩欄的快速捏一下全部做不到）。預警帶 EDGE_WARN 只預警，不擋
                tr.since = t
            elif t - tr.since >= (SETTLE if ctx.consumer == "mouse" else SETTLE_NAV):
                tr.phase, tr.reanchor, tr.released = "present", False, False
                tr.accepted = True
        # 對位中開始的捏不算（正在進來）；在最邊上開始的捏：空中滑鼠（點擊）四邊都不算，用手選只有下緣不算（鍵盤、桌上的手；
        # 2026-12-23 以前四邊都擋：指尖在畫面最邊上的快速捏一下全部被擋，左右兩欄、最上面一列都不能用）
        at_edge = edge_distance((tr.norm, tr.tip)) < EDGE_BLOCK and (
            ctx.consumer == "mouse" or nearest_edge((tr.norm, tr.tip)) == "bottom")  # 下緣＝鍵盤、桌上的手
        if started and (tr.phase != "present" or at_edge):
            tr.need_release = True  # 放開再捏

    def _missing(self, t: float, tr: _Track, holding: bool) -> None:
        if tr.phase == "away":
            return
        out = bool(leaving((tr.norm, tr.tip), tr.vel))
        if tr.lapse is None:  # 從最後看到的那一格算（影格稀疏、隔很久才來一格也不會多等）
            tr.lapse = Grace(min(t, tr.last_t), tr.at, tr.palm, out, holding)
        else:  # 在忙的時候不見了：同一段
            tr.lapse.out = tr.lapse.out or out
        tr.lapse.held = holding
        tr.lapse.grabbed = tr.lapse.grabbed or holding
        if tr.phase != "grace":
            tr.prev, tr.phase = tr.phase, "grace"
        if tr.lapse.expired(t):
            self._gone(tr)

    def _gone(self, tr: _Track) -> None:
        """手走了（超過寬限）：放掉這隻手的一切；抓著東西的話，畫面說「在這裡放開了」。走的時候準備好了的滑動也丟掉
        （:attr:`drop_arming`：叫手勢庫作廢這隻手的武裝，11.4「準備好的滑動：丟掉、要重新準備」；手勢庫自己會留到 arm_window）。"""
        held = tr.lapse is not None and tr.lapse.grabbed
        if tr.phase != "away" and tr.ready:
            self.drop_arming.append(tr.name)
        tr.ready = False
        tr.phase, tr.lapse = "away", None
        tr.fist_since, tr.clutched, tr.keyboard, tr.need_release = None, False, False, False
        tr.occupied, tr.clear_since, tr.good = "", None, None
        tr.accepted, tr.reanchor, tr.pinching, tr.drag_since = False, False, False, None
        tr.palms.clear()
        tr.median, tr.stat_t = None, -math.inf
        tr.beats.clear()
        tr.shapes.clear()
        tr.slow, tr.shape, tr.shape_new, tr.shape_n = True, -1, -1, 0
        tr.released = held

    def _enter(self, t: float, tr: _Track, pinching: bool) -> None:
        """（重新）進畫面：先對位 SETTLE 秒；還捏著的要先放開才算（**回來絕不點**）。"""
        tr.phase, tr.since = "settling", t
        tr.need_release = pinching
        tr.lapse = None

    def _available_again(self, t: float, tr: _Track, holding: bool, pinching: bool, busy: bool) -> None:
        """跟丟（或在忙）的那一段結束了。抓著東西的：看回來的手（接著抓／放開／太遠）；其他的：還捏著就要先放開；
        在忙（``busy``）結束的：游標從定住的地方相對接續（追蹤閃一下的不用：手的位移照樣是游標的位移）。"""
        lapse, tr.lapse = tr.lapse, None
        if lapse is None:
            return
        if holding:
            tr.verdict = lapse.back(tr.at, tr.palm, pinching)
            if tr.verdict == "far":
                self._enter(t, tr, pinching)
                tr.reanchor = True
            return
        if pinching:
            tr.need_release = True
        tr.rebase = busy

    def _rhythm(self, t: float, tr: _Track, shape: int) -> None:
        """講話的手（4.5）：一拍一拍地動、一直換手型。記下最近的「拍」與「換手型」。"""
        if tr.speed >= BEAT_FAST and tr.slow:
            tr.beats.append(t)
            tr.slow = False
        elif tr.speed <= BEAT_SLOW:
            tr.slow = True
        if shape == tr.shape:
            tr.shape_n = 0
        elif shape == tr.shape_new:
            tr.shape_n += 1
            if tr.shape_n >= SHAPE_HOLD:
                if tr.shape >= 0:
                    tr.shapes.append(t)
                tr.shape, tr.shape_n = shape, 0
        else:
            tr.shape_new, tr.shape_n = shape, 1
            if tr.shape < 0:
                tr.shape = shape
        for q in (tr.beats, tr.shapes):
            while q and t - q[0] > max(TALK_WINDOW, TALK_TWO):
                q.popleft()

    def _recent(self, q: deque, window: float) -> int:
        return sum(1 for x in q if self.t - x <= window)

    def talking(self, hand: str | None) -> bool:
        """這隻手（``None``＝兩隻手）正在講話比手畫腳。"""
        if hand in HANDS:
            tr = self.tracks[hand]
            return (tr.phase != "away" and self._recent(tr.beats, TALK_WINDOW) >= TALK_BEATS
                    and self._recent(tr.shapes, TALK_WINDOW) >= TALK_SHAPES)
        both = [tr for tr in self.tracks.values() if tr.phase != "away"]
        return len(both) == 2 and all(self._recent(tr.beats, TALK_TWO) >= TALK_TWO_BEATS for tr in both)

    def _busy(self, tr: _Track, f: HandFrame, ctx: Ctx, curled: int) -> str:
        """手在忙（4.1～4.4）：碰臉、大小不對、看不清楚、快速伸手拿東西。回傳原因（:data:`OCCUPIED`）或 ""。
        「平常多大」是這隻手這一次進畫面的中位數（換一個人、換姿勢回來都重新算）；碰臉、大小不對只在手慢的時候算。"""
        cfg, med = self.cfg, tr.median
        x, y = tr.norm
        slow = tr.speed < SLOW
        if cfg.face_guard and cfg.face_zone and slow:  # 只在校正過、知道臉在哪裡時才擋：預設的區域會把畫面上半部中間（往上滑的終點）擋掉
            x0, y0, x1, y1 = cfg.face_zone
            ref = med or cfg.palm  # 這一次進畫面還沒有自己的中位數：拿校正量的「平常」比（P12；沒校正＝照舊）
            if x0 <= x <= x1 and y0 <= y <= y1 and ((ref and tr.palm < FACE_SMALL * ref) or f.score < LOW_SCORE):
                return "face"
        if slow and med and tr.accepted and not SIZE_BAND[0] * med <= tr.palm <= SIZE_BAND[1] * med:
            return "size"
        if f.score < LOW_SCORE or ctx.flips.get(tr.name, 0) >= FLIP_COUNT:
            return "unsure"
        if tr.jump > TELEPORT:
            return "jump"
        if tr.speed > REACH_SPEED and curled >= 3 and tr.name not in ctx.pinching and tr.name not in ctx.armed:
            vx, vy = tr.vel
            if vy > abs(vx) * 0.5 or (vx * (x - 0.5) > 0 and abs(vx) > abs(vy)):
                return "reach"  # 往下（伸向桌上的杯子、手機）或往旁邊出去；往上是把手舉進畫面，不算
        return ""

    def _stat(self, t: float) -> None:
        """手掌大小：每一隻手這一次進畫面的中位數（大小不對、碰臉跟它比），與最近 FAR_RECENT 秒你的手最大多大（遠的手跟它比）。
        只記認定是你的、在畫面裡、不在忙的手。"""
        good = [tr for tr in self.tracks.values()
                if tr.phase == "present" and tr.accepted and not tr.blocked
                and (not tr.occupied or (tr.occupied == "face" and tr.median is None and self.cfg.palm))]
        # ↑ 校正過的「平常」只是起點：手一直在頭的區域裡也照樣記，2 秒後這隻手有了自己的中位數就照它（P12；
        #   不然往後躺著用、手在頭的區域裡的人會一直被當成在碰臉）
        for tr in good:
            if t - tr.stat_t >= STAT_EVERY:
                tr.stat_t = t
                tr.palms.append((t, tr.palm))
                while tr.palms and t - tr.palms[0][0] > MEDIAN_WINDOW:
                    tr.palms.popleft()
                vals = sorted(p for _, p in tr.palms)
                tr.median = vals[len(vals) // 2] if len(vals) >= STAT_MIN else None
        if good:
            self._stats.append((t, max(tr.palm for tr in good)))
        while self._stats and t - self._stats[0][0] > FAR_RECENT:
            self._stats.popleft()
        self.ref = max((p for _, p in self._stats), default=None)

    def _yield(self, t: float, ctx: Ctx) -> None:
        """讓位：你自己動了滑鼠＝空中滑鼠先讓開（放開按著的鍵）；實體滑鼠停 YIELD_QUIET 秒、手再穩 SETTLE 秒才接回。"""
        if ctx.consumer != "mouse":
            self.yielded, self._quiet_since = False, None
            return
        if ctx.physical:
            if not self.yielded:
                log.info("空中滑鼠讓位：你在用滑鼠")
            self.yielded, self._quiet_since = True, t
            return
        if self.yielded and self._quiet_since is not None and t - self._quiet_since >= YIELD_QUIET:
            self.yielded, self._quiet_since = False, None
            for tr in self.tracks.values():
                if tr.phase in ("present", "settling"):
                    self._enter(t, tr, tr.pinching)  # 接回之前手要再穩一次

    def _usable(self, h: str, ctx: Ctx) -> bool:
        tr = self.tracks[h]
        return h in ctx.allowed and tr.phase != "away" and not tr.far

    def _pick_owner(self, t: float, ctx: Ctx) -> None:
        """擁有者＝接手中的那隻手。別的手不能接走：擁有者離開 OWNER_GRACE 秒以上（而且設定是兩手都可以）、
        新的手對位完才換（4.6、11.9 第 6 條）。兩隻手都可以的時候 ``main_hand`` 優先（4.9）。"""
        if not ctx.mode and not ctx.consumer:
            self.owner = None
            return
        if ctx.holding in HANDS:
            self.owner = ctx.holding
            return
        o = self.owner
        if o is not None and (o not in ctx.allowed or self.tracks[o].far):
            o = None
        if o is not None and self.tracks[o].phase == "away":
            others = [h for h in HANDS if h != o and self._usable(h, ctx)]
            if t - self.tracks[o].last_t <= OWNER_GRACE or not ctx.switchable or not others:
                self.owner = o  # 先等它（暫停中）；只准這隻手、或沒有別的手可以接
                return
            o = None
        if o is None:
            main = self.cfg.main_hand
            cands = [h for h in (main, "left" if main == "right" else "right") if self._usable(h, ctx)]
            ready = [h for h in cands if self.tracks[h].phase == "present"]
            o = (ready or cands or [None])[0]
        self.owner = o

    def _derive(self, t: float, ctx: Ctx) -> None:
        before = self.state
        hold = False
        edge = ""
        if not ctx.camera:
            state, phase, reason = "off", "off", "camera"
        elif ctx.locked:
            state, phase, reason = "paused", "locked", "locked"
        elif ctx.system:
            state, phase, reason = "paused", "system", ctx.system
        elif not ctx.mode:
            state, phase, reason = "off", "off", ctx.stopped
        else:
            o = self.owner
            tr = self.tracks[o] if o else None
            if tr is None:
                state, phase, reason = ("paused", "away", "lost") if self.engaged_once else ("paused", "wait", "wait")
            elif ctx.consumer == "mouse" and self.yielded:
                state, phase, reason = "paused", "yield", "yield"
            elif tr.blocked:
                state, phase, reason = "paused", tr.blocked, tr.blocked
            elif tr.phase == "away":
                state, phase, reason = "paused", "away", "released" if tr.released else "lost"
            elif tr.phase == "settling" or (tr.phase == "grace" and tr.prev == "settling"):
                state, phase, reason = "paused", "settling", "settling"
            else:
                state, phase, reason = "engaged", "grace" if tr.phase == "grace" else "engaged", tr.occupied
                hold = ctx.holding == o and (tr.phase == "grace" or bool(tr.occupied))
                if self.cfg.edge_warning and tr.phase == "present":
                    edge = leaving((tr.norm, tr.tip), tr.vel)
        if edge:  # 預警留一下（在邊上晃不要一直閃）
            self._edge_until = t + EDGE_HOLD
            self.edge = edge
        elif t >= self._edge_until or state != "engaged":
            self.edge = ""
        if state == "engaged":
            self.engaged_once = True
            self.paused_at = None
        elif state == "paused" and before == "engaged":
            self.paused_at = t
        elif state != "paused":
            self.paused_at = None
        self.state, self.phase, self.reason, self.hold = state, phase, reason, hold

    # ------------------------------------------------------------ 給用手選、空中滑鼠（filter_samples）

    def view(self, t: float, samples: Mapping[str, Any], ctx: Ctx, air: Any = None) -> dict:
        """用手選、空中滑鼠這一格拿到的手（``navigator.HandSample``）：

        - 用手選：握拳、鍵盤帶、遠的手＝``paused``（那一次捏結束、不進入）；手在忙＝拿掉（它自己的寬限會接著那一次捏）；
          剛回來、對位中、還捏著（要先放開）的手：「捏」拿掉（**回來絕不點**）。
        - 空中滑鼠：只給擁有者（:meth:`_view_mouse`）。
        """
        if ctx.system:
            return {}  # 系統暫停（P3 的 filter_samples 也會拿掉）：不補凍住的手、不寬限
        if ctx.consumer == "mouse":
            return self._view_mouse(t, samples, ctx, air)
        out: dict = {}
        for h, smp in samples.items():
            tr = self.tracks.get(h)
            if tr is None:
                continue
            if tr.blocked:
                out[h] = replace(smp, pinching=False, middle_pinch=False, paused=tr.blocked)
            elif tr.occupied:
                continue
            elif tr.phase == "settling" or tr.need_release:
                out[h] = replace(smp, pinching=False, middle_pinch=False)
            else:
                out[h] = smp
        return out

    def _view_mouse(self, t: float, samples: Mapping[str, Any], ctx: Ctx, air: Any) -> dict:
        """空中滑鼠只拿擁有者這隻手：

        - 暫停（離開、握拳、鍵盤帶、讓位、遠的手）＝拿掉（空中滑鼠同一格放開按著的鍵、取消還沒送出的點擊）；
        - 跟丟、手在忙＝**凍住的手**（游標定住）：拖曳中照樣按著，最多 :data:`DRAG_GRACE` 秒（從邊緣出去 :data:`EDGE_EXIT` 秒），
          時間到了拿掉＝在定住的地方放開；點擊還沒送出的先拿掉一格＝取消（看不到手的時候不點）；
        - 跟丟之後捏著回來、離得不遠＝接著拖（從回來的位置、現在的游標重新算位移：不跳）；離太遠＝先放開、整個重新對位；
        - 對位中、還捏著（要先放開）＝「捏」拿掉。
        """
        o = self.owner
        if o is None:
            return {}
        tr = self.tracks[o]
        smp = samples.get(o)
        if self.yielded or tr.blocked or tr.phase == "away" or (tr.reanchor and tr.phase == "settling"):
            tr.drag_since = None
            return {}
        holding = ctx.holding == o
        if holding:
            tr.drag_since = t if tr.drag_since is None else tr.drag_since
            if t - tr.drag_since > DRAG_MAX:
                log.info("拖曳按太久了（%.0f 秒）：先放開", DRAG_MAX)
                tr.drag_since, tr.need_release = None, True
                return {}  # 拿掉一格＝空中滑鼠放開
        else:
            tr.drag_since = None
        if smp is not None and not tr.occupied:
            tr.good = smp
            if air is not None and tr.verdict == "regrab":
                _air_regrab(air, smp, t)
            elif air is not None and tr.rebase:
                _air_rebase(air, smp, t)
            tr.rebase = False
            if tr.phase == "settling":  # 對位中：空中滑鼠不動、不點（它自己不再數對位，P2）
                return {o: replace(smp, pinching=False, middle_pinch=False, paused="settling")}
            if tr.need_release:
                return {o: replace(smp, pinching=False, middle_pinch=False)}
            return {o: smp}
        # 看不到手（寬限內）或手在忙：凍住
        lapse, last = tr.lapse, tr.good
        if lapse is None or last is None or (tr.phase == "grace" and tr.prev == "settling"):
            return {}  # 對位中跟丟：還沒接手，沒有東西要凍住
        if holding:
            if lapse.expired(t):
                tr.released = True
                tr.need_release = smp is not None
                return {}  # 寬限到了：拿掉＝空中滑鼠在定住的地方放開
            return {o: _frozen(last, pinching=True)}
        if ctx.pressing == o:
            return {}  # 點擊還沒送出：看不到手（或在忙）就取消
        return {o: _frozen(last, pinching=False)}

    # ------------------------------------------------------------ 手勢（skip_reason）、手勢盒

    def skip(self, hand: str | None) -> str | None:
        """這隻手的手勢現在不該執行的原因（:attr:`PresenceExt.SKIP_WHY` 的 code）；None＝照常。
        雙手手勢（``hand`` 是 None）只在兩隻手都在講話時擋（講話時兩手攤開停一下≠暫停手勢）；空中滑鼠的「雙手張開＝停」
        在 runtime 裡、不經過這裡，永遠有效。
        「快速伸手」不擋一下的手勢（滑動要先準備好，伸手時手勢庫本來就不會觸發；只擋游標與捏）。
        遠的手：一下的手勢只在**同時**有一隻認定是你的、比它大很多的手時擋（兩人入鏡）；接手（游標、用手選）照最近
        FAR_RECENT 秒你的手擋（擁有者剛離開，後面的人接不走）。"""
        if hand not in HANDS:  # 雙手手勢：兩隻手都剛在講話（兩手攤開停一下）才擋；其他一律照常
            return "talk" if self.talking(None) else None
        tr = self.tracks.get(hand or "")
        if tr is None or tr.phase == "away":
            return None
        if self.cfg.ignore_far_hands and any(
                o is not tr and o.phase != "away" and o.accepted and not o.far and tr.palm < FAR_HAND * o.palm
                for o in self.tracks.values()):
            return "far_hand"
        if tr.keyboard:
            return "keyboard"
        if self.talking(hand):
            return "talk"
        return {"face": "face", "size": "hand_size", "unsure": "unsure"}.get(tr.occupied)

    def not_ready(self, hand: str) -> str:
        """這隻手現在的捏算不算數（手勢盒）：剛回來、在忙、握拳、鍵盤帶、遠的手、還要先放開＝不算（回傳原因）。"""
        tr = self.tracks.get(hand)
        if tr is None or tr.phase == "away":
            return "away"
        if tr.blocked:
            return tr.blocked
        if tr.occupied:
            return tr.occupied
        if tr.phase == "settling" or tr.need_release or (tr.phase == "grace" and tr.prev == "settling"):
            return "settling"
        return ""

    # ------------------------------------------------------------ 給網頁

    def keeps_open(self, t: float | None = None) -> bool:
        """用手選暫停之後 ``keep_open`` 秒內啟動器先別自己收（手回來、滑鼠、鍵盤之前；11.4）。P3／P4 收起之前問它。"""
        t = self.t if t is None else t
        return (self.state == "paused" and self.paused_at is not None and self.mode == "nav"
                and t - self.paused_at < self.cfg.keep_open)

    def public(self) -> dict[str, Any]:
        off = self.state == "off"
        o = None if off else self.owner
        tr = self.tracks.get(o or "")
        return {"state": self.state, "mode": "" if off else self.mode, "hand": o,
                "occupied": bool(self.state == "engaged" and tr is not None and tr.occupied),
                "edge": self.edge, "reason": self.reason, "phase": self.phase, "hold": self.hold,
                "keep_open": self.keeps_open()}

    def set_off(self, reason: str) -> None:
        """鏡頭關了：沒有手會回來（「暫停」會騙人）。"""
        for tr in self.tracks.values():
            self._gone(tr)
            tr.released = False
        self.owner = None
        self.state, self.phase, self.reason, self.edge, self.hold = "off", "off", reason, "", False
        self.paused_at = None


def _frozen(smp: Any, pinching: bool) -> Any:
    """凍住的手（``paused = "frozen"``）：位置不變、空中滑鼠什麼都不動（游標定住、拖曳中照樣按著、不開始新的按）；不會右鍵、不會捲。"""
    return replace(smp, pinching=pinching, closing=True, middle_pinch=False, two_up=False, paused="frozen")


def _air_regrab(air: Any, smp: Any, t: float) -> None:
    """拖曳中跟丟、寬限內捏著回來、離得不遠（4.3「接著拖」）：空中滑鼠從**回來的位置、現在的游標**重新算拖曳的位移，不跳
    （``AirMouse.regrab``，P2）。"""
    try:
        air.regrab(smp, t)
    except Exception:  # noqa: BLE001 — 接不上就照原本的（最多跳一下），不能拖垮鏡頭執行緒
        log.debug("接著拖：空中滑鼠的接點不對", exc_info=True)


def _air_rebase(air: Any, smp: Any, t: float) -> None:
    """手在忙（碰臉、看不清楚、鏡頭被動到…）的那一段結束了：空中滑鼠的相對位移從**這一格的手**重新算，游標留在定住的地方
    （不追手在忙的時候走的路；相對接續，§11.5；``AirMouse.rebase``，P2）。"""
    try:
        air.rebase(smp, t)
    except Exception:  # noqa: BLE001 — 接不上就照原本的（最多跳一下），不能拖垮鏡頭執行緒
        log.debug("在忙結束：空中滑鼠的接點不對", exc_info=True)


# ---------------------------------------------------------------- 接進 runtime（hooks.Extension）

class PresenceExt(Extension):
    """把 :class:`Presence` 接進 runtime：每一格更新、過濾用手選與空中滑鼠拿到的手、擋手在忙的手勢、推 ``presence`` 事件。"""

    SKIP_WHY = {
        "face": "手在臉附近：不觸發",
        "hand_size": "手的大小跟平常差很多（太近或太遠）：不觸發",
        "unsure": "手看不清楚（可信度低、左右手一直換）：不觸發",
        "keyboard": "手在鍵盤上：不觸發",
        "far_hand": "比你的手小很多（後面的人？）：不觸發",
        "talk": "手在講話比手畫腳（一拍一拍、一直換手型）：不觸發",
    }

    def __init__(self, rt: Any) -> None:
        super().__init__(rt)
        cfg = getattr(getattr(rt, "config", None), "presence", None)
        self.core = Presence(cfg if isinstance(cfg, PresenceConfig) else None)
        self._lock = threading.Lock()
        self._ctx = Ctx()
        self._sent: deque[tuple[float, tuple[float, float]]] = deque()  # 我們最近送出的游標位置（讓位用）
        self._anchor: tuple[float, float] | None = None                  # 游標「應該」在的地方（最後一次對上的）
        self._screen_w = 1920.0
        self._last: dict[str, Any] = {}
        self._frame_wall = -math.inf

    # ---- 生命週期
    def start(self) -> None:
        self._read_screen()

    def on_config(self, new: Any, old: Any) -> None:
        cfg = getattr(new, "presence", None)
        if isinstance(cfg, PresenceConfig):
            with self._lock:
                self.core.set_config(cfg)

    def poll(self, now: float) -> None:
        """鏡頭關了（沒有影格）＝關；暫停後啟動器多留的那幾秒到了也要跟網頁說。"""
        state = (getattr(self.rt, "camera_state", None) or {}).get("state")
        with self._lock:
            if state != "watching" and time.monotonic() - self._frame_wall > 1.0 and self.core.state != "off":
                self.core.set_off("camera")
            snap = self.core.public()
        self._publish(snap)

    def public(self) -> dict[str, Any]:
        with self._lock:
            return self.core.public()

    # ---- 鏡頭執行緒
    def on_frame(self, t: float, hands: dict, visible: bool) -> None:
        self._frame_wall = time.monotonic()
        ctx = self._context(t, visible)
        with self._lock:
            self._ctx = ctx
            self.core.update(t, hands, ctx)
            snap = self.core.public()
            vetoes = {h: self.core.not_ready(h) for h in ctx.pinching}
            gone = list(self.core.drop_arming)
        self._publish(snap)
        if gone:  # 準備好了才走掉的手：準備好的滑動丟掉（回來要重新準備；手勢庫自己會留到 arm_window）
            engine, lock = getattr(self.rt, "engine", None), getattr(self.rt, "_det_lock", None)
            if engine is not None and lock is not None:
                with lock:
                    for h in gone:
                        engine.interrupt(h, t)
        veto = getattr(getattr(self.rt, "detector", None), "veto", None)
        if veto is not None:
            for h, why in vetoes.items():
                if why:
                    veto(h, why)  # 手勢盒：這一次捏不算「快速捏一下」

    def filter_samples(self, t: float, samples: dict) -> dict:
        with self._lock:
            ctx = self._ctx
            if not ctx.consumer:
                return samples
            return self.core.view(t, samples, ctx, getattr(self.rt, "air", None))

    def skip_reason(self, action_id: str | None, source: str, hand: str | None) -> str | None:
        if source != "gesture":
            return None
        with self._lock:
            return self.core.skip(hand)

    # ---- 內部
    def _publish(self, snap: dict[str, Any]) -> None:
        if snap == self._last:
            return
        self._last = snap
        hub = getattr(self.rt, "hub", None)
        if hub is not None:
            hub.publish({"type": "presence", **snap})

    def _read_screen(self) -> None:
        try:
            got = self.rt.platform.primary_screen()
            if got:
                full = got[0]
                self._screen_w = float(max(1, full.right - full.left))
        except Exception:  # noqa: BLE001 — 讀不到就用 1920
            log.debug("讀不到主螢幕的大小", exc_info=True)

    def _context(self, t: float, visible: bool) -> Ctx:
        """runtime 這一格的樣子。只讀屬性、不拿 runtime 的鎖（鏡頭執行緒，要快）。
        誰拿手（用手選還是空中滑鼠）只問 runtime 這一格算好的 ``handoff.role``（S-A：啟動器展開＝選、收起＝游標），
        跟 ``runtime._hands_ui`` 同一個答案。"""
        rt = self.rt
        cfg = rt.config
        air = rt.air
        locked = bool(rt.locked)
        panel = rt.panel_shown()
        handoff = getattr(rt, "handoff", None)
        if handoff is not None:
            role = handoff.role
            air_on = bool(air.active) and role in ("mouse", "guard")  # 空中滑鼠開著、而且手是游標（不是在選球）
            nav_on = role == "nav"
        else:  # 沒有 handoff 的 runtime（測試的假物件）：0.3.0 的條件——空中滑鼠開著就不用手選
            recording = getattr(getattr(rt, "engine", None), "recorder", None) is not None
            air_on = bool(air.active)
            nav_on = (cfg.navigation.enabled and not locked and not recording and panel == "none"
                      and not air_on and not rt.fake_camera)
        consumer = "mouse" if air_on else "nav" if nav_on else ""
        if air_on:
            mode = "scroll" if getattr(air, "scroll_ref", None) is not None else "mouse"
        elif (nav_on and visible) or (panel == "box" and not locked):
            mode = "nav"  # 用手選（啟動器展開）、手勢盒的指標
        else:
            mode = ""
        tracker = rt.detector
        pinching = frozenset(h for h in HANDS if tracker.hands[h].pinching and h in tracker.last)
        states = {h: getattr(tracker.hands[h].detector, "state", "") for h in HANDS}
        armed = frozenset(h for h in HANDS if states[h] in ("armed", "cooldown"))
        ready = frozenset(h for h in HANDS if states[h] == "armed")
        flips_of = getattr(tracker, "flips", None)
        flips = {h: flips_of(h, t, FLIP_WINDOW) for h in HANDS} if flips_of is not None else {}
        holding = pressing = None
        physical = False
        if air_on:
            want = cfg.air_mouse.hand
            allowed = (want,) if want in HANDS else HANDS
            switchable = want not in HANDS
            if air.dragging:
                holding = air.owner
            elif air.press is not None or air.pending is not None:
                pressing = air.owner
            physical = self._physical(t, air)
        else:
            self._sent.clear()
            self._anchor = None
            want = cfg.navigation.hand
            allowed = (want,) if want in HANDS else HANDS
            switchable = True
            s = rt.navigator.session
            if nav_on and s is not None and s.state == "active":
                holding = s.hand
        system = ""
        exts = getattr(rt, "ext", None)
        if exts is not None and "system" in exts:  # P3：鎖定、睡眠、安全畫面、全螢幕遊戲＝系統暫停（不是手離開）
            try:
                system = exts["system"].paused_code() or ""
            except Exception:  # noqa: BLE001 — P3 的問題不能拖垮手的狀態
                system = ""
        return Ctx(mode=mode, consumer=consumer, camera=True, locked=locked, holding=holding, pressing=pressing,
                   allowed=allowed, switchable=switchable, pinching=pinching, armed=armed, ready=ready, flips=flips,
                   physical=physical, stopped="" if air_on else getattr(air, "reason", ""), system=system)

    def _physical(self, t: float, air: Any) -> bool:
        """你自己動了滑鼠嗎（讓位，camera-controller.md 4.1）：游標跟我們最近 SENT_KEEP 秒送出的每一個位置、
        跟最後一次對上的位置都差超過 YIELD_PX 像素。不裝鉤子。讓位中：跟上一格看到的比（還在動＝重新計時）。"""
        try:
            pos = air.mouse.position()
        except Exception:  # noqa: BLE001 — 讀不到就不判
            return False
        if pos is None:
            return False
        sent = getattr(air, "sent", None)
        if sent is not None and (not self._sent or self._sent[-1][1] != sent):
            self._sent.append((t, sent))
        while len(self._sent) > 1 and t - self._sent[0][0] > SENT_KEEP:
            self._sent.popleft()
        tol = YIELD_PX / self._screen_w

        def near(p: tuple[float, float]) -> bool:
            return abs(pos[0] - p[0]) <= tol and abs(pos[1] - p[1]) <= tol

        if any(near(p) for _, p in self._sent):
            self._anchor = pos  # 是我們送的
            return False
        if self._anchor is None or near(self._anchor):
            self._anchor = self._anchor or pos  # 沒動（慢慢飄的話跟最後一次對上的比，累積到 YIELD_PX 也抓得到）
            return False
        self._anchor = pos
        self._sent.clear()
        return True


def make(rt: Any) -> Extension:
    return PresenceExt(rt)
