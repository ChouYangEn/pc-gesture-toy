"""Windows 層裡能在 Linux 上驗的部分：結構大小、按鍵序列、快捷鍵解析。真的 SendInput 只能在 Windows 上試。"""

from __future__ import annotations

import ctypes
import os

import pytest

from gesture_toy.platform import keys as keymod
from gesture_toy.platform import win32
from gesture_toy.platform.base import PlatformError


def test_input_struct_matches_windows_layout():
    # 64 位元 Windows：sizeof(INPUT) == 40；32 位元：28。SendInput 的 cbSize 錯了會整批不送
    expected = 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28
    assert ctypes.sizeof(win32.INPUT) == expected
    assert ctypes.sizeof(win32.KEYBDINPUT) == (24 if expected == 40 else 16)


def test_key_events_press_in_order_release_in_reverse():
    ev = win32.key_events(["ctrl", "win", "right"])
    E, U = win32.KEYEVENTF_EXTENDEDKEY, win32.KEYEVENTF_KEYUP
    assert ev == [
        (0x11, 0), (0x5B, E), (0x27, E),
        (0x27, E | U), (0x5B, E | U), (0x11, U),
    ]


def test_media_keys_are_extended():
    (vk, flags), _ = win32.key_events(["playpause"])
    assert vk == 0xB3 and flags & win32.KEYEVENTF_EXTENDEDKEY


def test_make_inputs_fills_keyboard_inputs():
    arr = win32.make_inputs(win32.key_events(["alt", "tab"]), scan=lambda vk: vk + 1)
    assert len(arr) == 4
    assert all(i.type == win32.INPUT_KEYBOARD for i in arr)
    assert arr[0].ki.wVk == 0x12 and arr[0].ki.wScan == 0x13
    assert arr[3].ki.dwFlags & win32.KEYEVENTF_KEYUP


def test_unknown_or_empty_keys_raise():
    with pytest.raises(PlatformError):
        win32.key_events(["ctrl", "nope"])
    with pytest.raises(PlatformError):
        win32.key_events([])


def test_hotkey_modifiers():
    mods, vk = win32.hotkey_modifiers(["ctrl", "alt", "space"])
    assert mods == win32.MOD_CONTROL | win32.MOD_ALT and vk == 0x20
    with pytest.raises(PlatformError):
        win32.hotkey_modifiers(["ctrl", "alt"])
    with pytest.raises(PlatformError):
        win32.hotkey_modifiers(["ctrl", "a", "b"])


def test_key_table_aliases():
    assert keymod.lookup("Control").vk == keymod.lookup("ctrl").vk
    assert keymod.canonical("Windows") == "win"
    assert keymod.display("right") == "→"
    assert keymod.lookup("f12").vk == 0x7B


def test_default_browser_choice_means_no_app_window():
    assert win32.find_browser("default") is None


@pytest.mark.skipif(os.name == "nt", reason="在 Windows 上會真的建出來")
def test_windows_platform_refuses_to_start_elsewhere():
    with pytest.raises(PlatformError):
        win32.WindowsPlatform()
