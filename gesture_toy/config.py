"""設定檔（TOML）的讀取與驗證。

動作、選單、手勢綁定全部是資料：改 ``config/actions.toml`` 就好，不用改程式。
驗證時把**所有**問題一次列出來（含位置與「是不是打錯字」），不要讓人一個一個撞。

設定檔是擁有者自己寫的，是可信的；HTTP API 只能「用 id 觸發設定檔裡的動作」，
永遠不接受從網頁傳來的指令、網址或路徑（→ docs/security.md）。
"""

from __future__ import annotations

import codecs
import difflib
import logging
import os
import re
import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

from . import paths
from . import controls as controlsmod
from .controls import HOTKEY_TARGETS, HotkeysConfig
from .gestures import registry
from .gestures.detector import DEFAULT_SENSITIVITY, PRESETS, SENSITIVITIES, DetectorConfig
from .gestures.navigator import ACCELERATIONS, HAND_CHOICES, NavConfig
from .gestures.presence import DISENGAGE, MAIN_HANDS, PresenceConfig
from .history import HISTORY_MODES, HISTORY_SIZES, LOCK_SCOPES, LockConfig, PrivacyConfig
from .kits import AFTER_RUN, ITEM_FIELDS, KIT_FIELDS, KIT_ID_RE, KIT_OPTIONS, KitSettings, KitsConfig
from .lab import air_mouse as airmod
from .lab import more as airmore
from .lab.air_mouse import MAPPINGS, AirMouseConfig
from .media.common import KEY_OPS as MEDIA_KEY_OPS
from .media.common import SEEK_LIMITS, SPEED_LIMITS, TARGET_RE, MediaConfig
from .media.skip import MAX_NAME_LEN as SKIP_NAME_LEN
from .media.skip import MAX_NAMES as SKIP_MAX_NAMES
from .myfiles import is_ref as is_files_ref  # 我的東西（P9）：@files/<資料夾>/<檔名>
from .myfiles import ref_problem as files_ref_problem
from .myfiles import resolve as resolve_files_ref
from .platform import browsers as browsermod
from .platform import keys as keymod
from .platform.base import COMMAND_MODES

log = logging.getLogger(__name__)

REPO_ROOT = paths.REPO_ROOT
CONFIG_DIR = paths.bundle_root() / "config"  # 範例設定（種子）在這裡；你的設定在 paths.config_dir()

ID_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,63}$")
COLOR_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
IMG_ICON_RE = re.compile(r"^img:[0-9a-f]{16}\.(?:png|jpg|svg|ico|webp)$")  # 自己上傳的圖（icons.py）

# 上限：設定檔是你寫的，但網頁也能寫它（設定畫面），所以讀與寫用同一組上限
MAX_ACTIONS = 500
MAX_ITEMS = 64        # 一個選單、首頁最多幾項
MAX_ARGS = 64         # argv 最多幾格
MAX_TEXT = 2048       # 一格 argv、網址、路徑最多幾個字
SCHEME_RE = re.compile(r"^([a-zA-Z][a-zA-Z0-9+.-]*):")
BLOCKED_SCHEMES = {"javascript", "data", "vbscript", "file"}  # file 請用 type = "open"

USER_TYPES = ("hotkey", "command", "url", "open", "menu")
BROWSERS = ("auto", "edge", "chrome", "default", "none")
WINDOW_MODES = ("sidebar", "app", "fullscreen")  # sidebar＝貼在主螢幕右邊、整個高度
LAYOUTS = ("orbs", "grid")                       # orbs＝右邊一排球；grid＝舊的方塊格
EFFECTS = ("light", "full")                      # light＝效能優先（預設：沒有一直在動的裝飾）；full＝會動的背景、呼吸的光
SHELLS = ("auto", "webview", "browser")          # 畫面住在哪種視窗（→ gesture_toy/shell）
DOCKS = ("edge", "tray", "minimize")             # 收起時：縮成右邊一條｜藏到系統匣｜縮到工作列
START_VIEWS = ("status", "rail")                 # 啟動時：狀態那一疊打開（鏡頭狀態、手勢）｜只有一排球
TOP_LEVEL = ("app", "camera", "gestures", "gesture_box", "navigation", "air_mouse", "launcher", "actions", "media",
             # v0.4.0（P0 先放空殼：讀得進來、檢查形狀、只有預設值；有沒有作用看負責的那一包，docs/plans/v040-contract.md）
             "presence", "kits", "hotkeys", "privacy", "lock", "quick")
OPEN_AT = ("smart", "last", "top", "status")     # [launcher] open_at：叫出來時焦點在哪（6.3 C，P4）
QUICK_SLOTS = ("up", "left", "right", "up_left", "up_right", "down_left", "down_right")  # [quick]：down 固定是收起／取消

COMMON_FIELDS = ("id", "type", "label", "icon", "color", "category", "hint",
                 "after_run", "no_history", "locked")  # v0.4.0：執行之後（P5）、不進紀錄（P11）、鎖（0.5，只留位置）
TYPE_FIELDS = {
    "hotkey": ("keys", "hide_first"),
    "command": ("argv", "cwd", "mode", "timeout", "encoding"),
    "url": ("url", "browser", "profile", "private"),
    "open": ("path", "source"),  # source：從哪裡複製進「我的東西」的（v0.4.0，P9）
    "menu": ("items",),
}


class ConfigError(Exception):
    def __init__(self, problems: list[str], source: Path | None = None):
        self.problems = problems
        self.source = source
        where = f"{source}" if source else "設定"
        super().__init__(f"{where} 有 {len(problems)} 個問題：\n" + "\n".join(f"  - {p}" for p in problems))


@dataclass(frozen=True)
class Action:
    id: str
    type: str
    label: str
    icon: str = ""
    color: str = ""
    category: str = ""
    hint: str = ""
    keys: tuple[str, ...] = ()
    hide_first: bool = False
    argv: tuple[str, ...] = ()
    cwd: str | None = None
    mode: str = "capture"
    timeout: float = 15.0
    encoding: str = "utf-8"
    url: str = ""
    browser: str = "default"  # 網址用哪個瀏覽器：default｜chrome｜edge｜firefox
    profile: str = ""         # 那個瀏覽器的帳號（Chrome／Edge 的資料夾名、Firefox 的設定檔名稱）
    private: bool = False     # 無痕／InPrivate／私密視窗
    path: str = ""
    items: tuple[str, ...] = ()
    op: str = ""  # 只有內建的 ui.*、media.* 用（type = "ui"｜"media"）
    # v0.4.0（P0 讀進來；作用由負責的那一包接上）
    after_run: str = "auto"   # auto｜collapse｜stay｜hide：執行成功之後啟動器做什麼（P5；3.2）
    no_history: bool = False  # 不進最近、紀錄、使用次數、log（P11；8.1）
    locked: bool = False      # 密碼鎖（0.5；0.4.0 讀得進來、沒有作用）
    source: str = ""          # type = "open"：從哪裡複製進「我的東西」的（P9；7.3）

    @property
    def builtin(self) -> bool:
        """GestureToy 自己的（ui.*、media.*、內建工具組的 kit.*；P5、滑鼠側鍵 mouse.*；P6）：不算「你的動作」。
        保留的前綴（``RESERVED_PREFIXES``）你的設定檔不能用，所以有這個開頭的一定是內建的。"""
        return self.type in ("ui", "media") or self.id.startswith(RESERVED_PREFIXES)

    def detail(self) -> str:
        """給 UI 顯示的一行說明（不是拿來執行的）。"""
        if self.type == "hotkey":
            return " + ".join(keymod.display(k) for k in self.keys)
        if self.type == "command":
            return " ".join(self.argv)
        if self.type == "url":
            return self.url
        if self.type == "open":
            if is_files_ref(self.path):  # 我的東西（P9）：不給人看 @files/<id>/ 這種內部的寫法
                return "我的東西：" + self.path.replace("\\", "/").rsplit("/", 1)[-1]
            return self.path
        if self.type == "menu":
            return f"{len(self.items)} 項"
        return ""

    def public(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "id": self.id,
            "type": self.type,
            "label": self.label,
            "icon": self.icon,
            "color": self.color,
            "category": self.category,
            "hint": self.hint,
            "detail": self.detail(),
        }
        if self.type == "hotkey":
            d["keycaps"] = [keymod.display(k) for k in self.keys]
        if self.type == "menu":
            d["items"] = list(self.items)
        if self.type == "command":
            d["mode"] = self.mode
        if self.type == "url" and self.browser != "default":
            d["browser"] = {"name": self.browser, "profile": self.profile, "private": self.private,
                            "text": browsermod.describe(self.browser, self.profile, self.private)}
        if self.after_run != "auto":
            d["after_run"] = self.after_run
        if self.no_history:
            d["no_history"] = True
        return d


BUILTIN_ACTIONS: dict[str, Action] = {
    "ui.show": Action("ui.show", "ui", "叫出選單", icon="arrow-up", op="show", category="GestureToy"),
    "ui.hide": Action("ui.hide", "ui", "收起選單", icon="arrow-down", op="hide", category="GestureToy"),
    "ui.toggle": Action("ui.toggle", "ui", "切換選單", icon="grid", op="toggle", category="GestureToy"),
    "ui.lock": Action("ui.lock", "ui", "暫停手勢", icon="pause", op="lock", category="GestureToy",
                      hint="暫停的時候手勢不做任何事；同一個手勢再比一次就繼續（v0.4.0 以前叫「手勢鎖」）"),
    "ui.box": Action("ui.box", "ui", "手勢盒", icon="box", op="box", category="GestureToy",
                     hint="用食指指、捏一下就執行"),
    "ui.practice": Action("ui.practice", "ui", "練習場", icon="target", op="practice", category="GestureToy",
                          hint="練習手勢：看得到偵測到什麼，不會真的執行"),
}

