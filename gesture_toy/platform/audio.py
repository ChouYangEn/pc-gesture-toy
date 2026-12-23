"""系統音量、喇叭靜音、麥克風靜音（P7）：「聲音」那一組（``kit.sound``、內建動作 ``sound.*``）與媒體卡片最下面那兩列。

設計：docs/plans/v040-experience.md 1.4（音量與聲音）；docs/media.md「聲音」。約定：docs/plans/v040-contract.md 4.2。
做不到（沒有實作、讀不到裝置、逾時）＝回 None／False，畫面上那一列不出現——**不拿各家會議軟體的快捷鍵來猜**。
這裡只有「讀、設」；動作怎麼退（讀不到音量就送鍵盤的音量鍵）、給人看的字在 ``media/sound.py``。

- Windows：:class:`WindowsAudio`，Core Audio 的 ``IAudioEndpointVolume``（預設的輸出裝置；預設的錄音裝置——「一般」與「通訊」
  兩個角色都算：會議軟體常用「通訊」那一個）。用 ``comtypes``（MIT，純 Python；「略過」的 UI Automation 已經在用）的核心：
  介面是手寫的（只宣告用到的方法，其他是佔位；順序照 Windows SDK 的 ``mmdeviceapi.h``／``endpointvolume.h``），
  **不用** ``comtypes.client.GetModule``（它把產生的程式碼寫到硬碟，exe 不准寫東西）。所有 COM 呼叫在自己的一條執行緒（MTA）上、
  每次最多等 ``timeout`` 秒，跟 ``platform/uia.py`` 同一套。
- 其他系統、測試、``--dry-run``：:class:`DryRunAudio` 假的狀態、記下每一次設定。
- macOS：:class:`MacAudio`（還沒做的 stub：讀不到、什麼都不設，說為什麼）。

這支在 Linux 上也要 import 得起來：``comtypes`` 只在 Windows 的那條執行緒裡 import。
"""

from __future__ import annotations

import concurrent.futures
import logging
import sys
import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Callable

log = logging.getLogger(__name__)

PACKAGE = "comtypes"
TIMEOUT = 1.0  # 一次讀／設最多等幾秒（Core Audio 平常幾毫秒；Windows 的音訊服務卡住時不能拖住畫面）

# mmdeviceapi.h／endpointvolume.h（Wine 的 include/mmdeviceapi.idl、endpointvolume.idl 一樣）
CLSID_MM_DEVICE_ENUMERATOR = "{BCDE0395-E52F-467C-8E3D-C4579291692E}"
IID_MM_DEVICE_ENUMERATOR = "{A95664D2-9614-4F35-A746-DE8DB63617E6}"
IID_MM_DEVICE = "{D666063F-1587-4E43-81F1-B948E807363F}"
IID_AUDIO_ENDPOINT_VOLUME = "{5CDF2C82-841E-4546-9722-0CF74078229A}"
E_RENDER, E_CAPTURE = 0, 1                              # EDataFlow
E_CONSOLE, E_MULTIMEDIA, E_COMMUNICATIONS = 0, 1, 2     # ERole
CLSCTX_ALL = 0x17                                       # INPROC_SERVER | INPROC_HANDLER | LOCAL_SERVER | REMOTE_SERVER
# 錄音：「預設的裝置」與「預設的通訊裝置」都算（兩個是同一支時設兩次也一樣）；輸出：工作列音量那一格控制的那一個
CAPTURE_ROLES = (E_CONSOLE, E_COMMUNICATIONS)

# vtable 的順序（IUnknown 的三個之後）：一定要跟 SDK 的標頭一樣，用到的方法照這裡的位置宣告（tests/test_media_sound.py 釘住）
ENUMERATOR_METHODS = ("EnumAudioEndpoints", "GetDefaultAudioEndpoint", "GetDevice",
                      "RegisterEndpointNotificationCallback", "UnregisterEndpointNotificationCallback")
DEVICE_METHODS = ("Activate", "OpenPropertyStore", "GetId", "GetState")
ENDPOINT_VOLUME_METHODS = (
    "RegisterControlChangeNotify", "UnregisterControlChangeNotify", "GetChannelCount",
    "SetMasterVolumeLevel", "SetMasterVolumeLevelScalar", "GetMasterVolumeLevel", "GetMasterVolumeLevelScalar",
    "SetChannelVolumeLevel", "SetChannelVolumeLevelScalar", "GetChannelVolumeLevel", "GetChannelVolumeLevelScalar",
    "SetMute", "GetMute", "GetVolumeStepInfo", "VolumeStepUp", "VolumeStepDown", "QueryHardwareSupport",
    "GetVolumeRange",
)
USED = frozenset({"GetDefaultAudioEndpoint", "Activate", "GetMasterVolumeLevelScalar", "SetMasterVolumeLevelScalar",
                  "GetMute", "SetMute"})


