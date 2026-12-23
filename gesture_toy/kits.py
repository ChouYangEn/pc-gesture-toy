"""內建工具組（kit）與「執行之後」（**P5** 負責；P0 只放了契約）。

設計：docs/plans/v040-experience.md 1.2（內建的與自己的怎麼並存）、3.2（after_run）、1.9（有後果的項目）。
約定：docs/plans/v040-contract.md「P5」——**工具組建在擴充組（packs.py）上**：同一種檔案格式、同一個讀法與驗證器；
擴充組是「加入＝複製進你的設定」，工具組是「開著＝每次啟動從出貨的檔讀、你的設定只記開了哪幾組與改了什麼」。

P0 放的（改名字、改預設＝改契約）：

- ``[kits]`` 的設定 :class:`KitsConfig`（config.py 的 ``_kits`` 讀它、檢查形狀；工具組存不存在、合併、升級是 P5 的）。
- 內建工具組的 id 規則：球＝``kit.<組>``、項目＝``kit.<組>.<項>``（``kit.`` 是保留的前綴，config.RESERVED_PREFIXES）。
  例外：已經是內建動作的直接收（``media.*``、之後的 ``sound.*``、``mouse.*``）——同一件事只有一個 id。
- 動作的 ``after_run``（:data:`AFTER_RUN`）與 ``[launcher] after_run``：config.py 已經讀進來，**還沒有作用**，由 P5 在 actions.py 接上。
- :func:`make`：接進 runtime 的空殼（P5 用 ``before_action`` 做「最前面不是瀏覽器＝沒送出」、``after_action`` 做收起）。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .hooks import Extension

AFTER_RUN = ("auto", "collapse", "stay", "hide")   # 執行之後啟動器做什麼（3.2）；auto＝照類型
KIT_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")  # [kits] enabled 裡的組名（＝config/kits/<組>.toml 的檔名）
KIT_PREFIX = "kit."
KIT_FIELDS = ("hide", "extra", "order")             # [kits.<組>] 每一組都有的（1.2 的四顆鍵）
# [kits.<組>] 各組自己的選項（名字 → 型別）。P5／P6／P7 加自己那一組的，跟著改契約
KIT_OPTIONS: dict[str, dict[str, type]] = {
    "browser": {"any_app": bool},     # 1.5：不檢查最前面是不是瀏覽器
    "media": {"thumbnail": bool},     # 1.3：「現在在播」的縮圖
}
ITEM_FIELDS = ("label", "icon", "color", "hint", "after_run", "confirm")  # [kits.item."<id>"] 只能改這幾個（不能改送什麼）


@dataclass(frozen=True)
class KitSettings:
    """``[kits.<組>]``：這一組我收起了哪幾項、接了哪些自己的、排過的順序、這一組自己的選項。"""

    hide: tuple[str, ...] = ()
    extra: tuple[str, ...] = ()
    order: tuple[str, ...] = ()
    options: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class KitsConfig:
    """``[kits]``：沒有這一節＝沒開任何內建組（0.3.0 的設定檔行為不變，A12）。"""

    enabled: tuple[str, ...] = ()
    kits: dict[str, KitSettings] = field(default_factory=dict)       # [kits.<組>]
    items: dict[str, dict[str, Any]] = field(default_factory=dict)   # [kits.item."<id>"]：只有 ITEM_FIELDS


class KitsExt(Extension):
    """P0 的空殼：什麼都不做。"""


def make(rt: Any) -> Extension:
    return KitsExt(rt)