# ---- 媒體控制（gesture_toy/media；[media] 決定控制哪一個、倒退／快轉幾秒、加速一次多少）----
# 先用 Windows 的媒體控制（Chrome 在背景也行）；做不到的動作可以退回那個程式自己的快捷鍵（[media] fallback_keys）。
_MEDIA = (
    ("play_pause", "播放／暫停", "play-pause", "控制正在播的那一個（YouTube、Spotify…），不必切過去"),
    ("next", "下一首", "next", ""),
    ("prev", "上一首", "prev", ""),
    ("seek_back", "倒退", "arrow-left", "倒退幾秒（[media] seek_seconds）"),
    ("seek_forward", "快轉", "arrow-right", "快轉幾秒（[media] seek_seconds）"),
    ("faster", "加速", "chevron-up", "播放速度快一點（[media] speed_step）"),
    ("slower", "減速", "chevron-down", "播放速度慢一點"),
    ("speed_reset", "正常速度", "refresh", "播放速度回到 1×"),
    ("target_next", "換控制的播放器", "headphones", "自動 → Chrome → Spotify → …（這次啟動有效）"),
    ("press_skip", "按「略過」", "next", "YouTube 自己出現「略過」按鈕時幫你按一下（廣告照樣先播到可以略過）"),
)
MEDIA_ACTIONS: dict[str, Action] = {
    f"media.{op}": Action(f"media.{op}", "media", label, icon=icon, color="#f472b6", category="媒體", hint=hint, op=op)
    for op, label, icon, hint in _MEDIA
}
BUILTIN_ACTIONS.update(MEDIA_ACTIONS)
# ---- 滑鼠側鍵（P6：瀏覽器那一組的上一頁／下一頁；gesture_toy/kitsend.py 送）：送到**游標底下**的視窗——
# 不用切過去、檔案總管也認、在別的程式裡也不會變成別的意思（研究 #8）。type = "mouse" 只有內建的有，你的設定檔不能寫。
# 從啟動器按一定先收起（游標可能就在啟動器上，kitsend.click）：執行之後寫明「收起」，設定畫面才不會說「留著」。
MOUSE_ACTIONS: dict[str, Action] = {
    "mouse.back": Action("mouse.back", "mouse", "上一頁", icon="arrow-left", color="#60a5fa", category="瀏覽器",
                         hint="滑鼠側鍵：送到游標底下的視窗（瀏覽器、檔案總管都認）", op="x1",
                         after_run="collapse"),
    "mouse.forward": Action("mouse.forward", "mouse", "下一頁", icon="arrow-right", color="#60a5fa", category="瀏覽器",
                            hint="滑鼠側鍵：送到游標底下的視窗", op="x2", after_run="collapse"),
}
BUILTIN_ACTIONS.update(MOUSE_ACTIONS)
# ---- 聲音（「聲音」那一組 kit.sound；media/sound.py＋platform/audio.py：Windows 的 Core Audio）----
# 跟媒體同一條路執行（type = "media"，op 是 media.SOUND_OPS），但不算「媒體動作」（媒體球的記號不看它們）。
_SOUND = (
    ("volume_up", "大聲一點", "volume-up", "系統音量大一格（5%）；讀不到音量時送鍵盤的音量鍵"),
    ("volume_down", "小聲一點", "volume-down", "系統音量小一格（5%）"),
    ("volume_mute", "靜音", "mute", "喇叭／耳機靜音；再按一次取消"),
    ("mic_mute", "麥克風靜音", "mic", "預設的麥克風靜音（每個程式都聽不到，開會用）；再按一次打開"),
)
SOUND_ACTIONS: dict[str, Action] = {
    f"sound.{op}": Action(f"sound.{op}", "media", label, icon=icon, color="#fb923c", category="聲音", hint=hint, op=op)
    for op, label, icon, hint in _SOUND
}
BUILTIN_ACTIONS.update(SOUND_ACTIONS)
# 內建動作的 id；自己的動作不能用。v0.4.0 先保留：kit.（內建工具組，P5）、sound.（音量、麥克風，P7）、mouse.（側鍵，P6）
RESERVED_PREFIXES = ("ui.", "media.", "kit.", "sound.", "mouse.")
# 內建工具組（config/kits，P5）的球與項目也會放進 BUILTIN_ACTIONS（出貨的樣子：設定畫面的名字、圖示、選項目的清單）：
# 第一次讀設定（_kit_view → kits.catalog()）時放；不在 import 時讀檔（packs → config → kits → packs 會繞圈）。


@dataclass(frozen=True)
class AppSettings:
    port: int = 8765
    browser: str = "auto"
    window: str = "sidebar"
    sidebar_width: int = 440
    layout: str = "orbs"
    effects: str = "light"
    open_on_start: bool = True
    summon_hotkey: tuple[str, ...] = ("ctrl", "alt", "space")
    shell_mode: str = "auto"  # 設定檔裡寫 [app] shell（欄位不叫 shell：免得跟 subprocess 的 shell= 搞混）
    dock: str = "edge"
    edge_reveal: bool = True
    edge_dwell: float = 0.25
    collapse_delay: float = 0.8
    tray: bool = True
    start_view: str = "status"  # 啟動時打開狀態那一疊（鏡頭狀態、手勢清單）；rail＝只有一排球


@dataclass(frozen=True)
class CameraSettings:
    enabled: bool = True  # 啟動時開鏡頭——只在鏡頭套件與手部模型都已經在的時候（runtime.start）；寫 false 就不開
    device: int = 0
    mirror: bool = True
    swap_hands: bool = False  # 左右手標反了（有些鏡頭驅動自己先鏡像過）：true＝對調
    width: int = 0   # 0＝自動：用鏡頭最寬的視野（16:9 優先；gestures/camera.py 的 AUTO_MODES）。舊版預設的 640×480 也當自動
    height: int = 0
    preview: bool = True
    model_path: str = ""
    min_detection_confidence: float = 0.6
    min_tracking_confidence: float = 0.5
    # v0.4.0（P13；gestures/camera.py）
    num_hands: int = 2   # 1｜2：最多看幾隻手（一隻手比較省、雙手手勢就不會有；camera.hands_wanted）
    retry: bool = True   # 開不到、出錯（被別的程式用著、睡眠回來）：關＋原因、每 30 秒安靜地再試（4.5、A11）


@dataclass(frozen=True)
class LauncherOptions:
    """``[launcher]`` 除了 ``items`` 以外的（v0.4.0；P0 讀進來、還沒有作用）。"""

    open_at: str = "smart"        # smart｜last｜top｜status：叫出來時焦點在哪（6.3 C，P4）
    idle_collapse: float = 5.0    # 用手勢叫出、幾秒沒互動就收回；0＝不收（6.3，P4）
    after_run: str = "auto"       # 全部動作「執行之後」的預設（3.2，P5）；每個動作可以自己寫
    frequent: bool = True         # 「常用」那顆球（1.11）


@dataclass(frozen=True)
class QuickConfig:
    """``[quick]``：快選環（6.3 B，Should，預設關；P0 讀進來、還沒有作用）。格子 → 動作 id；down 固定是收起／取消。"""

    enabled: bool = False
    slots: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class GestureBoxSettings:
    menu: str = ""  # 手勢盒裡放哪一顆球（選單）的項目；空的＝「媒體」，沒有就首頁的第一個選單


