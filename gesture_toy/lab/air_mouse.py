"""實驗室：空中滑鼠——手移動電腦的游標、拇指碰食指＝左鍵、碰中指＝右鍵／捲動。**測試中、預設關**（``[air_mouse] enabled``）。

設計：docs/plans/camera-controller.md 第 4 節（指向點、對應、平滑與增益、點擊）、docs/plans/v040-experience.md 第 9 節（每一個鍵）。
純 Python 的狀態機（``tests/test_air_mouse.py``、``tests/test_mouse_buttons.py``、``tests/test_cursor_realism.py`` 用合成的軌跡與
:class:`~gesture_toy.platform.mouse.DryRunMouse` 測）；真的動游標的只有 ``platform/mouse.py``。runtime 每一格呼叫 :meth:`AirMouse.update`。

**手在不在、能不能接手只問 presence**（``gestures/presence.py``，P1）：runtime 給這裡的手已經過 ``filter_samples``——
只有擁有者那一隻；對位中的手 ``paused = "settling"``（不動、不點）；跟丟或在忙的手是凍住的（``paused = "frozen"``：什麼都不動、
拖曳照樣按著）；暫停、握拳、讓位、遠的手、系統暫停＝沒有手。這裡不再自己數對位、閃一下、換手的寬限。
跟丟後接著拖、在忙結束時，presence 叫 :meth:`AirMouse.regrab`／:meth:`AirMouse.rebase`（從這一格的手重新算位移，不跳）。

三個狀態（:attr:`AirMouse.status`）：``off``（關著）｜``active``（在動）｜``paused``（開著，但沒有手、對位中、或點太快了）。

**指向**（camera-controller.md 4.2～4.4）：
- 錨點＝0.6×食指根＋0.4×手掌中心（``anchor = "knuckle"``，預設；``palm``｜``tip``）：捏、點的時候動的是指尖，指根幾乎不動。
- 相對（預設）：手的位移換成公分（手掌≈9 公分，手掌的尺用慢的平均），乘上 S 形的增益（螢幕寬／公分，``speed`` 四組）；
  上下另外乘 ``y_boost``。手回來從**游標現在的位置**接著走。絕對（``mapping = "absolute"``）：範圍對到 −2%～102% 的螢幕。
- 1€ 濾波在**手掌單位**上（離鏡頭遠近都一樣）；**精準鎖**：慢於 1.5 公分／秒 0.25 秒 → 增益 ×0.6＋一點點輸出死區，快過 6 才解開。

**點的時候游標不動**（三層）：錨點在指根；手指一開始靠近就凍住、退回 80 ms 前的位置（放開後再凍 80 ms）；按下的死區 0.25 個手掌
（離開才是拖，那 2.2 公分在 0.15 秒內慢慢還，不跳）。

**按鍵**（v040-experience.md 9.3、9.5）：
- **哪一根要贏得明顯**（:func:`finger_of`）：拇指碰到的那一根 < ``pinch_on``，而且另外每一根都 > 它的 1.5 倍、自己也沒碰到
  （中指贏：> ``pinch_off``；食指贏：> ``pinch_on``，中指會跟著彎）；碰到後 0.1 秒內每一格都要是同一根，決定了就不改。
  不然＝「不確定」→ 什麼都不送（光圈閃一下「沒認出是哪根手指」）。寧可漏、不可錯鍵。
- **延後按下**：捏的那一刻什麼都不送。放開時（＝點：按下與放開一起送在凍住的那一點，再等 0.1 秒確定手還在）或離開死區時
  （＝拖：在凍住的那一點按下）才送。捏住不動滿 ``more_hold`` 秒＝「按住」：「更多」環長出來（S-B，``lab/more.py``、
  :attr:`AirMouse.ring`）——往一格移、放開＝在凍住的那一點送那個鍵（中鍵、右鍵）或選「下一下加 Ctrl／Shift」「中鍵拖」，
  原地放開＝不點。``more_hold = 0``（沒有環）：原地放開＝不點、移出死區照樣是拖。
- S-B 的另外三樣（``lab/more.py``）：黏鍵（下一下的點、拖帶著 Ctrl／Shift，跟點擊一起送、不一直按著）、中鍵拖（下一下拖按的是中鍵；
  拖曳寬限、放開的規則跟左鍵拖一樣）、兩手縮放（另一隻手由 runtime 給：``update(..., other=)``，過了 presence 的規則才有）；
  進階的「拇指碰無名指＝中鍵」要校正量過（``ring_pinch_ok``）。
- 拇指碰食指：點一下（0.6 秒內放開）／雙擊、三擊（同一群、送在第一下的位置）／捏住移動＝拖（含拖著選字）。
- 拇指碰中指：0.35 秒內放開、沒移動＝右鍵；捏住移動＝捲（第一個 1 公分決定直的還是橫的，之後鎖住；放開時甩一下＝慣性）。
- 要碰實：碰著的那幾格拇指尖離指尖（中位數）< 0.22 個手掌（拿手機滑螢幕、握杯子時拇指只是靠著，不算）。
- 手在動（手掌 > 1.5 個手掌／秒）時開始的捏不算；要拖要先停 0.1 秒再捏。手指一直在碰（1 秒內已經有 2 次沒變成點擊的
  「碰到」：打字、按空白鍵、比手畫腳）時的這一下也不算——故意的捏是從張開、安靜的手開始的（計畫書沒有這一條：A4 的打字量出來的）。
- 按下之前問平台游標底下是不是系統管理員的視窗（``Mouse.elevated_at``）：是＝不送、光圈說「系統管理員：點不到」。

安全（數字寫死、不給調；docs/security.md「實驗室：空中滑鼠」）：
- 停下來（``off``）的方法：全域快捷鍵（預設 Ctrl+Alt+M，開著時 **Esc** 也是）、**雙手張開停住**、網頁上的按鈕、手勢鎖、
  設定裡關掉、錄手勢、結束、滑鼠送不出去、鏡頭關了、鎖定（P3）。停的時候一定先放開按著的鍵。
- 沒有手（presence 說暫停）的那一格：**馬上**放開按著的鍵、取消還沒送出的點擊、停掉捲動的慣性；游標留在原地。
- 帶著捏回來的那一次不算（presence 管食指；中指在這裡另外看）；手在畫面邊上 4% 以內開始的捏不算。
- 點擊群與群之間至少 ``CLICK_GAP`` 秒；``BURST_WINDOW`` 秒內最多按下 ``BURST_DOWNS`` 次（再多＝自動暫停一下，「點太快了」）。
- 放開要連續 2 格都分開（一格的抖動不算）；拖曳最久按著 ``DRAG_MAX`` 秒。
"""

from __future__ import annotations

import logging
import math
import threading
from collections import deque
from dataclasses import dataclass, field
from typing import Mapping

from ..gestures.navigator import HandSample
from ..gestures.strokes import PALM_CM
from . import more

log = logging.getLogger(__name__)

HAND_CHOICES = ("any", "left", "right")
ACCELERATIONS = ("off", "low", "high")          # 舊的 [air_mouse] acceleration（沒寫 speed 的時候照它選一組）
MAPPINGS = ("relative", "absolute")
SPEEDS = ("slow", "normal", "fast", "small")    # 增益曲線的四組（小動作＝只轉手腕）
ANCHORS = ("knuckle", "palm", "tip")
SCROLLS = ("middle_drag", "two_finger", "off")  # 拇指碰中指捏住拖（預設）｜舊的食指＋中指上下｜關
SCROLL_DIRECTIONS = ("natural", "wheel")        # 內容跟著手走（像觸控板）｜像滾輪

# 增益（螢幕寬／公分）：g(v) = g_min + (g_max − g_min) / (1 + exp(−(v − v_mid) / v_w))，v＝錨點的速度（公分／秒）。
# camera-controller.md 4.4 的表；「fixed」只給舊設定的 acceleration = "off"（中那一組在 v_mid 那一點的固定增益）
GAINS: dict[str, tuple[float, float, float, float]] = {
    "slow": (0.010, 0.05, 12.0, 4.0),
    "normal": (0.012, 0.08, 10.0, 3.5),
    "fast": (0.016, 0.12, 8.0, 3.0),
    "small": (0.02, 0.20, 6.0, 2.5),
    "fixed": (0.046, 0.046, 10.0, 3.5),
}
LEGACY_SPEED = {"off": "fixed", "low": "normal", "high": "fast"}
KNUCKLE_W = 0.6     # 錨點＝0.6×食指根＋0.4×手掌中心
ASPECT = 4 / 3      # 不知道鏡頭畫面的寬高比時（手寫的測試樣子）

