"""媒體控制（v0.4.0）：控制正在播的 YouTube（Chrome／Edge）、Spotify、媒體播放器、VLC……

- ``common.py``：設定（``[media]``）、一個播放器的樣子、後端的介面。
- ``apps.py``：認得的播放器（app id → 名字、視窗是哪個程式、它自己的快捷鍵）。
- ``controller.py``：控制哪一個、指令怎麼退（Windows 的媒體控制 → 快捷鍵 → 媒體鍵）、給網頁的狀態。
- ``runner.py``：WinRT 的非同步呼叫跑在自己的一條 asyncio loop 上，呼叫的人最多等幾秒。
- ``fake.py``：假的後端（測試、dry-run 畫面的示範）。

平台的部分在 ``platform/``：``media_smtc.py``（Windows 的 SMTC，PyWinRT）、``appwindows.py``（找視窗、切焦點、送鍵）。
**不做跳過或擋廣告**（docs/media.md）。
"""

from __future__ import annotations

import os
import sys

from .common import (AUTO, KEY_OPS, MEDIA_KEYS, OPS, VALUE_OPS, Caps, MediaBackend, MediaConfig, MediaError,
                     MediaTimeout, SessionInfo, UnavailableBackend)
from .controller import MediaController, MediaResult, indicator, media_orbs

__all__ = ["AUTO", "KEY_OPS", "MEDIA_KEYS", "OPS", "VALUE_OPS", "Caps", "MediaBackend", "MediaConfig", "MediaController",
           "MediaError", "MediaResult", "MediaTimeout", "SessionInfo", "UnavailableBackend", "backend_for",
           "indicator", "make", "media_orbs"]


def backend_for(platform) -> MediaBackend:
    """這個平台的媒體控制：Windows（不是 dry-run）＝WinRT；dry-run＝示範用的假播放器；其他＝用不了（說為什麼）。"""
    if getattr(platform, "dry_run", True):
        from .fake import FakeBackend

        return FakeBackend.demo_backend()
    if getattr(platform, "name", "") == "windows" and os.name == "nt":
        from ..platform.media_smtc import WinRTBackend

        return WinRTBackend()
    if sys.platform == "darwin":
        return UnavailableBackend("macOS 的媒體控制還沒做（媒體鍵照樣能用）")
    return UnavailableBackend("這個系統沒有媒體控制（媒體鍵照樣能用）")


def make(platform, config: MediaConfig, **kw) -> MediaController:
    """Runtime 用：這個平台的後端＋視窗工具，接成一個 controller。dry-run 的假視窗配合示範播放器。"""
    from ..platform import appwindows

    backend = backend_for(platform)
    windows = appwindows.for_platform(platform)
    if getattr(backend, "demo", False) and isinstance(windows, appwindows.DryRunAppWindows) and not windows.windows:
        windows.windows = [appwindows.AppWindow(101, "chrome.exe", "Lo-fi 讀書音樂（示範） - YouTube - Google Chrome"),
                           appwindows.AppWindow(102, "spotify.exe", "Spotify Free")]
        windows.fg = 1
    return MediaController(backend, windows, config, send_media_key=getattr(platform, "send_hotkey", None), **kw)
