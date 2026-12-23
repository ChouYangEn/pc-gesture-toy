"""校正與空中滑鼠的教學（**P12**）。

設計：docs/plans/camera-controller.md 4.8（校正六步、60 秒教學、「練習的限制」）、docs/plans/v040-experience.md 4.1／4.4／4.9
（臉的區域、鍵盤帶、主要用哪隻手）、9.8（教學）、§11 P12；約定：docs/plans/v040-contract.md（這一包擁有這支、``web/calibrate.js``、
``web/calibrate.css``、``web/practice.js``、``/api/calibrate/``）。說明：docs/calibrate.md。

**校正**（≤ 60 秒，每一步都可以跳過、可以重來；沒有鏡頭時只剩「哪隻手」與「回到預設」）：

| 步驟 | 你做什麼 | 量什麼 → 寫到哪 |
|---|---|---|
| ``hand`` | 點「右手」或「左手」 | ``[presence] main_hand`` |
| ``region`` | 手肘放桌上，像擦一扇小窗戶一樣隨便移 6 秒 | 錨點的 5%～95% 分位數、各邊放寬 15% → ``[air_mouse] margin_x／margin_y``（P2 的範圍是左右、上下對稱的：取包住你的範圍的那一個）；你的範圍有多寬 → 四組增益裡最接近「移過整個範圍＝1.2 個螢幕寬」的那一組（``speed``，P2）；你平常的手掌多大 → ``[presence] palm`` |
| ``keyboard`` | 手放回鍵盤上 2 秒 | 手掌中心的高度再往上 3% → ``[presence] keyboard_line``；看不到放在鍵盤上的手＝不用鍵盤帶（拿掉） |
| ``still`` | 手舉著不動 2 秒 | 錨點的抖動 → 精準增益下殘餘抖動 ≤ 0.5 像素要的 ``min_cutoff``（只會往下調：比預設穩就照預設） |
| ``pinch`` | 捏緊、自然地放開，3 次 | 你捏得多緊、放開時手指鬆到哪 → 你自己的 ``[gestures] pinch_on／pinch_off``（放開只鬆一點的人也放得開；拇指只是靠著不算捏） |
| ``face`` | 手托著下巴 2 秒（選） | 頭的區域 → ``[presence] face_zone`` |

量的方法全部是這裡的純函式（:func:`fit_region`、:func:`keyboard_line`、:func:`jitter`、:func:`pinch_thresholds`…；
``tests/test_calibrate.py`` 用合成的軌跡測）。錄的時候只在記憶體裡留每一格的幾個數字（手掌中心、錨點、手掌大小、拇指到食指的距離），
**不留影像**、不寫檔、不進 log；算完就丟。寫設定檔走設定畫面同一條路（``settings.Store.apply``：同一個驗證器、要版本、先備份），
寫進去的數字只從這裡量到的來（請求只說「要哪幾步」），「回到預設」拿掉校正寫的每一個鍵。

**教學**（``web/calibrate.js``：移動、點、雙擊、拖、右鍵、捲、暫停再回來、停）**只在 GestureToy 自己的視窗上真的點**：
教學開著時空中滑鼠拿到的滑鼠換成 :class:`GuardMouse`——按下、捲動之前看游標是不是在 GestureToy 的視窗上（``runtime.WINDOW_TITLE``
的那個視窗、而且它在最前面），不是就**不送**（游標照樣動），網頁說「這一下在視窗外面，沒有送出」。放開一定送（不會有按著的鍵）。
網頁每 10 秒說一聲「還開著」；30 秒沒說（網頁不見了）或開了 15 分鐘就自己收掉。
"""

from __future__ import annotations

import logging
import math
import statistics
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Sequence

from ..gestures.detector import DetectorConfig
from ..gestures.strokes import PALM_CM
from ..hooks import Extension
from ..platform.mouse import Mouse
from . import air_mouse as airmod

log = logging.getLogger(__name__)

# ---------------------------------------------------------------- 步驟
STEPS = ("hand", "region", "keyboard", "still", "pinch", "face")   # 照這個順序（face 是選的）
RECORD = {"region": 6.0, "keyboard": 2.0, "still": 2.0, "pinch": 6.0, "face": 2.0}  # 錄幾秒（寫死；請求不能改）
MIN_FRAMES = {"region": 30, "keyboard": 12, "still": 20, "pinch": 40, "face": 12}  # 至少要看到手幾格才算
SEEN_SHARE = 0.4      # 錄的這段時間裡，至少這麼多格看得到手（不然＝「看不到手」）
MAX_SAMPLES = 2400    # 一段最多留幾筆（30 fps × 6 秒 × 2 隻手 ＝ 360；多的是保險）
STALL = 2.5           # 錄的時間到了再等這麼久還沒有新的一格（鏡頭停了）：用已經有的算
HANDS = ("left", "right")
CAMERA_OFF = ("off", "error", "unavailable")  # 鏡頭這幾個狀態＝量不到（app.js 的 camOn()）

