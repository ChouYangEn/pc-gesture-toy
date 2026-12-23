"""紀錄與隱私、首次導覽、密碼鎖的位置（**P11** 負責；P0 只放了契約）。

設計：docs/plans/v040-experience.md 第 8 節（紀錄、隱私、鎖）、5.1（導覽）、5.4（說明）。
約定：docs/plans/v040-contract.md「P11」。

P0 放的：

- ``[privacy]`` :class:`PrivacyConfig`、``[lock]`` :class:`LockConfig`（0.4.0 讀得進來但**沒有作用**，設定畫面寫「之後的版本」）、
  動作的 ``no_history``、``locked``（config.Action）。檔案的位置：``paths.history_file()``、``paths.usage_file()``、
  ``paths.onboarding_file()``（安裝程式的刪除清單已經有）。
- 事件 ``history``：``{"type": "history", "op": "add"|"remove"|"clear", "entry"?: {...}, "id"?: str}``。
- :func:`make`：接進 runtime 的空殼（P11 用 ``after_action`` 記一筆、``routes`` 給清單、單筆刪、全部清掉）。

log 永遠不寫名字、網址、路徑、指令的參數、媒體的標題、視窗標題（8.1）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .hooks import Extension

HISTORY_MODES = ("session", "keep", "off")   # 只在這次開著時｜一直記著（history.jsonl）｜不要記
HISTORY_SIZES = (50, 200, 1000)
LOCK_SCOPES = ("settings", "items", "launcher")


@dataclass(frozen=True)
class PrivacyConfig:
    """``[privacy]``（8.1）。"""

    history: str = "session"
    history_size: int = 200
    show_recent: bool = True     # 首頁的「最近」（分享螢幕時關掉）
    log_actions: bool = True     # log 寫不寫做了什麼（只寫 id；False＝連 id 都不寫，只留錯誤）
    usage: bool = True           # 使用次數（「常用」要它；只有 id 與次數）


@dataclass(frozen=True)
class LockConfig:
    """``[lock]``（8.2）：**0.4.0 只留位置**，讀得進來、沒有作用。"""

    auto_lock: float = 10.0                 # 閒置幾分鐘自動鎖上（0～240）
    scope: tuple[str, ...] = ("settings",)  # 鎖什麼：settings｜items｜launcher


class HistoryExt(Extension):
    """P0 的空殼：什麼都不記。"""


def make(rt: Any) -> Extension:
    return HistoryExt(rt)