@dataclass(frozen=True)
class Config:
    app: AppSettings
    camera: CameraSettings
    detector: DetectorConfig
    bindings: dict[str, str]    # 手勢（正式名稱，可以帶 left./right.）→ 動作 id；舊名字讀檔時就換掉了
    actions: dict[str, Action]  # 依設定檔順序；含內建的 ui.*
    launcher: tuple[str, ...]
    source: Path | None = None
    gesture_box: GestureBoxSettings = GestureBoxSettings()
    gesture_params: dict[str, dict[str, float]] = field(default_factory=dict)  # [gestures.params]：逐個手勢的參數
    navigation: NavConfig = NavConfig()              # [navigation]：捏住上下選、快速捏一下進入（gestures/navigator.py）
    air_mouse: AirMouseConfig = AirMouseConfig()     # [air_mouse]：實驗室的空中滑鼠（lab/air_mouse.py），預設關
    media: MediaConfig = MediaConfig()               # [media]：媒體控制（gesture_toy/media）
    # v0.4.0（P0 先放；誰負責、什麼時候有作用：docs/plans/v040-contract.md「設定」）
    launcher_opts: LauncherOptions = LauncherOptions()  # [launcher] open_at、idle_collapse、after_run、frequent
    presence: PresenceConfig = PresenceConfig()          # [presence]（P1）
    kits: KitsConfig = KitsConfig()                      # [kits]（P5）
    hotkeys: HotkeysConfig = HotkeysConfig()             # [hotkeys]（P10）
    privacy: PrivacyConfig = PrivacyConfig()             # [privacy]（P11）
    lock: LockConfig = LockConfig()                      # [lock]（0.5；只留位置）
    quick: QuickConfig = QuickConfig()                   # [quick]（快選環，Should）

    def bound_gestures(self) -> set[str]:
        """有綁動作的手勢（正式名稱、不含手）：手勢庫只評估這些。"""
        return registry.gestures_of(self.bindings)

    def box_menu(self) -> str:
        """手勢盒用哪一個選單。"""
        m = self.gesture_box.menu
        if m in self.actions and self.actions[m].type == "menu":
            return m
        if "media" in self.actions and self.actions["media"].type == "menu":
            return "media"
        return next((i for i in self.launcher if i in self.actions and self.actions[i].type == "menu"), "")

    def action(self, action_id: str) -> Action | None:
        return self.actions.get(action_id)

    def resolve_binding(self, gesture: str, hand: str | None = None) -> str | None:
        """一個手勢（``motion.swipe_left``、``pose.thumbs_up``…）由哪一隻手比出來 → 綁到哪個動作 id。

        **查綁定只有這一個地方**：先找 ``<手>.<手勢>``（例如 ``right.motion.swipe_left``），再找不分手的 ``<手勢>``。
        舊名字（``swipe_left``）也收：先換成正式名稱再查。
        """
        gesture = registry.canonical(gesture)
        if hand in registry.HANDS:
            aid = self.bindings.get(f"{hand}.{gesture}")
            if aid:
                return aid
        return self.bindings.get(gesture)

    def public(self) -> dict[str, Any]:
        """給網頁的設定（不含 argv 以外的秘密——設定檔本來就不該有秘密）。"""
        return {
            "launcher": list(self.launcher),
            "actions": {a.id: a.public() for a in self.actions.values()},
            "bindings": [
                {
                    "gesture": g,
                    "action": aid,
                    "label": self.actions[aid].label if aid in self.actions else aid,
                }
                for g, aid in self.bindings.items()
            ],
            # num_hands（P13）：只看一隻手時，設定與練習場說哪些雙手手勢不能用
            "camera": {"enabled": self.camera.enabled, "preview": self.camera.preview, "num_hands": self.camera.num_hands},
            "gestures": {
                "arm_hold": self.detector.arm_hold,
                "arm_window": self.detector.arm_window,
                "both_hold": self.detector.both_hold,
                "sensitivity": self.detector.sensitivity,
                # 這一組靈敏度的數字（練習場、設定畫面說明用）；跟預設不一樣的是設定檔裡逐個寫的
                "swipe": {d: {"stroke_distance": round(sp.stroke_distance, 2), "stroke_time": sp.stroke_time,
                              "distance": round(sp.distance, 2), "time": sp.time}
                          for d, sp in ((d, self.detector.swipe_params(d)) for d in ("up", "down", "left", "right"))},
                "custom": sorted(k for k, v in PRESETS[self.detector.sensitivity].items()
                                 if getattr(self.detector, k) != v),
                "presets": {k: dict(v) for k, v in PRESETS.items()},
            },
            "summon_hotkey": [keymod.display(k) for k in self.app.summon_hotkey],
            "gesture_box": {"menu": self.box_menu()},
            "layout": self.app.layout,
            "effects": self.app.effects,
            "window": self.app.window,
            "start_view": self.app.start_view,
            "navigation": {"enabled": self.navigation.enabled, "hand": self.navigation.hand,
                           "pointer": self.navigation.pointer, "acceleration": self.navigation.acceleration},
            "air_mouse": {"enabled": self.air_mouse.enabled, "hand": self.air_mouse.hand,
                          "mapping": self.air_mouse.mapping, "idle_off": self.air_mouse.idle_off,
                          "margin_x": self.air_mouse.margin_x, "margin_y": self.air_mouse.margin_y,
                          "right_click": self.air_mouse.right_click, "scroll": self.air_mouse.scroll,
                          "hotkey": [keymod.display(k) for k in self.air_mouse.hotkey]},
            "media": self.media.public(),
            "source": self.source.name if self.source else "",
            # v0.4.0（P0）：網頁要的那幾個；欄位由負責的那一包加
            "launcher_opts": {"open_at": self.launcher_opts.open_at, "idle_collapse": self.launcher_opts.idle_collapse,
                              "after_run": self.launcher_opts.after_run, "frequent": self.launcher_opts.frequent},
            "presence": {"main_hand": self.presence.main_hand, "disengage": self.presence.disengage,
                         "keep_open": self.presence.keep_open, "edge_warning": self.presence.edge_warning},
            "kits": {"enabled": list(self.kits.enabled)},
            "hotkeys": {aid: [keymod.display(k) for k in keys] for aid, keys in self.hotkeys.keys.items()},
            "privacy": {"history": self.privacy.history, "show_recent": self.privacy.show_recent},
            "quick": {"enabled": self.quick.enabled, "slots": dict(self.quick.slots)},
        }


def flatten_bindings(tbl: dict, prefix: str = "") -> dict[str, Any]:
    """TOML 把 ``right.swipe_left = "x"`` 讀成 ``{"right": {"swipe_left": "x"}}``：攤平回 ``right.swipe_left``。

    手寫的（沒加引號的點）、設定畫面寫的（``"right.swipe_left" = "x"``）兩種寫法都認。
    """
    out: dict[str, Any] = {}
    for k, v in tbl.items():
        key = f"{prefix}{k}"
        if isinstance(v, dict):
            out.update(flatten_bindings(v, key + "."))
        else:
            out[key] = v
    return out


# ---------------------------------------------------------------- 讀檔

def default_config_path() -> Path:
    """你的設定檔（%APPDATA%\\GestureToy\\actions.toml 之類）；第一次會從舊位置搬過來或從範例複製。"""
    return paths.ensure_user_config().path


def load(path: Path | str | None = None) -> Config:
    p = Path(path) if path else default_config_path()
    try:
        # utf-8-sig：Windows 記事本存的 UTF-8 可能帶 BOM，tomllib 不吃 BOM
        text = p.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise ConfigError([f"找不到設定檔：{p}"], p) from None
    except UnicodeDecodeError as exc:
        raise ConfigError([f"設定檔不是 UTF-8（{exc}）。請用 UTF-8 存檔"], p) from None
    return parse(text, source=p)


def parse(text: str, source: Path | None = None) -> Config:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError([f"TOML 語法錯誤：{exc}"], source) from None
    return from_dict(data, source=source)


# ---------------------------------------------------------------- 驗證

class _P(list):
    def add(self, where: str, msg: str) -> None:
        self.append(f"{where}：{msg}")


_KIND = {bool: "true/false", int: "整數", float: "數字", str: "字串", list: "list"}


def _unknown(tbl: dict, known: tuple[str, ...] | list[str], where: str, p: _P) -> None:
    for k in tbl:
        if k not in known:
            hint = difflib.get_close_matches(k, list(known), n=1)
            p.add(where, f"不認得的欄位 {k!r}" + (f"（是不是 {hint[0]!r}？）" if hint else ""))


def _get(tbl: dict, key: str, kind: type, default: Any, where: str, p: _P, *,
         choices: tuple | None = None, lo: float | None = None, hi: float | None = None) -> Any:
    if key not in tbl:
        return default
    v = tbl[key]
    if kind is float and isinstance(v, int) and not isinstance(v, bool):
        v = float(v)
    if (kind in (int, float) and isinstance(v, bool)) or not isinstance(v, kind):
        p.add(f"{where}.{key}", f"要是{_KIND.get(kind, kind.__name__)}，現在是 {v!r}")
        return default
    if choices is not None and v not in choices:
        hint = difflib.get_close_matches(v, [str(c) for c in choices], n=1) if isinstance(v, str) else []
        p.add(f"{where}.{key}", f"只能是 {' | '.join(map(str, choices))}，現在是 {v!r}"
              + (f"（是不是 {hint[0]!r}？）" if hint else ""))
        return default
    if lo is not None and v < lo or hi is not None and v > hi:
        p.add(f"{where}.{key}", f"要在 {lo}～{hi} 之間，現在是 {v!r}")
        return default
    return v


def _str_list(tbl: dict, key: str, where: str, p: _P, default: tuple = ()) -> tuple[str, ...]:
    if key not in tbl:
        return default
    v = tbl[key]
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        extra = "（不接受一整串字串，避免變成 shell 指令）" if key == "argv" and isinstance(v, str) else ""
        p.add(f"{where}.{key}", f"要是字串的 list，例如 [\"a\", \"b\"]，現在是 {v!r}{extra}")
        return default
    return tuple(v)


def _keys(names: tuple[str, ...], where: str, p: _P, allow_empty: bool = False) -> tuple[str, ...]:
    if not names:
        if not allow_empty:
            p.add(where, "至少要一個按鍵")
        return ()
    out = []
    for n in names:
        k = keymod.lookup(n)
        if k is None:
            hint = difflib.get_close_matches(n.lower(), list(keymod.KEYS), n=1)
            p.add(where, f"不認得的按鍵 {n!r}" + (f"（是不是 {hint[0]!r}？）" if hint else ""))
        else:
            out.append(k.name)
    if out and all(k in keymod.MODIFIERS for k in out):
        p.add(where, "只有修飾鍵（ctrl/alt/shift/win），還要一個主鍵")
    return tuple(out)