# ---------------------------------------------------------------- 量的方法（數字寫在這裡，測試照這些算）
REGION_LO, REGION_HI = 0.05, 0.95   # 舒服的範圍：錨點的分位數
REGION_PAD = 0.15                   # 各邊再放寬範圍寬的這麼多
REGION_MIN = (0.25, 0.20)           # 至少這麼大（畫面的比例：寬、高）
REGION_EDGE = 0.06                  # 離畫面邊至少這麼遠
SWEEP = 1.2                         # 增益：以中等速度移過你的範圍 ≈ 這麼多個螢幕寬
SWEEP_SPEED = 10.0                  # 「中等速度」（公分／秒）
KEY_RAISE = 0.03                    # 鍵盤帶：手掌中心的高度再往上這麼多（畫面高）
KEY_RANGE = (0.5, 0.97)             # 鍵盤帶只會在畫面下半部（在上面＝鏡頭擺法不對，不設）
KEY_CLEAR = 0.02                    # 鍵盤帶要在你操作的範圍（region 那一步手掌中心的 90%）下面這麼多
JITTER_PX = 0.5                     # 靜止時精準增益下的殘餘抖動（像素）
SCREEN_W = 1920                     # 算像素用的螢幕寬（主螢幕讀不到時）
CUTOFF_MIN = 0.2                    # min_cutoff 最低到這裡（再低就黏得動不了）；上限＝預設（只會更穩，不會更跟手）
PINCH_SPAN_MIN = 0.25               # 捏緊與放開至少要差這麼多（手掌）才分得出來
PINCH_MARGIN = (0.08, 0.2)          # 放開的門檻比你放開時近：至少 0.08、或捏緊到放開的 2 成（取大的）
PINCH_ABOVE = 0.1                   # 捏住的門檻比你捏緊時遠這麼多（捏得比較鬆的人）
PINCH_ON_MIN = 0.2                  # 捏住的門檻最低（再低快捏快放會來不及：手勢盒、用手選的指標有平滑）
PINCH_GAP = 0.12                    # 放開至少比捏住遠這麼多（遲滯）
PINCH_DEBOUNCE = 0.05               # 分段時在中線上下這麼多才算換邊（一格的抖動不算）
LOOSE = 0.19                        # 捏緊的中位數比這個鬆：空中滑鼠的「要碰實」可能不點（提示捏緊一點）
FACE_HALF = 0.2                     # 頭的區域：托下巴那隻手的左右各這麼寬
FACE_BELOW = 0.05                   # 頭的區域的下緣：托下巴的手掌中心再往下這麼多
FACE_Y = (0.2, 0.85)                # 托下巴的手掌中心要在這個高度之間（不然是量錯了）
PALM_RANGE = (0.03, 0.8)            # 手掌大小（畫面高）合理的範圍（跟 config 的 [presence] palm 同一組）

# ---------------------------------------------------------------- 教學
TUTORIAL_IDLE = 30.0  # 網頁這麼久沒說「還開著」：收掉教學
TUTORIAL_MAX = 900.0  # 教學最多開這麼久（15 分鐘）

DEFAULT_PINCH = (DetectorConfig.pinch_on, DetectorConfig.pinch_off)  # 0.35／0.55

# 量不到的原因（代號；網頁 calibrate.js 的 WHY 說人話）
WHY = ("camera", "not_seen", "few", "no_pinch", "overlap", "high", "cancelled")


# ================================================================ 純函式：一格的幾個數字

@dataclass(frozen=True)
class Sample:
    """錄的時候每一格每一隻手留的東西（只有數字；正規化座標＝畫面的 0～1）。"""

    t: float
    hand: str
    center: tuple[float, float]     # 手掌中心（正規化）
    anchor: tuple[float, float]     # 空中滑鼠的錨點＝0.6×食指根＋0.4×手掌中心（正規化，P2 的預設 knuckle）
    palm: float                     # 手掌大小（畫面高度）
    pinch: float                    # 拇指尖到食指尖 ÷ 手掌
    aspect: float = 4 / 3


def sample_of(t: float, hand: str, frame: Any) -> Sample:
    """一隻手（``landmarks.HandFrame``）→ :class:`Sample`。"""
    pts = frame.points
    cx = sum(pts[i][0] for i in (0, 5, 9, 13, 17)) / 5
    cy = sum(pts[i][1] for i in (0, 5, 9, 13, 17)) / 5
    k = pts[5]
    w = getattr(airmod, "KNUCKLE_W", 0.6)
    return Sample(t, hand, (cx, cy), (w * k[0] + (1 - w) * cx, w * k[1] + (1 - w) * cy),
                  float(frame.palm_size), float(frame.pinch_ratio), float(frame.aspect))


