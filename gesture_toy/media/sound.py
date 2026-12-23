"""聲音（「聲音」那一組 ``kit.sound``、內建動作 ``sound.*``、媒體卡片最下面那兩列）：系統音量、喇叭靜音、麥克風靜音。

真的讀、設在 ``platform/audio.py``（Windows 的 Core Audio）；這裡決定一個動作怎麼做、做不到時怎麼退、說什麼：

- **大聲／小聲**：讀得到音量 → 跳到下一個 5% 的格子（45 → 50 → 55），順便取消靜音（跟鍵盤的音量鍵一樣）；
  讀不到 → 送鍵盤的音量鍵（Windows 自己的音量提示會出來）。
- **喇叭靜音**：讀得到 → 切換；讀不到 → 送鍵盤的靜音鍵。
- **麥克風靜音**：只有 Core Audio（預設的錄音裝置，一般與通訊兩個角色：對所有程式有效）；讀不到 → **沒送出**＋原因
  （不拿各家會議軟體不一樣的快捷鍵來猜，1.4）。
- 卡片上的滑桿、兩顆開關是「設成某個樣子」（``value``），不是切換：連點兩下也不會弄反。

這是**你自己按的系統開關，跟廣告無關**：按 YouTube「略過」的那條路（``media/skip.py``）碰不到這裡
（``tests/test_media_sound.py::test_the_skip_path_never_touches_the_sound``）。
"""

from __future__ import annotations

import logging
import math
import threading
from typing import Any, Callable, Sequence

from ..platform import keys as keymod
from ..platform.audio import Audio, AudioState
from .common import SOUND_OPS, SOUND_VALUE_OPS
from .controller import MediaResult

log = logging.getLogger(__name__)

STEP = 0.05  # 大聲／小聲一次跳一格（5%）
# 讀不到音量時退回鍵盤的音量鍵（大聲、小聲、靜音：Windows 自己處理，送到哪個視窗都一樣）
KEYS = {"volume_up": "volumeup", "volume_down": "volumedown", "volume_mute": "volumemute"}
LABEL = {"volume_up": "大聲一點", "volume_down": "小聲一點", "volume_mute": "靜音", "mic_mute": "麥克風靜音", "volume": "音量"}
NO_OUTPUT = "讀不到系統的音量（沒有喇叭或耳機，或 Windows 的音訊控制沒有回應）"
NO_MIC = "找不到麥克風（沒有錄音裝置，或 Windows 的音訊控制沒有回應）"
STUCK = "Windows 的音訊控制沒有回應，沒有改到"


def pct(level: float | None) -> str:
    return "" if level is None else f"{round(level * 100)}%"


def next_level(level: float, up: bool, step: float = STEP) -> float:
    """下一格：往上＝比現在大的第一個 5% 的倍數，往下＝比現在小的第一個（不在格子上的先對齊）；夾在 0～1。"""
    n = level / step  # Windows 回的是 float（0.55 可能讀成 0.5499999）：差不到千分之一格的當成就在格子上
    k = math.floor(n + 1e-3) + 1 if up else math.ceil(n - 1e-3) - 1
    return round(min(1.0, max(0.0, k * step)), 4)