# ---------------------------------------------------------------- 寫死的數字（安全；量過才改，改了測試一起改）
EDGE_BAND = 0.04    # 指尖或手掌中心離畫面邊這麼近＝正在進來或離開：不點、提醒「快出畫面了」（presence 的 EDGE_BLOCK）
HINT_HOLD = 0.4     # 提醒出現後至少留這麼久（秒）：在邊上晃不要一直閃
SCREEN_EDGE = 0.002  # 游標離螢幕邊這麼近＝已經在邊上（不用提醒「到邊了」）
PINCH_ON, PINCH_OFF = 0.35, 0.55  # 拇指尖到指尖 ÷ 手掌：碰到／分開（[gestures] 的預設；「捏著」照 tracker 的判斷）
DISTINCT = 1.5      # 「哪一根」：另外每一根都要比贏的那根遠這麼多倍（也要 > PINCH_OFF）
FIRM = 0.22         # 要碰實：碰著的那幾格拇指尖到指尖的中位數 < 這個（手掌）才會點、拖（tracker 的 pinch_on 0.35 只是「靠近」）
# 上面三個是預設的 [gestures] pinch_on／pinch_off 時的數字；校正（P12）寫了自己的 pinch_on／pinch_off，空中滑鼠跟著
# （AirMouse.set_pinch：碰到／分開照設定，要碰實照 pinch_on 的比例縮放——FIRM 是 pinch_on 的 0.63 倍，量的是同一隻手的同一種距離）
DECIDE = 0.1        # 碰到後這麼久之內每一格都要是同一根（決定了就不改）
DEAD_ZONE = 0.25    # 按下的死區（手掌）：錨點離按下的位置超過這麼多才開始拖
RIGHT_MOVE = 0.15   # 拇指碰中指：移動超過這麼多（手掌）＝捲，這一次不會右鍵
CLICK_MAX = 0.35    # 右鍵：這麼久之內放開才算
CLICK_SLOW = 0.6    # 左鍵：這麼久之內放開都還是點（不懲罰手慢的人）；more_hold = 0 時「按住」從這裡開始
REWIND = 0.08       # 開始靠近：游標退回這麼久以前的位置
REWIND_KEEP = 0.3   # 游標的歷史留多久
RELEASE_FREEZE = 0.08  # 放開之後再凍這麼久（放開也會擾動）
APPROACH_MAX = 0.35  # 手指靠近但沒碰到：最多凍這麼久（不然手指一直半彎的人游標會黏住）
REPAY = 0.15        # 開始拖的那一刻，死區裡走掉的那一段在這麼久之內慢慢還
RELEASE_FRAMES = 2  # 連續這麼多格都分開才算放開（一格的抖動不算：提早放開很貴）
FAST_PRESS = 1.5    # 手掌／秒：手快過這個時開始的捏不算
FIDGET_WINDOW = 1.0  # 手指一直在碰（打字、按空白鍵、比手畫腳）：這麼久之內……
FIDGET_DIPS = 2      # ……已經有這麼多次沒變成點擊的「碰到」，這一次也不算（故意的捏是從張開、安靜的手開始的）
STILL_BEFORE_DRAG = 0.1  # 要拖：捏之前手要先慢下來這麼久
SPEED_TAU = 0.06    # 手掌速度的平滑（秒）
PALM_TAU = 1.0      # 手掌的尺：慢的平均（秒），只在手慢的時候更新
PALM_SLOW = 1.5     # 手掌／秒：慢過這個才更新手掌的尺
CLICK_GAP = 0.35    # 點擊群與群之間至少隔這麼久（秒）
DOUBLE_DEFAULT = 0.5  # 系統的「連按兩下」時間讀不到時用這個（秒；Windows 預設 500 ms）
DOUBLE_MIN, DOUBLE_MAX = 0.1, 1.0  # 讀到的時間夾在這之間（怪數字也不會變成連點機）
DOUBLE_RANGE_PX = 8  # 同一群：游標離第一下最多這麼多像素（系統的雙擊範圍比這個大就用系統的）
BURST_DOWNS = 6     # BURST_WINDOW 秒內最多按下這麼多次（點擊、拖曳的按下都算）
BURST_WINDOW = 3.0
BURST_PAUSE = 1.4   # 點太快了：先停這麼久（以前是 1 秒＋重新對位 0.4 秒）
COMMIT = 0.1        # 點擊在手指分開之後等這麼久才送出（手不見了就取消）
DRAG_MAX = 30.0     # 拖曳最久按著多久（presence 也有同一條；這裡是第二道）
PRECISION_ENTER, PRECISION_EXIT = 1.5, 6.0  # 公分／秒：慢於前者 PRECISION_HOLD 秒（淨位移）＝精準鎖；快過後者才解開
PRECISION_HOLD = 0.25
PRECISION_GAIN = 0.6
PRECISION_DEAD = 0.004  # 手掌：精準鎖時的輸出死區（靜止時游標完全不動）
PRECISION_CUTOFF = 0.4  # 精準鎖時 1€ 的 min_cutoff 再乘這個（停住時多平滑一點；動起來 beta 照樣讓它跟手）
ABS_STRETCH = 0.02  # 絕對對應：範圍對到 −2%～102% 的螢幕（邊一定點得到）
ABS_GLIDE = 0.25    # 絕對對應：手回來時游標滑過去的時間（這段時間不點）
AXIS_CM = 1.0       # 捲動：第一個 1 公分決定直的還是橫的……
AXIS_RATIO = 1.5    # ……一個方向是另一個的 1.5 倍才算
WHEEL_PX = 50.0     # 一格滾輪大約捲幾像素（Windows 預設一格 3 行）：換算 scroll_speed（像素／公分）用
WHEEL_MIN = 12      # 滾輪一次最少送多少（120＝一格；支援平滑捲動的程式照比例捲，其他累積到 120 才動）
SCROLL_MAX = 360    # 一格畫面最多捲 3 格
SCROLL_FAST = 2.0   # 捲動的加速：手快的時候最多 ×2（8～30 公分／秒之間平滑變）
MOMENTUM_MIN = 15.0  # 公分／秒：放開時快過這個＝慣性
MOMENTUM_TAU = 0.4
MOMENTUM_STOP = 50.0  # 像素／秒：慢過這個就停
SCROLL_STEP = 0.25  # 舊的食指＋中指捲動：手移動幾個手掌＝滾一格
MAX_SCROLL = 3
LEGACY_PALM = 0.2   # 舊的 beta 是在畫面座標上：手掌約 0.2 個畫面高（讀到舊的值照這個換成手掌單位，config.py）
MOVE_EPS = 1e-4     # 游標變這麼少就不送（累積起來，夠了再送）
FLASH = 0.8         # 光圈閃一下「沒認出是哪根手指」「系統管理員：點不到」多久

HALO_TEXT = {"frame": "快出畫面了", "region": "到邊了", "burst": "點太快了", "unsure": "沒認出是哪根手指",
             "elevated": "系統管理員：點不到", "held": "放開＝不點", "scroll": "捲動", "settling": "對位中",
             "zoom": "縮放"}


@dataclass(frozen=True)
class AirMouseConfig:
    enabled: bool = False          # 實驗室功能要先打開，快捷鍵、按鈕才會啟動它
    hand: str = "any"              # any｜left｜right
    mapping: str = "relative"      # relative＝接著移（像滑鼠）｜absolute＝指哪到哪
    speed: str = "normal"          # slow｜normal｜fast｜small（小動作）；舊設定的 acceleration 換成其中一組（config.py）
    gain: tuple[float, float, float, float] | None = None  # g_min, g_max, v_mid（公分／秒）, v_w；寫了就蓋過 speed
    anchor: str = "knuckle"        # knuckle（食指根＋手掌中心）｜palm｜tip
    precision: bool = True         # 停住自動精準
    y_boost: float = 1.2           # 上下的增益再乘這個（手肘放桌上時上下能動的範圍比較小）
    margin_x: float = 0.15         # 鏡頭畫面左右各扣多少（比例）不用（絕對對應、「到邊了」的範圍）
    margin_y: float = 0.15
    min_cutoff: float = 0.8        # 1€（手掌單位）：越小越穩（但越黏）
    beta: float = 1.5              # 1€：越大，快的時候越跟手（每手掌／秒）
    d_cutoff: float = 1.0
    acceleration: str = ""         # 舊的欄位（off｜low｜high）：讀檔時沒寫 speed 才換成 speed；這裡只是留著
    right_click: bool = True       # 拇指碰中指點一下＝右鍵
    scroll: str = "middle_drag"    # middle_drag｜two_finger｜off（舊的 true＝two_finger、false＝off）
    scroll_direction: str = "natural"
    scroll_speed: float = 60.0     # 像素／公分
    momentum: bool = True          # 捲動甩一下放開會繼續滑
    triple_click: bool = True      # 同一群的第三下＝三擊（選一整段）
    more_hold: float = 0.6         # 捏住不動幾秒＝「按住」（S-B 的「更多」環）；0＝不要環
    middle_click: str = "menu"     # S-B：menu（「更多」環）｜ring_pinch（拇指碰無名指；校正量過才有作用）｜off
    sticky_keys: bool = True       # S-B：環上的「下一下加 Ctrl／Shift」
    zoom: str = "two_hands"        # S-B：two_hands（兩手捏住拉開／靠近＝Ctrl＋滾輪）｜off
    ring_pinch_ok: bool = False    # 校正量過「無名指分得開」（P12 寫；9.4）：沒有它 middle_click = "ring_pinch" 照樣走環
    overlay: bool = True           # 游標旁的光圈（P3 畫）
    idle_off: float = 0.0          # 手不見幾「分鐘」就關掉；0＝不關（手不見只是暫停）
    hotkey: tuple[str, ...] = ("ctrl", "alt", "m")  # 開／關；[] 不註冊

    @property
    def scroll_middle(self) -> bool:
        return self.scroll == "middle_drag"

    @property
    def scroll_two(self) -> bool:
        return self.scroll == "two_finger"

    @property
    def scroll_coast(self) -> bool:
        """拇指碰中指的捲動、而且有慣性（小抄那一列：controls.MOUSE_SHEET）。"""
        return self.scroll_middle and self.momentum

    def curve(self) -> tuple[float, float, float, float]:
        return self.gain or GAINS.get(self.speed, GAINS["normal"])

    # 小抄那幾列（controls.MOUSE_SHEET）：S-B 的鍵開著沒有
    @property
    def ring_on(self) -> bool:
        return bool(more.slots_for(self))

    @property
    def ring_sticky(self) -> bool:
        return self.ring_on and self.sticky_keys

    @property
    def ring_middle(self) -> bool:
        return self.ring_on and self.middle_click != "off"

    @property
    def ring_plain(self) -> bool:
        return self.ring_on and self.middle_click == "off"

    @property
    def zoom_two(self) -> bool:
        return self.zoom == "two_hands"

    @property
    def ring_pinch_on(self) -> bool:
        return more.ring_pinch_on(self)


# ---------------------------------------------------------------- 純函式

def _clamp01(x: float) -> float:
    return 0.0 if x < 0 else 1.0 if x > 1 else x


def region_raw(p: tuple[float, float], margin_x: float, margin_y: float) -> tuple[float, float]:
    """鏡頭畫面上的正規化座標 → 範圍裡的位置（0～1 是範圍裡面；扣掉的邊上會 < 0 或 > 1，不夾）。"""
    return ((p[0] - margin_x) / max(1e-6, 1 - 2 * margin_x),
            (p[1] - margin_y) / max(1e-6, 1 - 2 * margin_y))


def region_map(p: tuple[float, float], margin_x: float, margin_y: float) -> tuple[float, float]:
    """鏡頭畫面上的正規化座標 → 主螢幕上的 0～1（中間那一塊對到整個螢幕，外面的夾在邊上）。"""
    u, v = region_raw(p, margin_x, margin_y)
    return _clamp01(u), _clamp01(v)


def gain_at(v_cm: float, curve: tuple[float, float, float, float]) -> float:
    """S 形增益：速度（公分／秒）→ 螢幕寬／公分。"""
    g_min, g_max, v_mid, v_w = curve
    z = max(-60.0, min(60.0, (v_cm - v_mid) / max(1e-6, v_w)))
    return g_min + (g_max - g_min) / (1.0 + math.exp(-z))


