"""瀏覽器：找執行檔、組 argv、列出設定檔（帳號）、算側邊欄的位置。

這裡全部是**純函式**：只讀檔、只組 list、只算數字，不開任何東西；真的開由 ``win32.py`` 做
（argv list、``shell=False``）。所以整支在 Linux 上也能測。

argv 的每一格只來自設定檔（已經過 ``config.py`` 驗證）或這台機器上找到的瀏覽器路徑，
**從來不來自 HTTP 請求**（→ docs/security.md）。

帳號的信箱（Chrome／Edge 的 ``Local State`` 裡有）只會被 ``--list-profiles`` 印在螢幕上，
這支檔案不寫任何檔案、不記 log。
"""

from __future__ import annotations

import configparser
import json
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

# ---------------------------------------------------------------- 名字

URL_BROWSERS = ("default", "chrome", "edge", "firefox")  # 網址動作的 browser
DISPLAY = {"chrome": "Chrome", "edge": "Edge", "firefox": "Firefox", "default": "預設瀏覽器"}
PRIVATE_FLAG = {"chrome": "--incognito", "edge": "--inprivate"}
PRIVATE_NAME = {"chrome": "無痕視窗", "edge": "InPrivate 視窗", "firefox": "私密視窗"}

# 設定檔（帳號）的名字：Chrome／Edge 是資料夾名（Default、Profile 1），Firefox 是設定檔名稱（可以是中文）。
# 不准 - 開頭（不能變成一個旗標）、不准 . 開頭（不能是 ..）、不准引號與斜線，最多 64 字。
PROFILE_RE = re.compile(r"^(?![-.\s])[\w .()+-]{1,64}(?<!\s)$")


def valid_profile(name: str) -> bool:
    return bool(PROFILE_RE.match(name))


# ---------------------------------------------------------------- 找執行檔

def _env(env: Mapping[str, str] | None) -> Mapping[str, str]:
    return os.environ if env is None else env