@dataclass(frozen=True)
class AudioState:
    """一次讀到的樣子：輸出音量 0～1、喇叭是不是靜音、麥克風是不是靜音；不知道的是 None。"""

    volume: float | None = None
    muted: bool | None = None
    mic_muted: bool | None = None


def clamp(level: float) -> float:
    return min(1.0, max(0.0, float(level)))


class Audio(ABC):
    name = "abstract"
    dry_run = False

    def available(self) -> tuple[bool, str]:
        """能不能用；不能用的話一句給人看的原因。便宜、不碰裝置。"""
        return True, ""

    @abstractmethod
    def volume(self) -> float | None:
        """系統的輸出音量 0～1；不知道回 None。"""

    @abstractmethod
    def set_volume(self, level: float) -> bool:
        """設成 ``level``（0～1，超出的夾回來）；做到了回 True。"""

    @abstractmethod
    def muted(self) -> bool | None:
        """預設的輸出裝置（喇叭、耳機）是不是靜音；不知道回 None。"""

    @abstractmethod
    def set_muted(self, muted: bool) -> bool: ...

    @abstractmethod
    def mic_muted(self) -> bool | None:
        """預設的錄音裝置是不是靜音（一般與通訊兩個角色都靜音才算）；不知道回 None。"""

    @abstractmethod
    def set_mic_muted(self, muted: bool) -> bool: ...

    def read(self) -> AudioState:
        """三個一起讀（卡片每次要的）。Windows 的版本一趟 COM 就讀完。"""
        return AudioState(self.volume(), self.muted(), self.mic_muted())

    def close(self) -> None:
        pass


class NullAudio(Audio):
    """還沒有實作的平台：什麼都做不到（畫面上那兩列不出現，動作說為什麼）。"""

    name = "none"

    def __init__(self, reason: str = "這個系統還沒有音量控制") -> None:
        self.reason = reason

    def available(self) -> tuple[bool, str]:
        return False, self.reason

    def volume(self) -> float | None:
        return None

    def set_volume(self, level: float) -> bool:
        return False

    def muted(self) -> bool | None:
        return None

    def set_muted(self, muted: bool) -> bool:
        return False

    def mic_muted(self) -> bool | None:
        return None

    def set_mic_muted(self, muted: bool) -> bool:
        return False


class MacAudio(NullAudio):
    """macOS：還沒做的 stub。TODO：CoreAudio 的 ``AudioObjectGetPropertyData``／``SetPropertyData``
    （``kAudioHardwarePropertyDefaultOutputDevice``、``kAudioDevicePropertyVolumeScalar``、``kAudioDevicePropertyMute``；
    錄音裝置用 ``…DefaultInputDevice``），一樣在自己的執行緒、有逾時。"""

    name = "macos"

    def __init__(self) -> None:
        super().__init__("macOS 的音量控制還沒做（鍵盤的音量鍵照樣能用）")


class DryRunAudio(Audio):
    """dry-run：假的音量、喇叭、麥克風，``calls`` 記下每一次設定（測試、示範用）。

    ``has_output``／``has_mic`` 設成 False＝假裝沒有那個裝置（讀到 None、設不了）。"""

    name = "dry-run"
    dry_run = True

    def __init__(self, level: float = 0.5) -> None:
        self.level = clamp(level)
        self.speaker_off = False
        self.mic = False
        self.has_output = True
        self.has_mic = True
        self.calls: list[tuple] = []

    def volume(self) -> float | None:
        return self.level if self.has_output else None

    def set_volume(self, level: float) -> bool:
        if not self.has_output:
            return False
        self.level = clamp(level)
        self.calls.append(("volume", round(self.level, 3)))
        return True

    def muted(self) -> bool | None:
        return self.speaker_off if self.has_output else None

    def set_muted(self, muted: bool) -> bool:
        if not self.has_output:
            return False
        self.speaker_off = bool(muted)
        self.calls.append(("muted", self.speaker_off))
        return True

    def mic_muted(self) -> bool | None:
        return self.mic if self.has_mic else None

    def set_mic_muted(self, muted: bool) -> bool:
        if not self.has_mic:
            return False
        self.mic = bool(muted)
        self.calls.append(("mic_muted", self.mic))
        return True


