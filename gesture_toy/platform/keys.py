"""按鍵名稱 → Windows 虛擬鍵碼（VK）的對照表。

這一份是純資料、不碰 Win32，所以 Linux 上也能 import、也能拿來驗證設定檔。
設定檔裡寫的是小寫的名字（例如 ``["ctrl", "win", "right"]``），這裡負責把它變成 VK 碼。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Key:
    name: str
    vk: int
    extended: bool = False  # 要不要帶 KEYEVENTF_EXTENDEDKEY（方向鍵、Win 鍵、媒體鍵…）


def _build() -> dict[str, Key]:
    table: dict[str, Key] = {}

    def add(vk: int, *names: str, extended: bool = False) -> None:
        for n in names:
            table[n] = Key(names[0], vk, extended)

    # 修飾鍵
    add(0x11, "ctrl", "control")
    add(0x10, "shift")
    add(0x12, "alt")
    add(0x5B, "win", "windows", "super", "meta", extended=True)

    # 方向與編輯
    add(0x25, "left", "arrowleft", extended=True)
    add(0x26, "up", "arrowup", extended=True)
    add(0x27, "right", "arrowright", extended=True)
    add(0x28, "down", "arrowdown", extended=True)
    add(0x2D, "insert", "ins", extended=True)
    add(0x2E, "delete", "del", extended=True)
    add(0x24, "home", extended=True)
    add(0x23, "end", extended=True)
    add(0x21, "pageup", "pgup", extended=True)
    add(0x22, "pagedown", "pgdn", extended=True)
    add(0x08, "backspace")
    add(0x09, "tab")
    add(0x0D, "enter", "return")
    add(0x1B, "esc", "escape")
    add(0x20, "space")
    add(0x14, "capslock")
    add(0x2C, "printscreen", "prtsc", extended=True)
    add(0x13, "pause")
    add(0x5D, "apps", "menu", extended=True)

    # 字母、數字、F 鍵
    for c in "abcdefghijklmnopqrstuvwxyz":
        add(ord(c.upper()), c)
    for d in "0123456789":
        add(ord(d), d)
    for i in range(1, 25):
        add(0x70 + i - 1, f"f{i}")

    # 標點（美式配列的位置）
    add(0xBA, "semicolon")
    add(0xBB, "equal", "plus")
    add(0xBC, "comma")
    add(0xBD, "minus")
    add(0xBE, "period")
    add(0xBF, "slash")
    add(0xC0, "backtick", "grave")
    add(0xDB, "lbracket")
    add(0xDC, "backslash")
    add(0xDD, "rbracket")
    add(0xDE, "quote")

    # 媒體與音量
    add(0xAD, "mute", "volumemute", extended=True)
    add(0xAE, "volumedown", "voldown", extended=True)
    add(0xAF, "volumeup", "volup", extended=True)
    add(0xB0, "nexttrack", "medianext", extended=True)
    add(0xB1, "prevtrack", "mediaprev", extended=True)
    add(0xB2, "mediastop", extended=True)
    add(0xB3, "playpause", "mediaplaypause", extended=True)
    return table


KEYS: dict[str, Key] = _build()

MODIFIERS = frozenset({"ctrl", "shift", "alt", "win"})

# 給人看的字（UI 的鍵帽）
_DISPLAY = {
    "ctrl": "Ctrl", "shift": "Shift", "alt": "Alt", "win": "Win",
    "left": "←", "right": "→", "up": "↑", "down": "↓",
    "enter": "Enter", "esc": "Esc", "space": "Space", "tab": "Tab",
    "backspace": "Backspace", "delete": "Del", "playpause": "Play/Pause", "nexttrack": "Next",
    "prevtrack": "Prev", "mediastop": "Stop", "mute": "Mute", "volumeup": "Vol +",
    "volumedown": "Vol −", "printscreen": "PrtSc", "pageup": "PgUp", "pagedown": "PgDn",
    "equal": "=", "minus": "-",  # 瀏覽器的放大／縮小（P6）：鍵帽寫符號，不寫 Equal、Minus
}


def lookup(name: str) -> Key | None:
    """名字（大小寫不拘）→ Key；不認得回 None。"""
    return KEYS.get(name.strip().lower())


def canonical(name: str) -> str:
    key = lookup(name)
    if key is None:
        raise KeyError(name)
    return key.name


def display(name: str) -> str:
    key = lookup(name)
    if key is None:
        return name
    return _DISPLAY.get(key.name, key.name.upper() if len(key.name) == 1 else key.name.capitalize())
