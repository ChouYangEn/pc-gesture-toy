"""鏡頭執行緒：OpenCV 讀畫面 → MediaPipe Hand Landmarker → 最多兩隻手、各 21 個 3D 點＋左右手 → 交給 sink
（偵測器與手勢庫在 sink 那邊：``runtime._on_frame``）。

**偵測範圍＝整個畫面、兩隻手，不管有沒有開練習場**（docs/gestures.md「鏡頭偵測範圍」）：
- 整張畫面（只有鏡像翻轉、換色彩順序）送進 MediaPipe，沒有裁切、沒有只看某一塊（ROI）、沒有縮小；
  MediaPipe 自己先在整張畫面找手掌，再追蹤每隻手（VIDEO 模式）。
- 預設兩隻手；``[camera] num_hands = 1``（v0.4.0，給比較慢的筆電：開發機上一隻手時推論 17 → 11 ms）只找一隻手，
  雙手手勢就比不出來——設定與練習場會說是哪幾個（:func:`hands_wanted`、:func:`landmarker_options`）。
  「只評估有綁的手勢」只少算手勢，不少看手（``link.enabled_for``）。
- 手有一部分出了畫面時，MediaPipe 給的點可以在 0～1 外面：照原樣送（不夾回畫面裡），手勢庫才知道手正在滑出去。
- 狀態球裡那個放大的骨架只是**畫面**：鏡頭跟著手移動、放大給你看，偵測本身不受影響。

效能（``capture.py``、docs/research.md「效能」）：鏡頭執行緒只負責讀（拍到的時間跟著每一格走），
推論在另一條執行緒、永遠拿最新的一格（舊的丟掉，不排隊）；MediaPipe 用 :func:`inference_threads` 條執行緒；
鏡像＋換色寫進重複使用的緩衝區。每一段花多久記在 ``perf``（``gesture_toy/perf.py``）。
推論執行緒一定在放開鏡頭、關掉 MediaPipe **之前**停下來（還在 :data:`DEVICE_GATE` 裡面）。

隱私規矩（tests/test_privacy.py 會掃這個資料夾）：
- 畫面只活在記憶體裡（讀到的那一格、等推論的那一格、重複使用的換色緩衝區）：不寫檔、不編碼成圖片、不送到網路、也不送給網頁。
- 網頁的小預覽只拿到 21 個點的座標（畫骨架），拿不到影像。
- 關掉鏡頭＝釋放裝置（鏡頭的燈會熄）。

**一次只有一個人拿著鏡頭**（2026-12 擁有者在 Windows 上撞到：改了設定、設定檔重新載入、鏡頭重開，
``cap.set(CAP_PROP_FRAME_HEIGHT)`` 丟「Unknown C++ exception from OpenCV code」，接著 ``cap.release()`` 也丟，把原本的錯蓋掉。
原因是舊的執行緒只被叫停、沒人等它放開，新的執行緒就用 DirectShow 打開同一支鏡頭、改解析度）：
- :data:`DEVICE_GATE`：打開 ``VideoCapture`` 之前先拿到這道門、放開裝置之後才還，還了之後至少隔 ``RELEASE_COOLDOWN`` 秒
  才給下一個。runtime 也會先停、等舊的執行緒結束才開新的（``runtime.camera_restart``）；這道門是最後一道保險。
- OpenCV 的呼叫都可能丟例外：``set`` 是盡力而為（不接受就用鏡頭自己的解析度，``cap.get`` 讀回來記在 log）；
  ``release`` 丟例外只記一行，不蓋掉原本的錯、也不讓執行緒默默死掉（:func:`release_quietly`）。
- Windows 先用 DirectShow，打不開或讀不到畫面就換 Media Foundation，再換 OpenCV 自己挑（:func:`backends`），log 寫用哪一個。
- 暫時性的失敗（被佔用、還沒放開、沒畫面）自動重試幾次（``RETRY_DELAYS``，狀態 ``starting`` 寫「幾秒後自動重試」）。
- **還是不行、或鏡頭執行緒丟了任何例外**（v0.4.0，計畫 4.5、4.10、驗收 A11）：``[camera] retry = true``（預設）時
  app 不掛、狀態是「關」＋一句人話的原因（例外的英文只進 log），之後每 ``QUIET_RETRY`` 秒**安靜地**再試一次
  （中間不閃「starting」；視訊會議結束、睡眠回來就自己接上，網頁說一聲「鏡頭開好了」）；按鏡頭開關（或 C）＝現在就試
  （:meth:`CameraWorker.retry_now`）。``retry = false``＝0.3.0 的樣子：停下來（狀態 ``error``），按鏡頭開關才重試。
  手部模型找不到、驗不過、建不起來不自動重試（要人處理；也不為它一直連網）：狀態 ``error``。
  準備的時候（載入模型檔、OpenCV）丟的別的例外一樣是人話＋重試（``_prepare``；以前是英文原文＋「出錯了」）。
- 太暗、鏡頭太慢：狀態那一句的最後多一段提示（``capture.Hints``；亮度每秒算一次、算完就丟）。

OpenCV／MediaPipe 是選配：沒裝的話 :func:`camera_support` 會說為什麼，其他功能照常。
"""

from __future__ import annotations

import importlib.util
import logging
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from .capture import FrameSlot, Hints, Pacer, Processor, brightness
from .landmarks import HandFrame, handedness_label
from .model import ModelError, ensure_model
from .synthetic import demo_loop

log = logging.getLogger(__name__)


MAX_HANDS = 2
FPS = 30

RETRY_DELAYS = (2.0, 4.0, 8.0)  # 暫時性的失敗：等這麼久再試；用完了就停下來說原因
RELEASE_COOLDOWN = 0.5          # 放開鏡頭之後，下一次打開前至少等多久（DirectShow 的驅動要一點時間真的放掉）
GATE_TIMEOUT = 10.0             # 等上一個放開鏡頭最多等多久（卡在驅動裡的 read）：等不到就當暫時性的失敗
PROBE_SECONDS = 3.0             # 打開之後在這麼久之內讀得到一格，才算這個後端能用（有些鏡頭剛打開前幾格是空的）
SAMPLE_FRAMES = 8               # 試一個大小時再多讀幾格量 fps
SAMPLE_SECONDS = 0.8            # 量 fps 最多花這麼久
SAMPLE_WARMUP = 0.25            # 換了大小之後頭幾格常常特別慢（驅動、自動曝光還在調）：這麼久之內的不算進 fps
# 房間暗的時候，很多鏡頭為了亮會把快門拉長，fps 掉到 8～15。自動挑完大小還是不夠快，就改用固定的快門：
# 2^-5 秒＝1/32 秒，最多 30 fps；畫面暗一點，手的骨架照樣認得出來。
# （2026-12-23 擁有者的「1280×720 · 8 fps」其實不是暗：是 DirectShow 的 MJPG 被蓋掉、720p 沒壓縮——見 _apply。）
AUTO_EXPOSURE_MANUAL = 0.25     # DirectShow 的 CAP_PROP_AUTO_EXPOSURE：0.25＝手動、0.75＝自動
AUTO_EXPOSURE_AUTO = 0.75
FAST_EXPOSURE = -5
READ_FAILURES_MAX = 60          # 看著看著連續這麼多格沒畫面：放開、重開
STABLE_SECONDS = 30.0           # 好好看了這麼久才又出問題＝新的一次，重試次數重算
QUIET_RETRY = 30.0              # [camera] retry：很快的重試用完（或任何例外）之後，每隔這麼久安靜地再試一次（計畫 4.5、A11）
QUIET_HINT = "按鏡頭開關（或 C）馬上再試；每 {s:g} 秒也會自己再試一次"
LIGHT_EVERY = 1.0               # 平均亮度多久算一次（capture.brightness；只是提示）
STIR_GRID = (32, 18)            # 閒置時「畫面動了嗎」取幾個點（寬 × 高；:class:`Stir`）
STIR_LEVEL = 36                 # 一個點（B＋G＋R，0～765）變了這麼多＝這個點動了（鏡頭的雜訊遠小於這個）
STIR_POINTS = 3                 # 至少這麼多個點動了＝畫面動了（手伸進來）
ONE_HAND_NOTE = "只看一隻手（[camera] num_hands = 1）：雙手手勢不會觸發"