class SoundControl:
    """一份在跑的 GestureToy 的聲音控制。``send_key``＝平台的 ``send_hotkey``（讀不到音量時送音量鍵）；``changed``＝狀態變了
    （媒體控制把新的狀態推給網頁）。所有方法都可能被不同的執行緒叫；一次只做一件。"""

    def __init__(self, audio: Audio, send_key: Callable[[Sequence[str]], None] | None = None,
                 changed: Callable[[], None] | None = None) -> None:
        self.audio = audio
        self.send_key = send_key
        self.changed = changed
        self._lock = threading.Lock()

    # ---------------------------------------------------------------- 看
    def state(self) -> dict[str, Any]:
        """給卡片：音量（0～1）、喇叭是不是靜音、麥克風是不是靜音（None＝沒有麥克風：那一列不出現）。"""
        ok, why = self.audio.available()
        s = self.audio.read() if ok else AudioState()
        return {"available": s.volume is not None, "volume": s.volume, "muted": s.muted, "mic": s.mic_muted,
                "backend": self.audio.name, "demo": bool(self.audio.dry_run),
                "reason": "" if s.volume is not None else (why or NO_OUTPUT)}

    # ---------------------------------------------------------------- 做
    def run(self, op: str, value: float | None = None) -> MediaResult:
        if op not in SOUND_OPS and op not in SOUND_VALUE_OPS:
            return MediaResult(False, op, f"不認得的聲音動作：{op}")
        if value is not None:
            lo, hi = SOUND_VALUE_OPS.get(op, (0.0, -1.0))
            if not lo <= float(value) <= hi:
                return MediaResult(False, op, f"{LABEL.get(op, op)}要一個 {lo:g}～{hi:g} 的數字")
        with self._lock:
            if op == "volume":
                result = self._level(value)
            elif op in ("volume_up", "volume_down"):
                result = self._step(op)
            elif op == "volume_mute":
                result = self._speaker(value)
            else:
                result = self._mic(value)
        # 拖滑桿時一秒好幾個 volume：記 DEBUG 就好；其他（按鍵、手勢）記一行 INFO
        log.log(logging.DEBUG if op == "volume" else logging.INFO, "聲音 %s：%s（%s）", op, result.message, result.via)
        if result.ok and self.changed is not None:
            self.changed()
        return result

    def _reason(self, default: str) -> str:
        ok, why = self.audio.available()
        return why if not ok and why else default

    def _key(self, op: str) -> MediaResult:
        """讀不到音量：送鍵盤的音量鍵（Windows 自己處理、自己顯示音量）。"""
        key = KEYS[op]
        if self.send_key is None:
            return MediaResult(False, op, self._reason(NO_OUTPUT), "audio", skipped=True)
        try:
            self.send_key([key])
        except Exception as exc:  # noqa: BLE001
            return MediaResult(False, op, f"音量鍵送不出去：{exc}", "media_key")
        return MediaResult(True, op, f"已送出 {keymod.display(key)}（讀不到系統的音量：用鍵盤的音量鍵）", "media_key")

    def _step(self, op: str) -> MediaResult:
        s = self.audio.read()
        if s.volume is None:
            return self._key(op)
        new = next_level(s.volume, op == "volume_up")
        if new == s.volume and not s.muted:
            edge = "最大" if op == "volume_up" else "最小"
            return MediaResult(True, op, f"音量已經是{edge}（{pct(new)}）", "audio")
        if not self.audio.set_volume(new):
            return MediaResult(False, op, STUCK, "audio")
        if s.muted:
            self.audio.set_muted(False)  # 跟鍵盤的音量鍵一樣：調音量就取消靜音
        return MediaResult(True, op, f"音量 {pct(new)}", "audio")

    def _level(self, value: float | None) -> MediaResult:
        if value is None:
            return MediaResult(False, "volume", "音量要一個 0～1 的數字")
        s = self.audio.read()
        if s.volume is None:
            return MediaResult(False, "volume", self._reason(NO_OUTPUT), "audio", skipped=True)
        level = round(float(value), 4)
        if not self.audio.set_volume(level):
            return MediaResult(False, "volume", STUCK, "audio")
        if s.muted and level > 0:
            self.audio.set_muted(False)
        return MediaResult(True, "volume", f"音量 {pct(level)}", "audio")

    def _speaker(self, value: float | None) -> MediaResult:
        op = "volume_mute"
        s = self.audio.read()
        if s.muted is None:
            if value is None:
                return self._key(op)  # 讀不到：靜音鍵自己會切換
            return MediaResult(False, op, self._reason(NO_OUTPUT), "audio", skipped=True)
        want = (not s.muted) if value is None else value >= 0.5
        if want != s.muted and not self.audio.set_muted(want):
            return MediaResult(False, op, STUCK, "audio")
        return MediaResult(True, op, "靜音" if want else f"取消靜音（音量 {pct(s.volume)}）", "audio")

    def _mic(self, value: float | None) -> MediaResult:
        op = "mic_mute"
        cur = self.audio.mic_muted()
        if cur is None:
            return MediaResult(False, op, self._reason(NO_MIC), "audio", skipped=True)
        want = (not cur) if value is None else value >= 0.5
        if want != cur and not self.audio.set_mic_muted(want):
            return MediaResult(False, op, STUCK, "audio")
        return MediaResult(True, op, "麥克風：靜音（每個程式都聽不到）" if want else "麥克風：打開", "audio")

    def close(self) -> None:
        try:
            self.audio.close()
        except Exception:  # noqa: BLE001
            log.exception("音訊控制關不掉")
