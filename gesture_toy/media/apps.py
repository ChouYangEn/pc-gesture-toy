"""認得的播放器：app id（Windows 的 ``SourceAppUserModelId``）→ 好認的名字、視窗是哪個程式、它自己的快捷鍵。

快捷鍵只用在「退回快捷鍵」（``[media] fallback_keys``，預設關）：Windows 的媒體控制做不到的事（YouTube 改速度、
VLC 3 根本沒有註冊），就**短暫切到那個程式的視窗、按它自己的快捷鍵、再切回來**。按鍵寫死在這裡，
網頁、設定檔都不能指定按什麼（→ docs/security.md「媒體控制」）。

每一組快捷鍵的出處寫在 docs/media.md（YouTube 說明中心、VLC 3.0 的原始碼 ``src/libvlc-module.c``、
Windows Media Player 的說明）。Spotify 刻意沒有：它在 Windows 的媒體控制裡已經會播放／暫停／上下一首，
快轉的快捷鍵一次跳幾秒沒有寫在任何地方，而且焦點在搜尋框時 Space 會打出空白——不夠可靠。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

MAX_PRESSES = 8  # 一次最多按幾下（快轉 30 秒＝按 3 下 L）


@dataclass(frozen=True)
class KeyPlan:
    """一個動作的快捷鍵：``options`` 是（按一下的量, 按鍵）；量是秒（倒退／快轉）或倍數（速度），0＝按一下就好。"""

    options: tuple[tuple[float, tuple[str, ...]], ...]

    def presses(self, amount: float = 0.0) -> list[tuple[str, ...]]:
        """要走 ``amount`` 這麼多：挑誤差最小、按最少下的那一組，回傳要按的每一下。"""
        best: tuple[float, int, tuple[str, ...]] | None = None
        for step, keys in self.options:
            if step <= 0:
                n = 1
                err = 0.0
            else:
                n = min(MAX_PRESSES, max(1, round(abs(amount) / step)))
                err = abs(abs(amount) - n * step)
            if best is None or (round(err, 6), n) < (round(best[0], 6), best[1]):
                best = (err, n, keys)
        if best is None:
            return []
        return [best[2]] * best[1]

    def step(self) -> float:
        return self.options[0][0] if self.options else 0.0


def _one(*keys: str) -> KeyPlan:
    return KeyPlan(((0.0, tuple(keys)),))


# YouTube（網頁播放器；分頁要是那個瀏覽器視窗目前的分頁，焦點在影片頁上，不是在網址列或留言框）
YOUTUBE_KEYS: dict[str, KeyPlan] = {
    "play_pause": _one("k"),
    "next": _one("shift", "n"),
    "prev": _one("shift", "p"),  # 只有播放清單裡才有「上一部」
    "seek_back": KeyPlan(((5.0, ("left",)), (10.0, ("j",)))),
    "seek_forward": KeyPlan(((5.0, ("right",)), (10.0, ("l",)))),
    "faster": KeyPlan(((0.25, ("shift", "period")),)),   # Shift + >
    "slower": KeyPlan(((0.25, ("shift", "comma")),)),    # Shift + <
}
YOUTUBE_RATE_STEP = 0.25  # 回到正常速度＝照現在的速度算要按幾下 Shift + < / >

# VLC 3.0 在 Windows 上的預設（src/libvlc-module.c：KEY_JUMP_*、KEY_RATE_*_FINE、extrashort/short/medium-jump-size）
VLC_KEYS: dict[str, KeyPlan] = {
    "play_pause": _one("space"),
    "next": _one("n"),
    "prev": _one("p"),
    "seek_back": KeyPlan(((3.0, ("shift", "left")), (10.0, ("alt", "left")), (60.0, ("ctrl", "left")))),
    "seek_forward": KeyPlan(((3.0, ("shift", "right")), (10.0, ("alt", "right")), (60.0, ("ctrl", "right")))),
    "faster": KeyPlan(((0.1, ("rbracket",)),)),   # ]：快一點（細調，每下 0.1 倍）
    "slower": KeyPlan(((0.1, ("lbracket",)),)),   # [：慢一點
    "speed_reset": _one("equal"),                 # =：正常速度
}

# 舊版 Windows Media Player（wmplayer.exe）
WMP_KEYS: dict[str, KeyPlan] = {
    "play_pause": _one("ctrl", "p"),
    "next": _one("ctrl", "f"),
    "prev": _one("ctrl", "b"),
}


@dataclass(frozen=True, eq=False)
class AppSpec:
    key: str                          # 設定檔可以寫的名字：[media] target = "vlc"
    name: str                         # 給人看的
    match: tuple[str, ...]            # app id（小寫）裡有這些字就是它
    exes: tuple[str, ...] = ()        # 視窗是哪個程式（退回快捷鍵時找視窗用）
    site: str = ""                    # 瀏覽器：快捷鍵只在視窗標題有這個字（目前的分頁是那個網站）時才按
    keys: dict[str, KeyPlan] = field(default_factory=dict)

    @property
    def browser(self) -> bool:
        return bool(self.site)


APPS: tuple[AppSpec, ...] = (
    AppSpec("msedge", "Edge", ("msedge", "microsoftedge"), ("msedge.exe",), "YouTube", YOUTUBE_KEYS),
    AppSpec("chrome", "Chrome", ("chrome",), ("chrome.exe",), "YouTube", YOUTUBE_KEYS),
    AppSpec("brave", "Brave", ("brave",), ("brave.exe",), "YouTube", YOUTUBE_KEYS),
    # Firefox 的 app id 是安裝路徑算出來的雜湊；預設安裝是這一個
    AppSpec("firefox", "Firefox", ("firefox", "308046b0af4a39cb"), ("firefox.exe",), "YouTube", YOUTUBE_KEYS),
    AppSpec("spotify", "Spotify", ("spotify",), ("spotify.exe",)),
    AppSpec("vlc", "VLC", ("vlc", "videolan"), ("vlc.exe",), keys=VLC_KEYS),
    AppSpec("wmp", "Windows Media Player（舊版）", ("wmplayer",), ("wmplayer.exe",), keys=WMP_KEYS),
    AppSpec("mediaplayer", "媒體播放器", ("microsoft.zunemusic",)),
    AppSpec("movies", "電影與電視", ("microsoft.zunevideo",)),
    AppSpec("applemusic", "Apple Music", ("appleinc.applemusic",)),
    AppSpec("itunes", "iTunes", ("itunes",)),
    AppSpec("foobar2000", "foobar2000", ("foobar2000",)),
    AppSpec("musicbee", "MusicBee", ("musicbee",)),
    AppSpec("potplayer", "PotPlayer", ("potplayer",)),
)
BY_KEY = {a.key: a for a in APPS}


def match(app_id: str) -> AppSpec | None:
    """app id → 認得的播放器；不認得回 None。"""
    low = (app_id or "").lower()
    if low in BY_KEY:
        return BY_KEY[low]
    for a in APPS:
        if any(m in low for m in a.match):
            return a
    return None


def friendly(app_id: str, site_open: bool = False) -> str:
    """給人看的名字：「Chrome（YouTube）」「Spotify」；不認得的從 app id 裡挑最像名字的那一段。"""
    spec = match(app_id)
    if spec is not None:
        return f"{spec.name}（{spec.site}）" if site_open and spec.site else spec.name
    raw = app_id or "?"
    raw = raw.split("!", 1)[1] if "!" in raw else raw       # 市集的 app：Package_hash!App → App
    raw = re.split(r"[\\/]", raw)[-1]                        # 路徑：只留檔名
    raw = re.sub(r"\.exe$", "", raw, flags=re.IGNORECASE)
    if "_" in raw and "." in raw.split("_", 1)[0]:
        raw = raw.split("_", 1)[0].rsplit(".", 1)[-1]
    return raw[:40] or "?"