# 畫面大小（docs/gestures.md「鏡頭的視野」）：[camera] width／height 沒寫或 0＝自動。
# **先求快，再求寬，再求小**（2026-12-23 擁有者：「整個畫面現在只有八 FPS」「寧可弄小一點，讓它的速度一樣」）：
# - MediaPipe 只吃 INFER_WIDTH（640）寬：比 640 寬的畫面只是多花 USB 頻寬、解壓縮、縮小，偵測範圍一樣（research.md）。
#   所以從最小的 16:9（640×360，完整視野、不用壓縮也有 30 fps）試起，大的只在小的拿不到時才用。
# - 16:9 的鏡頭要 4:3（640×480）時常常從中間切一塊（左右少四分之一）；但 8 fps 的寬畫面根本滑不成，
#   所以 16:9 都不夠快時，夠快的 4:3 贏（0.2.0 就是 640×480、30 fps）。
AUTO_MODES = ((640, 360), (848, 480), (960, 540), (1280, 720))
LEGACY_SIZE = (640, 480)  # 舊版內建的預設：設定檔裡還是這一組就當自動（真的要小畫面寫 640×360，一樣是完整視野）
MIN_FPS = 20              # 自動挑大小時要這麼快才算夠（滑動要看得到過程）；不夠就換下一個
WIDE_ASPECT = 1.6         # 寬高比到這裡＝寬畫面（16:9、16:10）
MJPG = ord("M") | (ord("J") << 8) | (ord("P") << 16) | (ord("G") << 24)  # FOURCC：大畫面要壓縮才有 30 fps
EXPLORE_BACKENDS = ("CAP_DSHOW", "CAP_MSMF")  # 自動時這兩個只給窄畫面，就比一比誰的好

# [camera] 裡鏡頭執行緒真的會用到的欄位：改了這些才要重開（enabled 是開關、preview 只是畫面，都不用重開）
WORKER_FIELDS = ("device", "mirror", "swap_hands", "width", "height", "model_path", "min_detection_confidence",
                 "min_tracking_confidence",
                 "num_hands", "retry")  # v0.4.0（P0 先分好類；P13 接上：num_hands 給 landmarker、retry 給開不到時的重試）
BACKEND_LABELS = {"CAP_DSHOW": "DirectShow", "CAP_MSMF": "Media Foundation", "CAP_ANY": "OpenCV 自動選"}
GIVE_UP_HINT = "關掉正在用鏡頭的程式（視訊會議、相機 App）之後，按鏡頭開關（或 C）重試；一直這樣就換 [camera] device 的號碼"
MODEL_HINT = "重開 GestureToy 試試；一直這樣就重新安裝鏡頭套件"


class FrameSink(Protocol):
    def on_frame(self, t: float, hands: list[HandFrame]) -> None: ...
    def on_status(self, state: str, message: str = "") -> None: ...


CAMERA_MODULES = ("cv2", "mediapipe")


def missing_camera_modules() -> list[str]:
    importlib.invalidate_caches()  # 剛在這個行程裡 pip install 完，也要找得到
    return [m for m in CAMERA_MODULES if importlib.util.find_spec(m) is None]


def camera_support() -> tuple[bool, str]:
    """鏡頭套件裝了沒（不真的 import，mediapipe 很重）。"""
    missing = missing_camera_modules()
    if missing:
        from ..doctor import camera_python_problem  # doctor 只用標準庫

        why = camera_python_problem()
        if why:
            return False, f"這個 Python 裝不了鏡頭套件。{why}"
        return False, (
            f"還沒安裝鏡頭套件（{', '.join('opencv' if m == 'cv2' else m for m in missing)}）。"
            "可以在鏡頭開關那裡一鍵安裝，或執行：pip install -r requirements-camera.txt"
        )
    return True, ""


def hands_wanted(s) -> int:
    """``[camera] num_hands``：MediaPipe 最多找幾隻手（1｜2；讀設定時已經檢查過範圍，這裡再夾一次）。

    1＝比較省（docs/research.md「效能」：一隻手 11 ms、num_hands = 2 而畫面裡只有一隻手時 17 ms——每一格都要在整張畫面
    再找一次第二隻手），代價是雙手手勢（``two.*``，包括預設的「雙手張開停住＝手勢鎖」）比不出來。
    """
    try:
        n = int(getattr(s, "num_hands", MAX_HANDS))
    except (TypeError, ValueError):
        n = MAX_HANDS
    return max(1, min(MAX_HANDS, n))


def landmarker_options(s) -> dict:
    """HandLandmarker 的設定（純資料，測試看得到）：一律 VIDEO 模式、整個畫面、最多 :func:`hands_wanted` 隻手（預設兩隻）。

    ``min_hand_presence_confidence`` 低於門檻時 MediaPipe 會回頭在整張畫面重新找手掌（不會卡在舊的位置）。
    """
    return {
        "running_mode": "VIDEO",
        "num_hands": hands_wanted(s),
        "min_hand_detection_confidence": s.min_detection_confidence,
        "min_hand_presence_confidence": s.min_detection_confidence,
        "min_tracking_confidence": s.min_tracking_confidence,
    }


def inference_threads(cores: int | None = None) -> int:
    """MediaPipe 用幾條 CPU 執行緒（``BaseOptions.cpu_num_threads``；預設是 1 條）。

    量過（4 核心、一隻手、num_hands=2）：1 條 24 ms、2 條 17 ms、4 條 16 ms——2 條拿到大部分的好處，
    剩下的核心留給網頁（WebView2）與其他程式。只有 2 核心的電腦維持 1 條。
    """
    n = cores if cores is not None else (os.cpu_count() or 2)
    return 2 if n >= 4 else 1


def base_options(model: Path, BaseOptions) -> object:
    """``BaseOptions``：模型＋執行緒數（舊版 mediapipe 沒有 ``cpu_num_threads`` 就不給）。**建 Hand Landmarker 一律經過這裡。**

    模型由 Python 讀成 bytes、用 ``model_asset_buffer`` 交給 MediaPipe，**永遠不給路徑**（``model_asset_path``）：
    MediaPipe 的原生程式在 Windows 上用系統的 ANSI 編碼開檔，路徑裡有中文就開不了
    （``FileNotFoundError: Unable to open file at …``）。台灣很多 Windows 使用者名稱是中文，安裝位置
    （``%LOCALAPPDATA%\\Programs\\GestureToy``）與狀態資料夾（``%LOCALAPPDATA%\\GestureToy``）都在它底下——
    v0.3.0 第一次在 CI 裝進中文資料夾，裝好的 exe 的 ``--selftest`` 就撞到這個。Python 讀檔走 Unicode 的 API，沒有這個問題。
    SHA-256 在這之前驗過（``model.ensure_model``）；mediapipe 0.10 與 1.x 的 ``BaseOptions`` 都有 ``model_asset_buffer``。
    """
    kw = {"model_asset_buffer": Path(model).read_bytes()}
    if "cpu_num_threads" in getattr(BaseOptions, "__dataclass_fields__", {}):
        kw["cpu_num_threads"] = inference_threads()
    return BaseOptions(**kw)


INFER_WIDTH = 640  # 送進 MediaPipe 的畫面最寬幾像素（等比例縮小整個畫面，不裁切；座標是 0～1，不受影響）


def infer_size(width: int, height: int) -> tuple[int, int]:
    """送進 MediaPipe 的大小：寬超過 :data:`INFER_WIDTH` 就等比例縮小（整個視野），否則原樣。"""
    if width <= INFER_WIDTH or width <= 0 or height <= 0:
        return width, height
    return INFER_WIDTH, max(2, round(height * INFER_WIDTH / width))


