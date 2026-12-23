"""媒體控制的共用型別：設定（``[media]``）、一個播放器的樣子（:class:`SessionInfo`）、後端的介面。

這裡只有資料與介面，不碰任何平台：Windows 的實作在 ``platform/media_smtc.py``（WinRT 的
``GlobalSystemMediaTransportControlsSessionManager``），測試與 dry-run 用 ``media/fake.py``。
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from typing import Any, Callable

# 一個「媒體動作」做的事（內建動作 media.<op>、POST /api/media/command 的 op 都從這裡來）
OPS = ("play_pause", "next", "prev", "seek_back", "seek_forward", "faster", "slower", "speed_reset")
# 可以退回「切到那個程式、按它自己的快捷鍵」的（[media] fallback_keys 的名字）
KEY_OPS = OPS
# 聲音（「聲音」那一組 kit.sound；media/sound.py ＋ platform/audio.py）：不是播放器的指令，是系統的音量。
# 內建動作 sound.<op> 用它們（音量大一點、小一點；喇叭靜音、麥克風靜音是「切換」）
SOUND_OPS = ("volume_up", "volume_down", "volume_mute", "mic_mute")
# 卡片上「設成某個值」：音量 0～1；喇叭、麥克風 1＝靜音、0＝打開（設成那個樣子，不是切換：連點兩下也不會弄反）
SOUND_VALUE_OPS = {"volume": (0.0, 1.0), "volume_mute": (0.0, 1.0), "mic_mute": (0.0, 1.0)}
# POST /api/media/command 另外收的「設成某個數字」：跳到第幾秒、播放速度、上面的聲音
VALUE_OPS = {"seek_to": (0.0, 86400.0), "rate": (0.25, 4.0), **SOUND_VALUE_OPS}
# 按 YouTube 自己的「略過」（media/skip.py）：不是 OPS（沒有快捷鍵、沒有媒體鍵可以退）
SKIP_OP = "press_skip"
# 系統的媒體鍵（任何播放器都認、但只會送到 Windows 認為「現在的」那一個）：萬一什麼都不行時的最後一招
MEDIA_KEYS = {"play_pause": "playpause", "next": "nexttrack", "prev": "prevtrack"}

STATUSES = ("closed", "opened", "changing", "stopped", "playing", "paused", "unknown")
AUTO = "auto"
# [media] target：auto、播放器的 app id（SourceAppUserModelId，例如 "Spotify.exe"、"Chrome"）或 apps.py 的名字（vlc）。
# 只拿來比對、從來不執行；不准控制字元
TARGET_RE = re.compile(r"^[^\x00-\x1f\x7f]{1,256}$")

SEEK_LIMITS = (1.0, 300.0)   # 倒退／快轉一次幾秒
SPEED_LIMITS = (0.05, 1.0)   # 加速／減速一次多少
RATE_LIMITS = VALUE_OPS["rate"]
MAX_THUMBNAIL = 2 * 1024 * 1024  # 專輯圖／影片縮圖最大 2 MB（只在記憶體裡）


class MediaError(RuntimeError):
    """給人看的錯誤（找不到播放器、Windows 沒回應…）。"""


class MediaTimeout(MediaError):
    pass


@dataclass(frozen=True)
class MediaConfig:
    """``[media]``：控制哪一個播放器、倒退／快轉幾秒、加速一次多少、哪些動作可以退回快捷鍵、
    YouTube 出現「略過」時要不要自動按、「略過」按鈕叫什麼名字。"""

    target: str = AUTO
    seek_seconds: float = 10.0
    speed_step: float = 0.25
    fallback_keys: tuple[str, ...] = ()  # 設定檔寫 true＝全部、false＝都不要、或列出動作名稱
    auto_press_skip: bool = False        # YouTube 自己出現「略過」時自動按（預設關：可能不符合 YouTube 的條款）
    skip_names: tuple[str, ...] = ()     # 「略過」按鈕的名字；空的＝內建的那一組（media/skip.py 的 SKIP_NAMES）

    def public(self) -> dict[str, Any]:
        return {"target": self.target, "seek_seconds": self.seek_seconds, "speed_step": self.speed_step,
                "fallback_keys": list(self.fallback_keys), "auto_press_skip": self.auto_press_skip,
                "skip_names": list(self.skip_names)}


@dataclass(frozen=True)
class Caps:
    """這個播放器說它能做什麼（WinRT 的 ``PlaybackControls``）。"""

    play: bool = False
    pause: bool = False
    toggle: bool = False
    next: bool = False
    prev: bool = False
    seek: bool = False   # IsPlaybackPositionEnabled：可以跳到某個位置
    rate: bool = False   # IsPlaybackRateEnabled：可以改速度
    stop: bool = False


@dataclass(frozen=True)
class SessionInfo:
    """一個正在（或剛剛）播放的程式。時間一律是秒；不知道就是 None。"""

    app_id: str
    status: str = "unknown"
    title: str = ""
    artist: str = ""
    album: str = ""
    position: float | None = None   # 從頭算起，已經補上「上次更新到現在」播過的時間
    duration: float | None = None
    rate: float | None = None
    caps: Caps = field(default_factory=Caps)
    current: bool = False           # Windows 認為「現在的」那一個（媒體鍵會送給它）
    has_thumbnail: bool = False
    source: str = "smtc"            # smtc＝Windows 的媒體控制；window＝沒有註冊、只找得到視窗（例如 VLC 3）

    def public(self) -> dict[str, Any]:
        d = asdict(self)
        d["caps"] = asdict(self.caps)
        return d


class MediaBackend(ABC):
    """一種「找播放器、下指令」的方法。所有方法都可能被不同的執行緒呼叫；不准卡住超過 ``timeout``。"""

    name = "abstract"
    demo = False  # 示範資料（dry-run）：畫面要寫清楚不是真的

    @abstractmethod
    def available(self) -> tuple[bool, str]:
        """能不能用；不能用的話一句給人看的原因。不准連到系統服務（便宜、不會卡）。"""

    @abstractmethod
    def sessions(self) -> list[SessionInfo]:
        """現在有哪些播放器（每個 app id 一個）。做不到丟 :class:`MediaError`。"""

    @abstractmethod
    def command(self, app_id: str, op: str, value: float | None = None) -> bool:
        """對一個播放器下指令。``op``：toggle｜play｜pause｜next｜prev｜seek_to（秒）｜rate（倍數）。

        回傳播放器有沒有接受（WinRT 的 ``Try…Async`` 的結果）。找不到那個播放器丟 :class:`MediaError`。"""

    def thumbnail(self, app_id: str) -> tuple[bytes, str] | None:
        """那個播放器現在的縮圖：（內容、content type）。只在記憶體裡，不寫檔。"""
        return None

    def set_listener(self, fn: Callable[[], None] | None) -> None:
        """有東西變了（換歌、暫停、出現新的播放器…）就呼叫 ``fn``（可能在任何執行緒；要很快回來）。"""

    def close(self) -> None:
        pass


class UnavailableBackend(MediaBackend):
    """用不了（沒裝套件、不是 Windows、macOS 還沒做）：每個動作都說為什麼，媒體鍵照樣是最後一招。"""

    name = "none"

    def __init__(self, reason: str) -> None:
        self.reason = reason

    def available(self) -> tuple[bool, str]:
        return False, self.reason

    def sessions(self) -> list[SessionInfo]:
        return []

    def command(self, app_id: str, op: str, value: float | None = None) -> bool:
        raise MediaError(self.reason)