def _app(tbl: dict, p: _P) -> AppSettings:
    _unknown(tbl, [f.name for f in fields(AppSettings) if f.name != "shell_mode"] + ["shell"], "[app]", p)
    hotkey = _str_list(tbl, "summon_hotkey", "[app]", p, AppSettings.summon_hotkey)
    if hotkey:
        hotkey = _keys(hotkey, "[app].summon_hotkey", p)
    return AppSettings(
        port=_get(tbl, "port", int, 8765, "[app]", p, lo=1024, hi=65535),
        browser=_get(tbl, "browser", str, "auto", "[app]", p, choices=BROWSERS),
        window=_get(tbl, "window", str, "sidebar", "[app]", p, choices=WINDOW_MODES),
        sidebar_width=_get(tbl, "sidebar_width", int, 440, "[app]", p, lo=320, hi=1600),
        layout=_get(tbl, "layout", str, "orbs", "[app]", p, choices=LAYOUTS),
        effects=_get(tbl, "effects", str, "light", "[app]", p, choices=EFFECTS),
        open_on_start=_get(tbl, "open_on_start", bool, True, "[app]", p),
        summon_hotkey=hotkey,
        shell_mode=_get(tbl, "shell", str, "auto", "[app]", p, choices=SHELLS),
        dock=_get(tbl, "dock", str, "edge", "[app]", p, choices=DOCKS),
        edge_reveal=_get(tbl, "edge_reveal", bool, True, "[app]", p),
        edge_dwell=_get(tbl, "edge_dwell", float, 0.25, "[app]", p, lo=0.0, hi=3.0),
        collapse_delay=_get(tbl, "collapse_delay", float, 0.8, "[app]", p, lo=0.1, hi=10.0),
        tray=_get(tbl, "tray", bool, True, "[app]", p),
        start_view=_get(tbl, "start_view", str, "status", "[app]", p, choices=START_VIEWS),
    )


def _size(tbl: dict, key: str, lo: int, hi: int, p: _P) -> int:
    """[camera] width／height：0＝自動，不然要在範圍裡；兩個要一起寫（只寫一個的話不知道你要什麼比例）。"""
    v = _get(tbl, key, int, 0, "[camera]", p, lo=0, hi=hi)
    if 0 < v < lo:
        p.add(f"[camera].{key}", f"0＝自動，不然要在 {lo}～{hi} 之間，現在是 {v!r}")
        return 0
    if v and not tbl.get("height" if key == "width" else "width"):
        p.add("[camera]", f"width 和 height 要一起寫（或都不寫＝自動，用鏡頭最寬的視野），現在只有 {key} = {v}")
    return v


def _camera(tbl: dict, p: _P) -> CameraSettings:
    _unknown(tbl, [f.name for f in fields(CameraSettings)], "[camera]", p)
    w = "[camera]"
    return CameraSettings(
        enabled=_get(tbl, "enabled", bool, True, w, p),
        device=_get(tbl, "device", int, 0, w, p, lo=0, hi=63),
        mirror=_get(tbl, "mirror", bool, True, w, p),
        swap_hands=_get(tbl, "swap_hands", bool, False, w, p),
        width=_size(tbl, "width", 160, 3840, p),
        height=_size(tbl, "height", 120, 2160, p),
        preview=_get(tbl, "preview", bool, True, w, p),
        model_path=_get(tbl, "model_path", str, "", w, p),
        min_detection_confidence=_get(tbl, "min_detection_confidence", float, 0.6, w, p, lo=0.0, hi=1.0),
        min_tracking_confidence=_get(tbl, "min_tracking_confidence", float, 0.5, w, p, lo=0.0, hi=1.0),
        num_hands=_get(tbl, "num_hands", int, 2, w, p, lo=1, hi=2),
        retry=_get(tbl, "retry", bool, True, w, p),
    )


# [navigation]／[air_mouse] 給人調的欄位（其他是程式裡的固定數字：剛進畫面、空中滑鼠的點擊頻率…調錯了會變危險）
NAV_FIELDS = ("enabled", "hand", "step", "page", "acceleration", "pointer", "summon_hold", "tap_max", "tap_move")
# 不再有作用、但舊設定檔寫了也照樣讀得進來的欄位（讀了就丟掉，log 說一聲可以刪）
NAV_RETIRED = {"cancel_hold": "捏住不動再放開本來就什麼都不做了（只有快速捏一下會進入），這一行可以刪掉"}
AIR_FIELDS = ("enabled", "hand", "mapping", "margin_x", "margin_y", "min_cutoff", "beta", "acceleration",
              "right_click", "scroll", "idle_off", "hotkey",
              # v0.4.0（P2）：指向與按鍵（camera-controller.md 4.12、v040-experience.md 9.9）
              "speed", "gain", "anchor", "precision", "y_boost", "d_cutoff", "scroll_direction", "scroll_speed",
              "momentum", "triple_click", "more_hold", "overlay",
              # v0.4.0（S-B）：「更多」環的中鍵、黏鍵、兩手縮放（v040-experience.md 9.9）；ring_pinch_ok＝校正量過無名指（P12 寫）
              "middle_click", "sticky_keys", "zoom", "ring_pinch_ok")
# 舊的欄位：還收（不報錯），但不用了。[air_mouse] lost_stop（手不見幾秒自動停）→ 現在手不見＝暫停。
# 不換成 idle_off：以前的範例設定一律寫了 lost_stop = 3.0（第一次啟動就複製進你的設定），分不出是你寫的還是範例的；
# 照搬就是「手放下 3 秒就關掉」——正是要改掉的行為。要很久沒手就關，寫 idle_off（分鐘）。設定畫面存檔時順手拿掉它。
AIR_OBSOLETE = ("lost_stop",)
_noted: set[str] = set()


def _note_once(key: str, msg: str) -> None:
    """讀檔、每次存檔都會驗證一次：同一句話一個行程只記一次。"""
    if key not in _noted:
        _noted.add(key)
        log.info("%s", msg)


def _navigation(tbl: dict, p: _P) -> NavConfig:
    w = "[navigation]"
    _unknown(tbl, NAV_FIELDS + tuple(NAV_RETIRED), w, p)
    for k in NAV_RETIRED.keys() & tbl.keys():
        _note_once(w + "." + k, w + "." + k + " 已經沒有作用：" + NAV_RETIRED[k])
    d = NavConfig()
    hold = _get(tbl, "summon_hold", float, d.summon_hold, w, p, lo=0.0, hi=5.0)
    if 0 < hold < 0.3:
        p.add(f"{w}.summon_hold", f"0（不用捏住展開）或 0.3～5 秒，現在是 {hold!r}")
        hold = d.summon_hold
    return NavConfig(
        enabled=_get(tbl, "enabled", bool, d.enabled, w, p),
        hand=_get(tbl, "hand", str, d.hand, w, p, choices=HAND_CHOICES),
        step=_get(tbl, "step", float, d.step, w, p, lo=0.15, hi=1.5),
        page=_get(tbl, "page", float, d.page, w, p, lo=0.4, hi=3.0),
        acceleration=_get(tbl, "acceleration", str, d.acceleration, w, p, choices=ACCELERATIONS),
        pointer=_get(tbl, "pointer", bool, d.pointer, w, p),
        summon_hold=hold,
        tap_max=_get(tbl, "tap_max", float, d.tap_max, w, p, lo=0.15, hi=1.0),
        tap_move=_get(tbl, "tap_move", float, d.tap_move, w, p, lo=0.05, hi=0.6),
    )


