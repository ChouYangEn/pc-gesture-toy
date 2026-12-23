"""媒體控制：控制哪一個播放器、怎麼下指令、做不到的時候退到哪裡。

一個指令（``play_pause``、``seek_forward``、``faster``…）照這個順序試，第一個成功的就停：

1. **Windows 的媒體控制**（後端：``platform/media_smtc.py``）：播放器自己說它能做的（``Caps``），直接下指令。
   不用切視窗、Chrome 在背景也行。
2. **退回快捷鍵**（``[media] fallback_keys``，預設關、可以只開某幾個動作）：短暫把那個程式的視窗叫到前景、
   按它自己的快捷鍵（``media/apps.py`` 寫死的；YouTube 的 K／J／L、Shift + > …）、再把原本的視窗叫回來。
   一定真的在前景才按；結果訊息寫明「用快捷鍵」。
3. **系統的媒體鍵**（播放／暫停、上下一首）：只在「自動」時用——媒體鍵只會到 Windows 認為「現在的」那個播放器，
   固定控制某一個（例如 Spotify）時送出去可能會停到別的。

控制哪一個（target）：``auto``＝正在播的那一個（好幾個在播就用 Windows 認為「現在的」，再來是最近在播的）；
固定的話寫 app id 或 apps.py 的名字（``vlc``）。``media.target_next`` 與畫面上的切換只在這次啟動有效，
設定檔的 ``[media] target`` 才是開機的預設。

「有沒有在播」（``indicator``）：右邊那一排裡的媒體球（``media_orbs``：選項裡有媒體動作或媒體鍵的選單）
在播的時候會動、暫停時顯示暫停——狀態跟著 WinRT 的事件推給網頁（``{"type": "media"}``），不輪詢。

這裡不碰平台：後端與 ``AppWindows``（``platform/appwindows.py``）都是傳進來的，測試用假的。
"""

from __future__ import annotations

import hashlib
import logging
import threading
import time
from dataclasses import asdict, dataclass
from typing import Any, Callable, Sequence

from ..platform import keys as keymod
from . import apps
from .apps import AppSpec, KeyPlan
from .common import (AUTO, KEY_OPS, MEDIA_KEYS, OPS, RATE_LIMITS, SKIP_OP, SOUND_OPS, SOUND_VALUE_OPS, VALUE_OPS,
                     MediaBackend, MediaConfig, MediaError, SessionInfo)

log = logging.getLogger(__name__)

OP_LABEL = {
    "play_pause": "播放／暫停", "next": "下一首", "prev": "上一首", "seek_back": "倒退", "seek_forward": "快轉",
    "faster": "加速", "slower": "減速", "speed_reset": "正常速度", "seek_to": "跳到", "rate": "改速度",
    "target_next": "換控制的播放器", "press_skip": "按「略過」",
}
FOCUS_SETTLE = 0.08   # 叫到前景後等一下再按（瀏覽器要把焦點交給網頁）
KEY_GAP = 0.04        # 連按之間
RETURN_DELAY = 0.05   # 按完等一下再切回去
SITE_CACHE = 2.0      # 「Chrome 有沒有開著 YouTube」記幾秒（只影響名字）
AUTO_NAME = "自動（正在播的）"
INDICATORS = ("playing", "paused", "none")


class MediaMenus(list):
    """:func:`media_orbs` 的結果：媒體球的 id（就是一個 list），順便帶這一份設定裡跟卡片有關、但不在 ``[media]`` 的選項——
    ``thumbnail``（``[kits.media] thumbnail``，預設 True）。runtime 每次算狀態時用整份設定叫 :func:`media_orbs`
    （它只在這裡把整份設定交給媒體控制），所以這個選項跟著設定檔即時生效、不用另外接線。"""

    thumbnail: bool = True
# 算「媒體球」的時候，這些媒體鍵的快捷鍵也算媒體動作（預設的「媒體」球裡是這種）
MEDIA_KEY_NAMES = frozenset({"playpause", "nexttrack", "prevtrack", "mediastop"})