# ---------------------------------------------------------------- Windows：Core Audio（comtypes）

def interfaces():
    """手寫的 IMMDeviceEnumerator／IMMDevice／IAudioEndpointVolume：只宣告用到的方法，其他是佔位（不會呼叫）。
    回傳 ``(IMMDeviceEnumerator, IAudioEndpointVolume)``。只在 Windows 的 COM 執行緒上叫（要 comtypes）。"""
    from ctypes import POINTER, c_float, c_int, c_void_p
    from ctypes.wintypes import BOOL, DWORD

    from comtypes import COMMETHOD, GUID, HRESULT, IUnknown

    class IMMDevice(IUnknown):
        _iid_ = GUID(IID_MM_DEVICE)

    class IMMDeviceEnumerator(IUnknown):
        _iid_ = GUID(IID_MM_DEVICE_ENUMERATOR)

    class IAudioEndpointVolume(IUnknown):
        _iid_ = GUID(IID_AUDIO_ENDPOINT_VOLUME)

    real = {
        "GetDefaultAudioEndpoint": COMMETHOD([], HRESULT, "GetDefaultAudioEndpoint",
                                             (["in"], c_int, "dataFlow"), (["in"], c_int, "role"),
                                             (["out", "retval"], POINTER(POINTER(IMMDevice)), "endpoint")),
        "Activate": COMMETHOD([], HRESULT, "Activate", (["in"], POINTER(GUID), "iid"), (["in"], DWORD, "clsCtx"),
                              (["in"], c_void_p, "activationParams"),
                              (["out", "retval"], POINTER(POINTER(IUnknown)), "interface")),
        "SetMasterVolumeLevelScalar": COMMETHOD([], HRESULT, "SetMasterVolumeLevelScalar", (["in"], c_float, "level"),
                                                (["in"], POINTER(GUID), "eventContext")),
        "GetMasterVolumeLevelScalar": COMMETHOD([], HRESULT, "GetMasterVolumeLevelScalar",
                                                (["out", "retval"], POINTER(c_float), "level")),
        "SetMute": COMMETHOD([], HRESULT, "SetMute", (["in"], BOOL, "mute"), (["in"], POINTER(GUID), "eventContext")),
        "GetMute": COMMETHOD([], HRESULT, "GetMute", (["out", "retval"], POINTER(BOOL), "mute")),
    }

    def table(names: tuple[str, ...]) -> list:
        return [real[n] if n in real else COMMETHOD([], HRESULT, "_" + n) for n in names]

    IMMDevice._methods_ = table(DEVICE_METHODS)
    IMMDeviceEnumerator._methods_ = table(ENUMERATOR_METHODS)
    IAudioEndpointVolume._methods_ = table(ENDPOINT_VOLUME_METHODS)
    return IMMDeviceEnumerator, IAudioEndpointVolume


class ComTypes:
    """真的 COM（comtypes）：:class:`WindowsAudio` 只透過這三樣碰 COM，測試換成假的（``tests/test_media_sound.py``）。"""

    def available(self) -> tuple[bool, str]:
        import importlib.util

        if importlib.util.find_spec(PACKAGE) is None:
            return False, f"少了 {PACKAGE} 套件：重新跑 start.bat，或 pip install -r requirements.txt"
        return True, ""

    def init(self) -> None:
        from .uia import init_mta

        init_mta()

    def enumerator(self):
        """（在 COM 執行緒上）建 IMMDeviceEnumerator，回傳（列舉器, IAudioEndpointVolume 介面）。"""
        import comtypes

        enum_iface, volume_iface = interfaces()
        enumerator = comtypes.CoCreateInstance(comtypes.GUID(CLSID_MM_DEVICE_ENUMERATOR), interface=enum_iface,
                                               clsctx=comtypes.CLSCTX_INPROC_SERVER)
        return enumerator, volume_iface