def _air_mouse(tbl: dict, p: _P) -> AirMouseConfig:
    """[air_mouse]（P2）。舊的設定檔一個字都不用改：``acceleration``（沒寫 ``speed`` 時）換成一組增益——off＝固定增益、
    low＝中、high＝快；``scroll = true／false``＝食指＋中指上下／關；沒寫 ``d_cutoff`` 的 ``min_cutoff``／``beta`` 是舊的畫面單位
    （以前的預設 1.0／2.0＝用新的預設；自己調過的 beta 照手掌換算）。"""
    w = "[air_mouse]"
    _unknown(tbl, AIR_FIELDS + AIR_OBSOLETE, w, p)
    if "lost_stop" in tbl:
        _note_once("air_mouse.lost_stop", "[air_mouse] lost_stop 已經不用了（忽略）：手不見＝暫停、手回來接著用；"
                   "要很久沒看到手就關掉，改寫 idle_off（分鐘，0＝不關）")
    d = AirMouseConfig()
    hotkey = _str_list(tbl, "hotkey", w, p, d.hotkey)
    if hotkey:
        hotkey = _keys(hotkey, f"{w}.hotkey", p)
    accel = _get(tbl, "acceleration", str, d.acceleration, w, p, choices=ACCELERATIONS)
    speed = _get(tbl, "speed", str, "", w, p, choices=airmod.SPEEDS) or airmod.LEGACY_SPEED.get(accel, d.speed)
    gain = None
    if "gain" in tbl:
        g = tbl["gain"]
        ok = (isinstance(g, list) and len(g) == 4 and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in g)
              and 0 < g[0] <= g[1] <= 1 and 0 < g[2] <= 100 and 0 < g[3] <= 50)
        if ok:
            gain = tuple(float(x) for x in g)
        else:
            p.add(f"{w}.gain", "要是四個數字 [g_min, g_max, v_mid, v_w]（螢幕寬／公分、公分／秒；0 < g_min ≤ g_max ≤ 1、"
                  f"0 < v_mid ≤ 100、0 < v_w ≤ 50），例如 [0.012, 0.08, 10.0, 3.5]，現在是 {g!r}")
    min_cutoff = _get(tbl, "min_cutoff", float, d.min_cutoff, w, p, lo=0.05, hi=10.0)
    beta = _get(tbl, "beta", float, d.beta, w, p, lo=0.0, hi=50.0)
    if "d_cutoff" not in tbl and ("min_cutoff" in tbl or "beta" in tbl):
        # 舊的平滑數字（畫面單位）：以前的預設＝換成新的預設；自己調過的 beta 照手掌（約 0.2 個畫面高）換成手掌單位
        min_cutoff = d.min_cutoff if min_cutoff == 1.0 else min_cutoff
        beta = d.beta if beta == 2.0 else round(beta * airmod.LEGACY_PALM, 4)
        _note_once("air_mouse.filter_units", "[air_mouse] min_cutoff／beta 是舊的單位（畫面座標）：已經換成手掌單位；"
                   "在設定的「實驗室」頁按一次「儲存」就會改寫成新的")
    scroll = tbl.get("scroll", d.scroll)
    if isinstance(scroll, bool):
        scroll = "two_finger" if scroll else "off"
    elif scroll not in airmod.SCROLLS:
        p.add(f"{w}.scroll", f"只能是 {' | '.join(airmod.SCROLLS)}（舊的 true／false 也可以），現在是 {scroll!r}")
        scroll = d.scroll
    more_hold = _get(tbl, "more_hold", float, d.more_hold, w, p, lo=0.0, hi=3.0)
    if 0 < more_hold < 0.4:
        p.add(f"{w}.more_hold", f"0（不要「更多」環）或 0.4～3 秒，現在是 {more_hold!r}")
        more_hold = d.more_hold
    return AirMouseConfig(
        enabled=_get(tbl, "enabled", bool, d.enabled, w, p),
        hand=_get(tbl, "hand", str, d.hand, w, p, choices=HAND_CHOICES),
        mapping=_get(tbl, "mapping", str, d.mapping, w, p, choices=MAPPINGS),
        speed=speed,
        gain=gain,
        anchor=_get(tbl, "anchor", str, d.anchor, w, p, choices=airmod.ANCHORS),
        precision=_get(tbl, "precision", bool, d.precision, w, p),
        y_boost=_get(tbl, "y_boost", float, d.y_boost, w, p, lo=0.5, hi=3.0),
        margin_x=_get(tbl, "margin_x", float, d.margin_x, w, p, lo=0.0, hi=0.4),
        margin_y=_get(tbl, "margin_y", float, d.margin_y, w, p, lo=0.0, hi=0.4),
        min_cutoff=min_cutoff,
        beta=beta,
        d_cutoff=_get(tbl, "d_cutoff", float, d.d_cutoff, w, p, lo=0.05, hi=10.0),
        acceleration=accel,
        right_click=_get(tbl, "right_click", bool, d.right_click, w, p),
        scroll=scroll,
        scroll_direction=_get(tbl, "scroll_direction", str, d.scroll_direction, w, p, choices=airmod.SCROLL_DIRECTIONS),
        scroll_speed=_get(tbl, "scroll_speed", float, d.scroll_speed, w, p, lo=10.0, hi=300.0),
        momentum=_get(tbl, "momentum", bool, d.momentum, w, p),
        triple_click=_get(tbl, "triple_click", bool, d.triple_click, w, p),
        more_hold=more_hold,
        # S-B：middle_click = "ring_pinch" 沒校正過（ring_pinch_ok）照樣收：執行時走環、設定頁說為什麼（9.10 第 9 條）
        middle_click=_get(tbl, "middle_click", str, d.middle_click, w, p, choices=airmore.MIDDLE_CLICKS),
        sticky_keys=_get(tbl, "sticky_keys", bool, d.sticky_keys, w, p),
        zoom=_get(tbl, "zoom", str, d.zoom, w, p, choices=airmore.ZOOMS),
        ring_pinch_ok=_get(tbl, "ring_pinch_ok", bool, d.ring_pinch_ok, w, p),
        overlay=_get(tbl, "overlay", bool, d.overlay, w, p),
        idle_off=_get(tbl, "idle_off", float, d.idle_off, w, p, lo=0.0, hi=240.0),
        hotkey=hotkey,
    )


MEDIA_FIELDS = ("target", "seek_seconds", "speed_step", "fallback_keys", "auto_press_skip", "skip_names")


def _media(tbl: dict, p: _P) -> MediaConfig:
    """[media]：控制哪一個播放器（auto｜app id｜apps.py 的名字）、倒退／快轉幾秒、加速一次多少、哪些動作可以退回快捷鍵。"""
    w = "[media]"
    _unknown(tbl, MEDIA_FIELDS, w, p)
    d = MediaConfig()
    target = _get(tbl, "target", str, d.target, w, p).strip() or d.target
    if not TARGET_RE.match(target):
        p.add(f"{w}.target", f"要是 \"auto\" 或播放器的 app id（最多 256 字、不能有控制字元），現在是 {target!r}")
        target = d.target
    fallback: tuple[str, ...] = d.fallback_keys
    raw = tbl.get("fallback_keys", False)
    if isinstance(raw, bool):
        fallback = MEDIA_KEY_OPS if raw else ()
    elif isinstance(raw, list) and all(isinstance(x, str) for x in raw):
        bad = [x for x in raw if x not in MEDIA_KEY_OPS]
        for x in bad:
            hint = difflib.get_close_matches(x, list(MEDIA_KEY_OPS), n=1)
            p.add(f"{w}.fallback_keys", f"不認得的動作 {x!r}（可以寫 {' | '.join(MEDIA_KEY_OPS)}）"
                  + (f"（是不是 {hint[0]!r}？）" if hint else ""))
        fallback = tuple(x for x in MEDIA_KEY_OPS if x in raw) if not bad else ()
    else:
        p.add(f"{w}.fallback_keys", f"要是 true／false，或動作名稱的 list（例如 [\"faster\", \"slower\"]），現在是 {raw!r}")
    names = _str_list(tbl, "skip_names", w, p)
    names = tuple(" ".join(n.split()) for n in names)
    if len(names) > SKIP_MAX_NAMES or any(not n or len(n) > SKIP_NAME_LEN or not TARGET_RE.match(n) for n in names):
        p.add(f"{w}.skip_names", f"最多 {SKIP_MAX_NAMES} 個名字、每個 1～{SKIP_NAME_LEN} 字（YouTube「略過」按鈕上的字，"
              "例如 [\"略過\", \"Skip\"]；不寫＝內建的那一組）")
        names = ()
    return MediaConfig(
        target=target,
        seek_seconds=_get(tbl, "seek_seconds", float, d.seek_seconds, w, p, lo=SEEK_LIMITS[0], hi=SEEK_LIMITS[1]),
        speed_step=_get(tbl, "speed_step", float, d.speed_step, w, p, lo=SPEED_LIMITS[0], hi=SPEED_LIMITS[1]),
        fallback_keys=fallback,
        auto_press_skip=_get(tbl, "auto_press_skip", bool, d.auto_press_skip, w, p),
        skip_names=names,
    )


# ---------------------------------------------------------------- v0.4.0 的空殼（P0）
# 每一節一個函式、各包只改自己的那一個（docs/plans/v040-contract.md「設定」）：P1 _presence、P5 _kits、P10 _hotkeys、
# P11 _privacy／_lock、P4 _launcher_opts、Should 的快選環 _quick。名字與預設＝契約；加欄位就加在自己的函式與 dataclass 裡。


def _launcher_opts(tbl: dict, p: _P) -> LauncherOptions:
    w = "[launcher]"
    d = LauncherOptions()
    return LauncherOptions(
        open_at=_get(tbl, "open_at", str, d.open_at, w, p, choices=OPEN_AT),
        idle_collapse=_get(tbl, "idle_collapse", float, d.idle_collapse, w, p, lo=0.0, hi=60.0),
        after_run=_get(tbl, "after_run", str, d.after_run, w, p, choices=AFTER_RUN),
        frequent=_get(tbl, "frequent", bool, d.frequent, w, p),
    )


def _unit_floats(tbl: dict, key: str, n: int, where: str, p: _P) -> tuple[float, ...] | None:
    """畫面上的位置（0～1）：``n`` 個數字的 list；沒寫＝None（還沒校正）。"""
    if key not in tbl:
        return None
    v = tbl[key]
    if (not isinstance(v, list) or len(v) != n
            or not all(isinstance(x, (int, float)) and not isinstance(x, bool) and 0 <= x <= 1 for x in v)):
        p.add(f"{where}.{key}", f"要是 {n} 個 0～1 的數字，現在是 {v!r}")
        return None
    return tuple(float(x) for x in v)


