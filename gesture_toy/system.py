"""工作階段與系統：鎖定、睡眠、全螢幕遊戲、系統管理員的視窗、游標旁的光圈（**P3** 負責；P0 只放了契約）。

設計：docs/plans/v040-experience.md 4.10、3.3、第 10 節第 2、18 條。約定：docs/plans/v040-contract.md「P3」。

P0 放的：

- 平台層的方法（``platform/base.py``，dry-run 有假的實作）：``last_foreground()``、``elevated_at(x, y)``、
  ``fullscreen_state()``、``secure_desktop()``、``listen_session(callback)``、``show_without_focus(title)``、
  ``restore_foreground(fg)``、``desktop_count()``；光圈是 ``platform/overlay.py`` 的 ``for_platform(platform)``。
  Windows 的實作在 ``platform/win32.py``、``platform/overlay.py``（P3 的檔）。
- 事件 ``system``：``{"type": "system", "session": SESSION 之一, "fullscreen": FULLSCREEN 之一, "reason"}``。
- 不執行的原因（``SKIP_WHY`` 的 code）：``game``、``elevated``、``session``。
- :func:`make`：接進 runtime 的空殼。P3 在這裡實作 ``start``（``listen_session``：鎖定＝關鏡頭、停空中滑鼠、放開所有鍵；
  解鎖＝鏡頭回到鎖定前的樣子）、``on_ui``（叫出來之前記下 ``last_foreground``）、``skip_reason``、``before_action``、``public``。
"""

from __future__ import annotations

from typing import Any

from .hooks import Extension

SESSION = ("active", "locked", "asleep")                # 這個 Windows 工作階段現在
SESSION_EVENTS = ("lock", "unlock", "sleep", "resume")  # platform.listen_session 的 callback 收到的
FULLSCREEN = ("none", "video", "game")                  # platform.fullscreen_state()；不知道＝None


class SystemExt(Extension):
    """P0 的空殼：什麼都不擋。P3 換成真的。"""

    SKIP_WHY = {
        "game": "全螢幕遊戲中：手勢先暫停",
        "elevated": "最前面是系統管理員的視窗：Windows 不讓 GestureToy 送鍵給它",
        "session": "電腦鎖定中",
    }

    def public(self) -> dict[str, Any]:
        return {"session": "active", "fullscreen": "none"}


def make(rt: Any) -> Extension:
    return SystemExt(rt)