class WindowsAudio(Audio):
    name = "windows"

    def __init__(self, timeout: float = TIMEOUT, *, com: Any = None) -> None:
        self.timeout = timeout
        self.com = com if com is not None else ComTypes()
        self._pool: concurrent.futures.ThreadPoolExecutor | None = None
        self._lock = threading.Lock()
        self._problem: str | None = None
        self._enum: Any = None    # 列舉器（只在 COM 執行緒上碰）
        self._iface: Any = None   # IAudioEndpointVolume 的介面類別
        self._stuck: concurrent.futures.Future | None = None  # 逾時的那一個還沒回來：之後的不排隊等，直接當成讀不到

    def available(self) -> tuple[bool, str]:
        if self._problem is None:
            ok, why = self.com.available()
            self._problem = "" if ok else why
        return (not self._problem, self._problem)

    def _call(self, fn: Callable, *args) -> Any:
        """在 COM 執行緒上跑 ``fn``；逾時、COM 錯誤（沒有那個裝置、服務沒回應）都當成「不知道」回 None。"""
        ok, _ = self.available()
        if not ok:
            return None
        with self._lock:
            if self._stuck is not None:
                if not self._stuck.done():
                    return None  # 只有一條 COM 執行緒：排在卡住的那一個後面只會每次都等滿逾時（卡片、狀態都跟著慢）
                self._stuck = None
            if self._pool is None:
                self._pool = concurrent.futures.ThreadPoolExecutor(1, "audio-com", initializer=self.com.init)
            pool = self._pool
        fut = pool.submit(fn, *args)
        try:
            return fut.result(self.timeout)
        except concurrent.futures.TimeoutError:
            log.warning("Windows 的音訊控制超過 %.1f 秒沒有回應", self.timeout)
            with self._lock:
                self._stuck = fut
            return None
        except Exception as exc:  # noqa: BLE001 — COMError（裝置被拔掉、服務出錯）：當成讀不到
            log.debug("音訊控制失敗：%r", exc)
            return None

    # ---- 以下都在 audio-com 執行緒上
    def _endpoint(self, flow: int, role: int):
        """預設的那一個裝置的 IAudioEndpointVolume；沒有（沒插喇叭、沒有麥克風）回 None。每次重新拿（插拔耳機會換）。"""
        if self._enum is None:
            self._enum, self._iface = self.com.enumerator()
        try:
            device = self._enum.GetDefaultAudioEndpoint(flow, role)
        except Exception:  # noqa: BLE001 — E_NOTFOUND：沒有這種裝置
            return None
        if not device:
            return None
        return device.Activate(self._iface._iid_, CLSCTX_ALL, None).QueryInterface(self._iface)

    def _mics(self) -> list:
        return [ep for ep in (self._endpoint(E_CAPTURE, r) for r in CAPTURE_ROLES) if ep is not None]

    def _read(self) -> AudioState:
        out = self._endpoint(E_RENDER, E_CONSOLE)
        mics = self._mics()
        return AudioState(
            volume=round(float(out.GetMasterVolumeLevelScalar()), 4) if out is not None else None,
            muted=bool(out.GetMute()) if out is not None else None,
            mic_muted=all(bool(m.GetMute()) for m in mics) if mics else None,
        )

    def _set_volume(self, level: float) -> bool:
        out = self._endpoint(E_RENDER, E_CONSOLE)
        if out is None:
            return False
        out.SetMasterVolumeLevelScalar(level, None)
        return True

    def _set_muted(self, muted: bool) -> bool:
        out = self._endpoint(E_RENDER, E_CONSOLE)
        if out is None:
            return False
        out.SetMute(muted, None)
        return True

    def _set_mic(self, muted: bool) -> bool:
        mics = self._mics()
        for m in mics:
            m.SetMute(muted, None)
        return bool(mics)

    # ---- 給別人叫的（任何執行緒）
    def read(self) -> AudioState:
        return self._call(self._read) or AudioState()

    def volume(self) -> float | None:
        return self.read().volume

    def muted(self) -> bool | None:
        return self.read().muted

    def mic_muted(self) -> bool | None:
        return self.read().mic_muted

    def set_volume(self, level: float) -> bool:
        return bool(self._call(self._set_volume, clamp(level)))

    def set_muted(self, muted: bool) -> bool:
        return bool(self._call(self._set_muted, bool(muted)))

    def set_mic_muted(self, muted: bool) -> bool:
        return bool(self._call(self._set_mic, bool(muted)))

    def close(self) -> None:
        with self._lock:
            pool, self._pool = self._pool, None
        if pool is not None:
            pool.submit(self._release)
            pool.shutdown(wait=False)

    def _release(self) -> None:
        self._enum = None
        self._iface = None


def for_platform(platform) -> Audio:
    """這個平台的音量：dry-run 是假的；Windows（不是 dry-run）＝Core Audio；macOS＝還沒做的 stub；其他做不到。"""
    if getattr(platform, "dry_run", True):
        return DryRunAudio()
    if getattr(platform, "name", "") == "windows":
        return WindowsAudio()
    if sys.platform == "darwin":
        return MacAudio()
    return NullAudio()