def _q(values: Sequence[float], q: float) -> float:
    """分位數（線性內插；``q`` 0～1）。"""
    v = sorted(values)
    if not v:
        raise ValueError("沒有數字")
    pos = q * (len(v) - 1)
    lo = math.floor(pos)
    hi = min(lo + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (pos - lo)


def _r(x: float, n: int = 3) -> float:
    return round(float(x), n)


def usual_palm(samples: Iterable[Sample]) -> float | None:
    """你平常的手掌多大（畫面高度）：中位數。"""
    v = [s.palm for s in samples if s.palm > 0]
    if len(v) < 5:
        return None
    p = statistics.median(v)
    return _r(p) if PALM_RANGE[0] <= p <= PALM_RANGE[1] else None


def fit_region(points: Sequence[tuple[float, float]]) -> tuple[float, float, float, float] | None:
    """舒服的範圍（camera-controller.md 4.8.1 第 3 步）：分位數 5%～95%、各邊放寬 15%、至少 0.25×0.2、離畫面邊 ≥ 6%。
    回傳 (左, 上, 右, 下)（正規化座標）；點太少回 None。"""
    if len(points) < MIN_FRAMES["region"]:
        return None
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    box = []
    for vals, least in ((xs, REGION_MIN[0]), (ys, REGION_MIN[1])):
        lo, hi = _q(vals, REGION_LO), _q(vals, REGION_HI)
        pad = (hi - lo) * REGION_PAD
        lo, hi = lo - pad, hi + pad
        if hi - lo < least:  # 太小：照中心撐開
            mid = (lo + hi) / 2
            lo, hi = mid - least / 2, mid + least / 2
        lo, hi = max(lo, REGION_EDGE), min(hi, 1 - REGION_EDGE)
        if hi - lo < least:  # 撐開之後頂到邊：往另一邊推
            if lo <= REGION_EDGE + 1e-9:
                hi = min(1 - REGION_EDGE, lo + least)
            else:
                lo = max(REGION_EDGE, hi - least)
        box.append((lo, hi))
    (x0, x1), (y0, y1) = box
    return (_r(x0), _r(y0), _r(x1), _r(y1))


def margins_of(region: tuple[float, float, float, float]) -> tuple[float, float]:
    """P2 的範圍是對稱的（``margin_x``／``margin_y``：左右、上下各扣多少）：取**包住**你的範圍的那一個（兩邊比較小的那一邊），
    「到邊了」只會在你的範圍外面才提醒。上限 0.4（設定的驗證器）。"""
    x0, y0, x1, y1 = region
    mx = min(x0, 1 - x1)
    my = min(y0, 1 - y1)
    return (_r(max(0.0, min(0.4, mx))), _r(max(0.0, min(0.4, my))))


def span_cm(points: Sequence[tuple[float, float]], palm: float, aspect: float) -> float | None:
    """你的範圍有多寬（公分；沒有放寬的 5%～95%）。手掌（畫面高度）≈ 9 公分。"""
    if len(points) < MIN_FRAMES["region"] or palm <= 0:
        return None
    xs = [p[0] for p in points]
    width = (_q(xs, REGION_HI) - _q(xs, REGION_LO)) * aspect  # 畫面高度單位
    return width / palm * PALM_CM


def _gain(v_cm: float, curve: tuple[float, float, float, float]) -> float:
    fn = getattr(airmod, "gain_at", None)
    if fn is not None:
        return fn(v_cm, curve)
    g_min, g_max, v_mid, v_w = curve
    return g_min + (g_max - g_min) / (1.0 + math.exp(-max(-60.0, min(60.0, (v_cm - v_mid) / v_w))))


def speed_for(width_cm: float | None) -> str | None:
    """四組增益（P2 的 ``speed``）裡，以中等速度移過你的範圍最接近 1.2 個螢幕寬的那一組（4.4「校正會把整條曲線乘一個倍數」：
    我們只有四組，挑最近的那一組）。空中滑鼠還沒有四組（P2 還沒併）回 None。"""
    gains = getattr(airmod, "GAINS", None)
    speeds = getattr(airmod, "SPEEDS", None)
    if not gains or not speeds or not width_cm or width_cm <= 0:
        return None
    return min(speeds, key=lambda s: abs(math.log(max(1e-6, _gain(SWEEP_SPEED, gains[s]) * width_cm) / SWEEP)))


def keyboard_line(samples: Sequence[Sample], frames: int, region_y: float | None = None) -> tuple[float | None, str]:
    """鍵盤帶（4.4）：手放在鍵盤上時，每一格比較高的那隻手的手掌中心（中位數）再往上 3%。回傳 (線, 原因)：
    看不到放在鍵盤上的手（``not_seen``）＝不用鍵盤帶（None）；線在畫面上半部（``high``）或在你操作的範圍裡（``overlap``）＝不設。"""
    by_t: dict[float, float] = {}
    for s in samples:
        by_t[s.t] = min(by_t.get(s.t, 1.0), s.center[1])
    if len(by_t) < MIN_FRAMES["keyboard"] or len(by_t) < SEEN_SHARE * max(frames, 1):
        return None, "not_seen"
    line = _r(statistics.median(by_t.values()) - KEY_RAISE)
    if not KEY_RANGE[0] <= line <= KEY_RANGE[1]:
        return None, "high"
    if region_y is not None and line < region_y + KEY_CLEAR:
        return None, "overlap"
    return line, ""


def _detrend(ts: Sequence[float], xs: Sequence[float]) -> list[float]:
    """減掉一條直線（手慢慢飄不算抖）。"""
    n = len(ts)
    mt, mx = sum(ts) / n, sum(xs) / n
    var = sum((t - mt) ** 2 for t in ts)
    slope = sum((t - mt) * (x - mx) for t, x in zip(ts, xs)) / var if var > 0 else 0.0
    return [x - (mx + slope * (t - mt)) for t, x in zip(ts, xs)]


def jitter(samples: Sequence[Sample]) -> tuple[float, float] | None:
    """靜止的手的錨點抖多少：(每一軸的 RMS（手掌）, 每秒幾格)。點太少回 None。"""
    if len(samples) < MIN_FRAMES["still"]:
        return None
    ts = [s.t for s in samples]
    palm = statistics.median(s.palm for s in samples)
    if palm <= 0:
        return None
    asp = samples[0].aspect
    rx = _detrend(ts, [s.anchor[0] * asp / palm for s in samples])
    ry = _detrend(ts, [s.anchor[1] / palm for s in samples])
    rms = math.sqrt((sum(x * x for x in rx) + sum(y * y for y in ry)) / (2 * len(samples)))
    gaps = sorted(b - a for a, b in zip(ts, ts[1:]) if b > a)
    fps = 1.0 / gaps[len(gaps) // 2] if gaps else 30.0
    return rms, fps


def cutoff_for(sigma: float, fps: float, speed: str = "normal", screen_w: int = SCREEN_W) -> float | None:
    """靜止的抖動（手掌，RMS）→ 讓精準增益下的殘餘抖動 ≤ :data:`JITTER_PX` 像素的 1€ ``min_cutoff``（4.4／4.8.1 第 5 步）。

    靜止時 1€ 就是一個一階低通（截止 ``min_cutoff``；精準鎖時再乘 P2 的 ``PRECISION_CUTOFF``）：白雜訊過去剩
    ``α／(2−α)`` 的變異數，``α = 1／(1＋fps／(2π fc))``。**只會往下調**（比預設穩就回 None＝照預設）：
    快的時候跟不跟手是 ``beta`` 的事，這一步只管停住時不抖。"""
    if sigma <= 0 or fps <= 0:
        return None
    gains = getattr(airmod, "GAINS", None) or {"normal": (0.012, 0.08, 10.0, 3.5)}
    curve = gains.get(speed) or gains.get("normal") or (0.012, 0.08, 10.0, 3.5)
    gain = curve[0] * getattr(airmod, "PRECISION_GAIN", 0.6)        # 螢幕寬／公分
    px_per_palm = gain * PALM_CM * screen_w
    ratio = (JITTER_PX / px_per_palm) / sigma                        # 要剩下的比例（標準差）
    if ratio >= 1:
        return None
    f = ratio * ratio
    alpha = 2 * f / (1 + f)
    fc = fps / (2 * math.pi * (1 / alpha - 1))
    fc /= getattr(airmod, "PRECISION_CUTOFF", 1.0)
    if fc >= airmod.AirMouseConfig().min_cutoff:
        return None
    return round(max(CUTOFF_MIN, fc), 2)


def pinch_runs(values: Sequence[float]) -> tuple[list[float], list[float]]:
    """拇指到食指的距離（一格一個）→ (每一次捏的最緊, 每一次放開的中位數)。中線＝5%～95% 的中間，上下 0.05 才算換邊。"""
    if not values:
        return [], []
    lo, hi = _q(values, 0.05), _q(values, 0.95)
    mid = (lo + hi) / 2
    below: list[list[float]] = []
    above: list[list[float]] = []
    side = None
    for v in values:
        if side != "below" and v < mid - PINCH_DEBOUNCE:
            side = "below"
            below.append([])
        elif side != "above" and v > mid + PINCH_DEBOUNCE:
            side = "above"
            above.append([])
        if side == "below":
            below[-1].append(v)
        elif side == "above":
            above[-1].append(v)
    mins = [min(r) for r in below if len(r) >= 2]
    rests = [statistics.median(r) for r in above if len(r) >= 2]
    return mins, rests


@dataclass(frozen=True)
class Pinch:
    tight: float      # 捏緊時（每一次最緊的中位數）
    rest: float       # 放開時（每一次放開的中位數）
    on: float         # → [gestures] pinch_on
    off: float        # → [gestures] pinch_off
    loose: bool       # 捏得比較鬆（空中滑鼠的「要碰實」可能不點）


def pinch_thresholds(values: Sequence[float], default_on: float = 0.35,
                     default_off: float = 0.55) -> tuple[Pinch | None, str]:
    """你自己的捏住／放開門檻（4.8.1 第 6 步）。**預設對你不對才改**（跟 ``min_cutoff`` 一樣）：

    - 放開時手指只鬆一點（放開的中位數離預設的 ``pinch_off`` 太近）：放開的門檻跟著低（比你放開時近 0.08 或兩者距離的 2 成）——
      不然捏住拖曳、選到一半之後「放開」看不到（快捏快放 P1 另有放鬆就算的規則，捏住比較久的沒有）；
    - 捏得比較鬆（捏緊的中位數離預設的 ``pinch_on`` 太近）：捏住的門檻跟著高（比你捏緊時遠 0.1）。
    - 不往下調捏住的門檻：量過（合成的快捏快放）0.25 時快捏快放的成功率從 100% 掉到 87%——指標有平滑，很快的那一下到不了。

    回傳 (門檻, 原因)；兩個門檻擠不出 0.12 的遲滯＝分不開（``no_pinch``）。"""
    if len(values) < MIN_FRAMES["pinch"]:
        return None, "not_seen"
    mins, rests = pinch_runs(values)
    if len(mins) < 2 or len(rests) < 2:
        return None, "few"
    tight, rest = statistics.median(mins), statistics.median(rests)
    span = rest - tight
    if span < PINCH_SPAN_MIN:
        return None, "no_pinch"
    off = min(default_off, rest - max(PINCH_MARGIN[0], PINCH_MARGIN[1] * span))
    on = max(default_on, tight + PINCH_ABOVE)
    if off - on < PINCH_GAP:
        on = off - PINCH_GAP
    if on < max(PINCH_ON_MIN, tight + PINCH_ABOVE / 2):
        return None, "no_pinch"
    return Pinch(_r(tight, 2), _r(rest, 2), _r(on, 2), _r(off, 2), tight > LOOSE), ""


def face_zone(samples: Sequence[Sample]) -> tuple[tuple[float, float, float, float] | None, str]:
    """頭的區域（4.1）：手托著下巴時手掌中心（中位數）往上到畫面頂、左右各 0.2。"""
    if len(samples) < MIN_FRAMES["face"]:
        return None, "not_seen"
    cx = statistics.median(s.center[0] for s in samples)
    cy = statistics.median(s.center[1] for s in samples)
    if not FACE_Y[0] <= cy <= FACE_Y[1]:
        return None, "high"
    x0, x1 = max(0.0, cx - FACE_HALF), min(1.0, cx + FACE_HALF)
    return (_r(x0), 0.0, _r(x1), _r(min(1.0, cy + FACE_BELOW))), ""


# ================================================================ 一次錄音（一步）

@dataclass
class Take:
    """錄一步：從第一格開始算 ``RECORD[step]`` 秒。"""

    step: str
    hand: str                       # 錄哪一隻手（keyboard 兩隻都錄）
    wall: float                     # 開始錄的時間（time.monotonic；鏡頭停了用它收尾）
    t0: float | None = None         # 第一格的時間（鏡頭的時鐘）
    t_last: float | None = None
    frames: int = 0                 # 錄到幾格（不管有沒有手）
    samples: list[Sample] = field(default_factory=list)
    done: bool = False

    @property
    def duration(self) -> float:
        return RECORD[self.step]

    def add(self, t: float, hands: dict) -> None:
        if self.done:
            return
        if self.t0 is None:
            self.t0 = t
        if t - self.t0 > self.duration:
            self.done = True
            return
        self.t_last = t
        self.frames += 1
        if len(self.samples) >= MAX_SAMPLES:
            return
        names = HANDS if self.step == "keyboard" else (self.hand,)
        for name in names:
            f = hands.get(name)
            if f is None and self.step != "keyboard" and len(hands) == 1:
                name, f = next(iter(hands.items()))  # 舉的是另一隻手（畫面裡只有一隻）：照樣量
            if f is not None:
                try:
                    self.samples.append(sample_of(t, name, f))
                except Exception:  # noqa: BLE001 — 一格怪怪的手不要讓鏡頭執行緒出錯
                    log.debug("校正：這一格的手讀不了", exc_info=True)

    def left(self) -> float:
        if self.t0 is None or self.t_last is None:
            return self.duration
        return max(0.0, self.duration - (self.t_last - self.t0))

    def stalled(self, now_wall: float) -> bool:
        return now_wall - self.wall > self.duration + STALL


def analyze(take: Take, results: dict[str, dict]) -> dict[str, Any]:
    """一步錄完 → 結果 ``{"ok", "why", "values": {設定的鍵: 值}, "show": {給人看的數字}}``。
    ``values`` 的鍵是 ``<section>.<key>``；值是 None＝拿掉（回到沒校正的樣子）。"""
    s, step = take.samples, take.step
    seen = len({x.t for x in s})
    out: dict[str, Any] = {"ok": False, "why": "", "values": {}, "show": {"frames": take.frames, "seen": seen}}
    if step != "keyboard" and (seen < MIN_FRAMES[step] or seen < SEEN_SHARE * max(take.frames, 1)):
        out["why"] = "not_seen"
        return out
    if step == "region":
        pts = [x.anchor for x in s]
        region = fit_region(pts)
        palm = usual_palm(s)
        if region is None or palm is None:
            out["why"] = "few"
            return out
        mx, my = margins_of(region)
        width = span_cm(pts, palm, s[0].aspect)
        speed = speed_for(width)
        out["values"] = {"air_mouse.margin_x": mx, "air_mouse.margin_y": my, "presence.palm": palm}
        if speed:
            out["values"]["air_mouse.speed"] = speed
        out["show"].update(region=list(region), width_cm=round(width or 0, 1), palm=palm, speed=speed,
                           center_y=_r(_q([x.center[1] for x in s], 0.9)))
    elif step == "keyboard":
        reg = results.get("region") or {}
        line, why = keyboard_line(s, take.frames, (reg.get("show") or {}).get("center_y"))
        if why in ("high", "overlap"):
            out["why"] = why
            return out
        out["values"] = {"presence.keyboard_line": line}  # 看不到＝不用鍵盤帶（拿掉舊的那一條）
        out["show"].update(line=line, absent=why == "not_seen")
    elif step == "still":
        j = jitter(s)
        if j is None:
            out["why"] = "few"
            return out
        sigma, fps = j
        reg = results.get("region") or {}
        speed = ((reg.get("values") or {}).get("air_mouse.speed")) or "normal"
        mc = cutoff_for(sigma, fps, speed)
        if mc is not None:
            out["values"] = {"air_mouse.min_cutoff": mc}
        out["show"].update(jitter_mm=round(sigma * PALM_CM * 10, 2), fps=round(fps, 1), min_cutoff=mc)
    elif step == "pinch":
        d = DEFAULT_PINCH
        p, why = pinch_thresholds([x.pinch for x in s], d[0], d[1])
        if p is None:
            out["why"] = why
            return out
        # 跟預設一樣＝拿掉這一行（以後預設改了跟著改）
        out["values"] = {"gestures.pinch_on": None if p.on == d[0] else p.on,
                         "gestures.pinch_off": None if p.off == d[1] else p.off}
        out["show"].update(tight=p.tight, rest=p.rest, on=p.on, off=p.off, loose=p.loose)
    elif step == "face":
        zone, why = face_zone(s)
        if zone is None:
            out["why"] = why
            return out
        out["values"] = {"presence.face_zone": list(zone)}
        out["show"].update(zone=list(zone))
    out["ok"] = True
    return out


# ================================================================ 寫設定檔

# 校正會寫的每一個鍵（「回到預設」拿掉的就是這些）：<section>.<key> → 預設（None＝拿掉這一行）
RESET: dict[str, Any] = {
    "presence.main_hand": None, "presence.keyboard_line": None, "presence.face_zone": None, "presence.palm": None,
    "air_mouse.margin_x": None, "air_mouse.margin_y": None, "air_mouse.min_cutoff": None,
    "gestures.pinch_on": None, "gestures.pinch_off": None,
}


def _air_fields() -> frozenset[str]:
    from .. import config as configmod

    return frozenset(getattr(configmod, "AIR_FIELDS", ()))


def ops_for(values: dict[str, Any]) -> list[dict]:
    """``{"<section>.<key>": 值}`` → 設定畫面的修改（``set_section``，一節一個）。
    空中滑鼠還不認得的鍵（P2 還沒併：``speed``、``d_cutoff``）不寫——驗證器會整份擋掉。
    寫 ``min_cutoff`` 時一起寫 ``d_cutoff``：P2 看到只有舊的平滑數字、沒有 ``d_cutoff`` 會當成舊的單位換算。"""
    air = _air_fields()
    by: dict[str, dict[str, Any]] = {}
    for key, v in values.items():
        section, name = key.split(".", 1)
        if section == "air_mouse" and name not in air:
            continue
        by.setdefault(section, {})[name] = v
    am = by.get("air_mouse", {})
    if "min_cutoff" in am and "d_cutoff" in air:
        am["d_cutoff"] = None if am["min_cutoff"] is None else airmod.AirMouseConfig().d_cutoff
    return [{"op": "set_section", "section": sec, "values": vals} for sec, vals in sorted(by.items())]


def reset_values() -> dict[str, Any]:
    """「回到預設」：校正寫的每一個鍵拿掉；``speed`` 寫回「中」（拿掉的話，舊設定檔的 ``acceleration`` 會變成別的那一組）。"""
    out = dict(RESET)
    if "speed" in _air_fields():
        out["air_mouse.speed"] = "normal"
    return out


def current(cfg: Any) -> dict[str, Any]:
    """現在的設定裡，校正管的那幾個值（給網頁畫「現在」那一欄）。"""
    pr, am, det = cfg.presence, cfg.air_mouse, cfg.detector
    return {
        "main_hand": pr.main_hand, "keyboard_line": pr.keyboard_line,
        "face_zone": list(pr.face_zone) if pr.face_zone else None, "palm": getattr(pr, "palm", None),
        "margin_x": am.margin_x, "margin_y": am.margin_y, "speed": getattr(am, "speed", None),
        "min_cutoff": am.min_cutoff, "pinch_on": det.pinch_on, "pinch_off": det.pinch_off,
    }


# ================================================================ 教學：只在自己的視窗上點

class GuardMouse(Mouse):
    """教學開著時空中滑鼠拿到的滑鼠：移動照送；**按下、捲動之前看游標是不是在 GestureToy 的視窗上**（``inside``），不是就不送
    （``blocked`` 說一聲）。放開：我們按下的（或裝上之前就按著的）一定送——不會有按著的鍵。其他（游標在哪、螢幕多大、
    系統管理員的視窗…）照問原本的滑鼠。"""

    def __init__(self, inner: Mouse, inside: Callable[[float, float], bool], blocked: Callable[[str], None],
                 held: Iterable[str] = ()) -> None:
        self.inner = inner
        self.inside = inside
        self.blocked = blocked
        self.pressed: set[str] = set(held)
        self.name = getattr(inner, "name", "guard")
        self.dry_run = getattr(inner, "dry_run", False)
        self.platform = getattr(inner, "platform", None)
        self._last: tuple[float, float] | None = None

    def __getattr__(self, name: str) -> Any:  # 其他的照原本的滑鼠（DryRunMouse 的 pos、down、calls：測試讀的）
        inner = self.__dict__.get("inner")
        if inner is None:
            raise AttributeError(name)
        return getattr(inner, name)

    def _where(self) -> tuple[float, float] | None:
        try:
            p = self.inner.position()
        except Exception:  # noqa: BLE001
            p = None
        return p if p is not None else self._last

    def _ok(self) -> bool:
        p = self._where()
        if p is None:
            return False
        try:
            return bool(self.inside(p[0], p[1]))
        except Exception:  # noqa: BLE001 — 讀不到＝不是我們的視窗（不點）
            log.debug("教學：看不出游標底下是不是我們的視窗", exc_info=True)
            return False

    def move(self, u: float, v: float) -> None:
        self._last = (u, v)
        self.inner.move(u, v)

    def button(self, which: str, down: bool) -> None:
        if not down:
            if which in self.pressed:
                self.pressed.discard(which)
                self.inner.button(which, False)
            return
        if not self._ok():
            self.blocked("click")
            return
        self.pressed.add(which)
        self.inner.button(which, True)

    def scroll(self, notches: int) -> None:
        if self._ok():
            self.inner.scroll(notches)
        else:
            self.blocked("scroll")

    def hscroll(self, notches: int) -> None:
        if self._ok():
            self.inner.hscroll(notches)
        else:
            self.blocked("scroll")

    def wheel(self, delta: int, horizontal: bool = False) -> None:
        if not self._ok():
            self.blocked("scroll")
            return
        fn = getattr(self.inner, "wheel", None)
        if fn is not None:
            fn(delta, horizontal)
        elif int(delta / 120):
            (self.inner.hscroll if horizontal else self.inner.scroll)(int(delta / 120))

    def position(self) -> tuple[float, float] | None:
        return self.inner.position()

    def screen_size(self) -> tuple[int, int] | None:
        fn = getattr(self.inner, "screen_size", None)
        return fn() if fn is not None else None

    def double_click_range(self) -> tuple[int, int]:
        fn = getattr(self.inner, "double_click_range", None)
        return fn() if fn is not None else (4, 4)

    def double_click_time(self) -> float:
        return self.inner.double_click_time()

    def elevated_at(self, u: float, v: float) -> bool | None:
        fn = getattr(self.inner, "elevated_at", None)
        return fn(u, v) if fn is not None else None


def _screen(platform: Any, mouse: Any) -> tuple[int, int]:
    """主螢幕多大（實體像素）：問平台（跟視窗的方框同一個單位），不知道再問滑鼠，都不知道用 1920×1080。"""
    try:
        got = platform.primary_screen()
    except Exception:  # noqa: BLE001
        got = None
    if got:
        full = got[0]
        return (int(full.right - full.left), int(full.bottom - full.top))
    fn = getattr(mouse, "screen_size", None)
    size = fn() if fn is not None else None
    return size or (SCREEN_W, 1080)


def own_window_at(platform: Any, mouse: Any, u: float, v: float) -> bool:
    """主螢幕上的 (u, v)（0～1）是不是在 GestureToy 自己的視窗上：那個視窗（``runtime.WINDOW_TITLE``）在最前面、
    而且游標在它的方框裡（實體像素）。讀不到任何一樣＝不是（不點）。"""
    from ..runtime import WINDOW_TITLE  # 用到才拿：runtime 載入擴充時這支還沒載完

    if not (0.0 <= u <= 1.0 and 0.0 <= v <= 1.0):
        return False
    if not platform.is_window_foreground(WINDOW_TITLE):
        return False
    rect = platform.window_rect(WINDOW_TITLE)
    if rect is None:
        return False
    w, h = _screen(platform, mouse)
    x, y = u * (w - 1), v * (h - 1)
    return rect.left <= x < rect.right and rect.top <= y < rect.bottom


# ================================================================ 接進 runtime

class CalibrateExt(Extension):
    """校正的錄音（鏡頭執行緒：每一格只把幾個數字放進記憶體）、結果、寫設定檔；教學的「只點自己的視窗」。"""

    ROUTES = (
        (("GET",), "/state", "只讀：現在校正管的那幾個設定值、這一次量到的結果、教學開著沒有；不收參數、不寫檔、不執行"),
        (("POST",), "/record", "只收步驟的名字（固定的幾個字）與哪隻手（left｜right）：開始錄那一步（秒數寫死；只在記憶體留手的幾個數字，"
                               "沒有影像、不寫檔）；鏡頭關著回 409"),
        (("POST",), "/cancel", "不收參數：不錄了（量到的丟掉）"),
        (("POST",), "/apply", "只收版本、要寫哪幾步（固定的名字）與哪隻手（left｜right）：把**這裡量到的**數字寫進設定檔"
                              "（settings.Store.apply：同一個驗證器、要版本、先備份）；請求裡沒有任何數字、路徑、指令"),
        (("POST",), "/reset", "只收版本：拿掉校正寫的每一個鍵（同一個驗證器、要版本、先備份）；不執行"),
        (("POST",), "/tutorial", "只收 on（true｜false）：教學開著時空中滑鼠只在 GestureToy 自己的視窗上按下、捲動（游標底下不是"
                                 "就不送）；只會讓空中滑鼠點得更少，不收座標、不執行"),
    )

    def __init__(self, rt: Any) -> None:
        super().__init__(rt)
        self._lock = threading.Lock()
        self.take: Take | None = None
        self.results: dict[str, dict] = {}
        self.hand: str | None = None          # 這一次校正選的手（還沒寫進設定）
        # 教學
        self.guard: GuardMouse | None = None
        self.tutorial_since: float | None = None
        self.tutorial_beat = 0.0
        self.blocked = 0

    # ------------------------------------------------------------ 錄音（鏡頭執行緒）

    def on_frame(self, t: float, hands: dict, visible: bool) -> None:
        take = self.take
        if take is None or take.done:
            return
        with self._lock:
            if self.take is take:
                take.add(t, hands or {})

    def _finish(self, now: float) -> None:
        """錄完了（或鏡頭停了）：算結果。拿著鎖叫。"""
        take = self.take
        if take is None or not (take.done or take.stalled(now)):
            return
        take.done = True
        try:
            self.results[take.step] = analyze(take, self.results)
        except Exception:  # noqa: BLE001 — 量壞了不能讓網頁卡住
            log.exception("校正：算 %s 的結果出錯", take.step)
            self.results[take.step] = {"ok": False, "why": "few", "values": {}, "show": {}}
        self.take = None

    def _camera_on(self) -> bool:
        cam = getattr(self.rt, "camera_state", None) or {}
        return cam.get("state", "off") not in CAMERA_OFF  # 跟網頁的 camOn() 同一個判斷

    def record(self, body: Any) -> dict[str, Any]:
        if not isinstance(body, dict) or set(body) - {"step", "hand"}:
            raise ValueError('body 要是 {"step": "region|keyboard|still|pinch|face", "hand"?: "left|right"}')
        step, hand = body.get("step"), body.get("hand")
        if step not in RECORD:
            raise ValueError(f"step 只能是 {' | '.join(RECORD)}")
        if hand is not None and hand not in HANDS:
            raise ValueError("hand 只能是 left｜right")
        if not self._camera_on():
            raise LookupError("鏡頭關著：開鏡頭才量得到（只選哪隻手不用鏡頭）")
        with self._lock:
            self.hand = hand or self.hand
            self.take = Take(step, self.hand or self.rt.config.presence.main_hand, time.monotonic())
            self.results.pop(step, None)
        return self.state()

    def cancel(self) -> dict[str, Any]:
        with self._lock:
            if self.take is not None:
                self.results[self.take.step] = {"ok": False, "why": "cancelled", "values": {}, "show": {}}
            self.take = None
        return self.state()

    # ------------------------------------------------------------ 結果、寫設定檔

    def state(self) -> dict[str, Any]:
        now = time.monotonic()
        with self._lock:
            self._finish(now)
            take = self.take
            rec = None
            if take is not None:
                rec = {"step": take.step, "hand": take.hand, "left": round(take.left(), 2), "duration": take.duration,
                       "seen": len({s.t for s in take.samples}), "frames": take.frames}
            results = {k: dict(v) for k, v in self.results.items()}
            hand = self.hand
        store = getattr(self.rt, "store", None)
        writable, why = (store.writable() if store is not None else (False, "這次啟動沒有設定檔可以改"))
        return {"camera": self._camera_on(), "recording": rec, "results": results, "hand": hand,
                "current": current(self.rt.config), "steps": list(STEPS), "seconds": dict(RECORD),
                "writable": writable, "reason": why, "rev": store.rev() if store is not None and writable else None,
                "tutorial": self.tutorial_public()}

    def values(self, steps: Iterable[str], hand: str | None) -> dict[str, Any]:
        """要寫的值：這一次量到的、人選的那幾步。"""
        out: dict[str, Any] = {}
        with self._lock:
            for step in steps:
                if step == "hand":
                    h = hand or self.hand
                    if h in HANDS:
                        out["presence.main_hand"] = h
                    continue
                r = self.results.get(step)
                if r and r.get("ok"):
                    out.update(r.get("values") or {})
        return out

    def _write(self, values: dict[str, Any], rev: Any) -> dict[str, Any]:
        store = getattr(self.rt, "store", None)
        if store is None:
            raise LookupError("這次啟動沒有設定檔可以改")
        ops = ops_for(values)
        if not ops:
            return {"ok": True, "written": {}, "rev": store.rev(), "current": current(self.rt.config)}
        cfg = store.apply(ops, rev)            # 同一個驗證器、要版本、先備份（SettingsError：route 轉成 409／422）
        self.rt.settings_applied(cfg)
        written = {f"{o['section']}.{k}": v for o in ops for k, v in o["values"].items()}
        log.info("校正寫進設定檔：%s", ", ".join(sorted(written)))
        return {"ok": True, "written": written, "rev": store.rev(), "current": current(self.rt.config)}

    def apply(self, body: Any) -> dict[str, Any]:
        if not isinstance(body, dict) or set(body) - {"rev", "steps", "hand"}:
            raise ValueError('body 要是 {"rev": "…", "steps": ["hand", "region", …], "hand"?: "left|right"}')
        steps = body.get("steps")
        hand = body.get("hand")
        if not isinstance(steps, list) or not all(s in STEPS for s in steps):
            raise ValueError(f"steps 只能是 {', '.join(STEPS)} 的清單")
        if hand is not None and hand not in HANDS:
            raise ValueError("hand 只能是 left｜right")
        return self._write(self.values(steps, hand), body.get("rev"))

    def reset(self, body: Any) -> dict[str, Any]:
        if not isinstance(body, dict) or set(body) - {"rev"}:
            raise ValueError('body 要是 {"rev": "…"}')
        out = self._write(reset_values(), body.get("rev"))
        with self._lock:
            self.results.clear()
            self.hand = None
        return out

    # ------------------------------------------------------------ 教學

    def tutorial_public(self) -> dict[str, Any]:
        return {"on": self.guard is not None, "blocked": self.blocked}

    def _inside(self, u: float, v: float) -> bool:
        g = self.guard
        mouse = g.inner if g is not None else self.rt.air.mouse
        return own_window_at(self.rt.platform, mouse, u, v)

    def _blocked(self, what: str) -> None:
        self.blocked += 1
        air = self.rt.air
        try:
            self.rt.hub.publish({"type": "air_mouse", "op": "click_cancelled", "reason": "outside", "what": what,
                                 "active": air.active, "paused": air.active and air.paused, "hint": air.hint})
        except Exception:  # noqa: BLE001
            log.debug("教學：說不出「在視窗外面」", exc_info=True)

    def tutorial(self, body: Any) -> dict[str, Any]:
        if not isinstance(body, dict) or set(body) - {"on"} or not isinstance(body.get("on"), bool):
            raise ValueError('body 要是 {"on": true|false}')
        if body["on"]:
            self.tutorial_on()
        else:
            self.tutorial_off("closed")
        return self.tutorial_public()

    def tutorial_on(self, now: float | None = None) -> None:
        """教學開始（或網頁說「還開著」）：空中滑鼠的滑鼠換成 :class:`GuardMouse`。"""
        now = time.monotonic() if now is None else now
        air = self.rt.air
        with air._lock:  # 空中滑鼠在鏡頭執行緒用它的滑鼠：換的那一下不要夾在一格中間
            if self.guard is None:
                inner = air.mouse
                held = {"left"} if getattr(air, "dragging", False) else set()
                held |= set(getattr(inner, "down", ()) or ())
                self.guard = GuardMouse(inner, self._inside, self._blocked, held)
                air.mouse = self.guard
                self.tutorial_since = now
                self.blocked = 0
                log.info("教學：空中滑鼠只在 GestureToy 自己的視窗上點")
            self.tutorial_beat = now

    def tutorial_off(self, why: str) -> None:
        air = self.rt.air
        with air._lock:
            g = self.guard
            if g is None:
                return
            if air.mouse is g:
                air.mouse = g.inner
            for b in list(g.pressed):  # 保險：教學收掉時我們按著的一定放開
                try:
                    g.inner.button(b, False)
                except Exception:  # noqa: BLE001
                    log.exception("教學：放開 %s 失敗", b)
            self.guard = None
            self.tutorial_since = None
        log.info("教學收掉了（%s）", why)

    def poll(self, now: float) -> None:
        now = time.monotonic()
        with self._lock:
            self._finish(now)
        if self.guard is not None and (now - self.tutorial_beat > TUTORIAL_IDLE
                                       or (self.tutorial_since is not None and now - self.tutorial_since > TUTORIAL_MAX)):
            self.tutorial_off("idle")

    def shutdown(self) -> None:
        self.tutorial_off("shutdown")

    def public(self) -> dict[str, Any] | None:
        take = self.take
        return {"tutorial": self.guard is not None, "recording": take.step if take is not None else None}

    # ------------------------------------------------------------ 路由

    def routes(self, router: Any, kit: Any) -> None:
        from fastapi import Request

        from ..settings import SettingsError

        async def call(fn: Callable[..., dict], *args: Any) -> dict:
            try:
                return await kit.threadpool(fn, *args)
            except SettingsError as exc:   # 版本不對（409）、驗證器不收（422）：跟設定畫面同一句話
                detail = exc.message + ("：" + "；".join(exc.problems[:3]) if exc.problems else "")
                raise kit.HTTPException(status_code=exc.status, detail=detail) from None
            except LookupError as exc:
                raise kit.HTTPException(status_code=409, detail=str(exc)) from None
            except ValueError as exc:
                raise kit.HTTPException(status_code=422, detail=str(exc)) from None

        async def state_route() -> dict:
            return await call(self.state)

        async def record_route(request: Request) -> dict:
            return await call(self.record, await kit.json(request))

        async def cancel_route(request: Request) -> dict:
            if await kit.json(request):
                raise kit.HTTPException(status_code=422, detail="這個端點不收任何參數")
            return await call(self.cancel)

        async def apply_route(request: Request) -> dict:
            return await call(self.apply, await kit.json(request))

        async def reset_route(request: Request) -> dict:
            return await call(self.reset, await kit.json(request))

        async def tutorial_route(request: Request) -> dict:
            return await call(self.tutorial, await kit.json(request))

        # 這支有 from __future__ import annotations：註記是字串，FastAPI 要真的型別
        for fn in (record_route, cancel_route, apply_route, reset_route, tutorial_route):
            fn.__annotations__["request"] = Request
        for fn in (state_route, record_route, cancel_route, apply_route, reset_route, tutorial_route):
            fn.__annotations__["return"] = dict
        router.get("/state")(state_route)
        router.post("/record")(record_route)
        router.post("/cancel")(cancel_route)
        router.post("/apply")(apply_route)
        router.post("/reset")(reset_route)
        router.post("/tutorial")(tutorial_route)


def make(rt: Any) -> Extension:
    return CalibrateExt(rt)
