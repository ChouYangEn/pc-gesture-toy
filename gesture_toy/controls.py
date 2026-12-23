"""操作與按鍵：一張表、``[hotkeys]``、「現在可以做什麼」（**P10** 負責；P0 只放了契約）。

設計：docs/plans/settings-redesign.md 第 2 節、12.2；docs/plans/v040-experience.md 5.3、6.3 E。
約定：docs/plans/v040-contract.md「P10」。

P0 放的：

- ``[hotkeys]`` 的設定 :class:`HotkeysConfig`：動作 id（或 :data:`HOTKEY_TARGETS`）→ 按鍵。config.py 的 ``_hotkeys``
  檢查形狀、按鍵名、id 存不存在。**還沒有作用**：全域快捷鍵照舊由 ``[app] summon_hotkey``、``[air_mouse] hotkey`` 註冊；
  舊的兩個鍵併進這張表（兩邊都寫而且不一樣＝報錯）、真的註冊（``start``／``on_config``）、衝突檢查是 P10 的。
- :func:`make`：接進 runtime 的空殼。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .hooks import Extension

HOTKEY_TARGETS = ("lab.air_mouse",)  # 不是動作、但可以有全域快捷鍵的（[air_mouse] hotkey 的那一格）


@dataclass(frozen=True)
class HotkeysConfig:
    """``[hotkeys]``：``"ui.toggle" = ["ctrl", "alt", "space"]``；空的 list＝這一格不設。"""

    keys: dict[str, tuple[str, ...]] = field(default_factory=dict)


class ControlsExt(Extension):
    """P0 的空殼：什麼都不做。"""


def make(rt: Any) -> Extension:
    return ControlsExt(rt)
