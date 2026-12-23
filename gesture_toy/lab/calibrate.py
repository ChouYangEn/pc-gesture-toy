"""校正與空中滑鼠的教學（**P12** 負責；P0 只放了契約）。

設計：docs/plans/v040-experience.md 9.8（十步教學）、第 10 節第 17 條（校正）、4.1、4.4（臉的區域、鍵盤帶）。
約定：docs/plans/v040-contract.md「P12」。

校正的結果寫進設定檔（``[presence] face_zone``、``keyboard_line``、``main_hand``；``[air_mouse]`` 的鍵），走設定畫面同一條路
（settings 的 ops、同一個驗證器）。教學只在 GestureToy 自己的視窗上真的點。

P0 放的：路由前綴 ``/api/calibrate/``、:func:`make`（接進 runtime 的空殼）。
"""

from __future__ import annotations

from typing import Any

from ..hooks import Extension


class CalibrateExt(Extension):
    """P0 的空殼：什麼都不做。"""


def make(rt: Any) -> Extension:
    return CalibrateExt(rt)