def candidates(browser: str, env: Mapping[str, str] | None = None) -> list[str]:
    """``browser`` 可能裝在哪裡（依序試）。``auto``＝Edge 再 Chrome（Firefox 沒有 --app 模式）。"""
    e = _env(env)
    pf = e.get("ProgramFiles", r"C:\Program Files")
    pf86 = e.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    local = e.get("LOCALAPPDATA", "")
    edge = [
        os.path.join(pf86, "Microsoft", "Edge", "Application", "msedge.exe"),
        os.path.join(pf, "Microsoft", "Edge", "Application", "msedge.exe"),
        shutil.which("msedge"),
    ]
    chrome = [
        os.path.join(pf, "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(pf86, "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(local, "Google", "Chrome", "Application", "chrome.exe") if local else None,
        shutil.which("chrome"),
    ]
    firefox = [
        os.path.join(pf, "Mozilla Firefox", "firefox.exe"),
        os.path.join(pf86, "Mozilla Firefox", "firefox.exe"),
        os.path.join(local, "Mozilla Firefox", "firefox.exe") if local else None,  # 只裝給自己的
        shutil.which("firefox"),
    ]
    table = {"edge": edge, "chrome": chrome, "firefox": firefox, "auto": edge + chrome}
    return [c for c in table.get(browser, []) if c]


def find_browser(browser: str, env: Mapping[str, str] | None = None) -> str | None:
    """找瀏覽器的執行檔。``browser``：auto｜edge｜chrome｜firefox｜default（default 一律回 None）。"""
    for c in candidates(browser, env):
        if os.path.isfile(c):
            return c
    return None


# ---------------------------------------------------------------- 組 argv

def url_argv(exe: str, browser: str, url: str, *, profile: str = "", private: bool = False) -> list[str]:
    """網址動作：用指定的瀏覽器、帳號、無痕開 ``url``。

    - Chrome／Edge：``--profile-directory=<資料夾>``；無痕是 ``--incognito``／``--inprivate``。
    - Firefox：``-P <設定檔名稱>``；私密視窗是 ``-private-window <url>``。
      不加 ``-no-remote``：新版 Firefox 會把網址交給「同一個設定檔」已經開著的視窗，
      加了反而會在那個設定檔已經開著時跳出「Firefox 已在執行」（→ README）。

    網址在 config.py 已經驗過一定是 ``http(s)://`` 開頭，所以不可能被當成旗標。
    """
    if url.startswith("-") or (profile and not valid_profile(profile)):
        raise ValueError("網址或設定檔名稱不合格（應該在讀設定檔時就被擋下）")
    if browser in ("chrome", "edge"):
        argv = [exe]
        if profile:
            argv.append(f"--profile-directory={profile}")
        if private:
            argv.append(PRIVATE_FLAG[browser])
        argv.append(url)
        return argv
    if browser == "firefox":
        argv = [exe]
        if profile:
            argv += ["-P", profile]
        argv += ["-private-window", url] if private else [url]
        return argv
    raise ValueError(f"不認得的瀏覽器：{browser}")


def describe(browser: str, profile: str = "", private: bool = False) -> str:
    """給人看的一句話：「Edge（Profile 1）InPrivate 視窗」。"""
    if browser == "default":
        return DISPLAY["default"]
    text = DISPLAY[browser] + (f"（{profile}）" if profile else "")
    return text + (" " + PRIVATE_NAME[browser] if private else "")


# ---------------------------------------------------------------- 啟動器視窗與側邊欄

@dataclass(frozen=True)
class Rect:
    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def height(self) -> int:
        return self.bottom - self.top


def sidebar_rect(work_area: Rect, width: int) -> Rect:
    """貼著工作區（扣掉工作列的螢幕）右邊、整個高度的一條。單位跟 ``work_area`` 一樣。"""
    w = max(1, min(width, work_area.width))
    return Rect(work_area.right - w, work_area.top, work_area.right, work_area.bottom)


def scale(width_dip: int, dpi: int) -> int:
    """DIP → 實體像素（440 DIP 在 150% 縮放＝660 px）。"""
    return round(width_dip * (dpi or 96) / 96)


def flush_right(visible: Rect, work_area: Rect) -> Rect:
    """瀏覽器不肯縮到那麼窄（視窗有最小寬度）時：保持它實際的寬度，整個往左挪到右邊貼齊。"""
    w = min(visible.width, work_area.width)
    return Rect(work_area.right - w, work_area.top, work_area.right, work_area.bottom)


def to_dips(r: Rect, dpi: int) -> Rect:
    """實體像素 → Chromium 的 DIP（96 dpi 的像素）。125% 縮放＝120 dpi。"""
    s = 96 / (dpi or 96)
    return Rect(round(r.left * s), round(r.top * s), round(r.right * s), round(r.bottom * s))


def with_invisible_frame(target: Rect, window: Rect, visible: Rect) -> Rect:
    """Windows 10／11 的視窗四周有看不見的縮放邊框（約 7px）。

    ``window`` 是 GetWindowRect（含隱形邊框）、``visible`` 是 DWM 的 EXTENDED_FRAME_BOUNDS（看得見的那塊）。
    回傳要交給 SetWindowPos 的矩形，讓「看得見的那塊」剛好等於 ``target``。
    """
    return Rect(
        target.left - (visible.left - window.left),
        target.top - (visible.top - window.top),
        target.right + (window.right - visible.right),
        target.bottom + (window.bottom - visible.bottom),
    )


def launcher_argv(exe: str, url: str, *, profile_dir: str, window: str,
                  sidebar: Rect | None = None) -> list[str]:
    """啟動器自己的視窗（Edge／Chrome 的 --app 模式）。``sidebar`` 是 DIP 單位的位置與大小。"""
    argv = [
        exe,
        f"--app={url}",
        # 自己一個設定檔＝自己一個瀏覽器行程，--app 等參數才會生效、也不會混進你平常的分頁
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
    ]
    if window == "sidebar" and sidebar is not None:
        argv += [f"--window-position={sidebar.left},{sidebar.top}",
                 f"--window-size={sidebar.width},{sidebar.height}"]
    else:
        argv.append("--window-size=1280,820")
    if window == "fullscreen":
        argv.append("--start-fullscreen")
    return argv


# ---------------------------------------------------------------- 設定檔（帳號）

@dataclass(frozen=True)
class BrowserProfile:
    browser: str      # chrome | edge | firefox
    profile: str      # 寫進設定檔 profile = "…" 的值
    name: str         # 瀏覽器裡看到的名字
    account: str = ""  # 登入的帳號（信箱）：只印在螢幕上，不寫進任何檔案
    note: str = ""    # 最後使用／預設


def chromium_user_data(browser: str, env: Mapping[str, str] | None = None) -> Path | None:
    local = _env(env).get("LOCALAPPDATA")
    if not local:
        return None
    sub = {"chrome": ("Google", "Chrome"), "edge": ("Microsoft", "Edge")}[browser]
    return Path(local, *sub, "User Data")


def firefox_profiles_ini(env: Mapping[str, str] | None = None) -> Path | None:
    roaming = _env(env).get("APPDATA")
    return Path(roaming, "Mozilla", "Firefox", "profiles.ini") if roaming else None


def _natural(s: str) -> list:
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


def read_chromium_profiles(local_state: Path, browser: str) -> list[BrowserProfile]:
    """讀 Chrome／Edge 的 ``Local State``（JSON）的 ``profile.info_cache``。"""
    data = json.loads(local_state.read_text(encoding="utf-8-sig"))
    prof = data.get("profile") if isinstance(data, dict) else None
    cache = prof.get("info_cache") if isinstance(prof, dict) else None
    if not isinstance(cache, dict):
        return []
    last = prof.get("last_used", "")
    order = [d for d in (prof.get("profiles_order") or []) if d in cache]
    order += sorted((d for d in cache if d not in order), key=_natural)
    out = []
    for d in order:
        info = cache[d] if isinstance(cache[d], dict) else {}
        out.append(BrowserProfile(
            browser=browser, profile=d,
            name=str(info.get("name") or info.get("shortcut_name") or d),
            account=str(info.get("user_name") or ""),
            note="最後使用" if d == last else "",
        ))
    return out


def read_firefox_profiles(ini_path: Path) -> list[BrowserProfile]:
    """讀 Firefox 的 ``profiles.ini``：每個 ``[ProfileN]`` 的 Name。``-P`` 要的就是 Name。"""
    ini = configparser.ConfigParser(interpolation=None, strict=False)
    ini.optionxform = str  # type: ignore[assignment]  # 保留大小寫
    ini.read_string(ini_path.read_text(encoding="utf-8-sig", errors="replace"))
    install_default = {ini.get(s, "Default", fallback="") for s in ini.sections() if s.startswith("Install")}
    out = []
    for s in ini.sections():
        if not s.startswith("Profile"):
            continue
        name = ini.get(s, "Name", fallback="").strip()
        if not name:
            continue
        path = ini.get(s, "Path", fallback="")
        is_default = path in install_default or (not install_default and ini.get(s, "Default", fallback="") == "1")
        out.append(BrowserProfile(browser="firefox", profile=name, name=name, note="預設" if is_default else ""))
    return out


@dataclass
class ProfileListing:
    browser: str
    source: str                      # 給人看的位置（用 %LOCALAPPDATA% 表示，不印出真的使用者路徑）
    profiles: list[BrowserProfile]
    problem: str = ""                # 找不到檔案、檔案壞了


def list_profiles(env: Mapping[str, str] | None = None) -> list[ProfileListing]:
    out: list[ProfileListing] = []
    for b in ("chrome", "edge"):
        root = chromium_user_data(b, env)
        shown = "%LOCALAPPDATA%\\" + ("Google\\Chrome" if b == "chrome" else "Microsoft\\Edge") + "\\User Data\\Local State"
        if root is None or not (root / "Local State").is_file():
            out.append(ProfileListing(b, shown, [], "找不到（沒有安裝，或還沒開過）"))
            continue
        try:
            out.append(ProfileListing(b, shown, read_chromium_profiles(root / "Local State", b)))
        except (OSError, ValueError) as exc:
            out.append(ProfileListing(b, shown, [], f"讀不懂：{exc.__class__.__name__}"))
    ini = firefox_profiles_ini(env)
    shown = "%APPDATA%\\Mozilla\\Firefox\\profiles.ini"
    if ini is None or not ini.is_file():
        out.append(ProfileListing("firefox", shown, [], "找不到（沒有安裝，或還沒開過）"))
    else:
        try:
            out.append(ProfileListing("firefox", shown, read_firefox_profiles(ini)))
        except (OSError, configparser.Error) as exc:
            out.append(ProfileListing("firefox", shown, [], f"讀不懂：{exc.__class__.__name__}"))
    return out


def profile_exists(browser: str, profile: str, env: Mapping[str, str] | None = None) -> bool | None:
    """這個帳號在這台機器上存在嗎？None＝看不出來（瀏覽器沒裝或沒開過）。

    Chrome／Edge 對不存在的 ``--profile-directory`` 會**默默建一個新的空白帳號**，所以開之前要先擋。
    """
    if browser in ("chrome", "edge"):
        root = chromium_user_data(browser, env)
        if root is None or not root.is_dir():
            return None
        return (root / profile).is_dir()
    if browser == "firefox":
        ini = firefox_profiles_ini(env)
        if ini is None or not ini.is_file():
            return None
        try:
            return any(p.profile == profile for p in read_firefox_profiles(ini))
        except (OSError, configparser.Error):
            return None
    return None