def near_edge(s: HandSample) -> bool:
    for x, y in (s.tip, s.center):
        if min(x, y, 1 - x, 1 - y) < EDGE_BAND:
            return True
    return False


def in_frame(p: tuple[float, float]) -> bool:
    """指尖還在鏡頭畫面裡（MediaPipe 手出去一半時會猜到畫面外面：那樣算離開了可以用的範圍）。"""
    return 0.0 <= p[0] <= 1.0 and 0.0 <= p[1] <= 1.0


def aspect_of(s: HandSample) -> float:
    """鏡頭畫面的寬高比（``palm_at`` 是畫面高度單位、``center`` 是正規化座標）。"""
    if s.palm_at is not None and s.center[0] > 1e-6:
        return s.palm_at[0] / s.center[0]
    return ASPECT


def anchor_of(s: HandSample, mode: str = "knuckle") -> tuple[float, float]:
    """錨點（正規化座標）：``knuckle``＝0.6×食指根＋0.4×手掌中心；``palm``＝手掌中心；``tip``＝食指尖。
    樣子裡沒有食指根（舊的、手寫的樣子）就用指尖。"""
    if mode == "tip" or s.knuckle is None:
        return s.tip
    c = s.center
    if mode == "palm":
        return c
    k = s.knuckle
    return (KNUCKLE_W * k[0] + (1 - KNUCKLE_W) * c[0], KNUCKLE_W * k[1] + (1 - KNUCKLE_W) * c[1])


def finger_of(s: HandSample, on: float = PINCH_ON, off: float = PINCH_OFF) -> str | None:
    """這一格拇指碰的是哪一根（:data:`DISTINCT`）：``index``｜``middle``｜``unsure``；沒有碰＝None。
    「碰」照 tracker／presence 給的旗標（``pinching``、``middle_pinch``：presence 拿掉的就是沒碰）；距離只拿來判「贏得明不明顯」：
    另外每一根都要比贏的那根遠 1.5 倍以上、自己也沒有碰到。

    - 中指贏（右鍵）：照計畫書最嚴的那一條——食指 > ``pinch_off``（旗標本來就要）、無名指 > 1.5 倍也 > ``pinch_off``。
      漏掉一次右鍵很便宜；比食指、拇指收在中指上（托腮、推眼鏡）的手才不會變成右鍵。
    - 食指贏（左鍵）：中指、無名指 > 1.5 倍、而且 > ``pinch_on``（沒碰到）就好。中指會跟著食指一起彎（同一條肌腱）：
      計畫書的「> pinch_off」在 A17 的 1000 次食指捏裡擋掉了 29%（中指在 0.36～0.55 之間），而且 1.5 倍那一條已經
      讓「其實是中指」的那種（食指與中指都近）一定是「不確定」。"""
    if not (s.pinching or s.middle_pinch):
        return None
    r = s.fingers
    if s.pinching and s.middle_pinch:
        return "unsure"
    if r is None:  # 舊的、手寫的樣子：只有旗標
        return "index" if s.pinching else "middle"
    i = 0 if s.pinching else 1
    near = r[i]
    others = [r[j] for j in range(3) if j != i]
    if near >= on:  # 正在分開（捏住與放開兩個門檻中間）：只要沒有別根更近，就還是這一根（放開不是換手指）
        return ("index", "middle")[i] if all(o > near for o in others) else "unsure"
    floor = on if i == 0 else off
    if all(o > max(DISTINCT * near, floor) for o in others):
        return ("index", "middle")[i]
    return "unsure"


def touching(s: HandSample, on: float = PINCH_ON) -> bool:
    """拇指還碰著食指或中指（回來的時候還捏著的那一次不算）。"""
    r = s.fingers
    return s.pinching or s.middle_pinch or (r is not None and min(r[0], r[1]) < on)


class PalmEuro:
    """1€ 濾波（Casiez 2012）在**手掌單位**上：輸入是畫面高度單位，``beta`` 照這一格的手掌大小換算；``velocity`` 是濾過的速度
    （畫面高度／秒，給增益與慣性用）。速度照論文的參考實作從**前一格的原始值**算（``library.tracking.OneEuro`` 從濾過的值算，
    手在動的時候會把速度多算兩三倍：增益曲線要的是真的速度）。"""

    def __init__(self, min_cutoff: float, beta: float, d_cutoff: float = 1.0) -> None:
        self.min_cutoff, self.beta, self.d_cutoff = min_cutoff, beta, d_cutoff
        self.reset()

    def reset(self) -> None:
        self.x: tuple[float, float] | None = None
        self.raw: tuple[float, float] | None = None
        self.velocity = (0.0, 0.0)
        self.t = 0.0

    @staticmethod
    def _alpha(cutoff: float, dt: float) -> float:
        return 1.0 / (1.0 + 1.0 / (2 * math.pi * cutoff * dt))

    def __call__(self, t: float, x: tuple[float, float], palm: float) -> tuple[float, float]:
        if self.x is None or self.raw is None or t <= self.t:
            self.x, self.raw, self.t = x, x, t
            return x
        dt = t - self.t
        ad = self._alpha(self.d_cutoff, dt)
        dx = ((x[0] - self.raw[0]) / dt, (x[1] - self.raw[1]) / dt)
        self.raw = x
        self.velocity = (ad * dx[0] + (1 - ad) * self.velocity[0], ad * dx[1] + (1 - ad) * self.velocity[1])
        speed = math.hypot(*self.velocity) / max(palm, 1e-4)  # 手掌／秒
        a = self._alpha(self.min_cutoff + self.beta * speed, dt)
        self.x = (a * x[0] + (1 - a) * self.x[0], a * x[1] + (1 - a) * self.x[1])
        self.t = t
        return self.x