class Stir:
    """閒置時「畫面動了嗎」（``capture.Processor`` 的 ``wake``）：手伸進來的那一格馬上處理，不等閒置的間隔。

    每一格只取 :data:`STIR_GRID` 個點（720p 約每 40 像素一個；B＋G＋R 加起來，幾微秒），跟上一次**處理**的那一格的同樣
    那幾個點比：至少 :data:`STIR_POINTS` 個點變了 :data:`STIR_LEVEL` 以上＝動了。只在記憶體裡留這 576 個數字
    （認不出任何東西；關鏡頭就跟著推論執行緒一起丟掉）。不用 import numpy（鏡頭給的畫面本身就是陣列）。"""

    def __init__(self, grid: tuple[int, int] = STIR_GRID, level: int = STIR_LEVEL, points: int = STIR_POINTS) -> None:
        self.grid, self.level, self.points = grid, level, points
        self._ref = None

    def _dots(self, frame):
        h, w = frame.shape[:2]
        sx, sy = max(1, w // self.grid[0]), max(1, h // self.grid[1])
        return frame[sy // 2::sy, sx // 2::sx].sum(axis=2, dtype="int32")

    def changed(self, frame) -> bool:
        dots = self._dots(frame)
        ref = self._ref
        if ref is None or ref.shape != dots.shape:
            return False
        return int((abs(dots - ref) > self.level).sum()) >= self.points

    def remember(self, frame) -> None:
        self._ref = self._dots(frame)


def hands_from_result(result, width: int, height: int, mirror: bool, swap: bool = False) -> list[HandFrame]:
    """MediaPipe 的結果（只看 ``hand_landmarks``、``handedness``，duck typing）→ 最多兩隻 :class:`HandFrame`。

    左右手照 ``mirror`` 換成**你的**手（``handedness_label``）；點的座標照原樣（出了畫面就是 < 0 或 > 1）。
    """
    hands = []
    lms_all = getattr(result, "hand_landmarks", None) or []
    cats_all = getattr(result, "handedness", None) or []
    for i, lms in enumerate(lms_all[:MAX_HANDS]):
        pts = tuple((float(p.x), float(p.y)) for p in lms)
        zs = tuple(float(getattr(p, "z", 0.0) or 0.0) for p in lms)  # 深度：手勢庫算手指彎曲要用
        cats = cats_all[i] if i < len(cats_all) else []
        side = handedness_label(cats[0].category_name if cats else "", mirror, swap)
        score = float(getattr(cats[0], "score", 1.0) or 1.0) if cats else 1.0
        hands.append(HandFrame(pts, aspect=width / height if height else 4 / 3, handedness=side, z=zs, score=score))
    return hands


def needs_restart(old, new) -> bool:
    """``[camera]`` 改了要不要重開鏡頭（``runtime.apply_config``）：只看 :data:`WORKER_FIELDS`。"""
    return any(getattr(old, f) != getattr(new, f) for f in WORKER_FIELDS)


def wanted_size(s) -> tuple[int, int] | None:
    """設定裡指定的畫面大小；``None``＝自動（用鏡頭最寬的視野）。沒寫、0、舊版預設的 640×480 都是自動。"""
    w, h = int(s.width or 0), int(s.height or 0)
    if not w or not h or (w, h) == LEGACY_SIZE:
        return None
    return w, h


def ratio_text(w: int, h: int) -> str:
    a = w / h if h else 0.0
    for name, r in (("16:9", 16 / 9), ("16:10", 16 / 10), ("4:3", 4 / 3), ("3:2", 3 / 2), ("5:4", 5 / 4)):
        if abs(a - r) < 0.03:
            return name
    return f"{a:.2f}:1"


def status_text(w: int, h: int, fps: float = 0.0, note: str = "") -> str:
    """狀態裡那一句：「整個畫面 1280×720（16:9，寬視野）· 30 fps」。**大小一定在最前面**（小地圖用正規表示式抓第一個「數字×數字」）。"""
    wide = h > 0 and w / h >= WIDE_ASPECT
    text = f"整個畫面 {w}×{h}（{ratio_text(w, h)}{'，寬視野' if wide else ''}）"
    if fps:
        text += f" · {fps:.0f} fps"
    return text + (f" · {note}" if note else "")


@dataclass(frozen=True)
class Shot:
    """一個畫面大小試讀出來的樣子：鏡頭真的給的寬高、量到的 fps（0＝量不出來）。"""

    width: int
    height: int
    fps: float = 0.0

    @property
    def wide(self) -> bool:
        return self.height > 0 and self.width / self.height >= WIDE_ASPECT

    @property
    def good(self) -> bool:
        """寬畫面、而且夠快：自動挑到這樣的就不用再試了。"""
        return self.wide and self.fps >= MIN_FPS

    def rank(self) -> tuple:
        """越大越好：**夠快優先**（8 fps 的寬畫面滑不成），再來是寬畫面，再來是 fps（不夠快的時候），
        最後是寬度離 :data:`INFER_WIDTH` 近的（再寬只是多花力氣，MediaPipe 一樣縮到 640）。"""
        return (self.fps >= MIN_FPS, self.wide, min(self.fps, MIN_FPS), -abs(self.width - INFER_WIDTH))


def backends(os_name: str = os.name) -> tuple[str, ...]:
    """依序試的 OpenCV 後端（cv2 的常數名）。Windows：DirectShow（開得快）→ Media Foundation → OpenCV 自己挑。"""
    return ("CAP_DSHOW", "CAP_MSMF", "CAP_ANY") if os_name == "nt" else ("CAP_ANY",)


class CameraTrouble(Exception):
    """暫時性的鏡頭問題（被佔用、還沒放開、沒畫面、OpenCV 或驅動丟了例外）：放開裝置、等一下再試。訊息是給人看的中文。"""


class ModelTrouble(Exception):
    """手部模型建不起來（MediaPipe 本身的問題）：不自動重試，要人處理。訊息是給人看的中文（細節在 log）。"""


class _InferenceFailed(Exception):
    """推論執行緒丟了例外（MediaPipe、或拿到手之後的處理）：這一個 MediaPipe 不再用，下一次重新建。"""


class _NoCv2Error(Exception):
    """沒有 ``cv2.error`` 的 OpenCV（測試的假模組）：什麼都不抓，別的錯照原樣往上丟。"""


def _cv2_error(cv2) -> type[BaseException]:
    return getattr(cv2, "error", _NoCv2Error)


def release_quietly(cap) -> None:
    """放開鏡頭；OpenCV 在這裡丟例外也只記一行：不能蓋掉原本的錯，也不能讓執行緒默默死掉。"""
    if cap is None:
        return
    try:
        cap.release()
    except Exception as exc:  # noqa: BLE001 — 放不掉也要繼續往下走（還門、回報原本的錯）
        log.warning("放開鏡頭時 OpenCV 出錯（不影響之後重開）：%s", exc)


def _close_quietly(thing) -> None:
    try:
        thing.close()
    except Exception as exc:  # noqa: BLE001
        log.warning("關掉手部模型時出錯：%s", exc)


class DeviceGate:
    """這個行程裡同一時間只有一個執行緒拿著鏡頭（一個打開的 ``VideoCapture``）。

    打開之前 :meth:`acquire`、放開之後 :meth:`release`；還了之後至少隔 ``cooldown`` 秒才給下一個。
    """

    def __init__(self, cooldown: float = RELEASE_COOLDOWN) -> None:
        self.cooldown = cooldown
        self._lock = threading.Lock()
        self._released_at = float("-inf")

    def busy(self) -> bool:
        return self._lock.locked()

    def acquire(self, stop: threading.Event, timeout: float = GATE_TIMEOUT, poll: float = 0.05) -> bool:
        """拿到了＝True；被叫停或等太久＝False（呼叫的人看 ``stop`` 分辨是哪一種）。"""
        deadline = time.monotonic() + timeout
        while not self._lock.acquire(timeout=poll):
            if stop.is_set() or time.monotonic() >= deadline:
                return False
        wait = self._released_at + self.cooldown - time.monotonic()
        if stop.is_set() or (wait > 0 and stop.wait(wait)):
            self._lock.release()
            return False
        return True

    def release(self) -> None:
        self._released_at = time.monotonic()
        self._lock.release()


DEVICE_GATE = DeviceGate()


SECOND_HAND_EVERY = 6  # 只看到一隻手的時候：每幾格才用「兩隻手」的模型找一次第二隻手（:class:`HandSearch`）
ONE_HAND_EDGE = 0.15   # 手掌中心離畫面邊這麼近（比例）：每一格都用兩隻手的模型（它每一格都找手掌，手在邊上比較不會跟丟）


class HandSearch:
    """``num_hands = 2`` 時，只看到一隻手的那幾格怎麼省（2026-12-23「效能越改越差」）。

    MediaPipe 的 VIDEO 模式追到的手比 ``num_hands`` 少時，**每一格**都要在整張畫面再找一次手掌：畫面裡只有一隻手的時候
    （最常見），兩隻手的模型一格要 20 ms 左右，只找一隻手的模型 10 ms（4 核心開發機、640 寬，docs/research.md）。
    MediaPipe 不能中途改 ``num_hands``，所以建兩個，每一格用哪個（:meth:`mode`）：

    - ``one``：上一格剛好一隻手、不在畫面邊上——只用只追一隻手的那個；
    - ``both``：同上，但已經 :data:`SECOND_HAND_EVERY` 格沒找第二隻手了——先用只追一隻的（它的追蹤是新的），再用兩隻手的
      找第二隻：找到兩隻＝之後每一格都用兩隻手的；沒找到＝這一格照只追一隻的結果（兩隻手的那個隔了幾格，手動了它會跟丟，
      不能讓這一格少一隻手）；
    - ``two``：沒有手、兩隻手、或手在畫面邊上（:data:`ONE_HAND_EDGE`；只追一隻的那個在最邊上比較早跟丟——量過：小的手在左右邊
      5% 就丟，兩隻手的追到 0.1～0.3%；邊上 15% 改用兩隻手的之後一樣）——每一格都用兩隻手的。只追一隻的那個跟丟了，
      同一格也改用兩隻手的再找。

    代價：第二隻手伸進來最多晚 :data:`SECOND_HAND_EVERY` 格（30 fps 時 0.2 秒）才被看到（雙手張開停住要 1 秒，另一隻手的武裝
    要停 0.5 秒，都在裡面）。純 Python：只決定這一格用哪一個（測試直接造）。"""

    def __init__(self, every: int = SECOND_HAND_EVERY) -> None:
        self.every = max(1, every)
        self.last = 0      # 上一格看到幾隻手
        self.since = 0     # 離上一次用兩隻手的模型幾格
        self.edge = False  # 上一格那隻手在畫面邊上

    def mode(self) -> str:
        if self.last != 1 or self.edge:
            return "two"
        return "one" if self.since < self.every - 1 else "both"

    def ran(self, n: int, edge: bool = False, searched: bool = False) -> None:
        """這一格看到 ``n`` 隻手（``edge``＝只有一隻、而且在畫面邊上）；``searched``＝這一格用了兩隻手的模型。"""
        self.since = 0 if searched else self.since + 1
        self.last = n
        self.edge = edge


def _count(result) -> int:
    return len(getattr(result, "hand_landmarks", None) or [])


def _at_edge(result) -> bool:
    """結果裡的第一隻手，手掌中心（手腕＋四個指根）離畫面邊 < :data:`ONE_HAND_EDGE` 嗎（座標是 0～1，跟鏡像無關）。"""
    try:
        pts = result.hand_landmarks[0]
        x = sum(float(pts[i].x) for i in (0, 5, 9, 13, 17)) / 5
        y = sum(float(pts[i].y) for i in (0, 5, 9, 13, 17)) / 5
    except (AttributeError, IndexError, TypeError, ValueError):
        return False
    return min(x, y, 1.0 - x, 1.0 - y) < ONE_HAND_EDGE


class _MediaPipeHands:
    """MediaPipe Hand Landmarker（:func:`landmarker_options`：VIDEO 模式、兩隻手、整個畫面）。測試換成假的。
    兩隻手的時候另外建一個只追一隻手的（:class:`HandSearch`）：只看到一隻手的格子用它，推論快將近一倍。"""

    def __init__(self, model: Path, s) -> None:
        import mediapipe as mp  # 選配套件：只在真的開鏡頭時才載入
        from mediapipe.tasks.python import BaseOptions, vision

        opts = landmarker_options(s)
        mode = vision.RunningMode[opts.pop("running_mode")]

        def make(n: int):
            options = vision.HandLandmarkerOptions(base_options=base_options(model, BaseOptions), running_mode=mode,
                                                   **{**opts, "num_hands": n})
            return vision.HandLandmarker.create_from_options(options)

        self._mp = mp
        self._one = make(1) if opts["num_hands"] > 1 else None
        try:
            self._landmarker = make(opts["num_hands"])
        except BaseException:
            if self._one is not None:
                _close_quietly(self._one)
            raise
        self.search = HandSearch()

    def detect(self, rgb, ts_ms: int):
        mp = self._mp
        image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
        search = self.search
        mode = search.mode() if self._one is not None else "two"
        lone = None
        if mode != "two":
            lone = self._one.detect_for_video(image, ts_ms)
            if _count(lone) == 1 and mode == "one":
                search.ran(1, _at_edge(lone))
                return lone
        result = self._landmarker.detect_for_video(image, ts_ms)  # 兩隻手的：找第二隻、或只追一隻的跟丟了
        n = _count(result)
        if lone is not None and _count(lone) == 1 and n < 2:
            search.ran(1, _at_edge(lone), searched=True)
            return lone  # 沒有第二隻：照只追一隻的（兩隻手的那個隔了幾格，手動了它可能跟丟）
        search.ran(n, n == 1 and _at_edge(result), searched=True)
        return result

    def close(self) -> None:
        if self._one is not None:
            _close_quietly(self._one)
        self._landmarker.close()


class CameraWorker(threading.Thread):
    """一支鏡頭的執行緒：載入模型 → 拿到 :data:`DEVICE_GATE` → 打開（換後端）→ 一直看到被叫停；
    暫時性的失敗放開裝置、很快再試幾次；還是不行（或丟了任何例外）就照 ``[camera] retry``：
    狀態「關」＋原因、每 ``quiet_retry`` 秒安靜地再試（預設），或停下來說原因（``retry = false``）。

    ``cv2``、``hands``（``(model, settings) -> 有 detect／close 的物件``）、``gate`` 給測試換成假的。
    ``perf``：``gesture_toy/perf.py`` 的 PerfMonitor（None＝不量）；``pacer``：沒看到手時省一點（``capture.Pacer``；None＝每一格都做）。
    """

    def __init__(self, settings, model_dir: Path, sink: FrameSink, perf=None, pacer: Pacer | None = None, *,
                 cv2=None, hands=None, gate: DeviceGate | None = None,
                 retry_delays: tuple[float, ...] | None = None, os_name: str | None = None,
                 quiet_retry: float | None = None) -> None:
        super().__init__(name="camera", daemon=True)
        self.settings = settings
        self.model_dir = model_dir
        self.sink = sink
        self.perf = perf
        self.pacer = pacer
        self.gate = gate or DEVICE_GATE
        self.retry_delays = tuple(RETRY_DELAYS if retry_delays is None else retry_delays)
        self.quiet_retry = QUIET_RETRY if quiet_retry is None else quiet_retry
        self.os_name = os_name or os.name
        self.backend = ""  # 現在用哪個後端（給人看的名字）
        self.resting = False  # 狀態「關」＋原因、在等下一次安靜的重試（runtime 的鏡頭開關問 retry_now）
        self._cv2 = cv2
        self._make_hands = hands or _MediaPipeHands
        self._model: Path | None = None
        self._hands = None    # 建好的手部模型：重試之間留著；推論出錯過就丟掉、下一次重新建
        self._preferred = ""  # 上一次打得開的後端：重開時先試它
        self._legacy_noted = False
        self._good_since: float | None = None
        self._t0: float | None = None  # VIDEO 模式時間戳的起點＝第一格拍到的時間（重開也接著算、嚴格遞增）
        self._last_ts = -1
        self._quiet = False   # 安靜重試中：中間的「starting」不說，狀態維持「關＋原因」（不閃）
        self._said: tuple[str, str] = ("", "")
        self._logged: set[str] = set()  # 同一個例外的完整 traceback 只寫一次（30 秒一次的重試不灌爆 log）
        self._stop_event = threading.Event()
        self._wake = threading.Event()  # 叫停、或人按了鏡頭開關：不用等滿 quiet_retry
        self._wake_lock = threading.Lock()

    def stop(self) -> None:
        self._stop_event.set()
        with self._wake_lock:  # 跟 _rest 的「清掉叫醒的旗子」排隊：叫停一定叫得醒
            self._wake.set()

    @property
    def stopping(self) -> bool:
        return self._stop_event.is_set()

    def retry_now(self) -> bool:
        """鏡頭開關（``runtime._start_camera``：這一個還活著就不開第二個）：正在等安靜重試的話，**現在就試**——
        狀態先變成「starting」，之後照一般的流程說（很快的重試也會做）。沒在等就什麼都不做、回 False。"""
        with self._wake_lock:
            if not self.resting or self.stopping:
                return False
            self._quiet = False
            self._say("starting", "再試一次…")
            self._wake.set()
            return True

    def _say(self, state: str, message: str = "") -> None:
        """回報狀態（只經過這裡）。安靜重試的那一輪，中間的「starting」不說。"""
        if self._quiet and state == "starting":
            return
        self._said = (state, message)
        self.sink.on_status(state, message)

    def _log_once(self, exc: BaseException, what: str) -> None:
        """例外的細節只進 log（畫面上只有人話）；同一個例外第一次寫完整的 traceback，之後一行。"""
        key = f"{type(exc).__name__}: {exc}"
        if key in self._logged:
            log.warning("%s：%s", what, key)
            return
        self._logged.add(key)
        log.warning("%s：%s", what, key, exc_info=(type(exc), exc, exc.__traceback__))

    def run(self) -> None:
        try:
            self._run()
        except CameraTrouble as exc:  # [camera] retry = false：很快的重試用完了，說原因和怎麼辦（按鏡頭開關就是重試）
            log.error("鏡頭開不起來：%s", exc)
            self._say("error", f"{exc}。{GIVE_UP_HINT}")
            return
        except ModelTrouble as exc:  # 手部模型建不起來：要人處理
            self._say("error", f"{exc}。{MODEL_HINT}")
            return
        except ModelError as exc:  # 模型找不到、驗不過、下載失敗（訊息本來就是中文）：要人處理，不自動重試
            log.error("手部模型：%s", exc)
            self._say("error", str(exc))
            return
        except Exception:  # noqa: BLE001 — 意料之外（照理到不了這裡）：一定要回報到 UI，但只說人話（英文只進 log）
            log.exception("鏡頭執行緒失敗")
            self._say("error", f"鏡頭出了意料之外的錯（細節寫在 log）。{GIVE_UP_HINT}")
            return
        self._say("off")

    def _run(self) -> None:
        s = self.settings
        try:
            while not self.stopping:
                try:
                    if self._prepare():
                        self._look()
                    return  # 被叫停了（關鏡頭、換設定）
                except CameraTrouble as exc:
                    if not s.retry:
                        raise
                    if not self._rest(str(exc)):
                        return
        finally:
            self._drop_hands()

    def _prepare(self) -> bool:
        """手部模型檔、OpenCV、MediaPipe（第一次；重試時沿用）。被叫停回 False。

        要人處理的往上丟：模型拿不到（:class:`~.model.ModelError`：找不到、下載失敗，不為它一直連網）、MediaPipe 建不起來
        （:class:`ModelTrouble`）。**其他任何例外**（在這裡丟的 OpenCV、檔案系統…）跟 ``_session`` 裡的一樣：一句人話
        （英文只進 log）、照 ``[camera] retry`` 走（驗收 A11）——以前這條路把例外的英文原文直接放上畫面、狀態「出錯了」、不重試。"""
        try:
            if self._model is None:
                self._say("starting", "載入手部模型…")
                self._model = ensure_model(self.model_dir, self.settings.model_path)
            if self.stopping:
                return False
            if self._cv2 is None:
                import cv2  # 選配套件：只在真的開鏡頭時才載入

                self._cv2 = cv2
        except ModelError:
            raise
        except Exception as exc:  # noqa: BLE001
            self._log_once(exc, "準備鏡頭時出錯")
            raise CameraTrouble("準備鏡頭時出了意料之外的錯（細節寫在 log）") from exc
        self._ready_hands()  # 先建好（打開鏡頭之後馬上就能看）；建不起來＝ModelTrouble
        return True

    def _look(self) -> None:
        """打開、一直看到被叫停。暫時性的失敗照 ``retry_delays`` 很快再試幾次（狀態寫「幾秒後自動重試」）；
        安靜重試的那一輪不再試，回去等下一輪。"""
        tries = 0
        while not self.stopping:
            try:
                self._session()
                return
            except CameraTrouble as exc:
                if self._good_since is not None and time.monotonic() - self._good_since >= STABLE_SECONDS:
                    tries = 0  # 好好看了一陣子才出問題：重新算
                if self._quiet or tries >= len(self.retry_delays):
                    raise
                delay = self.retry_delays[tries]
                tries += 1
                log.warning("%s；%g 秒後重試（%d/%d）", exc, delay, tries, len(self.retry_delays))
                self._say("starting", f"{exc}，{delay:g} 秒後自動重試（{tries}/{len(self.retry_delays)}）")
                if self._stop_event.wait(delay):
                    return

    def _rest(self, why: str) -> bool:
        """``[camera] retry``：狀態「關」＋原因（同一句不重送），等 ``quiet_retry`` 秒、或人按鏡頭開關，再安靜地試一次。
        裝置已經放開了（``_session`` 的 finally）：別的程式（視訊會議）可以用。被叫停回 False。"""
        msg = f"{why}。{QUIET_HINT.format(s=self.quiet_retry)}"
        if self._said != ("off", msg):
            log.warning("鏡頭先關著：%s（每 %g 秒安靜地再試一次）", why, self.quiet_retry)
            self._say("off", msg)
        with self._wake_lock:
            self._quiet = True
            self.resting = True
            if not self.stopping:
                self._wake.clear()
        self._wake.wait(self.quiet_retry)
        with self._wake_lock:
            self.resting = False
        return not self.stopping

    def _ready_hands(self):
        if self._hands is None:
            try:
                self._hands = self._make_hands(self._model, self.settings)
            except Exception as exc:  # noqa: BLE001 — MediaPipe 建不起來：細節進 log，畫面上說人話
                self._log_once(exc, "建立手部模型失敗")
                raise ModelTrouble("手部模型建不起來（細節寫在 log）") from exc
        return self._hands

    def _drop_hands(self) -> None:
        hands, self._hands = self._hands, None
        if hands is not None:
            _close_quietly(hands)

    def _session(self) -> None:
        """拿到門 → 打開 → 一直看到停下來。不管怎麼結束都先放開裝置、再還門。

        裡面丟出來的**任何**例外（OpenCV、驅動、推論）都變成 :class:`CameraTrouble`：一句人話（例外本身只進 log），
        照一般的重試走（計畫的驗收 A11：鏡頭執行緒丟任何例外，app 不掛、狀態是關＋原因、之後重試）。"""
        s = self.settings
        hands = self._ready_hands()
        if self.gate.busy():
            self._say("starting", "等剛才的鏡頭放開…")
        if not self.gate.acquire(self._stop_event):
            if self.stopping:
                return
            raise CameraTrouble("剛才的鏡頭還沒放開（驅動卡住了？拔掉再插上鏡頭，或重開 GestureToy）")
        cap = None
        self._good_since = None
        try:
            self._say("starting", f"打開鏡頭 #{s.device}…")
            cap, shot, note = self._open()
            if cap is not None:
                self._watch(cap, hands, shot, note)
        except CameraTrouble:
            raise
        except _InferenceFailed as exc:
            self._drop_hands()  # 這一個 MediaPipe 可能壞了：下一次重新建
            self._log_once(exc.__cause__ or exc, "手部偵測出錯")
            raise CameraTrouble("手部偵測出了意料之外的錯（細節寫在 log）") from exc
        except Exception as exc:  # noqa: BLE001 — 任何例外：放開裝置、說人話、照重試走
            self._log_once(exc, f"鏡頭 #{s.device} 出錯")
            what = "的驅動程式回報錯誤" if isinstance(exc, _cv2_error(self._cv2)) else "出了意料之外的錯"
            raise CameraTrouble(f"鏡頭 #{s.device} {what}（細節寫在 log）") from exc
        finally:
            release_quietly(cap)
            self.gate.release()

    def _open(self):
        """照 :func:`backends` 的順序試：打得開、讀得到畫面才算數。回傳 ``(cap, Shot, 給人看的一句話)``；
        被叫停回傳 ``(None, None, "")``。

        自動大小時，DirectShow／Media Foundation 只給得出窄畫面（4:3）的話先放開，看看下一個後端給不給 16:9；
        都只有窄的就回頭用最好的那一個（同一支鏡頭，兩個後端常常給不一樣的模式、不一樣的視野）。
        """
        cv2, s = self._cv2, self.settings
        order = [b for b in backends(self.os_name) if hasattr(cv2, b)]
        if self._preferred in order:
            order.remove(self._preferred)
            order.insert(0, self._preferred)
        auto = wanted_size(s) is None
        problems: list[str] = []
        narrow: list[tuple] = []  # (rank, -順序, 後端)：只給窄畫面、先放開的
        no_frames = False
        for i, name in enumerate(order):
            if self.stopping or (i and self._stop_event.wait(RELEASE_COOLDOWN)):  # 換後端之前也讓驅動放乾淨
                return None, None, ""
            label = BACKEND_LABELS.get(name, name)
            cap, shot, note, why = self._try_backend(name, label)
            if cap is None:
                if self.stopping:
                    return None, None, ""
                problems.append(why)
                no_frames = no_frames or why.endswith("讀不到畫面")
                continue
            if auto and not shot.wide and name in EXPLORE_BACKENDS:
                rank = (shot.rank(), -i, name)
                if any(b in EXPLORE_BACKENDS for b in order[i + 1:]):  # 還有別的後端可以比：先放開這個
                    problems.append(f"{label} 只給 {shot.width}×{shot.height}")
                    narrow.append(rank)
                    release_quietly(cap)
                    continue
                if narrow and max(narrow) > rank:  # 前面那個比較好：放開這個，回頭重開那個
                    release_quietly(cap)
                    return self._reopen(max(narrow)[2], problems)
            return self._chosen(name, label, cap, shot, note, problems)
        if narrow and not self.stopping:
            return self._reopen(max(narrow)[2], problems)
        (log.debug if self._quiet else log.warning)(  # 安靜重試（每 30 秒）的那幾次不灌 log：開始等的時候已經寫過一行
            "鏡頭 #%s 打不開：%s", s.device, "；".join(problems) or "OpenCV 沒有可以用的後端")
        if no_frames:
            raise CameraTrouble(f"鏡頭 #{s.device} 打開了但讀不到畫面：被別的程式佔用，或鏡頭的隱私開關／蓋子關著")
        raise CameraTrouble(f"鏡頭 #{s.device} 被別的程式用著（可能是視訊會議），或剛剛還沒放開")

    def _reopen(self, name: str, problems: list[str]):
        label = BACKEND_LABELS.get(name, name)
        if self._stop_event.wait(RELEASE_COOLDOWN):
            return None, None, ""
        cap, shot, note, why = self._try_backend(name, label)
        if cap is None:
            if self.stopping:
                return None, None, ""
            raise CameraTrouble(f"鏡頭 #{self.settings.device} 剛剛還打得開、重開就不行了（{why}）")
        return self._chosen(name, label, cap, shot, note, problems)

    def _chosen(self, name: str, label: str, cap, shot: "Shot", note: str, problems: list[str]):
        if problems:
            log.info("鏡頭 #%s 改用 %s（%s）", self.settings.device, label, "；".join(problems))
        log.info("鏡頭 #%s：%s（%s）", self.settings.device, status_text(shot.width, shot.height, shot.fps, note), label)
        self._preferred, self.backend = name, label
        return cap, shot, note

    def _try_backend(self, name: str, label: str):
        """用一個後端打開、挑大小、試讀。回傳 ``(cap, Shot, 一句話, "")``，不行就 ``(None, None, "", 原因)``（已經放開）。"""
        cv2 = self._cv2
        cap = None
        try:
            cap = cv2.VideoCapture(self.settings.device, getattr(cv2, name))
            if not cap.isOpened():
                release_quietly(cap)
                return None, None, "", f"{label} 打不開"
            shot, note = self._configure(cap, label)
            if shot is None:
                release_quietly(cap)
                return None, None, "", f"{label} 讀不到畫面"
            return cap, shot, note, ""
        except _cv2_error(cv2) as exc:
            release_quietly(cap)
            return None, None, "", f"{label}：{exc}"
        except BaseException:  # 意料之外的錯：照樣往上丟，但先放開這一個
            release_quietly(cap)
            raise

    def _configure(self, cap, label: str):
        """挑畫面大小（盡力而為：鏡頭不接受就用它給的），回傳 ``(Shot, 給人看的一句話)``；讀不到畫面回傳 ``(None, "")``。

        - 自動（``[camera] width／height`` 沒寫、0，或舊版預設的 640×480）：:meth:`_auto_size`。
        - 指定了大小：就用那個。已經是那個大小就一個 set 都不送（DirectShow 每改一次都要重建一次，擁有者的例外就丟在這裡）。
        """
        s = self.settings
        want = wanted_size(s)
        if (s.width, s.height) == LEGACY_SIZE and not self._legacy_noted:
            self._legacy_noted = True
            log.info("[camera] width／height 是 640×480＝舊版的預設（4:3，16:9 的鏡頭會切掉兩邊）：當成自動，用鏡頭最寬的視野")
        if want is not None:
            refused = self._apply(cap, want, label) if self._size_now(cap) != want else []
            shot = self._sample(cap)
            if shot is None:
                return None, ""
            if refused:
                return shot, f"這支鏡頭不支援 {want[0]}×{want[1]}，已改用它預設的解析度"
            if not shot.wide:
                return shot, (f"{shot.width}×{shot.height} 是設定裡指定的：16:9 的鏡頭給 4:3 常常是從中間切的，視野比較窄"
                              "（刪掉 [camera] width／height 就用最寬的）")
            return shot, ""
        return self._auto_size(cap, label)

    def _auto_size(self, cap, label: str):
        """自動挑大小：照 :data:`AUTO_MODES`（小的 16:9 先）一個一個試，第一個「寬畫面、夠快」（:attr:`Shot.good`）的就用；
        都不夠就挑 :meth:`Shot.rank` 最好的（夠快的優先）。還是不夠快（暗的房間）再試固定快門（:meth:`_fast_shutter`）。"""
        best = None
        wide_fps = 0.0  # 試過的寬畫面最快幾 fps（最後用的是 4:3 時，狀態說為什麼）
        for size in AUTO_MODES:
            if self.stopping:
                return None, ""
            applied = False
            if self._size_now(cap) != size:
                if self._apply(cap, size, label):
                    continue  # 這個大小鏡頭直接拒絕（丟例外）：下一個
                applied = True
            shot = self._sample(cap)
            if shot is not None and shot.fps < MIN_FPS and not applied:
                if not self._apply(cap, size, label):  # 一打開就是這個大小但太慢：要 30 fps（大畫面要 MJPG）再試一次
                    shot = self._sample(cap) or shot
            if shot is None:
                continue
            if shot.wide:
                wide_fps = max(wide_fps, shot.fps)
            if best is None or shot.rank() > best[0].rank():
                best = (shot, size)
            if shot.good:
                break
        if best is None:  # 一個都不行：用鏡頭自己的
            shot = self._sample(cap)
            return (shot, "") if shot is None else (shot, self._auto_note(shot, wide_fps))
        shot, _ = best
        real = (shot.width, shot.height)  # 鏡頭真的給的（要 640×360 給 640×480 的鏡頭：換回去要的是 640×480）
        if self._size_now(cap) != real:  # 最好的不是最後試的那一個：換回去
            self._apply(cap, real, label)
            shot = self._sample(cap) or shot
        if shot.fps and shot.fps < MIN_FPS:
            faster = self._fast_shutter(cap, label, shot)
            if faster is not None:
                return faster, ""
        return shot, self._auto_note(shot, wide_fps)

    def _fast_shutter(self, cap, label: str, slow: "Shot") -> "Shot | None":
        """太慢（多半是房間暗、自動曝光把快門拉長）：改成固定的快快門再量一次；夠快就留著，不夠快就還原成自動。"""
        cv2 = self._cv2
        err = _cv2_error(cv2)
        auto = getattr(cv2, "CAP_PROP_AUTO_EXPOSURE", None)
        exposure = getattr(cv2, "CAP_PROP_EXPOSURE", None)
        if auto is None or exposure is None:
            return None
        try:
            cap.set(auto, AUTO_EXPOSURE_MANUAL)
            cap.set(exposure, FAST_EXPOSURE)
        except err as exc:
            log.info("鏡頭 #%s（%s）不讓改快門：%s", self.settings.device, label, exc)
            return None
        shot = self._sample(cap)
        if shot is not None and shot.fps > slow.fps * 1.2 and shot.fps >= MIN_FPS * 0.75:
            log.info("鏡頭 #%s（%s）：自動曝光只有 %.0f fps，改用固定快門 → %.0f fps（畫面暗一點，手的骨架照樣認得出來）",
                     self.settings.device, label, slow.fps, shot.fps)
            return shot
        try:
            cap.set(auto, AUTO_EXPOSURE_AUTO)
        except err:
            pass
        return None

    @staticmethod
    def _auto_note(shot: "Shot", wide_fps: float = 0.0) -> str:
        if not shot.wide and wide_fps:
            return f"16:9 只有 {wide_fps:.0f} fps，改用比較快的 {shot.width}×{shot.height}（兩邊可能被切掉一點）"
        if not shot.wide:
            return "這支鏡頭沒有給 16:9：如果它是寬螢幕的鏡頭，兩邊被切掉了，視野比較窄"
        if shot.fps and shot.fps < MIN_FPS:
            return f"這支鏡頭只有 {shot.fps:.0f} fps：房間亮一點會快一點，揮太快會糊"
        return ""

    def _size_now(self, cap) -> tuple[int, int]:
        cv2 = self._cv2
        out = []
        for prop in (cv2.CAP_PROP_FRAME_WIDTH, cv2.CAP_PROP_FRAME_HEIGHT):
            try:
                out.append(int(round(float(cap.get(prop) or 0))))
            except (_cv2_error(cv2), TypeError, ValueError):
                out.append(0)
        return out[0], out[1]

    def _apply(self, cap, size: tuple[int, int], label: str) -> list[str]:
        """送出一組大小（寬高一起：DirectShow 要兩個都設了才真的換）＋30 fps，大畫面**最後**要 MJPG（沒壓縮的 720p
        在 USB 2.0 上只有 5～10 fps）。每個 set 都可能丟例外：記一行、繼續。回傳被拒絕的是寬還是高。

        **順序很重要**（OpenCV 的 DirectShow，cap_dshow.cpp）：設了高、或改了 fps，它都會用預設的格式清單重新接一次鏡頭，
        清單裡沒壓縮的 YUY2 排在 MJPG 前面——先要的 MJPG 就這樣被蓋掉了（0.3.0～0.4.0 的 720p 只有 8 fps 就是這樣）。
        MJPG 放在最後，它是在已經換好的大小上換格式。Media Foundation 不管 FOURCC（它自己挑 fps 最接近 30 的格式）。"""
        cv2 = self._cv2
        err = _cv2_error(cv2)
        w, h = size
        props = [(cv2.CAP_PROP_FRAME_WIDTH, w, "寬"), (cv2.CAP_PROP_FRAME_HEIGHT, h, "高"), (cv2.CAP_PROP_FPS, FPS, "fps")]
        fourcc = getattr(cv2, "CAP_PROP_FOURCC", None)
        if fourcc is not None and w * h > 640 * 480:
            props.append((fourcc, MJPG, "MJPG"))
        refused = []
        for prop, value, what in props:
            try:
                cap.set(prop, value)
            except err as exc:
                refused.append((what, exc))
        if refused:
            log.warning("鏡頭 #%s（%s）要 %d×%d 時不接受 %s；照它的來", self.settings.device, label, w, h,
                        "、".join(f"{what}（{exc}）" for what, exc in refused))
        return [what for what, _ in refused if what in ("寬", "高")]

    def _sample(self, cap) -> "Shot | None":
        """試讀：``PROBE_SECONDS`` 內要讀到第一格（打開了不代表有畫面：被別的程式佔著時常常「打得開、讀不到」），
        再讀幾格量 fps。大小以真的讀到的那一格為準（``cap.get`` 有時候說的跟給的不一樣）。"""
        err = _cv2_error(self._cv2)
        deadline = time.monotonic() + PROBE_SECONDS
        first = last = None
        n = 0
        size = (0, 0)
        while not self.stopping:
            try:
                ok, frame = cap.read()
            except err as exc:
                log.debug("試讀畫面失敗：%s", exc)
                ok, frame = False, None
            now = time.monotonic()
            if ok and frame is not None:
                h, w = frame.shape[:2]
                del frame
                size = (int(w), int(h))
                if first is None:
                    first = now
                    warm = now + SAMPLE_WARMUP
                elif now < warm:
                    first = now  # 還在暖機：量 fps 從這一格之後才開始算
                else:
                    n, last = n + 1, now
                if n >= SAMPLE_FRAMES or (now >= warm and now - first >= SAMPLE_SECONDS):
                    break
                continue
            if first is not None:
                if now - first >= SAMPLE_SECONDS:
                    break
            elif now >= deadline:
                return None
            if self._stop_event.wait(0.02):
                return None
        if first is None:
            return None
        fps = n / (last - first) if n and last and last > first else 0.0
        return Shot(size[0], size[1], round(fps, 1))

    def _watch(self, cap, hands, shot: "Shot | None", note: str) -> None:
        """這條執行緒只讀（拍到的時間跟著每一格走）；推論在 :class:`capture.Processor`，永遠拿最新的一格。
        直到被叫停。推論執行緒一定在這裡停下來（``finally``），之後 ``_session`` 才放開鏡頭、還門。"""
        cv2, s = self._cv2, self.settings
        err = _cv2_error(cv2)
        small_buffer = False
        prop = getattr(cv2, "CAP_PROP_BUFFERSIZE", None)
        if prop is not None:
            try:  # 驅動程式肯的話只排一格（不肯也沒關係：反正只拿最新的）
                small_buffer = bool(cap.set(prop, 1))
            except err as exc:
                log.debug("鏡頭不接受 BUFFERSIZE=1：%s", exc)
        if self.perf is not None:
            self.perf.camera_opened(backend=_backend_name(cap) or self.backend,
                                    requested=(shot.width, shot.height, FPS) if shot is not None else None,
                                    driver_fps=shot.fps if shot is not None else 0,
                                    buffer=1 if small_buffer else "驅動預設", threads=inference_threads(),
                                    hands=hands_wanted(s))
        slot = FrameSlot()
        proc = Processor(slot, self._processor(hands), pacer=self.pacer, perf=self.perf,
                         wake=Stir() if self.pacer is not None else None)
        proc.start()
        # 安靜的重試：等第一格真的走完整條路（讀到、推論完）才說「偵測中」——打得開、一推論就壞的話不要每 30 秒閃一次
        # 「好了」又「壞了」。接上了（視訊會議結束、睡眠回來）網頁看到「關＋原因 → 偵測中」會說一聲
        live = not self._quiet
        if live:
            self._say("watching")
        self._good_since = time.monotonic()
        # 狀態那一句的提示（只給畫面）：打開時的提醒、只看一隻手、太暗／太慢（capture.Hints；打開時已經說過這支鏡頭慢就不再說）
        hints = Hints(slow=not (shot is not None and 0 < shot.fps < MIN_FPS))
        notes = (note, ONE_HAND_NOTE if hands_wanted(s) == 1 else "")
        hint = ""
        next_light = 0.0
        failures = 0
        last_err: BaseException | None = None
        size = None
        fps = 0.0
        try:
            while not self.stopping:
                if proc.error is not None:
                    raise _InferenceFailed(str(proc.error)) from proc.error
                t_read = time.monotonic()
                try:
                    ok, frame = cap.read()
                except err as exc:  # 偶爾讀不到：跟沒畫面一樣算
                    log.debug("讀畫面失敗：%s", exc)
                    ok, frame, last_err = False, None, exc
                t = time.monotonic()  # 拍到（讀到）的時間：跟著這一格走，推論晚一點做也不會把時間拉長
                if not ok or frame is None:
                    failures += 1
                    if failures > READ_FAILURES_MAX:
                        log.warning("鏡頭 #%s 連續 %d 格沒有畫面（最後一次 OpenCV 說：%s）", s.device, failures, last_err or "—")
                        raise CameraTrouble(f"鏡頭 #{s.device} 沒有畫面了（拔掉了？被別的程式搶走？）")
                    self._stop_event.wait(0.03)
                    continue
                failures = 0
                h, w = frame.shape[:2]
                if not live and proc.processed:
                    log.info("鏡頭 #%s 又可以用了", s.device)
                    self._quiet, live = False, True
                    self._say("watching")
                hints.frame(t)
                if t >= next_light:  # 平均亮度：每秒一次、只留一個數字（capture.brightness）
                    next_light = t + LIGHT_EVERY
                    hints.level(t, brightness(frame))
                said = hints.text()
                if live and (size != (w, h) or said != hint):
                    if size != (w, h):  # 鏡頭真的給的大小、寬高比：狀態裡看得到（大小一定寫在最前面，小地圖抓它）
                        size = (w, h)
                        fps = shot.fps if shot is not None and (shot.width, shot.height) == size else 0.0
                        if self.perf is not None:
                            self.perf.camera_opened(size=size)
                    if said != hint:
                        hint = said
                        if said:
                            log.info("鏡頭 #%s：%s（平均亮度 %s／255、送來 %.0f fps）", s.device, said,
                                     "—" if hints.level_now is None else f"{hints.level_now:.0f}", hints.fps)
                    self._say("watching", status_text(w, h, fps, " · ".join(x for x in (*notes, hint) if x)))
                if self.perf is not None:
                    self.perf.captured(t, (t - t_read) * 1000)
                if slot.put(frame, t) and self.perf is not None and proc.mode == "active":
                    self.perf.dropped()  # 推論還在做上一格：沒處理到的那一格丟掉，只留最新的（idle 時本來就隔幾格才做，不算）
                del frame
        finally:
            proc.stop()
            proc.join(timeout=2.0)
            if proc.is_alive():
                log.warning("推論執行緒 2 秒內沒有停下來（MediaPipe 卡住？）；照樣放開鏡頭")
            if self.perf is not None:
                self.perf.camera_closed()

    def _processor(self, hands):
        """推論執行緒每一格做的事：縮小（整個畫面、不裁切）→ 換色 → 鏡像（寫進重複使用的緩衝區）→ MediaPipe → 交給 sink。

        鏡頭給 1280×720 時整張送進 MediaPipe 要多花約 3 倍時間；手部模型本來就把畫面縮到 192／224 來找手，
        所以先縮到 :data:`INFER_WIDTH` 寬：視野一樣寬，偵測範圍不變，每一格快很多（2026-12-23 使用者實測變慢）。"""
        cv2, s = self._cv2, self.settings
        perf = self.perf
        clock = time.monotonic
        bufs: dict[str, object] = {}

        def process(frame, t: float) -> int:
            t_start = clock()
            h, w = frame.shape[:2]
            if bufs.get("shape") != frame.shape:  # 第一格、或鏡頭換了大小：重新配緩衝區（之後每一格重複用，省掉配記憶體）
                size = infer_size(w, h)
                small = frame if size == (w, h) else cv2.resize(frame, size, interpolation=cv2.INTER_AREA)
                bufs.update(shape=frame.shape, size=size, small=small.copy(), rgb=small.copy(), out=small.copy())
            if bufs["size"] != (w, h):
                frame = cv2.resize(frame, bufs["size"], interpolation=cv2.INTER_AREA, dst=bufs["small"])
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB, dst=bufs["rgb"])
            if s.mirror:
                rgb = cv2.flip(rgb, 1, dst=bufs["out"])  # 自拍視角：你往右，畫面上也往右
            t_prep = clock()
            if self._t0 is None:
                self._t0 = t
            ts = max(int((t - self._t0) * 1000), self._last_ts + 1)  # VIDEO 模式的時間戳要嚴格遞增（用拍到的時間；重開也一樣）
            self._last_ts = ts
            result = hands.detect(rgb, ts)
            t_infer = clock()
            del rgb  # 影像到此為止，只留下關鍵點
            found = hands_from_result(result, w, h, s.mirror, getattr(s, "swap_hands", False))
            self.sink.on_frame(t, found)
            if perf is not None:
                perf.processed(t, t_start, (t_prep - t_start) * 1000, (t_infer - t_prep) * 1000, clock(), len(found))
            return len(found)

        return process


def _backend_name(cap) -> str:
    try:
        return str(cap.getBackendName())
    except Exception:  # noqa: BLE001 — 舊版 OpenCV 沒有
        return ""


class FakeCameraWorker(threading.Thread):
    """``--fake-camera``：沒有鏡頭也能看整條管線（合成的手，照真實時間播放）。"""

    def __init__(self, sink: FrameSink, fps: float = 30.0, perf=None) -> None:
        super().__init__(name="fake-camera", daemon=True)
        self.sink = sink
        self.fps = fps
        self.perf = perf
        self._stop_event = threading.Event()

    def stop(self) -> None:
        self._stop_event.set()

    def run(self) -> None:
        self.sink.on_status("watching", "模擬鏡頭（合成的手）")
        perf = self.perf
        if perf is not None:
            perf.camera_opened(backend="fake", requested=(640, 480, int(self.fps)), size=(640, 480),
                               driver_fps=self.fps, buffer="—", threads=0)
            perf.set_mode("active")
        start = time.monotonic()
        for t, hand in demo_loop(self.fps):
            if self._stop_event.is_set():
                break
            delay = start + t - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            t0 = time.monotonic()
            self.sink.on_frame(start + t, hand)  # 一格：一串手（0～2 隻）
            if perf is not None:
                perf.captured(start + t, 0.0)
                perf.processed(start + t, t0, 0.0, 0.0, time.monotonic(), len(hand))
        if perf is not None:
            perf.camera_closed()
        self.sink.on_status("off")
