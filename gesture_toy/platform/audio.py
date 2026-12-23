"""系統音量、麥克風靜音（**P7** 負責 Windows 的實作：Core Audio；P0 只放了介面）。

設計：docs/plans/v040-experience.md 1.4（音量與聲音）。約定：docs/plans/v040-contract.md「P7」。
做不到（沒有實作、讀不到裝置）＝回 None／False，畫面上那一列不出現——**不拿各家會議軟體的快捷鍵來猜**。
大聲、小聲、靜音照舊是媒體鍵（``send_hotkey``），不在這裡。

- Windows：P7 在這支加 Core Audio（``IAudioEndpointVolume``；COM 呼叫在自己的執行緒、有逾時，跟 ``platform/uia.py`` 一樣的做法）。
- 其他系統、測試、``--dry-run``：:class:`DryRunAudio` 假的狀態、記下每一次設定。
"""

from __future__ import annotations

from abc import ABC, abstractmethod


class Audio(ABC):
    name = "abstract"

    @abstractmethod
    def volume(self) -> float | None:
        """系統的輸出音量 0～1；不知道回 None。"""

    @abstractmethod
    def set_volume(self, level: float) -> bool:
        """設成 ``level``（0～1，超出的夾回來）；做到了回 True。"""

    @abstractmethod
    def mic_muted(self) -> bool | None:
        """預設的錄音裝置是不是靜音；不知道回 None。"""

    @abstractmethod
    def set_mic_muted(self, muted: bool) -> bool: ...


class NullAudio(Audio):
    """還沒有實作的平台：什麼都做不到（畫面上那兩列不出現）。"""

    name = "none"

    def volume(self) -> float | None:
        return None

    def set_volume(self, level: float) -> bool:
        return False

    def mic_muted(self) -> bool | None:
        return None

    def set_mic_muted(self, muted: bool) -> bool:
        return False


class DryRunAudio(Audio):
    """dry-run：假的音量與麥克風，``calls`` 記下每一次設定（測試、示範用）。"""

    name = "dry-run"

    def __init__(self) -> None:
        self.level = 0.5
        self.mic = False
        self.calls: list[tuple] = []

    def volume(self) -> float | None:
        return self.level

    def set_volume(self, level: float) -> bool:
        self.level = min(1.0, max(0.0, float(level)))
        self.calls.append(("volume", round(self.level, 3)))
        return True

    def mic_muted(self) -> bool | None:
        return self.mic

    def set_mic_muted(self, muted: bool) -> bool:
        self.mic = bool(muted)
        self.calls.append(("mic_muted", self.mic))
        return True


def for_platform(platform) -> Audio:
    """這個平台的音量：dry-run 是假的；其他（含 Windows，直到 P7 做好）做不到。"""
    if getattr(platform, "dry_run", True):
        return DryRunAudio()
    return NullAudio()
