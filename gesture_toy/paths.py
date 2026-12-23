"""檔案放在哪裡：程式自己的檔（網頁、範例設定）、你的設定、本機狀態。

| 什麼 | 在哪裡 |
|---|---|
| 你的設定 ``actions.toml``、備份 ``backups/``、自己的圖示 ``icons/``、自己錄的手勢 ``gestures/``、匯入的擴充組 ``packs/`` | ``GESTURE_TOY_HOME``；沒設的話 Windows 是 ``%APPDATA%\\GestureToy``，其他系統是 ``~/.config/gesture-toy`` |
| 本機狀態（模型、啟動器的瀏覽器設定檔、log） | ``GESTURE_TOY_HOME``；沒設的話從原始碼跑是 repo 的 ``var/``，exe 是 ``%LOCALAPPDATA%\\GestureToy`` |
| 範例設定（第一次啟動時複製一份給你） | ``config/actions.example.toml``（exe 裡也有一份） |
| 內建的擴充組（設定畫面「加入這組」才合進你的設定） | ``config/packs/<id>.toml``（exe 裡也有一份；唯讀） |

第一次啟動：你的設定檔不存在 → 有舊的 ``config/actions.toml``（以前放在 repo 裡的那份）就搬過來，
沒有就從範例複製一份。之後只讀寫你的那一份；範例只是種子。
"""

from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

REPO_ROOT = Path(__file__).resolve().parent.parent
CONFIG_NAME = "actions.toml"
GESTURES_NAME = "gestures"  # 自己錄的手勢：一個手勢一個 <id>.json（只有數字，沒有影像）
PACKS_NAME = "packs"        # 你匯入的擴充組：一組一個 <id>.toml（設定畫面「擴充組」→「匯入」）
SEED_NAME = "actions.example.toml"
MOVED_SUFFIX = ".moved"  # 搬走之後，舊的那份改名成 actions.toml.moved（留著，不刪）


def frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def bundle_root() -> Path:
    """程式自己的檔案（網頁、範例設定）在哪裡：exe 是解開的那個資料夾，原始碼是 repo。"""
    base = getattr(sys, "_MEIPASS", None)
    return Path(base) if base else REPO_ROOT


def _env(env: Mapping[str, str] | None) -> Mapping[str, str]:
    return os.environ if env is None else env


def config_dir(env: Mapping[str, str] | None = None, system: str = os.name, plat: str = sys.platform) -> Path:
    """你的設定放在哪：Windows %APPDATA%\\GestureToy、macOS ~/Library/Application Support/GestureToy、
    其他 ~/.config/gesture-toy；GESTURE_TOY_HOME 優先。"""
    e = _env(env)
    if e.get("GESTURE_TOY_HOME"):
        return Path(e["GESTURE_TOY_HOME"])
    if system == "nt":
        base = e.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / "GestureToy"
    if plat == "darwin":
        return Path.home() / "Library" / "Application Support" / "GestureToy"
    base = e.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "gesture-toy"


def state_dir(env: Mapping[str, str] | None = None, system: str = os.name) -> Path:
    e = _env(env)
    if e.get("GESTURE_TOY_HOME"):
        return Path(e["GESTURE_TOY_HOME"])
    if frozen():
        if system == "nt":
            base = e.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
            return Path(base) / "GestureToy"
        return config_dir(env, system)
    return REPO_ROOT / "var"


def seed_config() -> Path:
    return bundle_root() / "config" / SEED_NAME


def packs_dir() -> Path:
    """內建的擴充組（一顆現成的球）：``config/packs/<id>.toml``，唯讀，exe 裡也有一份。"""
    return bundle_root() / "config" / "packs"


def legacy_config() -> Path:
    """以前的位置：repo 裡的 config/actions.toml（不進版控的那份）。"""
    return REPO_ROOT / "config" / CONFIG_NAME


def user_config(env: Mapping[str, str] | None = None) -> Path:
    return config_dir(env) / CONFIG_NAME


def user_packs_dir(env: Mapping[str, str] | None = None) -> Path:
    """你匯入的擴充組放在哪：設定的旁邊（%APPDATA%\\GestureToy\\packs），跟著設定一起備份、搬家。"""
    return config_dir(env) / PACKS_NAME


def gestures_dir(env: Mapping[str, str] | None = None) -> Path:
    """自己錄的手勢放在哪：設定的旁邊（%APPDATA%\\GestureToy\\gestures），跟著設定一起備份、搬家。"""
    return config_dir(env) / GESTURES_NAME


def display(path: Path, env: Mapping[str, str] | None = None) -> str:
    """給人看的路徑：把使用者資料夾換成 %APPDATA%／%LOCALAPPDATA%／~，畫面與 log 不印出真的使用者路徑。"""
    e = _env(env)
    text = str(path)
    norm = text.replace("\\", "/").lower()
    for var in ("APPDATA", "LOCALAPPDATA"):
        root = (e.get(var) or "").replace("\\", "/").rstrip("/")
        # 不分 / 與 \ 比對（環境變數、Path 在 Windows 上的寫法不一定一樣），而且要在資料夾邊界上
        if root and norm.startswith(root.lower()) and norm[len(root):len(root) + 1] in ("", "/"):
            return f"%{var}%" + text[len(root):]
    home = str(Path.home())
    if home and home != "/" and text.startswith(home):
        return "~" + text[len(home):]
    return text


@dataclass
class Setup:
    path: Path
    note: str = ""          # 給人看的一句話（第一次建立、從哪裡搬過來）；沒事就空字串
    created: bool = False
    migrated_from: Path | None = None


def ensure_user_config(env: Mapping[str, str] | None = None) -> Setup:
    """確定你的設定檔存在；第一次就搬舊的或複製範例。回傳路徑與要告訴你的話。"""
    target = user_config(env)
    if target.exists():
        return Setup(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    legacy = legacy_config()
    if not frozen() and legacy.is_file():
        tmp = target.with_suffix(".tmp")
        shutil.copyfile(legacy, tmp)
        os.replace(tmp, target)
        moved = legacy.with_name(legacy.name + MOVED_SUFFIX)
        try:
            os.replace(legacy, moved)
        except OSError:
            moved = legacy  # 搬不動（例如被編輯器鎖住）：留在原地，但之後只讀新的那份
        note = (f"你的設定檔搬到了 {display(target, env)}（舊的 config\\{CONFIG_NAME} 改名成 "
                f"{moved.name}，留著當備份）。之後請改新的那份，或直接用 GestureToy 裡的「設定」。")
        return Setup(target, note, created=True, migrated_from=legacy)
    tmp = target.with_suffix(".tmp")
    shutil.copyfile(seed_config(), tmp)
    os.replace(tmp, target)
    note = f"第一次啟動：從範例建立了你的設定檔 {display(target, env)}。之後的修改都存在這裡。"
    return Setup(target, note, created=True)