def _presence(tbl: dict, p: _P) -> PresenceConfig:
    """[presence]（P1）：手離開、回來；手在忙。"""
    w = "[presence]"
    d = PresenceConfig()
    _unknown(tbl, [f.name for f in fields(PresenceConfig)], w, p)
    zone = _unit_floats(tbl, "face_zone", 4, w, p)
    if zone and not (zone[0] < zone[2] and zone[1] < zone[3]):
        p.add(f"{w}.face_zone", f"要是 [左, 上, 右, 下]（左 < 右、上 < 下），現在是 {list(zone)}")
        zone = None
    line = _get(tbl, "keyboard_line", float, None, w, p, lo=0.0, hi=1.0) if "keyboard_line" in tbl else None
    palm = _get(tbl, "palm", float, None, w, p, lo=0.03, hi=0.8) if "palm" in tbl else None  # 校正寫的（P12）
    return PresenceConfig(
        main_hand=_get(tbl, "main_hand", str, d.main_hand, w, p, choices=MAIN_HANDS),
        disengage=_get(tbl, "disengage", str, d.disengage, w, p, choices=DISENGAGE),
        keep_open=_get(tbl, "keep_open", float, d.keep_open, w, p, lo=0.0, hi=600.0),
        edge_warning=_get(tbl, "edge_warning", bool, d.edge_warning, w, p),
        face_guard=_get(tbl, "face_guard", bool, d.face_guard, w, p),
        face_zone=zone,
        keyboard_line=line,
        palm=palm,
        ignore_far_hands=_get(tbl, "ignore_far_hands", bool, d.ignore_far_hands, w, p),
        pause_in_games=_get(tbl, "pause_in_games", bool, d.pause_in_games, w, p),
    )


def _kits(tbl: dict, p: _P) -> KitsConfig:
    """[kits]（P5）：開了哪幾組、每一組改了什麼。只檢查形狀：**指到不存在的組、不存在的項目不是錯誤**
    （升級時內建的檔少一項、改名，設定檔照樣讀得進來；1.2）——那一層在 :func:`_kit_view`（kits.resolve）。"""
    w = "[kits]"
    enabled = _str_list(tbl, "enabled", w, p)
    for kid in enabled:
        if not KIT_ID_RE.match(kid):
            p.add(f"{w}.enabled", f"組名要是小寫英數字、- 和 _（config/kits/<組>.toml 的檔名），現在是 {kid!r}")
    if len(set(enabled)) != len(enabled):
        p.add(f"{w}.enabled", "同一組寫了兩次")
    choose = _get(tbl, "choose", bool, False, w, p)
    kits: dict[str, KitSettings] = {}
    items: dict[str, dict[str, Any]] = {}
    for key, v in tbl.items():
        if key in ("enabled", "choose"):
            continue
        if not isinstance(v, dict):
            p.add(w, f"不認得的欄位 {key!r}（[kits] 只有 enabled、choose、[kits.<組>]、[kits.item.\"<id>\"]）")
            continue
        if key == "item":
            for aid, over in v.items():
                where = f"{w}.item.{aid!r}"
                if not isinstance(over, dict):
                    p.add(where, "要是一個表格，例如 { label = \"下一首歌\" }")
                    continue
                _unknown(over, ITEM_FIELDS, where, p)
                out: dict[str, Any] = {}
                for f in ITEM_FIELDS:
                    if f in over:
                        kind = bool if f == "confirm" else str
                        out[f] = _get(over, f, kind, None, where, p,
                                      choices=AFTER_RUN if f == "after_run" else None)
                if "color" in out and out["color"] and not COLOR_RE.match(out["color"]):
                    p.add(f"{where}.color", f"要是 #rgb 或 #rrggbb，現在是 {out['color']!r}")
                    out.pop("color")
                if "label" in out and out["label"] is not None and not 0 < len(out["label"].strip()) <= 40:
                    p.add(f"{where}.label", "要是 1～40 字（這是 UI 上的名字）")
                    out.pop("label")
                icon = out.get("icon")
                if icon and (not IMG_ICON_RE.match(icon) if icon.startswith("img:") else len(icon) > 24):
                    p.add(f"{where}.icon", "要是一個 emoji、內建圖示名稱，或設定畫面上傳的圖（img:…）")
                    out.pop("icon")
                items[aid] = {k: x for k, x in out.items() if x is not None}
            continue
        where = f"{w}.{key}"
        if not KIT_ID_RE.match(key):
            p.add(where, "組名要是小寫英數字、- 和 _")
            continue
        options = KIT_OPTIONS.get(key, {})
        _unknown(v, KIT_FIELDS + tuple(options), where, p)
        kits[key] = KitSettings(
            hide=_str_list(v, "hide", where, p), extra=_str_list(v, "extra", where, p),
            order=_str_list(v, "order", where, p), show=_str_list(v, "show", where, p),
            options={k: _get(v, k, kind, None, where, p) for k, kind in options.items() if k in v},
        )
    return KitsConfig(enabled=enabled, kits=kits, items=items, choose=choose)


def _kit_view(data: dict, actions: dict[str, Action], kits: KitsConfig
              ) -> tuple[dict, dict[str, Action], dict[str, Action], KitsConfig]:
    """（P5）內建工具組 × 你的設定：**在檢查參照之前**整理 ``kit.*``（改名的換、指到沒有的或沒開那一組的球拿掉，
    不是錯誤）、算出每一組現在的樣子。回傳（data、你的動作、內建動作＋工具組、kits）；細節在 ``kits.resolve``。"""
    from .kits import resolve

    return resolve(data, actions, kits)


def _hotkeys(tbl: dict, all_actions: dict, p: _P, data: dict | None = None, app: AppSettings | None = None,
             air_mouse: AirMouseConfig | None = None) -> tuple[HotkeysConfig, AppSettings, AirMouseConfig]:
    """[hotkeys]（P10）：動作 id（或 ``lab.air_mouse``）→ 全域快捷鍵，**全域快捷鍵的唯一一張表**（gesture_toy/controls.py）。

    - 舊的 ``[app] summon_hotkey``、``[air_mouse] hotkey`` 照讀：它們是 ``ui.toggle``、``lab.air_mouse`` 那兩格；
      兩邊都寫而且不一樣＝錯誤（說留哪一個）。回傳的 ``app``／``air_mouse`` 那兩個欄位換成生效的那一組（runtime 照舊用它們註冊）。
    - 整張表（含舊的兩格、預設）不能有兩格是同一組鍵。新寫的（``[hotkeys]`` 裡的）另外要過 ``controls.keys_problem``：
      剛好一個主鍵、不能是會吃掉打字的單鍵、不是 Windows 保留的、不是那個動作自己送的鍵（舊的兩格不查：0.3.0 的設定檔照樣讀得進來）。
    """
    w = "[hotkeys]"
    app = app or AppSettings()
    air_mouse = air_mouse or AirMouseConfig()
    out: dict[str, tuple[str, ...]] = {}
    for aid, raw in flatten_bindings(tbl).items():
        where = f"{w}.{aid!r}"
        if aid not in all_actions and aid not in HOTKEY_TARGETS:
            p.add(where, f"沒有 id 是 {aid!r} 的動作")
            continue
        if not isinstance(raw, list) or not all(isinstance(x, str) for x in raw):
            p.add(where, f"要是按鍵的 list（例如 [\"ctrl\", \"alt\", \"space\"]；空的＝不設），現在是 {raw!r}")
            continue
        n = len(p)
        keys = _keys(tuple(raw), where, p, allow_empty=True)
        if len(p) == n:
            why = controlsmod.keys_problem(keys, all_actions.get(aid))
            if why:
                p.add(where, why)
        out[aid] = keys
    # 舊的兩格：[hotkeys] 寫了就用它（舊的也寫了而且不一樣＝錯誤）；沒寫就用舊的（或預設）
    data = data or {}
    table: dict[str, tuple[str, ...]] = {}
    source: dict[str, str] = {}
    at: dict[str, str] = {}  # 錯誤寫在哪一行（設定檔裡真的寫了它的那一行）
    for target, (sec, key) in controlsmod.LEGACY.items():
        written = isinstance(data.get(sec), dict) and key in data[sec]
        legacy = app.summon_hotkey if target == "ui.toggle" else air_mouse.hotkey
        if target in out:
            if written and set(legacy) != set(out[target]):
                p.add(f"[{sec}].{key}", f"跟 [hotkeys].\"{target}\" 都寫了、而且不一樣（{controlsmod.shown(legacy) or '空的'}"
                      f"／{controlsmod.shown(out[target]) or '空的'}）：留一個就好——建議拿掉 [{sec}] 的 {key}"
                      "（設定畫面改快捷鍵都寫在 [hotkeys]）")
            table[target], source[target], at[target] = out[target], "[hotkeys]", f"{w}.{target!r}"
        elif written:
            table[target], source[target], at[target] = tuple(legacy), f"[{sec}] {key}", f"[{sec}].{key}"
        else:
            table[target], source[target], at[target] = tuple(legacy), "預設", "預設"
    for aid, keys in out.items():
        if aid not in table:
            table[aid], source[aid], at[aid] = keys, "[hotkeys]", f"{w}.{aid!r}"
    # 整張表：一組鍵只能做一件事
    seen: dict[frozenset, str] = {}
    for target, keys in table.items():
        k = frozenset(keys)
        if keys and k in seen:
            other = seen[k]
            label = controlsmod.TARGET_LABELS.get(other) or (all_actions[other].label if other in all_actions else other)
            p.add(at[target], f"跟「{label}」（{at[other]}）是同一組 {controlsmod.shown(keys)}：一組全域快捷鍵只能做一件事，換一組")
        elif keys:
            seen[k] = target
    import dataclasses

    app = dataclasses.replace(app, summon_hotkey=table["ui.toggle"])
    air_mouse = dataclasses.replace(air_mouse, hotkey=table["lab.air_mouse"])
    return HotkeysConfig(keys=out, table=table, source=source), app, air_mouse