@dataclass
class MediaResult:
    """一個媒體（或聲音）動作的結果。``skipped``＝**沒送出**（契約 4.3：播放器不支援、沒有在播的、找不到視窗、
    讀不到麥克風…——故意不送、說為什麼，不是錯誤；一定跟 ``ok=False`` 一起）。"""

    ok: bool
    op: str
    message: str
    via: str = "none"   # smtc｜keys｜media_key｜uia｜audio｜none
    target: str = ""
    skipped: bool = False

    def public(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Target:
    id: str                         # app id（Windows 給的）或 apps.py 的名字（只找得到視窗的，例如 vlc）
    name: str
    spec: AppSpec | None
    session: SessionInfo | None
    pinned: bool


def clock_text(seconds: float | None) -> str:
    if seconds is None:
        return ""
    s = int(round(seconds))
    h, rest = divmod(s, 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


KEY_TEXT = {"period": ".", "comma": ",", "lbracket": "[", "rbracket": "]", "equal": "="}


def keys_text(presses: Sequence[tuple[str, ...]]) -> str:
    if not presses:
        return ""
    shown = " + ".join(KEY_TEXT.get(k) or keymod.display(k) for k in presses[0])
    return shown + (f" ×{len(presses)}" if len(presses) > 1 else "")


def sniff_image(data: bytes) -> str | None:
    """縮圖是哪種圖（看檔頭，不信播放器說的）；不是認得的圖回 None。"""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if data.startswith(b"BM"):
        return "image/bmp"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def is_media_action(a) -> bool:
    """一個動作是不是「媒體的」：內建的 media.*，或送媒體鍵的快捷鍵。聲音（``sound.*``：音量、麥克風）不算——
    只放了聲音的選單不是媒體球（不會有「正在播放」的記號）。"""
    if a is None:
        return False
    if a.type == "media":
        return a.op not in SOUND_OPS
    return a.type == "hotkey" and any(k in MEDIA_KEY_NAMES for k in a.keys)


def media_orbs(cfg) -> MediaMenus:
    """右邊那一排裡哪些球是「媒體球」：選項裡（含下一層）有媒體動作的選單。不認 id，只看裡面放什麼，
    所以自己做的媒體球、改了名字的「媒體」、內建工具組的 ``kit.media`` 都算。另外帶 ``[kits.media] thumbnail``（:class:`MediaMenus`）。"""
    out = MediaMenus()
    kits = getattr(cfg, "kits", None)
    if kits is not None and hasattr(kits, "option"):
        out.thumbnail = bool(kits.option("media", "thumbnail", True))
    for aid in cfg.launcher:
        a = cfg.actions.get(aid)
        if a is None or a.type != "menu":
            continue
        items = [cfg.actions.get(i) for i in a.items]
        nested = [cfg.actions.get(j) for m in items if m is not None and m.type == "menu" for j in m.items]
        if any(is_media_action(x) for x in items + nested):
            out.append(aid)
    return out


def indicator(sessions: Sequence[SessionInfo]) -> str:
    """球上顯示什麼：有任何一個在播＝playing；有播放器但都停著＝paused；什麼都沒有＝none。"""
    if any(s.status == "playing" for s in sessions):
        return "playing"
    if any(s.status in ("paused", "changing") for s in sessions):
        return "paused"
    return "none"


class MediaController:
    def __init__(self, backend: MediaBackend, windows, config: MediaConfig, *,
                 send_media_key: Callable[[Sequence[str]], None] | None = None,
                 publish: Callable[[dict], None] | None = None,
                 listening: Callable[[], bool] | None = None,
                 media_menus: Callable[[], list[str]] | None = None,
                 sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic,
                 debounce: float = 0.25) -> None:
        self.backend = backend
        self.windows = windows
        self.config = config
        self.send_media_key = send_media_key
        self.publish = publish
        self.listening = listening
        self.media_menus = media_menus
        self.sleep = sleep
        self.clock = clock
        self.debounce = debounce
        self._lock = threading.RLock()
        self._keys_lock = threading.Lock()
        self._override: str | None = None          # 畫面／media.target_next 換的（這次啟動有效）
        self._last_playing: dict[str, float] = {}  # app id → 最後一次看到它在播的時間
        self._last: list[SessionInfo] = []
        self._error = ""
        self._failed = False                       # 上一次問 Windows 失敗（逾時…）：_error 是錯誤，不是「做不到」
        self._site: dict[str, tuple[float, bool]] = {}
        self._timer: threading.Timer | None = None
        self._closed = False
        self.skip = None  # media/skip.SkipPresser：按 YouTube 自己的「略過」（make() 接上）
        self.sound = None  # media/sound.SoundControl：系統音量、喇叭與麥克風靜音（make() 接上；sound.* 內建動作）
        backend.set_listener(self._on_change)

    # ---------------------------------------------------------------- 設定
    @property
    def target_setting(self) -> str:
        return self._override if self._override is not None else self.config.target

    def set_config(self, config: MediaConfig) -> None:
        with self._lock:
            if config.target != self.config.target:
                self._override = None  # 設定檔換了目標：照新的
            self.config = config
        if self.skip is not None:
            self.skip.configure(config)
        self._schedule()

    # ---------------------------------------------------------------- 看
    def _refresh(self) -> list[SessionInfo]:
        ok, why = self.backend.available()
        if not ok:
            self._error, self._failed = why, False
            return []
        try:
            found = self.backend.sessions()
        except MediaError as exc:
            self._error, self._failed = str(exc), True
            return list(self._last)  # Windows 一時沒回應：先用上一次看到的
        now = self.clock()
        with self._lock:
            self._error, self._failed = "", False
            self._last = found
            for s in found:
                if s.status == "playing":
                    self._last_playing[s.app_id] = now
        return found

    def _site_open(self, spec: AppSpec | None) -> bool:
        """瀏覽器現在的分頁是不是那個網站（只影響名字；按快捷鍵前另外再找一次視窗）。"""
        if spec is None or not spec.site or self.windows is None:
            return False
        now = self.clock()
        hit = self._site.get(spec.key)
        if hit is not None and now - hit[0] < SITE_CACHE:
            return hit[1]
        try:
            found = self.windows.find(spec.exes, (spec.site,)) is not None
        except Exception:  # noqa: BLE001 — 名字而已
            found = False
        self._site[spec.key] = (now, found)
        return found

    def name_of(self, app_id: str) -> str:
        return apps.friendly(app_id, self._site_open(apps.match(app_id)))

    def _auto(self, sessions: list[SessionInfo]) -> SessionInfo | None:
        playing = [s for s in sessions if s.status == "playing"]
        if playing:
            cur = next((s for s in playing if s.current), None)
            return cur or max(playing, key=lambda s: self._last_playing.get(s.app_id, 0.0))
        if not sessions:
            return None
        return max(sessions, key=lambda s: (self._last_playing.get(s.app_id, -1.0), s.current))

    def _keys_ops(self) -> tuple[str, ...]:
        return tuple(op for op in self.config.fallback_keys if op in KEY_OPS)

    def _window_only(self, sessions: list[SessionInfo]) -> list[Target]:
        """沒有註冊到 Windows 的媒體控制、但有快捷鍵可以按的播放器（例如 VLC 3）：開了退回快捷鍵才列出來。"""
        if not self._keys_ops() or self.windows is None:
            return []
        have = {apps.match(s.app_id) for s in sessions}
        out = []
        for spec in apps.APPS:
            if spec.keys and not spec.site and spec.exes and spec not in have:
                try:
                    w = self.windows.find(spec.exes)
                except Exception:  # noqa: BLE001
                    w = None
                if w is not None:
                    out.append(Target(spec.key, spec.name, spec, None, False))
        return out

    def _resolve(self, sessions: list[SessionInfo]) -> Target | None:
        setting = self.target_setting
        if setting == AUTO:
            s = self._auto(sessions)
            if s is None:
                return None
            return Target(s.app_id, self.name_of(s.app_id), apps.match(s.app_id), s, False)
        low = setting.lower()
        s = next((x for x in sessions if x.app_id.lower() == low), None)
        spec = apps.match(setting)
        if s is None and low in apps.BY_KEY:
            spec = apps.BY_KEY[low]
            s = next((x for x in sessions if apps.match(x.app_id) is spec), None)
        if s is not None:
            return Target(s.app_id, self.name_of(s.app_id), apps.match(s.app_id), s, True)
        name = spec.name if spec is not None and low in apps.BY_KEY else apps.friendly(setting)
        return Target(setting, name, spec, None, True)

    def choices(self, sessions: list[SessionInfo] | None = None) -> list[dict[str, str]]:
        """可以選的控制目標：自動、每個播放器、只找得到視窗的。"""
        sessions = self._refresh() if sessions is None else sessions
        out = [{"id": AUTO, "name": AUTO_NAME, "source": "auto"}]
        out += [{"id": s.app_id, "name": self.name_of(s.app_id), "source": "smtc"} for s in sessions]
        out += [{"id": t.id, "name": t.name, "source": "window"} for t in self._window_only(sessions)]
        setting = self.target_setting
        if not any(c["id"].lower() == setting.lower() for c in out):
            t = self._resolve(sessions)  # 固定的那一個不在了：還是列著（寫「沒有在播放」），才換得回來
            if t is not None:
                out.append({"id": t.id, "name": t.name, "source": "missing"})
        return out

    # ---------------------------------------------------------------- 換控制的播放器
    def set_target(self, target: str) -> dict[str, Any]:
        """``auto``、清單上的一個、或 apps.py 的名字。只在這次啟動有效。"""
        if not isinstance(target, str) or not target:
            raise MediaError("要選一個播放器")
        ids = {c["id"].lower(): c["id"] for c in self.choices()}
        low = target.lower()
        if low not in ids and low not in apps.BY_KEY and target != self.config.target:
            raise MediaError(f"現在沒有這個播放器：{target}")
        chosen = ids.get(low, target)
        with self._lock:
            self._override = None if chosen == self.config.target else chosen
        log.info("媒體控制改成控制 %s", chosen)
        self._schedule(0.0)
        return self.snapshot()

    def cycle_target(self) -> MediaResult:
        sessions = self._refresh()
        ids = [c["id"] for c in self.choices(sessions) if c["source"] != "missing"]
        real = ids[1:]
        if not real or (len(real) == 1 and self.target_setting == AUTO):
            only = f"只有「{self.name_of(real[0])}」一個播放器，" if real else ""
            return MediaResult(False, "target_next", f"{only}現在沒有別的播放器可以換", target=AUTO_NAME, skipped=True)
        low = [i.lower() for i in ids]
        setting = self.target_setting.lower()
        i = low.index(setting) if setting in low else 0
        nxt = ids[(i + 1) % len(ids)]
        with self._lock:
            self._override = None if nxt == self.config.target else nxt
        t = self._resolve(sessions)
        name = AUTO_NAME if nxt == AUTO else (t.name if t else nxt)
        self._schedule(0.0)
        return MediaResult(True, "target_next", f"現在控制：{name}", target=name)

    # ---------------------------------------------------------------- 做
    def run(self, op: str, value: float | None = None, source: str = "ui") -> MediaResult:
        if op in SOUND_OPS or op in SOUND_VALUE_OPS:
            # 聲音（sound.*、卡片的音量與兩顆靜音）：不是播放器的指令，交給 media/sound.py（做完推一次新的狀態）
            if self.sound is None:
                return MediaResult(False, op, "這個系統沒有音量控制", "audio", skipped=True)
            return self.sound.run(op, value)
        if op == "target_next":
            return self.cycle_target()
        if op == SKIP_OP:
            from .skip import NOTHING

            result = self.skip.press() if self.skip is not None else MediaResult(False, op, NOTHING, "uia", skipped=True)
            log.info("媒體 %s（來源 %s）：%s", op, source, result.message)
            self._schedule()
            return result
        if op not in OPS and op not in VALUE_OPS:
            return MediaResult(False, op, f"不認得的媒體動作：{op}")
        if op in VALUE_OPS:
            lo, hi = VALUE_OPS[op]
            if value is None or not lo <= float(value) <= hi:
                return MediaResult(False, op, f"{OP_LABEL[op]}要一個 {lo:g}～{hi:g} 的數字")
        try:
            result = self._run(op, value)
        finally:
            self._schedule()
        log.info("媒體 %s（來源 %s）：%s（%s）", op, source, result.message, result.via)
        return result

    def _run(self, op: str, value: float | None) -> MediaResult:
        sessions = self._refresh()
        t = self._resolve(sessions)
        native = self._native(op, value, t) if t is not None else None
        if native is not None and native.ok:
            return native
        if t is not None and op in self._keys_ops():
            keyed = self._keys(op, t)
            if keyed is not None and (keyed.ok or native is None):
                return keyed
            native = native or keyed
        mk = self._media_key(op, t, sessions)
        if mk is not None:
            return mk
        if native is not None:
            return native
        # 做不到（播放器不支援、沒有在播的、沒有註冊）＝沒送出；Windows 沒回應（用的是上一次的清單）才是錯誤
        stale = self._failed and (t is None or t.session is None)
        return MediaResult(False, op, self._why_not(op, t), target=t.name if t else "", skipped=not stale)

    def _why_not(self, op: str, t: Target | None) -> str:
        label = OP_LABEL.get(op, op)
        if t is None:
            return self._error or "現在沒有在播放的東西（Chrome、Spotify… 先播一下）"
        if t.session is None:
            if t.spec is not None and t.spec.keys and not self._keys_ops():
                return f"「{t.name}」沒有註冊到 Windows 的媒體控制；要用它自己的快捷鍵，打開 [media] fallback_keys"
            return self._error or f"「{t.name}」現在沒有在播放（沒開，或還沒播過東西）"
        hint = ""
        if self.key_presses(op, t) is not None and op not in self._keys_ops():
            hint = f"；可以在 [media] fallback_keys 打開「{op}」，改用 {t.spec.name if t.spec else ''} 自己的快捷鍵"
        return f"「{t.name}」不接受{label}{hint}"

    # ---- 1) Windows 的媒體控制
    def _plan_native(self, op: str, value: float | None, s: SessionInfo) -> tuple[str, float | None, str] | None:
        """（指令、數字、成功時的說法）；這個播放器做不到回 None。"""
        c = s.caps
        if op == "play_pause":
            playing = s.status == "playing"
            if c.toggle:
                return "toggle", None, "暫停" if playing else "播放"
            if playing and c.pause:
                return "pause", None, "暫停"
            if not playing and c.play:
                return "play", None, "播放"
            return None
        if op == "next":
            return ("next", None, "下一首") if c.next else None
        if op == "prev":
            return ("prev", None, "上一首") if c.prev else None
        if op in ("seek_back", "seek_forward", "seek_to"):
            if not c.seek or (op != "seek_to" and s.position is None):
                return None
            if op == "seek_to":
                pos = float(value or 0.0)
            else:
                pos = (s.position or 0.0) + self.config.seek_seconds * (-1 if op == "seek_back" else 1)
            pos = round(max(0.0, pos if s.duration is None else min(pos, max(0.0, s.duration - 0.5))), 2)
            if op == "seek_to":
                return "seek_to", pos, f"跳到 {clock_text(pos)}"
            return "seek_to", pos, f"{OP_LABEL[op]} {self.config.seek_seconds:g} 秒（{clock_text(pos)}）"
        if op in ("faster", "slower", "speed_reset", "rate"):
            if not c.rate:
                return None
            if op == "speed_reset":
                rate = 1.0
            elif op == "rate":
                rate = float(value or 1.0)
            else:
                rate = (s.rate or 1.0) + self.config.speed_step * (1 if op == "faster" else -1)
            rate = round(min(RATE_LIMITS[1], max(RATE_LIMITS[0], rate)), 2)
            return "rate", rate, f"速度 {rate:g}×"
        return None

    def _native(self, op: str, value: float | None, t: Target) -> MediaResult | None:
        s = t.session
        if s is None:
            return None
        plan = self._plan_native(op, value, s)
        if plan is None:
            return None
        cmd, arg, said = plan
        try:
            accepted = self.backend.command(s.app_id, cmd, arg)
        except MediaError as exc:
            return MediaResult(False, op, f"{t.name}：{exc}", "smtc", t.name)
        if not accepted:  # 播放器自己說不要（例如廣告播的時候不能下一首）：沒送出，不是錯誤
            return MediaResult(False, op, f"「{t.name}」沒有接受{OP_LABEL.get(op, op)}", "smtc", t.name, skipped=True)
        return MediaResult(True, op, f"{t.name}：{said}", "smtc", t.name)

    # ---- 2) 退回快捷鍵
    def key_presses(self, op: str, t: Target) -> list[tuple[str, ...]] | None:
        """這個播放器做 ``op`` 要按的鍵；沒有回 None（回 [] 表示「已經是了，不用按」）。"""
        spec = t.spec
        if spec is None or not spec.keys or op in VALUE_OPS:
            return None
        if op == "speed_reset" and "speed_reset" not in spec.keys:
            rate = t.session.rate if t.session is not None else None
            faster, slower = spec.keys.get("faster"), spec.keys.get("slower")
            if rate is None or faster is None or slower is None or faster.step() <= 0:
                return None
            n = round((rate - 1.0) / faster.step())
            if n == 0:
                return []
            plan, amount = (slower, n * slower.step()) if n > 0 else (faster, -n * faster.step())
            return plan.presses(amount)
        plan: KeyPlan | None = spec.keys.get(op)
        if plan is None:
            return None
        if op in ("seek_back", "seek_forward"):
            return plan.presses(self.config.seek_seconds)
        if op in ("faster", "slower"):
            return plan.presses(self.config.speed_step)
        return plan.presses()

    def _keys(self, op: str, t: Target) -> MediaResult | None:
        spec = t.spec
        presses = self.key_presses(op, t)
        if presses is None or spec is None or self.windows is None:
            return None
        label = OP_LABEL.get(op, op)
        if not presses:
            return MediaResult(True, op, f"{t.name}：已經是正常速度", "keys", t.name)
        if not self._keys_lock.acquire(blocking=False):
            return MediaResult(False, op, "上一組快捷鍵還在送，等一下", "keys", t.name, skipped=True)
        try:
            return self._press(op, t, spec, presses, label)
        except NotImplementedError as exc:  # 這個系統不能切視窗、送鍵
            return MediaResult(False, op, f"{t.name}：{exc}", "keys", t.name, skipped=True)
        except Exception as exc:  # noqa: BLE001 — 送鍵失敗（UIPI 擋下之類）
            log.exception("媒體快捷鍵失敗")
            return MediaResult(False, op, f"{t.name}：快捷鍵送不出去（{exc}）", "keys", t.name)
        finally:
            self._keys_lock.release()

    def _press(self, op: str, t: Target, spec: AppSpec, presses: list[tuple[str, ...]], label: str) -> MediaResult:
        w = self.windows.find(spec.exes, (spec.site,) if spec.site else ())
        if w is None:
            where = f"（{spec.site} 要是那個視窗目前的分頁）" if spec.site else ""
            return MediaResult(False, op, f"找不到 {spec.name} 的視窗{where}，沒有送快捷鍵", "keys", t.name, skipped=True)
        prev = self.windows.foreground()
        switched = prev != w.handle
        if switched:
            if not self.windows.focus(w.handle):
                return MediaResult(False, op, f"{spec.name} 叫不到前景（Windows 不讓），沒有送快捷鍵", "keys", t.name,
                                   skipped=True)
            self.sleep(FOCUS_SETTLE)
        sent = 0
        try:
            for combo in presses:
                if switched and self.windows.foreground() != w.handle:
                    break  # 焦點被別的程式搶走了：不要打進別的地方
                self.windows.send_keys(combo)
                sent += 1
                self.sleep(KEY_GAP)
        finally:
            if switched:
                self.sleep(RETURN_DELAY)
                if w.minimized:
                    self.windows.minimize(w.handle)
                if prev:
                    self.windows.focus(prev)
        if sent < len(presses):
            return MediaResult(False, op, f"{spec.name} 的焦點被搶走了，只按了 {sent} 下", "keys", t.name)
        return MediaResult(True, op, f"{t.name}：{label}（用快捷鍵 {keys_text(presses)}）", "keys", t.name)

    # ---- 3) 系統的媒體鍵
    def _media_key(self, op: str, t: Target | None, sessions: list[SessionInfo]) -> MediaResult | None:
        key = MEDIA_KEYS.get(op)
        if key is None or self.send_media_key is None or self.target_setting != AUTO:
            return None
        if t is not None and t.session is not None and not t.session.current and any(s.current for s in sessions):
            return None  # 媒體鍵會到 Windows 的「現在的」那一個，不是我們挑的這一個
        try:
            self.send_media_key([key])
        except Exception as exc:  # noqa: BLE001
            return MediaResult(False, op, f"媒體鍵送不出去：{exc}", "media_key")
        return MediaResult(True, op, f"已送出媒體鍵 {keymod.display(key)}", "media_key", t.name if t else "")

    # ---------------------------------------------------------------- 給畫面
    def ops_for(self, t: Target | None) -> dict[str, dict[str, bool]]:
        keyed = set(self._keys_ops())
        auto = self.target_setting == AUTO
        out = {}
        for op in OPS:
            native = bool(t and t.session and self._plan_native(op, None, t.session) is not None)
            keys = bool(t and op in keyed and self.key_presses(op, t) is not None)
            out[op] = {"native": native, "keys": keys, "media_key": auto and op in MEDIA_KEYS}
        return out

    def snapshot(self) -> dict[str, Any]:
        """``GET /api/media``：控制誰、現在播什麼、每個動作做不做得到、有哪些播放器、球上顯示什麼。"""
        ok, why = self.backend.available()
        sessions = self._refresh()
        t = self._resolve(sessions)
        cur = None
        if t is not None:
            s = t.session
            cur = {"id": t.id, "name": t.name, "app": t.spec.key if t.spec else "", "source": "smtc" if s else
                   ("window" if t.spec and t.spec.keys and not t.spec.site else "missing")}
            if s is not None:
                cur.update(status=s.status, title=s.title, artist=s.artist, album=s.album, position=s.position,
                           duration=s.duration, rate=s.rate, current=s.current, caps=asdict(s.caps),
                           thumbnail=hashlib.sha1(f"{s.app_id}\n{s.title}\n{s.artist}".encode("utf-8")).hexdigest()[:16]
                           if s.has_thumbnail else None)
        setting = self.target_setting
        state = indicator(sessions)
        playing = next((s for s in sessions if s.status == "playing"), None)
        orbs = self._menus()
        if cur is not None and not orbs.thumbnail:
            cur["thumbnail"] = None  # [kits.media] thumbnail = false：卡片只顯示程式的圖示，縮圖連讀都不讀
        return {
            "available": ok,
            "reason": why or self._error,
            "backend": self.backend.name,
            "demo": bool(getattr(self.backend, "demo", False)),
            "target": {"setting": setting, "configured": self.config.target, "pinned": setting != AUTO,
                       "name": AUTO_NAME if setting == AUTO else (t.name if t else setting)},
            "current": cur,
            "sessions": [{"id": s.app_id, "name": self.name_of(s.app_id), "status": s.status, "title": s.title,
                          "artist": s.artist, "current": s.current} for s in sessions],
            "choices": self.choices(sessions),
            "ops": self.ops_for(t),
            "skip": self._skip_public(sessions),
            "sound": self._sound_public(),
            "indicator": {"state": state, "orbs": list(orbs),
                          "app": (apps.match(playing.app_id).key if playing and apps.match(playing.app_id) else ""),
                          "name": self.name_of(playing.app_id) if playing else ""},
            "settings": self.config.public(),
            # 設定畫面「控制誰」的選項：認得的播放器（media/apps.py；實際在播的在 choices）
            "known": [{"id": a.key, "name": a.name} for a in apps.APPS],
        }

    def _menus(self) -> MediaMenus:
        try:
            got = self.media_menus() if self.media_menus is not None else []
        except Exception:  # noqa: BLE001
            got = []
        return got if isinstance(got, MediaMenus) else MediaMenus(got)

    def _sound_public(self) -> dict[str, Any]:
        if self.sound is None:
            return {"available": False, "volume": None, "muted": None, "mic": None, "backend": "none", "demo": False,
                    "reason": "沒有接上"}
        try:
            return self.sound.state()
        except Exception:  # noqa: BLE001 — 讀不到音量不能讓整張卡片出不來
            log.exception("音量讀不到")
            return {"available": False, "volume": None, "muted": None, "mic": None, "backend": "none", "demo": False,
                    "reason": "讀不到系統的音量"}

    def _skip_public(self, sessions: list[SessionInfo]) -> dict[str, Any]:
        from .skip import AUTO_NOTICE, SKIP_NAMES

        if self.skip is None:
            return {"supported": False, "auto": False, "notice": AUTO_NOTICE, "reason": "沒有接上",
                    "names": list(SKIP_NAMES), "default_names": list(SKIP_NAMES)}
        ok, why = self.skip.finder.available()
        return {"supported": ok and self.skip.supported(sessions), "auto": self.config.auto_press_skip,
                "notice": AUTO_NOTICE, "reason": why, "names": list(self.skip.names), "default_names": list(SKIP_NAMES)}

    def thumbnail(self) -> tuple[bytes, str] | None:
        """現在控制的那個播放器的縮圖（只在記憶體裡）。種類看檔頭決定，不是認得的圖就不給。"""
        t = self._resolve(self._refresh())
        if t is None or t.session is None or not t.session.has_thumbnail or not self._menus().thumbnail:
            return None
        try:
            got = self.backend.thumbnail(t.session.app_id)
        except MediaError as exc:
            log.debug("縮圖讀不到：%s", exc)
            return None
        if not got:
            return None
        data = bytes(got[0])
        kind = sniff_image(data)
        return (data, kind) if kind else None

    # ---------------------------------------------------------------- 推給網頁
    def _on_change(self) -> None:
        self._schedule()

    def _schedule(self, delay: float | None = None) -> None:
        if self.publish is None or self._closed:
            return
        if self.listening is not None and not self.listening():
            return
        with self._lock:
            if self._timer is not None:
                return
            self._timer = threading.Timer(self.debounce if delay is None else delay, self._publish_now)
            self._timer.daemon = True
            self._timer.start()

    def publish_now(self) -> None:
        """馬上推一次（設定改了、網頁剛連上）。"""
        self._publish_now()

    def _publish_now(self) -> None:
        with self._lock:
            self._timer = None
        if self._closed or self.publish is None:
            return
        try:
            snap = self.snapshot()
        except Exception:  # noqa: BLE001 — 推不出去下一次再推
            log.exception("媒體狀態推不出去")
            return
        self.publish({"type": "media", **snap})

    def close(self) -> None:
        self._closed = True
        with self._lock:
            timer, self._timer = self._timer, None
        if timer is not None:
            timer.cancel()
        if self.skip is not None:
            self.skip.close()
        if self.sound is not None:
            self.sound.close()
        self.backend.set_listener(None)
        try:
            self.backend.close()
        except Exception:  # noqa: BLE001
            log.exception("媒體控制關不掉")