@dataclass
class Press:
    """一次「拇指碰到手指」，從碰到到放開。什麼鍵都還沒送（延後按下）：離開死區＝拖、放開＝點。"""

    t0: float
    finger: str                     # index｜middle｜unsure（DECIDE 秒內決定，之後不改）
    anchor0: tuple[float, float]    # 碰到那一格的錨點（濾過，畫面高度單位）
    blocked: str = ""               # 不會送任何鍵的原因：edge｜moving｜fidget｜glide｜rate｜elevated｜too_long
    dip: float | None = None        # 這一次「碰到」是從哪一次手指靠近開始的（變成點擊或拖曳就不算手指亂動）
    nodrag: bool = False            # 捏之前手沒有先停一下：可以點，不能拖
    at: tuple[float, float] | None = None  # 凍住的那一點（游標，主螢幕 0～1）：點、拖都在這裡按下
    decided: bool = False
    open: int = 0                   # 連續幾格分開了
    open_t: float = 0.0             # 這一段分開從哪一格開始（點擊從這裡算 COMMIT）
    held_until: float = 0.0         # 最後一格還碰著的時間
    far: float = 0.0                # 錨點離碰到的地方最遠多少（手掌）
    near: list = field(default_factory=list)  # 碰著的每一格，拇指尖到那根指尖多遠（手掌）：中位數 > FIRM＝只是靠著

    @property
    def firm(self) -> float:
        """這一次碰得多實（碰著的那幾格的中位數；雜訊偶爾一格很近不算）。"""
        if not self.near:
            return 0.0
        v = sorted(self.near)
        return v[(len(v) - 1) // 2]
    held: bool = False              # 捏住不動滿 more_hold 秒了（「更多」環的位置）
    rang: bool = False              # 這一次捏已經開過「更多」環了（一次捏只開一次）
    drag_t: float | None = None
    scroll: str = ""                # 捲動中：v｜h
    v_axis: float = 0.0             # 捲動那一軸最後的速度（公分／秒，給慣性）


FINGER_AT = {"index": 0, "middle": 1, "ring": 2}  # HandSample.fingers 裡是第幾個


class AirMouse:
    """``active``＝開著（``active`` 或 ``paused``）；``paused``＝開著但不動、不點。狀態的名字看 :attr:`status`。"""

    def __init__(self, cfg: AirMouseConfig | None = None, mouse=None) -> None:
        from ..platform.mouse import DryRunMouse

        self.cfg = cfg or AirMouseConfig()
        self.mouse = mouse or DryRunMouse()
        self.active = False
        self.reason = ""
        self._lock = threading.RLock()
        self.set_pinch(PINCH_ON, PINCH_OFF)
        self._reset(0.0)

    def _reset(self, t: float | None) -> None:
        cfg = self.cfg
        self.started_at = t  # None＝第一格進來時才開始算（鏡頭的時鐘不一定跟呼叫 start 的人一樣）
        self.t = t or 0.0
        self.owner: str | None = None
        self.last_seen: float | None = None
        self.paused = True                    # 開著的時候：還沒有手、手不見了、對位中、點太快了
        self.wait = "wait"                    # 為什麼暫停：wait｜lost｜settling｜burst｜presence 的原因
        self.hint = ""                        # frame＝快出畫面了；region＝到邊了；burst＝點太快了
        self.hint_until = -math.inf
        self.filter = PalmEuro(cfg.min_cutoff, cfg.beta, cfg.d_cutoff)
        self.aspect = ASPECT
        self.palm_ref: float | None = None    # 手掌的尺（畫面高度，慢的平均）
        self.anchor: tuple[float, float] | None = None  # 這一格濾過的錨點（畫面高度單位）
        self.base: tuple[float, float] | None = None    # 相對對應：上一次算到游標裡的錨點（None＝下一格重新起算）
        self.lref: tuple[float, float] | None = None    # 精準鎖的輸出死區：拖著走的參考點
        self.v_cm = 0.0                       # 錨點的速度（公分／秒）
        self.hand_speed = 0.0                 # 手掌中心的速度（手掌／秒）
        self.calm_since: float | None = None  # 手掌慢下來（≤ FAST_PRESS）從什麼時候開始
        self.prev_palm: tuple[float, float] | None = None
        self.prev_t: float | None = None
        self.cursor: tuple[float, float] | None = None  # 游標該在哪（主螢幕 0～1）
        self.sent: tuple[float, float] | None = None    # 最後一次真的送出去的位置
        self.history: deque[tuple[float, tuple[float, float]]] = deque()  # (t, 游標)：倒帶用
        self.trail: deque[tuple[float, tuple[float, float]]] = deque()    # (t, 濾過的錨點)：精準鎖看「這 0.25 秒走了多遠」
        self.frozen = False                   # 上一格是凍住的
        self.frozen_until = -math.inf         # 放開之後再凍到這時候
        self.approach_t: float | None = None  # 手指開始靠近的時間（凍住、倒帶）
        self.prev_near: float | None = None
        self.lock = False                     # 精準鎖
        self.fast_frames = 0                  # 連續幾格快過 PRECISION_EXIT
        self.slow_since: float | None = None
        self.press: Press | None = None
        self.dragging = False
        self.repay: dict | None = None        # 開始拖時死區裡走掉的那一段：{"offset", "t0", "done"}
        self.pending: tuple | None = None     # (什麼時候送, 哪個鍵, 在哪裡, 從哪一次碰到)
        self.last_click = -math.inf
        self.group: dict | None = None        # 這一群點擊：{"t", "n", "at", "button"}（第 2、3 下送在 at）
        self.downs: deque[float] = deque()    # 最近按下的時間（點太快了就暫停）
        self.burst_until: float | None = None
        self.need_open = False                # 回來的時候拇指還碰著：先放開才算
        self.dips: deque[float] = deque()     # 最近拇指碰到食指或中指的時間（沒變成點擊的；打字、比手畫腳）
        self.dipping = False
        self.scroll_ref: dict | None = None   # 捲動中（presence 看它說 mode = scroll）
        self.momentum: dict | None = None     # 捲動的慣性：{"axis", "v"（滾輪單位／秒）, "t", "acc"}
        self.glide: tuple[float, tuple[float, float] | None] | None = None  # 絕對對應：手回來時游標滑過去 (t0, 起點)
        self.flash: tuple[str, float] | None = None  # 光圈閃一下：(HALO_TEXT 的 key, 到什麼時候)
        self.screen = (1920, 1080)
        # S-B（lab/more.py）
        self.ring: more.Ring | None = None    # 開著的「更多」環（捏住不動滿 more_hold 秒之後）；None＝沒開
        self.sticky = more.Sticky()           # 下一下加 Ctrl／Shift、下一下拖用中鍵
        self.zoom = more.Zoom()               # 兩手縮放
        self.other: HandSample | None = None  # 這一格另一隻手（runtime 給；過了 presence 的規則才有）
        self.drag_btn = "left"                # 拖曳按著的是哪個鍵（中鍵拖＝middle）
        self.drag_mods: tuple[str, ...] = ()  # 拖曳一起按著的修飾鍵（黏鍵）：放開拖曳時一起放開

    @property
    def status(self) -> str:
        """``off``｜``active``｜``paused``。"""
        if not self.active:
            return "off"
        return "paused" if self.paused else "active"

    # ------------------------------------------------------------ 開關

    def set_pinch(self, on: float, off: float) -> None:
        """``[gestures] pinch_on``／``pinch_off``（校正會寫自己的）：碰到、分開照它，要碰實（FIRM）照 pinch_on 的比例縮放。
        runtime 開始時與每次套用設定時叫。"""
        on = float(on) if on and on > 0 else PINCH_ON
        off = float(off) if off and off > on else max(PINCH_OFF, on * PINCH_OFF / PINCH_ON)
        with self._lock:
            self.pinch_on, self.pinch_off, self.firm = on, off, FIRM * on / PINCH_ON

    def set_config(self, cfg: AirMouseConfig) -> None:
        with self._lock:
            self.cfg = cfg
            f = self.filter
            f.min_cutoff, f.beta, f.d_cutoff = cfg.min_cutoff, cfg.beta, cfg.d_cutoff

    def start(self, t: float | None = None) -> bool:
        """開始：先是 ``paused``（等手），presence 說接手了才動。"""
        with self._lock:
            if self.active:
                return False
            self._reset(t)
            self.active = True
            self.reason = ""
            self._read_screen()
            return True

    def stop(self, t: float, reason: str) -> dict | None:
        """停下來（``off``）：先放開按著的鍵。沒在跑回 None。"""
        with self._lock:
            if not self.active:
                return None
            self._release_all()
            self.active = False
            self.reason = reason
            self._reset(t)
            log.info("空中滑鼠停了（%s）", reason)
            return {"op": "stop", "reason": reason}

    def _release_all(self) -> None:
        if self.dragging:
            self.dragging = False
            try:
                self._drag_up()
            except Exception:  # noqa: BLE001 — 放開失敗也要繼續停下來
                log.exception("放開拖曳的鍵失敗")
        self.press = None
        self.pending = None
        self.momentum = None
        self.scroll_ref = None
        self.ring = None
        self.sticky.clear()
        self.zoom.reset()

    def _drag_up(self) -> str:
        """放開拖曳按著的鍵（左鍵或中鍵），再放開一起按著的修飾鍵（一定先放鍵、再放修飾鍵）。回傳是哪個鍵。"""
        btn, mods = self.drag_btn, self.drag_mods
        self.drag_btn, self.drag_mods = "left", ()
        try:
            self.mouse.button(btn, False)
        finally:
            if mods:
                self.mouse.keys(mods, False)
        return btn

    def public(self) -> dict:
        # active＝開著（含暫停）；舊的網頁只看它也不會把暫停當成關掉
        return {"active": self.active, "paused": self.active and self.paused, "status": self.status,
                "hint": self.hint if self.active else "", "reason": self.reason, "hand": self.owner,
                "cursor": [round(self.cursor[0], 4), round(self.cursor[1], 4)] if self.cursor else None,
                "dragging": self.dragging, "scrolling": self.scroll_ref is not None, "precision": self.lock,
                "speed": "custom" if self.cfg.gain else self.cfg.speed, "mouse": getattr(self.mouse, "name", ""),
                **self.more_public()}

    def more_public(self) -> dict:
        """S-B 給畫面的（橫幅、設定頁）：開著的環、黏鍵、兩手縮放。"""
        return {"ring": self.ring.public(self.sticky) if self.ring is not None and self.active else None,
                "sticky": self.sticky.public(), "zoom": self.zoom.state if self.active else "idle",
                "drag_button": self.drag_btn if self.dragging else ""}

    # ------------------------------------------------------------ 給 presence（P1）：跟丟、在忙之後接回來

    def regrab(self, s: HandSample | None = None, t: float | None = None) -> None:
        """拖曳中跟丟、寬限內捏著回來、離得不遠（4.3「接著拖」）：從**回來的位置、現在的游標**重新算位移，不跳。
        （presence 在 ``filter_samples`` 裡、這一格的 :meth:`update` 之前叫。）"""
        with self._lock:
            self._rebase()

    def rebase(self, s: HandSample | None = None, t: float | None = None) -> None:
        """手在忙（碰臉、看不清楚…）的那一段結束了：游標留在定住的地方，相對位移從這一格的手重新算（不追在忙時走的路）。"""
        with self._lock:
            self._rebase()

    def _rebase(self) -> None:
        self.filter.reset()
        self.base = self.lref = None
        self.repay = None
        self.prev_palm = None
        self.hand_speed = 0.0
        self.history.clear()
        self.trail.clear()

    # ------------------------------------------------------------ 給光圈（P3：system.Halo 每一格問）

    def halo_state(self) -> tuple[str, str] | None:
        """光圈現在該是什麼樣子：(``overlay.STATES`` 之一, 小字)；None＝不畫。"""
        with self._lock:
            if not self.active:
                return None
            if self.burst_until is not None:
                return ("blocked", HALO_TEXT["burst"])
            if self.paused:
                return ("paused", HALO_TEXT["settling"] if self.wait == "settling" else "")
            if self.flash is not None and self.t < self.flash[1]:
                return ("blocked", HALO_TEXT[self.flash[0]])
            if self.ring is not None:  # S-B：「更多」環（八格是 halo_ring 給的）；小字＝放開會做什麼
                return ("ring", self.ring.label(self.sticky))
            if self.zoom.state == "active":
                return ("pressed", HALO_TEXT["zoom"])
            tag = self._tag()  # S-B：黏鍵（「Ctrl」「中鍵拖」）一直看得到
            if self.dragging:
                return ("dragging", tag)
            if self.scroll_ref is not None or self.momentum is not None:
                return ("engaged", HALO_TEXT["scroll"])
            p = self.press
            if p is not None and not p.blocked and p.finger != "unsure":
                return ("pressed", HALO_TEXT["held"] if p.held and self.ring is None else tag)
            if self.hint in ("frame", "region"):
                return ("warn", HALO_TEXT[self.hint])
            return ("engaged", tag)

    def halo_ring(self) -> tuple[dict[str, str], str | None] | None:
        """「更多」環的八格（P3 的光圈畫：``overlay.ring(slots, selected)``）：({格子: 字}, 選了哪一格)；None＝沒開。"""
        with self._lock:
            if self.ring is None or not self.active or self.paused:
                return None
            return self.ring.words(self.sticky), self.ring.selected

    def _tag(self) -> str:
        if self.dragging and (self.drag_mods or self.drag_btn != "left"):
            words = ["Ctrl" if m == "ctrl" else "Shift" for m in self.drag_mods]
            if self.drag_btn == "middle":
                words.append("中鍵")
            return "＋".join(words)
        return self.sticky.label()

    # ------------------------------------------------------------ 每一格

    def _pick(self, samples: Mapping[str, HandSample]) -> tuple[str | None, HandSample | None]:
        want = self.cfg.hand
        if want in ("left", "right"):
            return want, samples.get(want)
        if self.owner in samples:
            return self.owner, samples[self.owner]
        for h in ("right", "left"):
            if h in samples:
                return h, samples[h]
        return None, None

    def update(self, t: float, samples: Mapping[str, HandSample], other: HandSample | None = None) -> list[dict]:
        """一格：移動游標、點擊、拖曳、捲動、暫停與接著移。回傳給畫面的事件（移動不回）。滑鼠出錯就停下來。
        ``other``：另一隻手（兩手縮放；runtime 的 ``lab.more.zoom_partner`` 過了 presence 的規則才給）。"""
        with self._lock:
            if not self.active:
                return []
            out: list[dict] = []
            self.other = other
            try:
                self._update(t, samples, out)
                if self.ring is not None and (self.paused or self.press is None or not self.press.held):
                    self._close_ring(out, "gone")  # 環只在「捏住不動」的那一次捏開著
            except Exception as exc:  # noqa: BLE001 — 動不了游標（例如 macOS 還沒做）：停下來、說為什麼
                log.exception("空中滑鼠出錯")
                stopped = self.stop(t, f"error: {exc}")
                if stopped:
                    out.append(stopped)
            return out

    def _update(self, t: float, samples: Mapping[str, HandSample], out: list[dict]) -> None:
        self.t = t
        if self.started_at is None:
            self.started_at = t
        hand, s = self._pick(samples)
        if s is not None and self.owner is not None and hand != self.owner and not self.paused:
            self._lose(t, out, "lost")  # 換了一隻手（presence 讓別的手接手了、或改了設定）：先放開、從頭接
        if s is None or not in_frame(s.tip):
            self._lose(t, out, "lost")
            since = self.last_seen if self.last_seen is not None else self.started_at
            if self.cfg.idle_off > 0 and t - since >= self.cfg.idle_off * 60:
                stopped = self.stop(t, "idle")
                if stopped:
                    out.append(stopped)
            return
        self.owner = hand
        self.last_seen = t
        if s.paused == "frozen":  # presence：跟丟（寬限內）或手在忙——什麼都不動，按著的照樣按著
            self.momentum = None
            return
        self._track_dips(t, s)  # 對位中也記：打字的手剛回來那幾下也算
        if s.paused:  # 對位中（或其他 presence 說還不能用的）：不動、不點
            self._lose(t, out, s.paused)
            return
        if self.burst_until is not None:
            if t < self.burst_until:
                return
            self.burst_until = None
            self._set_hint(t, "", out, now=True)
        if self.paused:
            self._resume(t, s, out)
        self._engaged(t, s, out)

    def _engaged(self, t: float, s: HandSample, out: list[dict]) -> None:
        cfg = self.cfg
        self.aspect = aspect = aspect_of(s)
        an = anchor_of(s, cfg.anchor)
        palm = max(s.palm, 1e-4)
        # 手掌中心的速度（手掌／秒）：手在動的時候開始的捏不算；手掌的尺只在手慢的時候更新
        pa = s.palm_at if s.palm_at is not None else (s.center[0] * aspect, s.center[1])
        dt = t - self.prev_t if self.prev_t is not None else 0.0
        if self.prev_palm is not None and 0 < dt <= 0.2:
            raw = math.hypot(pa[0] - self.prev_palm[0], pa[1] - self.prev_palm[1]) / dt / palm
            k = 1.0 - math.exp(-dt / SPEED_TAU)
            self.hand_speed = k * raw + (1 - k) * self.hand_speed
        else:
            self.hand_speed = 0.0
        self.prev_palm, self.prev_t = pa, t
        if self.hand_speed <= FAST_PRESS:
            self.calm_since = t if self.calm_since is None else self.calm_since
        else:
            self.calm_since = None
        if self.palm_ref is None:
            self.palm_ref = palm
        elif self.hand_speed < PALM_SLOW and 0 < dt <= 0.2:
            self.palm_ref += (1.0 - math.exp(-dt / PALM_TAU)) * (palm - self.palm_ref)
        self.filter.min_cutoff = cfg.min_cutoff * (PRECISION_CUTOFF if self.lock else 1.0)
        f = self.filter(t, (an[0] * aspect, an[1]), self.palm_ref)
        self.anchor = f
        self.v_cm = math.hypot(*self.filter.velocity) / self.palm_ref * PALM_CM
        self.trail.append((t, f))
        while len(self.trail) > 2 and t - self.trail[1][0] >= PRECISION_HOLD:
            self.trail.popleft()

        can_click = not near_edge(s) and self.glide is None
        if self.sticky.expire(t):
            out.append({"op": "sticky", **self.sticky.public()})
        if self.pending is not None and t >= self.pending[0]:
            self._commit(t, can_click, out)
        if self.need_open and not touching(s, self.pinch_on):
            self.need_open = False
        self._zoom_frame(t, s, out)  # S-B：兩手縮放（先看：兩隻手都捏住時，這隻手的這一次捏就不是點、拖、環）
        if self.press is not None:
            self._pressed(t, s, f, out)
        elif not self.need_open and (s.pinching or (s.middle_pinch and (cfg.right_click or cfg.scroll_middle))
                                     or (cfg.ring_pinch_on and more.ring_finger_of(s, self.pinch_on, self.pinch_off))):
            self._press_start(t, s, f, can_click)
        elif cfg.scroll_two and s.two_up:
            self._scroll_two(s, out)
        elif self.scroll_ref is not None and self.scroll_ref.get("two"):
            self.scroll_ref = None
        if self.burst_until is not None:
            return  # 這一格點太快了：已經暫停（不動、不提醒別的）
        self._motion(t, s, f)
        if self.momentum is not None:
            self._coast(t)
        self._set_hint(t, self._want_hint(s, an), out)

    # ------------------------------------------------------------ 暫停、接著移

    def _lose(self, t: float, out: list[dict], why: str) -> None:
        """沒有手（presence 說暫停、對位中，或指尖出了畫面）：馬上放開按著的鍵、取消還沒送出的點擊、停掉慣性；游標留在原地。"""
        if self.dragging:  # 鍵絕對不能一直按著
            self.dragging = False
            btn = self._drag_up()
            out.append({"op": "up", "reason": "lost", **({"button": btn} if btn != "left" else {})})
        if self.pending is not None:
            out.append({"op": "click_cancelled", "reason": "lost"})
        self._close_ring(out, "lost")
        if self.sticky.clear():  # 黏鍵：任何暫停、離開都放掉（9.6）
            out.append({"op": "sticky", **self.sticky.public()})
        if self.zoom.engaged:
            self._zoom_end(out, "lost")
        self.press = None
        self.pending = None
        self.scroll_ref = None
        self.momentum = None
        self.glide = None
        self.flash = None
        self.approach_t = self.prev_near = None
        self.frozen, self.frozen_until = False, -math.inf
        self.lock, self.slow_since = False, None
        self._rebase()
        self.wait = why
        self._set_hint(t, "", out, now=True)
        if not self.paused:
            self.paused = True
            log.debug("空中滑鼠暫停（%s）", why)
            out.append({"op": "pause", "reason": "lost" if why in ("lost", "settling") else why})

    def _resume(self, t: float, s: HandSample, out: list[dict]) -> None:
        """presence 說接手了：relative 從游標**現在**的位置接著走（暫停時用真的滑鼠移過也接得上）；absolute 滑過去。
        拇指還碰著的（帶著捏回來）：那一次不算，放開再碰才算。"""
        self.paused = False
        self.wait = ""
        self._read_screen()
        here = self._where()
        if here is not None:
            self.cursor = self.sent = here
        self._rebase()
        self.palm_ref = max(s.palm, 1e-4)
        self.calm_since = None
        self.need_open = touching(s, self.pinch_on)
        if self.cfg.mapping == "absolute":
            self.glide = (t, self.cursor)
        log.debug("空中滑鼠接著移（%s）", self.cfg.mapping)
        out.append({"op": "resume"})

    def _where(self) -> tuple[float, float] | None:
        """平台層說游標現在在哪（主螢幕 0～1）；不知道回自己記得的。"""
        get = getattr(self.mouse, "position", None)
        if get is None:
            return self.cursor
        try:
            pos = get()
        except Exception:  # noqa: BLE001 — 讀不到就用自己記得的位置
            log.debug("讀不到游標位置", exc_info=True)
            return self.cursor
        return self.cursor if pos is None else (_clamp01(float(pos[0])), _clamp01(float(pos[1])))

    def _read_screen(self) -> None:
        get = getattr(self.mouse, "screen_size", None)
        try:
            got = get() if get is not None else None
        except Exception:  # noqa: BLE001 — 讀不到就用 1920×1080
            got = None
        if got and got[0] > 0 and got[1] > 0:
            self.screen = (int(got[0]), int(got[1]))

    def _want_hint(self, s: HandSample, an: tuple[float, float]) -> str:
        if near_edge(s):
            return "frame"
        if self.cfg.mapping == "relative" and self.cursor is not None and not self.dragging:
            (u, v), (cu, cv) = region_raw(an, self.cfg.margin_x, self.cfg.margin_y), self.cursor
            if ((u <= 0 and cu > SCREEN_EDGE) or (u >= 1 and cu < 1 - SCREEN_EDGE)
                    or (v <= 0 and cv > SCREEN_EDGE) or (v >= 1 and cv < 1 - SCREEN_EDGE)):
                return "region"
        return ""

    def _set_hint(self, t: float, want: str, out: list[dict], now: bool = False) -> None:
        if want:
            self.hint_until = t + HINT_HOLD
        elif not now and t < self.hint_until:
            return  # 剛離開邊上：提醒再留一下，不要閃
        if want != self.hint:
            self.hint = want
            out.append({"op": "hint", "hint": want})

    # ------------------------------------------------------------ 移動：凍住、倒帶、相對／絕對、精準鎖

    def _approaching(self, t: float, s: HandSample) -> bool:
        """拇指正在往食指或中指靠（距離在縮、已經 < pinch_off）：凍住，最多 APPROACH_MAX 秒（沒碰到就放）。"""
        r = s.fingers
        near = min(r[0], r[1]) if r is not None else (self.pinch_off * 0.9 if s.closing else 9.0)
        prev, self.prev_near = self.prev_near, near
        if near >= self.pinch_off:
            self.approach_t = None
            return False
        if self.approach_t is None:
            if prev is None or (r is not None and near < prev - 1e-3) or (r is None and prev >= self.pinch_off):
                self.approach_t = t
            else:
                return False
        return t - self.approach_t <= APPROACH_MAX

    def _motion(self, t: float, s: HandSample, f: tuple[float, float]) -> None:
        p = self.press
        if self.dragging and p is not None and p.open:
            return  # 拖曳中手指分開了一格：先不動（第二格確定了就在這裡放開；只是抖一下的話，下一格把這段補上）
        frozen = False
        if not self.dragging:
            approach = self._approaching(t, s)
            frozen = (approach or self.pending is not None or t < self.frozen_until or self.scroll_ref is not None
                      or (p is not None and not p.blocked and p.finger != "unsure") or self.zoom.engaged)
        if frozen:
            if not self.frozen:
                self._rewind(t)
                self.base = self.lref = None  # 解凍的時候從那一刻的錨點重新算：凍住時走的路丟掉，不會跳
                self.lock, self.slow_since = False, None
            self.frozen = True
            if p is not None and p.at is None and not p.blocked:
                p.at = self.cursor
            return
        self.frozen = False
        self._follow(t, f)

    def _rewind(self, t: float) -> None:
        """凍住的那一刻：游標退回 REWIND 秒以前的位置（捏、點的那一下會帶著手動一點）。"""
        back = None
        for when, pos in self.history:
            if when <= t - REWIND + 1e-6:
                back = pos
            else:
                break
        if back is not None and back != self.cursor:
            self._move(back)

    def _follow(self, t: float, f: tuple[float, float]) -> None:
        cfg = self.cfg
        palm = self.palm_ref or 0.15
        if cfg.mapping == "absolute":
            target = self._absolute(t, f)
        else:
            if self.base is None or self.cursor is None:
                self.base = self.lref = f
                if self.cursor is None:  # 完全不知道游標在哪（平台讀不到）：只有這一次從指的地方開始
                    self._move(self._absolute(t, f))
                self._remember(t)
                return
            self._precision(t)
            if self.lock:
                r = PRECISION_DEAD * palm
                e = (f[0] - self.lref[0], f[1] - self.lref[1])
                n = math.hypot(*e)
                if n > r:
                    k = 1.0 - r / n
                    self.lref = (self.lref[0] + e[0] * k, self.lref[1] + e[1] * k)
                d = (self.lref[0] - self.base[0], self.lref[1] - self.base[1])
                self.base = self.lref
            else:
                d = (f[0] - self.base[0], f[1] - self.base[1])
                self.base = self.lref = f
            du, dv = self._to_screen(d)
            target = (_clamp01(self.cursor[0] + du), _clamp01(self.cursor[1] + dv))
        if self.repay is not None:
            r = self.repay
            frac = min(1.0, (t - r["t0"]) / REPAY)
            if cfg.mapping == "absolute":
                left = 1.0 - frac
                target = (_clamp01(target[0] - r["offset"][0] * left), _clamp01(target[1] - r["offset"][1] * left))
            else:
                inc = frac - r["done"]
                target = (_clamp01(target[0] + r["offset"][0] * inc), _clamp01(target[1] + r["offset"][1] * inc))
            r["done"] = frac
            if frac >= 1.0:
                self.repay = None
        self._move(target)
        self._remember(t)

    def _to_screen(self, d: tuple[float, float]) -> tuple[float, float]:
        """錨點的位移（畫面高度單位）→ 游標的位移（主螢幕 0～1）：公分 × 增益（螢幕寬／公分），上下再乘 y_boost 與螢幕的寬高比。"""
        palm = self.palm_ref or 0.15
        v = min(self.v_cm, self._net_speed(0.0)) if self.lock else self.v_cm  # 精準鎖：瞬間的速度大半是雜訊，看淨位移
        g = gain_at(v, self.cfg.curve()) * (PRECISION_GAIN if self.lock else 1.0)
        cx, cy = d[0] / palm * PALM_CM, d[1] / palm * PALM_CM
        w, h = self.screen
        return g * cx, g * cy * self.cfg.y_boost * w / max(1, h)

    def _net_speed(self, t: float) -> float:
        """濾過的錨點最近 PRECISION_HOLD 秒「淨」走了多快（公分／秒）：舉著不動時 MediaPipe 的雜訊讓瞬間的速度有 1～2 公分／秒，
        淨位移才分得出「停住」與「慢慢移」。"""
        if len(self.trail) < 2 or not self.palm_ref:
            return math.inf
        (t0, a), (t1, b) = self.trail[0], self.trail[-1]
        if t1 - t0 < PRECISION_HOLD * 0.8:
            return math.inf
        return math.hypot(b[0] - a[0], b[1] - a[1]) / (t1 - t0) / self.palm_ref * PALM_CM

    def _precision(self, t: float) -> None:
        if not self.cfg.precision or self.dragging:
            self.lock, self.slow_since = False, None
            return
        if not self.lock and self._net_speed(t) < PRECISION_ENTER:  # 淨位移量的就是「最近 PRECISION_HOLD 秒都很慢」
            self.lock = True
            self.lref = self.base
        self.fast_frames = self.fast_frames + 1 if self.v_cm > PRECISION_EXIT else 0
        if self.fast_frames >= 2:  # 連續兩格快過 PRECISION_EXIT 才解開（靜止時雜訊偶爾一格衝過去，不算）
            self.lock = False

    def _absolute(self, t: float, f: tuple[float, float]) -> tuple[float, float]:
        """絕對對應：錨點在範圍裡的位置 → −2%～102% 的螢幕（夾回來）；手剛回來時 ABS_GLIDE 秒滑過去。"""
        cfg = self.cfg
        u, v = region_raw((f[0] / self.aspect, f[1]), cfg.margin_x, cfg.margin_y)
        target = (_clamp01(-ABS_STRETCH + u * (1 + 2 * ABS_STRETCH)), _clamp01(-ABS_STRETCH + v * (1 + 2 * ABS_STRETCH)))
        if self.glide is not None:
            t0, start = self.glide
            k = (t - t0) / ABS_GLIDE
            if k >= 1.0 or start is None:
                self.glide = None
            else:
                target = (start[0] + (target[0] - start[0]) * k, start[1] + (target[1] - start[1]) * k)
        return target

    def _remember(self, t: float) -> None:
        if self.cursor is None:
            return
        self.history.append((t, self.cursor))
        while self.history and t - self.history[0][0] > REWIND_KEEP:
            self.history.popleft()

    def _move(self, target: tuple[float, float]) -> None:
        self.cursor = target
        if self.sent is None or abs(target[0] - self.sent[0]) > MOVE_EPS or abs(target[1] - self.sent[1]) > MOVE_EPS:
            self.mouse.move(target[0], target[1])
            self.sent = target

    # ------------------------------------------------------------ 按鍵：碰到、哪一根、死區、放開

    def _track_dips(self, t: float, s: HandSample) -> None:
        """記下每一次拇指碰到食指或中指（< pinch_on，分開到兩個門檻中間才算結束）：一直在碰的手＝打字、按空白鍵、比手畫腳。"""
        r = s.fingers
        near = min(r[0], r[1]) if r is not None else (0.0 if (s.pinching or s.middle_pinch) else 1.0)
        if near < self.pinch_on and not self.dipping:
            self.dips.append(t)
            self.dipping = True
        elif near > (self.pinch_on + self.pinch_off) / 2:
            self.dipping = False
        while self.dips and t - self.dips[0] > FIDGET_WINDOW:
            self.dips.popleft()

    def _counted(self, dip: float | None) -> None:
        """這一次碰到變成了點擊或拖曳：不算手指亂動（連點兩下、三下的下一下照樣算）。"""
        try:
            self.dips.remove(dip)
        except ValueError:
            pass

    def _press_start(self, t: float, s: HandSample, f: tuple[float, float], can_click: bool) -> None:
        finger = self._finger(s)
        if finger is None and self.cfg.ring_pinch_on and more.ring_finger_of(s, self.pinch_on, self.pinch_off):
            finger = "ring"  # S-B：拇指碰無名指＝中鍵（校正量過才有）
        if finger is None:
            return
        if finger == "middle" and not (self.cfg.right_click or self.cfg.scroll_middle):
            return
        self.momentum = None  # 「點一下停」：任何一次捏都停掉慣性
        dip = self.dips[-1] if self.dips else None
        fidget = sum(1 for d in self.dips if d != dip and t - d <= FIDGET_WINDOW) >= FIDGET_DIPS
        blocked = ("glide" if self.glide is not None else "edge" if not can_click
                   else "moving" if self.hand_speed > FAST_PRESS else "fidget" if fidget else "")
        nodrag = self.calm_since is None or t - self.calm_since < STILL_BEFORE_DRAG
        r = s.fingers
        near = [r[FINGER_AT[finger]]] if r is not None and finger in FINGER_AT else []
        self.press = Press(t0=t, finger=finger, anchor0=f, blocked=blocked, nodrag=nodrag, held_until=t, dip=dip,
                           near=near)

    def _held(self, s: HandSample, finger: str) -> bool:
        r = s.fingers
        if finger == "index":
            return s.pinching
        if finger == "ring":
            return more.ring_held(s, self.pinch_off)
        if finger == "middle":
            return s.middle_pinch or (r is not None and r[1] < self.pinch_off)
        return s.pinching or s.middle_pinch or (r is not None and min(r) < self.pinch_off)

    def _hold_at(self) -> float:
        return self.cfg.more_hold if self.cfg.more_hold > 0 else CLICK_SLOW

    def _pressed(self, t: float, s: HandSample, f: tuple[float, float], out: list[dict]) -> None:
        p = self.press
        if not p.decided:
            got = self._finger(s)
            if got is not None and got != p.finger:
                p.finger = "unsure"  # 開頭的 0.1 秒裡換了手指：寧可漏
            if t - p.t0 >= DECIDE - 1e-6:
                p.decided = True
                if p.finger == "unsure" and not p.blocked:
                    self.flash = ("unsure", t + FLASH)
                    out.append({"op": "click_cancelled", "reason": "unsure"})
        if self._held(s, p.finger):
            p.open, p.held_until = 0, t
            if s.fingers is not None and p.finger in FINGER_AT:
                p.near.append(s.fingers[FINGER_AT[p.finger]])
        else:
            if not p.open:
                p.open_t = t
            p.open += 1
            if p.open >= RELEASE_FRAMES:
                self._release(t, out)
            return  # 這一格分開了：先等下一格確定（拖曳中游標照樣跟）
        palm = self.palm_ref or 0.15
        moved = math.hypot(f[0] - p.anchor0[0], f[1] - p.anchor0[1]) / palm
        p.far = max(p.far, moved)
        if p.blocked or not p.decided:
            return
        if p.finger in ("index", "ring"):  # 無名指（S-B，量過才有）：點＝中鍵、捏住移動＝中鍵拖
            if self.dragging:
                if p.drag_t is not None and t - p.drag_t > DRAG_MAX:
                    self.dragging = False
                    btn = self._drag_up()
                    p.blocked = "too_long"
                    self.frozen_until = t + RELEASE_FREEZE
                    log.info("拖曳按太久了（%.0f 秒）：先放開", DRAG_MAX)
                    out.append({"op": "up", "button": btn, "reason": "too_long"})
            elif self.ring is not None:
                self._ring_point(t, f, out)  # S-B：環開著，移動是在選方向
            elif moved > DEAD_ZONE:
                if p.nodrag:
                    p.blocked = "moving"  # 捏之前手沒停：可以點、不能拖（游標放開，照常跟手）
                elif p.firm > self.firm:
                    p.blocked = "loose"   # 拇指只是靠著（拿手機、杯子）：不拖
                else:
                    self._drag_start(t, f, out)
            elif p.finger == "index" and not p.held and t - p.t0 >= self._hold_at():
                p.held = True
                out.append({"op": "hold", "button": "left"})
                self._open_ring(t, p, f, out)
            elif p.finger == "index" and p.held and not p.rang:
                self._open_ring(t, p, f, out)  # 滿 more_hold 秒的那一格手正在動（要開始拖了）：停住了才長環
        elif p.finger == "middle":
            if p.scroll:
                self._scroll(f)
            elif self.cfg.scroll_middle and p.far > RIGHT_MOVE:
                axis = self._axis(f, p.anchor0)
                if axis:
                    p.scroll = axis
                    self.scroll_ref = {"axis": axis, "last": f, "acc": 0.0}
                    out.append({"op": "scroll", "axis": axis})

    def _release(self, t: float, out: list[dict]) -> None:
        p, self.press = self.press, None
        self.frozen_until = t + RELEASE_FREEZE
        ring = self._close_ring(out, "release")
        if self.dragging:
            self.dragging = False
            out.append({"op": "up", "button": self._drag_up()})
            return
        if p.scroll:
            self.scroll_ref = None
            out.append({"op": "scroll_end"})
            if self.cfg.momentum and abs(p.v_axis) > MOMENTUM_MIN:
                self.momentum = {"axis": p.scroll, "v": self._wheel_units(p.scroll, p.v_axis), "t": t, "acc": 0.0}
            return
        if p.blocked or p.finger == "unsure" or p.firm > self.firm:
            return  # 不算的那一次；拇指只是靠著、沒碰實（拿手機滑螢幕、握杯子）也不算
        dur = p.held_until - p.t0
        if p.finger == "index":
            if p.held and ring is not None:
                self._choose(t, ring.choice, p, p.open_t + COMMIT, out)  # S-B：環上選的那一格（原地放開＝取消）
            elif p.held:
                out.append({"op": "click_cancelled", "reason": "held"})  # 捏住不動很久＝「按住」：原地放開什麼都不送
            elif self.sticky.middle is not None and self.sticky.take_middle(t):
                # 選了「下一下拖用中鍵」卻只點一下：不送（寧可漏；要中鍵點一下走環的「中鍵」），用掉
                out.append({"op": "click_cancelled", "reason": "middle_drag"})
                out.append({"op": "sticky", **self.sticky.public()})
            elif dur <= self._hold_at() + 1e-6 and p.at is not None:
                self.pending = (p.open_t + COMMIT, "left", p.at, p.dip)  # 從手指分開的那一格算 COMMIT 秒
        elif p.finger == "ring" and dur <= CLICK_MAX + 1e-6 and p.far < RIGHT_MOVE and p.at is not None:
            self.pending = (p.open_t + COMMIT, "middle", p.at, p.dip)  # S-B：拇指碰無名指一下＝中鍵
        elif (p.finger == "middle" and self.cfg.right_click and dur <= CLICK_MAX + 1e-6 and p.far < RIGHT_MOVE
              and p.at is not None):
            self.pending = (p.open_t + COMMIT, "right", p.at, p.dip)

    def _drag_start(self, t: float, f: tuple[float, float], out: list[dict]) -> None:
        """移出死區：在**凍住的那一點**按下，然後游標才開始跟；死區裡走掉的那一段在 REPAY 秒內慢慢還。"""
        p = self.press
        at = p.at or self.cursor
        if at is None:
            p.blocked = "unknown"
            return
        if t - self.last_click < CLICK_GAP:
            p.blocked = "rate"
            return
        if self._elevated(at):
            p.blocked = "elevated"
            self.flash = ("elevated", t + FLASH)
            out.append({"op": "click_cancelled", "reason": "elevated"})
            return
        if not self._room_for_down(t, out):
            return
        btn = "middle" if p.finger == "ring" or self.sticky.take_middle(t) else "left"  # S-B：中鍵拖
        mods = self.sticky.take(t)  # S-B：黏鍵跟著這一次拖（按著、放開拖曳時一起放開）
        if self.sent != at:
            self._move(at)
        if mods:
            self.mouse.keys(mods, True)
        try:
            self.mouse.button(btn, True)
        except Exception:
            if mods:
                self.mouse.keys(mods, False)
            raise
        self.dragging = True
        self.drag_btn, self.drag_mods = btn, mods
        p.drag_t = t
        self._counted(p.dip)
        self.last_click = t
        self.downs.append(t)
        self.group = None
        self.lock, self.slow_since = False, None
        if self.cfg.mapping == "absolute":
            target = self._absolute(t, f)
            offset = (target[0] - at[0], target[1] - at[1])
        else:
            offset = self._to_screen((f[0] - p.anchor0[0], f[1] - p.anchor0[1]))
        self.repay = {"offset": offset, "t0": t, "done": 0.0}
        self.base = self.lref = f
        self.frozen = False
        out.append({"op": "down", "button": btn, **({"mods": list(mods)} if mods else {})})
        if mods or btn != "left":
            out.append({"op": "sticky", **self.sticky.public()})

    # ------------------------------------------------------------ S-B：「更多」環、黏鍵、兩手縮放（lab/more.py）

    def _open_ring(self, t: float, p: Press, f: tuple[float, float], out: list[dict]) -> None:
        """捏住不動滿 more_hold 秒：環長在凍住的游標旁（光圈畫）。拇指只是靠著（沒碰實）、不知道游標在哪＝不開。"""
        slots = more.slots_for(self.cfg)
        if not slots or p.firm > self.firm or p.at is None or self.v_cm > more.STILL_CM:
            return  # 手還在動（要拖了）：這一格不開，停住了才開（沒移出死區之前每一格再看一次）
        p.rang = True
        self.ring = more.Ring(t0=t, center=f, slots=slots)
        self.flash = None
        log.debug("空中滑鼠：「更多」環")
        out.append({"op": "ring", "phase": "open", "ring": self.ring.public(self.sticky)})

    def _ring_point(self, t: float, f: tuple[float, float], out: list[dict]) -> None:
        """環開著：手往哪邊移了多少（手掌）＝選哪一格；太久沒換格＝取消（這一次捏放開什麼都不送）。"""
        r, p = self.ring, self.press
        palm = self.palm_ref or 0.15
        if r.point(t, ((f[0] - r.center[0]) / palm, (f[1] - r.center[1]) / palm)):
            out.append({"op": "ring", "phase": "select", "ring": r.public(self.sticky)})
        if r.expired(t):
            self._close_ring(out, "timeout")
            p.blocked = "ring"
            out.append({"op": "click_cancelled", "reason": "ring_timeout"})

    def _close_ring(self, out: list[dict], reason: str) -> more.Ring | None:
        r, self.ring = self.ring, None
        if r is not None:
            out.append({"op": "ring", "phase": "closed", "reason": reason, "ring": None,
                        "selected": r.selected if reason in ("release", "key") else None})
        return r

    def _choose(self, t: float, what: str | None, p: Press, due: float, out: list[dict]) -> None:
        """環上選的那一格：中鍵、右鍵＝在凍住的那一點點一下（跟一般的點擊一樣等 COMMIT 秒、手不見就取消）；
        Ctrl／Shift／中鍵拖＝下一下（黏鍵）；取消或沒選＝什麼都不送。"""
        if what in ("middle", "right") and p.at is not None:
            self.pending = (due, what, p.at, p.dip)
            out.append({"op": "ring_choose", "do": what})
        elif what in ("ctrl", "shift", "middle_drag"):
            state = self.sticky.arm(t, what)
            self._counted(p.dip)
            log.debug("空中滑鼠：%s → %s", what, state)
            out.append({"op": "ring_choose", "do": what})
            out.append({"op": "sticky", **self.sticky.public()})
        else:
            out.append({"op": "click_cancelled", "reason": "ring"})

    def ring_key(self, key: str) -> list[dict]:
        """鍵盤（環開著時 runtime 註冊的全域快捷鍵）：↑ ↓ ← → 選格、Enter＝送出（跟放開一樣，之後這一次捏放開什麼都不送）。"""
        with self._lock:
            out: list[dict] = []
            r, p = self.ring, self.press
            if not self.active or r is None or p is None:
                return out
            if key in more.KEY_DIRS:
                if r.key(self.t, key):
                    out.append({"op": "ring", "phase": "select", "ring": r.public(self.sticky)})
            elif key == "enter":
                self._close_ring(out, "key")
                p.blocked = "ring"
                self._choose(self.t, r.choice, p, self.t + COMMIT, out)
            return out

    def _pinched(self, x: HandSample | None) -> bool:
        """兩手縮放：拇指碰食指（tracker 說捏著，碰得實、贏得明顯）。"""
        if x is None or not x.pinching:
            return False
        r = x.fingers
        return r is None or (r[0] < self.firm and self._finger(x) == "index")

    def _finger(self, s: HandSample) -> str | None:
        return finger_of(s, self.pinch_on, self.pinch_off)

    def _zoom_frame(self, t: float, s: HandSample, out: list[dict]) -> None:
        """兩手縮放（9.3）：兩隻手都捏住（這隻手的這一次捏還沒變成拖、沒開環）→ 停住 ZOOM_CONFIRM 秒 → 拉開／靠近每 10% 一格
        Ctrl＋滾輪（最多每 ZOOM_GAP 秒一格）。這一次捏就不是點了（放開什麼都不送）。"""
        z = self.zoom
        other = self.other if self.cfg.zoom == "two_hands" else None
        held = s.pinching
        theirs = other is not None and other.pinching and not near_edge(other)
        z.track_other(t, other, self._pinched(other) and not near_edge(other) if other is not None else False)
        if z.state == "idle":
            p = self.press
            if (other is not None and z.other_ok and z.other_since is not None and self._pinched(s)
                    and p is not None and abs(p.t0 - z.other_since) <= more.ZOOM_SYNC
                    and p.finger == "index" and not p.blocked and not p.held and not self.dragging
                    and self.ring is None and self.hand_speed <= FAST_PRESS):
                p.blocked = "zoom"  # 這一次捏不是點、拖、環了
                z.state, z.since, z.d0, z.open, z.sent = "pending", t, more.pinch_distance(s, other), 0, 0
                out.append({"op": "zoom", "phase": "pending"})
            return
        if other is None:
            self._zoom_end(out, "lost")
            return
        if not (held and theirs):
            z.open += 1
            if z.open >= more.ZOOM_RELEASE:
                self._zoom_end(out, "released")
            return
        z.open = 0
        d = max(more.pinch_distance(s, other), 1e-6)
        if z.state == "pending":
            if abs(d / z.d0 - 1.0) > more.ZOOM_STILL or self.hand_speed > FAST_PRESS or z.speed > more.ZOOM_FAST:
                z.since, z.d0 = t, d  # 還在動：等兩隻手都停住再開始
            elif t - z.since >= more.ZOOM_CONFIRM:
                z.state, z.d0 = "active", d
                log.debug("空中滑鼠：兩手縮放")
                out.append({"op": "zoom", "phase": "start"})
            return
        step = 1 if d / z.d0 >= more.ZOOM_STEP else -1 if d / z.d0 <= 1 / more.ZOOM_STEP else 0
        if not step:
            return
        # 欠太多格（一下拉很開）：最多再欠兩格，不要手停了還一直縮放
        z.d0 = max(z.d0, d / more.ZOOM_STEP ** 3) if step > 0 else min(z.d0, d * more.ZOOM_STEP ** 3)
        if t - z.last_sent < more.ZOOM_GAP:
            return
        at = self.cursor
        if at is not None and self._elevated(at):
            self.flash = ("elevated", t + FLASH)
            z.d0 = d
            return
        self.mouse.zoom(step)
        z.d0 *= more.ZOOM_STEP ** step
        z.last_sent = t
        z.sent += step
        out.append({"op": "zoom", "notches": step})

    def _zoom_end(self, out: list[dict], reason: str) -> None:
        z = self.zoom
        sent, was = z.sent, z.state
        z.reset()
        self.frozen_until = max(self.frozen_until, self.t + RELEASE_FREEZE)
        out.append({"op": "zoom", "phase": "end", "reason": reason, "notches": sent, "was": was})

    # ------------------------------------------------------------ 點擊：一群一群、雙擊三擊、點太快了

    def _commit(self, t: float, can_click: bool, out: list[dict]) -> None:
        """放開之後等了 COMMIT 秒的點擊：真的送出去，或取消。同一群的第 2、3 下送在第一下的那一點。"""
        _due, which, at, dip = self.pending
        self.pending = None
        if not can_click:
            out.append({"op": "click_cancelled", "reason": "edge"})
            return
        g = self.group
        cap = 3 if self.cfg.triple_click else 2
        same = (g is not None and g["button"] == which and g["n"] < cap and t - g["t"] <= self._double_click_time()
                and self._px(at, g["at"]) <= self._double_range())
        if not same and t - self.last_click < CLICK_GAP:
            out.append({"op": "click_cancelled", "reason": "rate"})
            return
        pos = g["at"] if same else at
        if self._elevated(pos):
            self.flash = ("elevated", t + FLASH)
            out.append({"op": "click_cancelled", "reason": "elevated"})
            return
        if not self._room_for_down(t, out):
            out.append({"op": "click_cancelled", "reason": "burst"})
            return
        if self.sent != pos:
            self._move(pos)  # 同一個點：Windows 才認得是連按兩下、三下
        mods = self.sticky.take(t)  # S-B：「下一下加 Ctrl／Shift」跟這一下一起送（送完自己放開）
        if mods:
            self.mouse.click(which, mods)
        else:
            self.mouse.click(which)
        self.last_click = t
        self.downs.append(t)
        self._counted(dip)
        n = g["n"] + 1 if same else 1
        self.group = {"t": t, "n": n, "at": pos, "button": which}
        ev = {"op": "click", "button": which, "count": n}
        if n == 2:
            ev["double"] = True
        elif n == 3:
            ev["triple"] = True
        if mods:
            ev["mods"] = list(mods)
        out.append(ev)
        if mods:
            out.append({"op": "sticky", **self.sticky.public()})

    def _px(self, a: tuple[float, float], b: tuple[float, float]) -> float:
        w, h = self.screen
        return math.hypot((a[0] - b[0]) * w, (a[1] - b[1]) * h)

    def _double_range(self) -> float:
        get = getattr(self.mouse, "double_click_range", None)
        try:
            got = get() if get is not None else None
        except Exception:  # noqa: BLE001
            got = None
        return float(max(DOUBLE_RANGE_PX, *(got or (0, 0))))

    def _double_click_time(self) -> float:
        get = getattr(self.mouse, "double_click_time", None)
        try:
            v = float(get()) if get is not None else DOUBLE_DEFAULT
        except Exception:  # noqa: BLE001 — 讀不到就用預設
            v = DOUBLE_DEFAULT
        return min(DOUBLE_MAX, max(DOUBLE_MIN, v))

    def _elevated(self, at: tuple[float, float]) -> bool:
        """游標底下是系統管理員的視窗嗎（Windows 會默默丟掉送給它的輸入：不送、說出來）。不知道＝照送。"""
        fn = getattr(self.mouse, "elevated_at", None)
        if fn is None:
            return False
        try:
            return fn(at[0], at[1]) is True
        except Exception:  # noqa: BLE001 — 讀不到＝不知道
            return False

    def _room_for_down(self, t: float, out: list[dict]) -> bool:
        """再按一下會不會太多（BURST_WINDOW 秒內超過 BURST_DOWNS 次）？太多＝不按、暫停一下。"""
        while self.downs and t - self.downs[0] > BURST_WINDOW:
            self.downs.popleft()
        if len(self.downs) < BURST_DOWNS:
            return True
        self._burst(t, out)
        return False

    def _burst(self, t: float, out: list[dict]) -> None:
        """點太快了（手在抖、或一直被當成捏）：放開、取消，暫停一下；之後拇指要先放開才算。"""
        if self.dragging:
            self.dragging = False
            btn = self._drag_up()
            out.append({"op": "up", "reason": "burst", **({"button": btn} if btn != "left" else {})})
        self._close_ring(out, "burst")
        if self.sticky.clear():
            out.append({"op": "sticky", **self.sticky.public()})
        if self.zoom.engaged:
            self._zoom_end(out, "burst")
        self.press = None
        self.pending = None
        self.scroll_ref = None
        self.momentum = None
        self.group = None
        self.downs.clear()
        self.burst_until = t + BURST_PAUSE
        self.need_open = True
        self._rebase()
        if not self.paused:
            self.paused = True
            out.append({"op": "pause", "reason": "burst"})
        self.wait = "burst"
        self.hint_until = t + BURST_PAUSE
        if self.hint != "burst":
            self.hint = "burst"
            out.append({"op": "hint", "hint": "burst"})
        log.info("空中滑鼠：點太快了，先暫停一下")

    # ------------------------------------------------------------ 捲動：拇指碰中指捏住拖（直、橫、慣性）；舊的食指＋中指

    def _axis(self, f: tuple[float, float], a0: tuple[float, float]) -> str:
        """第一個 AXIS_CM 決定直的還是橫的：一個方向是另一個的 AXIS_RATIO 倍；分不出來就再等一下（走更遠就看哪個大）。"""
        palm = self.palm_ref or 0.15
        dx, dy = abs(f[0] - a0[0]) / palm * PALM_CM, abs(f[1] - a0[1]) / palm * PALM_CM
        if math.hypot(dx, dy) < AXIS_CM:
            return ""
        if dy >= AXIS_RATIO * dx:
            return "v"
        if dx >= AXIS_RATIO * dy:
            return "h"
        if math.hypot(dx, dy) >= 3 * AXIS_CM:
            return "v" if dy >= dx else "h"
        return ""

    def _wheel_units(self, axis: str, cm: float) -> float:
        """手沿著那一軸走了 ``cm`` 公分（或公分／秒）→ 滾輪的單位（120＝一格；正的＝往上／往右捲）。
        natural：內容跟著手走（手往下＝內容往下＝往上捲；手往右＝內容往右＝往左捲）；wheel：反過來（像滾輪）。"""
        units = cm * self.cfg.scroll_speed / WHEEL_PX * 120.0
        sign = 1.0 if axis == "v" else -1.0
        if self.cfg.scroll_direction == "wheel":
            sign = -sign
        return units * sign

    def _scroll(self, f: tuple[float, float]) -> None:
        ref, p = self.scroll_ref, self.press
        if ref is None:
            return
        palm = self.palm_ref or 0.15
        i = 1 if ref["axis"] == "v" else 0
        cm = (f[i] - ref["last"][i]) / palm * PALM_CM
        ref["last"] = f
        k = min(1.0, max(0.0, (self.v_cm - 8.0) / 22.0))
        accel = 1.0 + (SCROLL_FAST - 1.0) * k * k * (3 - 2 * k)
        ref["acc"] += self._wheel_units(ref["axis"], cm * accel)
        p.v_axis = self.filter.velocity[i] / palm * PALM_CM * accel
        self._send_wheel(ref, ref["axis"])

    def _send_wheel(self, ref: dict, axis: str) -> None:
        n = int(ref["acc"])
        if abs(n) < WHEEL_MIN:
            return
        n = max(-SCROLL_MAX, min(SCROLL_MAX, n))
        ref["acc"] -= n
        wheel = getattr(self.mouse, "wheel", None)
        if wheel is not None:
            wheel(n, horizontal=axis == "h")
            return
        notches = int(n / 120)  # 只會送整格的滑鼠：累積到一格才送
        ref["acc"] += n - notches * 120
        if notches:
            (self.mouse.hscroll if axis == "h" else self.mouse.scroll)(notches)

    def _coast(self, t: float) -> None:
        """慣性：照放開時的速度繼續捲、指數衰減；慢於 MOMENTUM_STOP 像素／秒就停。"""
        m = self.momentum
        dt = t - m["t"]
        m["t"] = t
        if dt <= 0:
            return
        m["v"] *= math.exp(-dt / MOMENTUM_TAU)
        if abs(m["v"]) / 120.0 * WHEEL_PX < MOMENTUM_STOP:
            self.momentum = None
            return
        m["acc"] += m["v"] * dt
        self._send_wheel(m, m["axis"])

    def _scroll_two(self, s: HandSample, out: list[dict]) -> None:
        """舊的捲動（``scroll = "two_finger"``）：比食指＋中指上下移動，每 SCROLL_STEP 個手掌一格（手往上＝往上捲）。"""
        y = s.tips2[1]
        ref = self.scroll_ref
        if ref is None or not ref.get("two"):
            self.scroll_ref = {"two": True, "y": y, "axis": "v"}
            return
        step = SCROLL_STEP * max(s.palm, 1e-3)
        q = -(y - ref["y"]) / step
        n = int(q + math.copysign(1e-9, q))  # 剛好一整格的時候浮點數別少算一格
        if n:
            n = max(-MAX_SCROLL, min(MAX_SCROLL, n))
            self.mouse.scroll(n)
            ref["y"] -= n * step
            out.append({"op": "scroll", "notches": n})