def _privacy(tbl: dict, p: _P) -> PrivacyConfig:
    """[privacy]（P11）。"""
    w = "[privacy]"
    d = PrivacyConfig()
    _unknown(tbl, [f.name for f in fields(PrivacyConfig)], w, p)
    return PrivacyConfig(
        history=_get(tbl, "history", str, d.history, w, p, choices=HISTORY_MODES),
        history_size=_get(tbl, "history_size", int, d.history_size, w, p, choices=HISTORY_SIZES),
        show_recent=_get(tbl, "show_recent", bool, d.show_recent, w, p),
        log_actions=_get(tbl, "log_actions", bool, d.log_actions, w, p),
        usage=_get(tbl, "usage", bool, d.usage, w, p),
    )


def _lock(tbl: dict, p: _P) -> LockConfig:
    """[lock]（0.5 才有作用；0.4.0 只留位置）。"""
    w = "[lock]"
    d = LockConfig()
    _unknown(tbl, [f.name for f in fields(LockConfig)], w, p)
    scope = _str_list(tbl, "scope", w, p, d.scope)
    for s in scope:
        if s not in LOCK_SCOPES:
            p.add(f"{w}.scope", f"只能是 {' | '.join(LOCK_SCOPES)}，現在是 {s!r}")
            scope = d.scope
            break
    return LockConfig(auto_lock=_get(tbl, "auto_lock", float, d.auto_lock, w, p, lo=0.0, hi=240.0), scope=scope)


def _quick(tbl: dict, all_actions: dict, p: _P) -> QuickConfig:
    """[quick]（快選環，Should）：格子 → 動作 id。有後果的動作不能放進來是做快選環那一包加的檢查。"""
    w = "[quick]"
    _unknown(tbl, ("enabled", "down") + QUICK_SLOTS, w, p)
    slots: dict[str, str] = {}
    for slot in QUICK_SLOTS:
        aid = _get(tbl, slot, str, "", w, p)
        if aid and aid not in all_actions:
            p.add(f"{w}.{slot}", f"沒有 id 是 {aid!r} 的動作")
        elif aid:
            slots[slot] = aid
    if "down" in tbl:
        p.add(f"{w}.down", "down 固定是「收起／取消」，不能放動作")
    return QuickConfig(enabled=_get(tbl, "enabled", bool, False, w, p), slots=slots)


GESTURE_SUBTABLES = ("bindings", "params")  # [gestures] 底下的兩張表：綁定、逐個手勢的參數


def _detector(tbl: dict, p: _P) -> DetectorConfig:
    """[gestures] 的數字。``sensitivity``（easy｜normal｜strict）先決定滑動那幾個數字的預設，逐個寫的再蓋過去。"""
    known = [f.name for f in fields(DetectorConfig)]
    _unknown({k: v for k, v in tbl.items() if k not in GESTURE_SUBTABLES}, known, "[gestures]", p)
    level = _get(tbl, "sensitivity", str, DEFAULT_SENSITIVITY, "[gestures]", p, choices=SENSITIVITIES)
    d = DetectorConfig.preset(level)
    kwargs: dict[str, Any] = {"sensitivity": level}
    for f in fields(DetectorConfig):
        if f.name == "sensitivity":
            continue
        default = getattr(d, f.name)
        kind = bool if isinstance(default, bool) else float
        lo, hi = DetectorConfig.LIMITS.get(f.name, (None, None))
        kwargs[f.name] = _get(tbl, f.name, kind, default, "[gestures]", p, lo=lo, hi=hi)
    return DetectorConfig(**kwargs)


def _action(i: int, tbl: Any, p: _P) -> Action | None:
    where = f"[[actions]] 第 {i + 1} 個"
    if not isinstance(tbl, dict):
        p.add(where, "要是一個表格")
        return None
    aid = tbl.get("id")
    if not isinstance(aid, str) or not ID_RE.match(aid):
        p.add(where, f"id 要是小寫英數字與 - _ .（最多 64 字），現在是 {aid!r}")
        return None
    where = f"[[actions]] id={aid!r}"
    if aid.startswith(RESERVED_PREFIXES):
        p.add(where, "、".join(RESERVED_PREFIXES) + " 開頭是保留給內建動作的（ui.show、media.play_pause、內建工具組的 kit.…）")
        return None
    atype = tbl.get("type")
    if atype not in USER_TYPES:
        hint = difflib.get_close_matches(str(atype), USER_TYPES, n=1)
        p.add(where, f"type 只能是 {' | '.join(USER_TYPES)}，現在是 {atype!r}"
              + (f"（是不是 {hint[0]!r}？）" if hint else ""))
        return None
    _unknown(tbl, COMMON_FIELDS + TYPE_FIELDS[atype], where, p)

    label = _get(tbl, "label", str, "", where, p)
    if not label.strip():
        p.add(where, "label 不能是空的（這是 UI 上的名字）")
    elif len(label) > 40:
        p.add(where, "label 太長（最多 40 字）")
    color = _get(tbl, "color", str, "", where, p)
    if color and not COLOR_RE.match(color):
        p.add(f"{where}.color", f"要是 #rgb 或 #rrggbb，現在是 {color!r}")
        color = ""
    icon = _get(tbl, "icon", str, "", where, p)
    if icon.startswith("img:"):
        if not IMG_ICON_RE.match(icon):
            p.add(f"{where}.icon", f"自己的圖要用設定畫面上傳（img:<16 位雜湊>.png），現在是 {icon!r}")
            icon = ""
    elif len(icon) > 24:
        p.add(f"{where}.icon", "太長（一個 emoji 或內建圖示名稱）")
        icon = ""
    common = dict(
        id=aid, type=atype, label=label, icon=icon, color=color,
        category=_get(tbl, "category", str, "", where, p),
        hint=_get(tbl, "hint", str, "", where, p),
        # v0.4.0（P0 讀進來）：執行之後、不進紀錄、鎖（0.5）
        after_run=_get(tbl, "after_run", str, "auto", where, p, choices=AFTER_RUN),
        no_history=_get(tbl, "no_history", bool, False, where, p),
        locked=_get(tbl, "locked", bool, False, where, p),
    )

    if atype == "hotkey":
        keys = _keys(_str_list(tbl, "keys", where, p), f"{where}.keys", p)
        return Action(**common, keys=keys, hide_first=_get(tbl, "hide_first", bool, False, where, p))
    if atype == "command":
        argv = _str_list(tbl, "argv", where, p)
        if len(argv) > MAX_ARGS or any(len(a) > MAX_TEXT for a in argv):
            p.add(f"{where}.argv", f"太長（最多 {MAX_ARGS} 格、每格 {MAX_TEXT} 字）")
            argv = ()
        if not argv:
            p.add(f"{where}.argv", "必填，例如 [\"git\", \"status\"]")
        elif not argv[0].strip():
            p.add(f"{where}.argv", "第一個（程式名稱）不能是空的")
        encoding = _get(tbl, "encoding", str, "utf-8", where, p)
        try:
            codecs.lookup(encoding)
        except LookupError:
            p.add(f"{where}.encoding", f"不認得的編碼 {encoding!r}")
            encoding = "utf-8"
        cwd = _get(tbl, "cwd", str, "", where, p) or None
        return Action(
            **common, argv=argv, cwd=cwd,
            mode=_get(tbl, "mode", str, "capture", where, p, choices=COMMAND_MODES),
            timeout=_get(tbl, "timeout", float, 15.0, where, p, lo=1.0, hi=600.0),
            encoding=encoding,
        )
    if atype == "url":
        url = _get(tbl, "url", str, "", where, p)
        if len(url) > MAX_TEXT:
            p.add(f"{where}.url", f"太長（最多 {MAX_TEXT} 字）")
            url = ""
        m = SCHEME_RE.match(url)
        if not m:
            p.add(f"{where}.url", f"要是完整網址（https://…），現在是 {url!r}")
        elif m.group(1).lower() in BLOCKED_SCHEMES:
            p.add(f"{where}.url", f"不接受 {m.group(1)}: 網址（檔案請用 type = \"open\"）")
        browser = _get(tbl, "browser", str, "default", where, p, choices=browsermod.URL_BROWSERS)
        profile = _get(tbl, "profile", str, "", where, p)
        private = _get(tbl, "private", bool, False, where, p)
        if browser == "default" and (profile or private):
            what = " 和 ".join(k for k, v in (("profile", profile), ("private", private)) if v)
            p.add(f"{where}.browser", f"用了 {what} 就要寫明 browser = \"chrome\" | \"edge\" | \"firefox\""
                  "（系統預設的瀏覽器沒辦法指定帳號或無痕）")
        if profile and not browsermod.valid_profile(profile):
            p.add(f"{where}.profile", f"不合格的名字 {profile!r}：英數、中文、空白與 . ( ) + - _，最多 64 字，"
                  "不能用 - 或 . 開頭（Chrome／Edge 寫資料夾名，例如 \"Profile 1\"；"
                  "python -m gesture_toy --list-profiles 會列出來）")
            profile = ""
        if browser != "default" and m and m.group(1).lower() not in ("http", "https"):
            p.add(f"{where}.url", f"指定了 browser 就只能開 http:// 或 https:// 網址，現在是 {url!r}")
        return Action(**common, url=url, browser=browser, profile=profile, private=private)
    if atype == "open":
        path = _get(tbl, "path", str, "", where, p)
        if not path.strip():
            p.add(f"{where}.path", "必填（檔案、資料夾或程式的路徑）")
        elif len(path) > MAX_TEXT:
            p.add(f"{where}.path", f"太長（最多 {MAX_TEXT} 字）")
        elif is_files_ref(path) and files_ref_problem(path):  # 我的東西（P9）：一定在 files/ 裡、沒有 ..、檔名乾淨
            p.add(f"{where}.path", files_ref_problem(path))
        source = _get(tbl, "source", str, "", where, p)
        if len(source) > MAX_TEXT:
            p.add(f"{where}.source", f"太長（最多 {MAX_TEXT} 字）")
            source = ""
        return Action(**common, path=path, source=source)
    # menu：可以是空的（剛新增的球、還沒放東西），畫面上會寫「還沒有項目」
    items = _str_list(tbl, "items", where, p)
    if len(items) > MAX_ITEMS:
        p.add(f"{where}.items", f"太多了（最多 {MAX_ITEMS} 項；分成幾個子選單吧）")
    if len(set(items)) != len(items):
        p.add(f"{where}.items", "同一個項目放了兩次")
    if aid in items:
        p.add(f"{where}.items", "選單不能包含自己")
    return Action(**common, items=items)


