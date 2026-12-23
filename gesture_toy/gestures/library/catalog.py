"""手勢目錄：每一個手勢的 id、中文名稱、怎麼做、分類、要幾隻手、預設門檻、要不要先武裝、誤觸風險。

**單一真理**：設定畫面的綁定選單、練習模式的說明、引擎的預設參數都讀這裡。
:func:`catalog` 回 JSON 可以直接序列化的 list[dict]。

參數的單位：時間是秒、距離是「手掌大小」的倍數（``min_distance`` 例外：畫面高度的倍數）、角度是度。
使用者可以用 ``EngineConfig.overrides = {"pose.fist": {"hold": 1.0}}`` 覆寫；
:func:`validate_overrides` 把打錯的 id、參數名稱、超出範圍的值一次列完（給 ``config.py`` 用）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

from ..detector import DetectorConfig
from . import finger_swipes

CATEGORIES = {"static": "靜態手勢", "motion": "動態手勢", "fingers": "手指組合", "two": "雙手", "custom": "自訂"}
RISKS = {"low": "低", "medium": "中", "high": "高"}

_DET = DetectorConfig()


@dataclass(frozen=True)
class GestureSpec:
    id: str
    name: str
    how: str
    category: str               # static | motion | fingers | two | custom
    hands: int = 1
    params: dict = field(default_factory=dict)
    clutch: bool = False        # 要先「張開手掌停住」武裝
    gate: str = ""              # 先決姿勢（例如畫圈要先比食指）
    risk: str = "low"
    risk_note: str = ""
    uses: str = ""
    continuous: bool = False    # 會持續送 hold 事件（data 裡有連續值）
    fires: bool = True          # 會不會有 fire（純連續的 two.zoom、motion.pinch_drag 沒有）

    def to_dict(self) -> dict:
        return {
            "id": self.id, "name": self.name, "how": self.how,
            "category": self.category, "category_label": CATEGORIES[self.category],
            "hands": self.hands, "params": dict(self.params), "clutch": self.clutch, "gate": self.gate,
            "risk": self.risk, "risk_label": RISKS[self.risk], "risk_note": self.risk_note,
            "uses": self.uses, "continuous": self.continuous, "fires": self.fires,
            "phases": ["start", "hold", "end", "fire"] if self.fires else ["start", "hold", "end"],
        }


def _pose(gid, name, how, hold=0.6, risk="low", note="", uses="", cooldown=1.0) -> GestureSpec:
    return GestureSpec(f"pose.{gid}", name, how, "static", params={"hold": hold, "cooldown": cooldown},
                       risk=risk, risk_note=note, uses=uses)


def _swipe(direction: str) -> dict:
    """滑動的門檻跟偵測器（gestures/detector.py）一致：直接讀它的預設值（往上的距離打 up_scale 折）。"""
    sp = _DET.swipe_params(direction)
    return {"distance": sp.distance, "min_distance": sp.min_distance, "time": sp.time, "axis_ratio": sp.axis_ratio,
            "blur_ratio": sp.blur_ratio, "stroke_distance": sp.stroke_distance, "stroke_time": sp.stroke_time,
            "stroke_speed": sp.stroke_speed, "exit_ratio": sp.exit_ratio, "cooldown": _DET.cooldown}


_SWIPE = _swipe("right")  # 舊名字：不分方向的滑動參數（左右；往上的另外打 up_scale 折，用 _swipe("up")）

_ARM = "先張開手掌停住 0.5 秒（武裝），"

CORE_SPECS: tuple[GestureSpec, ...] = (
    # ------------------------------------------------------------ 靜態手勢
    _pose("open_palm", "張開手掌", "五指張開、掌心朝鏡頭，停住", hold=1.5, risk="medium",
          note="跟武裝（離合器）是同一個手勢：停 0.5 秒先武裝（之後幾秒內可以滑動、推、拉），停滿 1.5 秒才算這個",
          uses="叫出／收起啟動器"),
    _pose("fist", "握拳", "四指握起、大拇指收在外側，停住", hold=0.8, risk="medium",
          note="拿東西、托腮時手常常是握著的；停住時間別設太短", uses="暫停、確認"),
    _pose("point", "食指", "只伸出食指，其他手指與大拇指收起", risk="medium",
          note="指東西時很自然；也是畫圈的起手式", uses="選取、下一個"),
    _pose("v_sign", "比 V", "伸出食指與中指，其他收起", uses="截圖、切換模式"),
    _pose("three", "三", "伸出食指、中指、無名指，大拇指壓住小指", risk="medium",
          note="無名指很難單獨伸直，人做起來不穩", uses="第三個常用功能"),
    _pose("four", "四", "四指伸直、大拇指收進掌心", risk="medium",
          note="大拇指是最不準的一根：跟「張開手掌」最常互相誤認", uses="第四個常用功能"),
    _pose("thumbs_up", "讚", "握拳、大拇指朝上（手側一點對鏡頭）", uses="確認、喜歡、音量加"),
    _pose("thumbs_down", "倒讚", "握拳、大拇指朝下", uses="取消、音量減"),
    _pose("ok", "OK", "大拇指與食指圈成圈，其他三指伸直", note="圈圈正對鏡頭最準；側面時容易變成「捏」",
          uses="確認、播放"),
    _pose("pinch", "捏", "大拇指與食指指尖碰在一起，其他手指輕輕收起", risk="medium",
          note="拿筆、拿小東西的手指也是捏著的", uses="點一下、抓取"),
    _pose("rock", "搖滾", "伸出食指與小指（大拇指隨意）", uses="播放音樂、派對模式"),
    _pose("call_me", "打電話", "伸出大拇指與小指，其他收起", uses="開通訊軟體、打電話"),
    _pose("l_shape", "L 形", "伸出食指與大拇指成直角，其他收起", uses="開瀏覽器、上一頁"),

    # ------------------------------------------------------------ 動態手勢（武裝後的滑動，跟舊偵測器一樣）
    GestureSpec("motion.swipe_up", "向上滑", _ARM + "往上滑（滑出畫面上緣也算）", "motion", params=_swipe("up"),
                clutch=True, uses="叫出啟動器、上一個"),
    GestureSpec("motion.swipe_down", "向下滑", _ARM + "往下滑", "motion", params=_swipe("down"),
                clutch=True, risk="medium", risk_note="放下手的動作很像下滑；預設不建議綁重要的動作",
                uses="收起、下一個"),
    GestureSpec("motion.swipe_left", "向左滑", _ARM + "往左滑（畫面上的左）", "motion",
                params=_swipe("left"), clutch=True, uses="切到左邊的虛擬桌面、上一首"),
    GestureSpec("motion.swipe_right", "向右滑", _ARM + "往右滑（畫面上的右）", "motion",
                params=_swipe("right"), clutch=True, uses="切到右邊的虛擬桌面、下一首"),
    GestureSpec("motion.push", "往前推", _ARM + "手掌朝鏡頭推近", "motion",
                params={"ratio": 1.3, "time": 0.6, "max_shift": 0.8, "cooldown": 0.8}, clutch=True,
                risk="medium", risk_note="前後只能從手變大變小看出來；手往前傾也會變大",
                uses="開啟、播放／暫停"),
    GestureSpec("motion.pull", "往回拉", _ARM + "手掌往後拉遠", "motion",
                params={"ratio": 1.3, "time": 0.6, "max_shift": 0.8, "cooldown": 0.8}, clutch=True,
                risk="medium", risk_note="手放下或往後靠也會變小", uses="關閉、返回"),
    GestureSpec("motion.circle_cw", "順時針畫圈", "伸出食指，在空中畫一整圈（畫面上看是順時針）", "motion",
                params={"min_turn": 300.0, "min_radius": 0.5, "roundness": 0.4, "min_time": 0.35,
                        "max_time": 2.0, "cooldown": 1.0},
                gate="pose.point", uses="音量加、重新整理"),
    GestureSpec("motion.circle_ccw", "逆時針畫圈", "伸出食指，在空中畫一整圈（畫面上看是逆時針）", "motion",
                params={"min_turn": 300.0, "min_radius": 0.5, "roundness": 0.4, "min_time": 0.35,
                        "max_time": 2.0, "cooldown": 1.0},
                gate="pose.point", uses="音量減、復原"),
    GestureSpec("motion.wave", "揮手", "張開手掌左右揮動兩下以上", "motion",
                params={"amplitude": 0.6, "reversals": 3, "window": 1.6, "cooldown": 1.5},
                risk="high", risk_note="視訊時跟人打招呼就會觸發；只綁無害的動作",
                uses="打招呼、喚醒、全部關閉"),
    GestureSpec("motion.v_swipe_left", "V 手勢左滑", "比 V 停一下（0.2 秒），快速往左滑", "motion",
                params={"hold": 0.2, "distance": 1.3, "min_distance": 0.1, "time": 0.45, "axis_ratio": 1.6,
                        "blur_ratio": 0.6, "cooldown": 0.8},
                gate="pose.v_sign", uses="上一首、上一頁（不必先武裝）"),
    GestureSpec("motion.v_swipe_right", "V 手勢右滑", "比 V 停一下（0.2 秒），快速往右滑", "motion",
                params={"hold": 0.2, "distance": 1.3, "min_distance": 0.1, "time": 0.45, "axis_ratio": 1.6,
                        "blur_ratio": 0.6, "cooldown": 0.8},
                gate="pose.v_sign", uses="下一首、下一頁（不必先武裝）"),
    GestureSpec("motion.pinch_drag", "捏住拖曳", "捏住（大拇指碰食指）之後移動手，放開結束", "motion",
                params={"confirm": 0.1, "release": 0.12, "min_cutoff": 1.0, "beta": 1.0},
                gate="pose.pinch", risk="medium", risk_note="拿東西時也會捏；只在 start／hold／end 送連續值",
                uses="捲動、拖曳、調音量（data.dx／dy／x／y）", continuous=True, fires=False),

    # ------------------------------------------------------------ 雙手
    GestureSpec("two.zoom", "雙手縮放", "兩手都捏住，拉開或靠近（連續送比例）", "two", hands=2,
                params={"confirm": 0.15, "release": 0.12}, gate="pose.pinch",
                uses="縮放（data.ratio）", continuous=True, fires=False),
    GestureSpec("two.spread", "雙手拉開", "兩手都捏住，往兩邊拉開", "two", hands=2,
                params={"ratio": 1.4, "min_change": 1.0, "cooldown": 1.0}, gate="pose.pinch",
                uses="放大、全螢幕"),
    GestureSpec("two.together", "雙手靠近", "兩手都捏住，往中間靠攏", "two", hands=2,
                params={"ratio": 0.7, "min_change": 1.0, "cooldown": 1.0}, gate="pose.pinch",
                uses="縮小、離開全螢幕"),
    GestureSpec("two.both_open", "雙手張開停住", "兩隻手都張開、掌心朝鏡頭，停住", "two", hands=2,
                params={"hold": 0.8, "cooldown": 1.5}, uses="停止一切、隱私模式（關鏡頭／靜音）"),
    GestureSpec("two.both_fists", "雙手握拳停住", "兩隻手都握拳，停住", "two", hands=2,
                params={"hold": 0.8, "cooldown": 1.5}, risk="low",
                risk_note="雙手同時握拳很少是無意的", uses="鎖定、專注模式"),
)

# 手指組合滑動（fingers.<組合>.swipe_<方向>）：15 種組合 × 上／左／右，扣掉跟上面同一下動作的 5 個（finger_swipes.ALIASES）。
# 滑多遠、多快讀主滑動（motion.swipe_*）的參數，這裡只有停住多久與冷卻。
FINGER_SPECS: tuple[GestureSpec, ...] = tuple(
    GestureSpec(e["id"], e["name"], e["how"], "fingers", params=e["params"], risk=e["risk"], risk_note=e["risk_note"],
                uses=e["uses"])
    for e in finger_swipes.entries(cooldown=_SWIPE["cooldown"])
)

SPECS: tuple[GestureSpec, ...] = CORE_SPECS + FINGER_SPECS

BY_ID: dict[str, GestureSpec] = {s.id: s for s in SPECS}
BUILTIN_IDS: tuple[str, ...] = tuple(s.id for s in SPECS)

# 拿掉的手勢與原因（文件與 UI 說明用）
DROPPED = {
    "two.clap": "拍手：兩手碰在一起的那一瞬間，MediaPipe 常把兩隻手合成一隻或整個跟丟，"
                "加上拍手是最快的動作（動態模糊最嚴重），便宜鏡頭上幾乎抓不到；"
                "而且跟「雙手靠近」只差在速度，容易互相誤認。",
}

# 自訂手勢的預設參數（錄製時可以改，存在定義檔裡）
CUSTOM_POSE_PARAMS = {"hold": 0.6, "cooldown": 1.0}
CUSTOM_MOTION_PARAMS = {"cooldown": 1.0}

PARAM_LIMITS: dict[str, tuple[float, float]] = {
    "hold": (0.1, 5.0), "cooldown": (0.0, 10.0), "distance": (0.3, 10.0), "min_distance": (0.0, 1.0),
    "time": (0.1, 2.0), "axis_ratio": (1.0, 5.0), "blur_ratio": (0.1, 1.0), "ratio": (0.1, 3.0),
    "max_shift": (0.1, 5.0), "min_turn": (180.0, 720.0), "min_radius": (0.1, 5.0), "roundness": (0.05, 1.0),
    "min_time": (0.0, 2.0), "max_time": (0.3, 6.0), "amplitude": (0.2, 5.0), "reversals": (2, 8),
    "window": (0.5, 5.0), "confirm": (0.0, 1.0), "release": (0.0, 1.0), "min_cutoff": (0.01, 10.0),
    "beta": (0.0, 50.0), "min_change": (0.0, 5.0),
    "stroke_distance": (0.5, 10.0), "stroke_time": (0.2, 2.0), "stroke_speed": (0.3, 10.0), "exit_ratio": (0.3, 1.0),
}


def params_for(gid: str, overrides: dict | None = None, custom_params: dict | None = None) -> dict:
    """一個手勢的實際參數＝目錄預設值（或自訂手勢自己的）＋使用者覆寫。"""
    base = dict(custom_params) if custom_params is not None else dict(BY_ID[gid].params)
    if overrides and gid in overrides:
        base.update(overrides[gid])
    return base


def validate_overrides(overrides: dict, custom_ids: Iterable[str] = ()) -> list[str]:
    """檢查 ``{手勢 id: {參數: 值}}``；回傳錯誤訊息（空的＝沒問題）。"""
    errors: list[str] = []
    known_custom = set(custom_ids)
    if not isinstance(overrides, dict):
        return ["手勢參數要是一個表格：{手勢 id: {參數: 值}}"]
    for gid, table in overrides.items():
        if gid in BY_ID:
            allowed = set(BY_ID[gid].params)
        elif gid.startswith("custom.") and (not known_custom or gid in known_custom):
            allowed = {"hold", "cooldown"}
        else:
            errors.append(f"不認得的手勢 {gid!r}")
            continue
        if not isinstance(table, dict):
            errors.append(f"{gid}：要是一個表格，例如 {{ hold = 0.8 }}")
            continue
        for k, v in table.items():
            if k not in allowed:
                errors.append(f"{gid}：沒有參數 {k!r}，可用：{', '.join(sorted(allowed))}")
                continue
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                errors.append(f"{gid}.{k}：要是數字")
                continue
            lo, hi = PARAM_LIMITS.get(k, (float("-inf"), float("inf")))
            if not lo <= v <= hi:
                errors.append(f"{gid}.{k} = {v}：要在 {lo}～{hi} 之間")
    return errors


def catalog(custom: Iterable = ()) -> list[dict]:
    """全部手勢（內建＋自訂）的清單，JSON 可以直接序列化。``custom`` 是 :class:`CustomGesture`。"""
    out = [s.to_dict() for s in SPECS]
    for c in custom:
        out.append(c.spec().to_dict())
    return out