def from_dict(data: dict, source: Path | None = None) -> Config:
    p = _P()
    _unknown(data, TOP_LEVEL, "設定檔最上層", p)

    def section(name: str) -> dict:
        v = data.get(name, {})
        if not isinstance(v, dict):
            p.add(f"[{name}]", "要是一個表格")
            return {}
        return v

    app = _app(section("app"), p)
    camera = _camera(section("camera"), p)
    gest = section("gestures")
    detector = _detector(gest, p)
    navigation = _navigation(section("navigation"), p)
    air_mouse = _air_mouse(section("air_mouse"), p)
    media = _media(section("media"), p)

    actions: dict[str, Action] = {}
    raw_actions = data.get("actions", [])
    if not isinstance(raw_actions, list):
        p.add("[[actions]]", "要用 [[actions]] 寫成一串")
        raw_actions = []
    if len(raw_actions) > MAX_ACTIONS:
        p.add("[[actions]]", f"動作太多了（最多 {MAX_ACTIONS} 個）")
        raw_actions = raw_actions[:MAX_ACTIONS]
    for i, tbl in enumerate(raw_actions):
        a = _action(i, tbl, p)
        if a is None:
            continue
        if a.id in actions:
            p.add(f"[[actions]] id={a.id!r}", "id 重複了")
            continue
        actions[a.id] = a
    # v0.4.0（P5）：內建工具組。指到已經沒有的 kit.* 不算錯（升級不能壞）：先整理、再檢查下面每一個參照
    kits = _kits(section("kits"), p)
    data, actions, builtins, kits = _kit_view(data, actions, kits)
    gest = section("gestures")
    all_actions = {**actions, **builtins}

    for a in actions.values():
        if a.type == "menu":
            for item in a.items:
                if item not in all_actions:
                    p.add(f"[[actions]] id={a.id!r}.items", f"沒有 id 是 {item!r} 的動作")

    bindings = _bindings(gest.get("bindings", {}), all_actions, p)
    gesture_params = _gesture_params(gest.get("params", {}), p)

    box_tbl = section("gesture_box")
    _unknown(box_tbl, ("menu",), "[gesture_box]", p)
    box = GestureBoxSettings(menu=_get(box_tbl, "menu", str, "", "[gesture_box]", p))
    if box.menu and (box.menu not in all_actions or all_actions[box.menu].type != "menu"):
        p.add("[gesture_box].menu", f"要是一個選單（type = \"menu\"）的 id，現在是 {box.menu!r}")

    launcher_tbl = section("launcher")
    _unknown(launcher_tbl, ("items",) + tuple(f.name for f in fields(LauncherOptions)), "[launcher]", p)
    launcher_opts = _launcher_opts(launcher_tbl, p)
    if "items" in launcher_tbl:
        launcher = _str_list(launcher_tbl, "items", "[launcher]", p)
        for item in launcher:
            if item not in all_actions:
                p.add("[launcher].items", f"沒有 id 是 {item!r} 的動作")
    else:
        in_menus = {i for a in actions.values() if a.type == "menu" for i in a.items}
        launcher = tuple(aid for aid in actions if aid not in in_menus)

    # v0.4.0 的空殼（P0）
    presence = _presence(section("presence"), p)
    # [hotkeys]＝全域快捷鍵的唯一一張表（P10）：舊的 [app] summon_hotkey、[air_mouse] hotkey 是它的兩格、重複也在那裡查；
    # 那兩個欄位換成生效的那一組，runtime 照舊用它們註冊（[kits] 在上面、檢查參照之前就讀了：P5 的 _kit_view）
    hotkeys, app, air_mouse = _hotkeys(section("hotkeys"), all_actions, p, data, app, air_mouse)
    privacy = _privacy(section("privacy"), p)
    lock = _lock(section("lock"), p)
    quick = _quick(section("quick"), all_actions, p)

    if p:
        raise ConfigError(list(p), source)
    return Config(app=app, camera=camera, detector=detector, bindings=bindings,
                  actions=all_actions, launcher=launcher, source=source, gesture_box=box,
                  gesture_params=gesture_params, navigation=navigation, air_mouse=air_mouse, media=media,
                  launcher_opts=launcher_opts, presence=presence, kits=kits, hotkeys=hotkeys, privacy=privacy,
                  lock=lock, quick=quick)


def _bindings(raw: Any, all_actions: dict[str, Action], p: _P) -> dict[str, str]:
    """[gestures.bindings]：手勢 → 動作 id。key 一律換成正式名稱（舊名字 swipe_up → motion.swipe_up）。"""
    out: dict[str, str] = {}
    if not isinstance(raw, dict):
        p.add("[gestures.bindings]", "要是一個表格，例如 \"motion.swipe_up\" = \"ui.show\"")
        return out
    written: dict[str, str] = {}  # 正式名稱 → 設定檔裡寫的那個 key（抓「新舊名字都寫了」）
    for g, aid in flatten_bindings(raw).items():
        why = registry.why_not(g)
        if why == "不認得這個手勢":
            hint = difflib.get_close_matches(g, registry.binding_keys(), n=1)
            p.add("[gestures.bindings]", f"不認得的手勢 {g!r}（設定畫面的「手勢」列出全部；"
                  "單手的手勢前面可以加 left. 或 right.；自己錄的寫 custom.<id>）"
                  + (f"（是不是 {hint[0]!r}？）" if hint else ""))
            continue
        if why:
            p.add(f"[gestures.bindings].{g}", why)
            continue
        if not isinstance(aid, str) or aid not in all_actions:
            p.add(f"[gestures.bindings].{g}", f"沒有 id 是 {aid!r} 的動作")
            continue
        key = registry.canonical_key(g)
        if key in written:
            old = next(k for k in (g, written[key]) if k != key)
            p.add(f"[gestures.bindings].{g}", f"跟 {written[key]!r} 是同一個手勢（{old!r} 是舊名字），只能留一個")
            continue
        written[key] = g
        out[key] = aid
    return out


def _gesture_params(raw: Any, p: _P) -> dict[str, dict[str, float]]:
    """[gestures.params]：逐個手勢的參數，例如 ``"pose.fist" = { hold = 1.0 }``。檢查交給手勢庫（validate_overrides）。"""
    from .gestures.library import validate_overrides

    if not isinstance(raw, dict):
        p.add("[gestures.params]", "要是一個表格，例如 \"pose.fist\" = { hold = 1.0 }")
        return {}
    out: dict[str, dict[str, float]] = {}
    for path, v in flatten_bindings(raw).items():  # "pose.fist.hold" → ("pose.fist", "hold")
        gid, _, key = path.rpartition(".")
        if not gid:
            p.add("[gestures.params]", f"{path!r} 要寫成 \"手勢 id\" = {{ 參數 = 值 }}")
            continue
        gid = registry.canonical(gid)
        if gid.startswith(registry.CUSTOM_PREFIX) and not registry.is_custom(gid):
            p.add("[gestures.params]", f"自訂手勢的 id 只能用小寫英數字、- 和 _：{gid!r}")
            continue
        out.setdefault(gid, {})[key] = v
    problems = validate_overrides(out)
    for problem in problems:
        p.add("[gestures.params]", problem)
    if problems:
        return {}
    return {gid: {k: float(v) for k, v in t.items()} for gid, t in out.items()}


def expand_path(raw: str) -> str:
    """``~``、``%USERPROFILE%``／``$HOME`` 展開，斜線方向整理成這台機器的樣子。

    ``@files/<資料夾>/<檔名>``＝我的東西（P9）：解析到 ``paths.files_dir()`` 裡（跑出去＝``ValueError``，驗證器先擋了）。"""
    if is_files_ref(raw):
        return str(resolve_files_ref(raw))
    return os.path.normpath(os.path.expandvars(os.path.expanduser(raw)))
