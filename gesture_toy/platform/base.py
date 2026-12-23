"""平台層的介面：所有會「真的動到電腦」的事都經過這裡。

- Windows 上是 :class:`gesture_toy.platform.win32.WindowsPlatform`（SendInput、os.startfile、視窗聚焦）。
- 其他情況（Linux、測試、``--dry-run``）是 :class:`gesture_toy.platform.dryrun.DryRunPlatform`：
  只記錄、不執行。

規矩：
- 指令一律是 argv list、``shell=False``，絕不 join 成字串丟給 shell。
- 子行程的文字一律明寫編碼（預設 UTF-8、``errors="replace"``），不靠系統編碼（Windows 是 cp950）。
"""

from __future__ import annotations

import os
import shutil
import subprocess
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Callable, Sequence

COMMAND_MODES = ("capture", "detach", "console")
OUTPUT_LIMIT = 20_000  # 回給 UI 的輸出最多幾個字


@dataclass
class CommandResult:
    ok: bool
    exit_code: int | None = None
    output: str = ""
    message: str = ""
    timed_out: bool = False


class PlatformError(RuntimeError):
    """平台層做不到的事（找不到程式、Win32 呼叫失敗…）。訊息要能直接給人看。"""


FULLSCREEN_STATES = ("none", "video", "game")      # fullscreen_state()：一般｜全螢幕的影片、簡報｜獨佔全螢幕（遊戲）
SESSION_EVENTS = ("lock", "unlock", "sleep", "resume")  # listen_session() 的 callback 收到的


@dataclass(frozen=True)
class Foreground:
    """啟動器出現之前在最前面的那個視窗（v0.4.0，P3；docs/plans/v040-contract.md）。

    **只在需要時讀、不記錄、不寫檔、不進 log**（標題、路徑是隱私）：瀏覽器組的「最前面是不是瀏覽器」（P5／P6）、
    「加我剛剛在用的程式」（P8）、執行完把焦點還回去（S-A）。"""

    exe: str                       # 執行檔名，小寫（"chrome.exe"）；讀不到＝""
    title: str = ""                # 視窗標題（只給畫面當下顯示）
    path: str = ""                 # 執行檔的完整路徑（「加我剛剛在用的程式」）；讀不到（系統管理員、商店 app）＝""
    elevated: bool | None = None   # 權限比 GestureToy 高（送鍵會被 Windows 默默丟掉）；不知道＝None
    handle: int = 0                # 平台自己認得的視窗代號（restore_foreground 用）；dry-run 是 0


class Platform(ABC):
    name = "abstract"
    dry_run = False
    supports_windows = False  # 能不能找視窗、聚焦、最小化

    # ---- 鍵盤 ----
    @abstractmethod
    def send_hotkey(self, keys: Sequence[str]) -> None: ...

    # ---- 開東西 ----
    @abstractmethod
    def open_url(self, url: str, *, browser: str = "default", profile: str = "", private: bool = False) -> None:
        """開網址。``browser`` 是 default（系統預設）｜chrome｜edge｜firefox；
        ``profile``＝那個瀏覽器的帳號、``private``＝無痕。只會收到設定檔裡驗證過的值。"""

    @abstractmethod
    def open_path(self, path: str) -> None: ...

    # ---- 指令 ----
    def run_command(
        self,
        argv: Sequence[str],
        *,
        cwd: str | None = None,
        mode: str = "capture",
        timeout: float = 15.0,
        encoding: str = "utf-8",
    ) -> CommandResult:
        return run_subprocess(argv, cwd=cwd, mode=mode, timeout=timeout, encoding=encoding)

    # ---- 啟動器視窗 ----
    def focus_window(self, title: str) -> bool:
        """把標題是 ``title`` 的視窗叫到前景；找不到回 False。"""
        return False

    def minimize_window(self, title: str) -> bool:
        return False

    def is_window_foreground(self, title: str) -> bool:
        return False

    # ---- v0.4.0：系統與前景（P3 實作 Windows；docs/plans/v040-contract.md「P3」）----
    # 預設＝「不支援／不知道」：回 None 或 False，呼叫的人一定要處理（說「讀不到」、不送出），不能當成成功。
    def last_foreground(self) -> Foreground | None:
        """啟動器出現之前在最前面的視窗（不是 GestureToy 自己的）。不知道回 None。"""
        return None

    def restore_foreground(self, fg: Foreground) -> bool:
        """把 ``fg`` 叫回前景（送快捷鍵給原本的視窗之前；3.3）。做到了回 True。"""
        return False

    def show_without_focus(self, title: str) -> bool:
        """顯示標題是 ``title`` 的視窗但不搶焦點（手勢、碰邊叫出時；3.3）。做到了回 True。"""
        return False

    def elevated_at(self, x: int, y: int) -> bool | None:
        """實體像素 (x, y) 底下的視窗權限比我們高嗎（空中滑鼠按下前問；4.10）。不知道回 None。"""
        return None

    def fullscreen_state(self) -> str | None:
        """前景是不是全螢幕：:data:`FULLSCREEN_STATES` 之一；不知道回 None。"""
        return None

    def secure_desktop(self) -> bool | None:
        """現在是不是安全桌面（UAC 的確認畫面、鎖定畫面）：是的話空中滑鼠暫停。不知道回 None。"""
        return None

    def listen_session(self, callback: Callable[[str], None]) -> Callable[[], None] | None:
        """工作階段的通知：鎖定／解鎖、睡眠／喚醒（:data:`SESSION_EVENTS`），在別的執行緒呼叫 ``callback``。
        回傳停止用的函式；不支援回 None。"""
        return None

    def desktop_count(self) -> int | None:
        """有幾個虛擬桌面（視窗與桌面組「只有一個桌面」的說明；1.6 ⟂）。不知道回 None。"""
        return None

    # ---- 別的程式開著嗎（擴充組的偵測，gesture_toy/packs.py）----
    def has_window(self, titles: Sequence[str]) -> bool | None:
        """有沒有一個最上層視窗，標題**完全是** ``titles`` 其中一個。只看標題，不碰那個程式。不支援回 None（不知道）。"""
        return None

    def launch_browser(self, url: str, *, browser: str, window: str, profile_dir: str,
                       sidebar_width: int = 440) -> str:
        """開一個瀏覽器視窗到 ``url``；回傳用了哪一個（給 log 看）。``default``＝退回成一般分頁。

        ``window``：sidebar（貼在主螢幕右邊、整個高度、寬 ``sidebar_width`` DIP）｜app｜fullscreen。
        """
        return "none"

    def dock_window(self, title: str, width: int) -> bool:
        """把標題是 ``title`` 的視窗貼到主螢幕工作區的右邊（寬 ``width`` DIP、整個高度）。找不到回 False。"""
        return False

    # ---- 收在右邊的外殼（gesture_toy/shell/webview.py）----
    def cursor_pos(self) -> tuple[int, int] | None:
        """滑鼠在哪（實體像素）。不支援回 None。"""
        return None

    def primary_screen(self):
        """主螢幕：（整個螢幕、工作區、DPI），座標是實體像素。不支援回 None。"""
        return None

    def window_rect(self, title: str):
        """標題是 ``title`` 的視窗在哪（實體像素）；找不到回 None。"""
        return None

    def place_window(self, title: str, rect) -> bool:
        """把視窗搬到 ``rect``（實體像素），不搶焦點。"""
        return False

    def set_tool_window(self, title: str) -> bool:
        """讓視窗不出現在工作列與 Alt+Tab（系統匣模式）。"""
        return False

    # ---- 全域快捷鍵 ----
    def start_hotkey_listener(
        self, keys: Sequence[str], callback: Callable[[], None]
    ) -> Callable[[], None] | None:
        """註冊全域快捷鍵；回傳停止用的函式。不支援就回 None。"""
        return None

    # ---- 「請結束」：安裝程式升級、解除安裝前的 --stop（gesture_toy/instance.py）----
    def listen_for_stop(self, name: str, on_stop: Callable[[], None]) -> Callable[[], None] | None:
        """建一個叫 ``name`` 的「請結束」訊號；有人發了就在另一條執行緒呼叫一次 ``on_stop``。

        訊號在這個行程結束（或呼叫回傳的函式）之前都在：``is_listening`` 靠它判斷那一份還在不在。
        不支援回 None。"""
        return None

    def request_stop(self, name: str) -> bool:
        """發「請結束」給聽著 ``name`` 的那一份；沒有人在聽回 False。"""
        return False

    def is_listening(self, name: str) -> bool:
        """還有沒有一份聽著 ``name``（它結束了就沒有）。"""
        return False

    def process_alive(self, pid: int, exe: str) -> bool:
        """``pid`` 還活著、而且執行檔就是 ``exe``（pid 會被別的程式重用，所以一定比對執行檔）。"""
        return False

    def kill_process(self, pid: int, exe: str) -> bool:
        """強制結束 ``pid``——只在它的執行檔就是 ``exe`` 時；結束了回 True。"""
        return False


def same_path(a: str, b: str) -> bool:
    """兩個路徑是不是同一個檔（Windows 不分大小寫、``/`` 與 ``\\`` 一樣）。"""
    if not a or not b:
        return False
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def _creationflags(mode: str) -> int:
    if os.name != "nt":
        return 0
    if mode == "capture":
        return getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    if mode == "console":
        return getattr(subprocess, "CREATE_NEW_CONSOLE", 0x00000010)
    # detach：自己一個行程群組，GestureToy 關掉時不會被一起帶走
    return getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200) | getattr(
        subprocess, "DETACHED_PROCESS", 0x00000008
    )


def resolve_program(argv0: str, cwd: str | None = None) -> str | None:
    """找出 argv[0] 的完整路徑。

    Windows 的 CreateProcess 不會照 PATHEXT 補 ``.cmd``，所以 ``code``、``npm`` 這種要先用
    :func:`shutil.which` 找出 ``code.cmd``。有寫路徑（含 ``/`` 或 ``\\``）的就照原樣。
    """
    if any(sep in argv0 for sep in ("/", "\\")):
        candidate = argv0 if os.path.isabs(argv0) or cwd is None else os.path.join(cwd, argv0)
        return candidate if os.path.exists(candidate) else None
    return shutil.which(argv0)


def run_subprocess(
    argv: Sequence[str],
    *,
    cwd: str | None,
    mode: str,
    timeout: float,
    encoding: str,
) -> CommandResult:
    """真的執行一個指令。argv 一定是 list、一定 ``shell=False``。"""
    if isinstance(argv, (str, bytes)):
        raise TypeError("argv 必須是 list，不能是字串（不准把指令 join 成字串給 shell）")
    args = [str(a) for a in argv]
    if not args:
        return CommandResult(False, message="argv 是空的")
    if mode not in COMMAND_MODES:
        return CommandResult(False, message=f"不認得的 mode：{mode}")
    if cwd is not None and not os.path.isdir(cwd):
        return CommandResult(False, message=f"資料夾不存在：{cwd}（改設定檔裡這個動作的 cwd）")
    program = resolve_program(args[0], cwd)
    if program is None:
        return CommandResult(False, message=f"找不到程式：{args[0]}（在 PATH 裡嗎？）")
    args[0] = program
    flags = _creationflags(mode)

    if mode == "capture":
        try:
            proc = subprocess.run(
                args,
                cwd=cwd,
                shell=False,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding=encoding,
                errors="replace",
                timeout=timeout,
                creationflags=flags,
            )
        except subprocess.TimeoutExpired as exc:
            partial = _as_text(exc.stdout, encoding) + _as_text(exc.stderr, encoding)
            return CommandResult(
                False,
                output=partial[-OUTPUT_LIMIT:],
                message=f"超過 {timeout:g} 秒，已停止",
                timed_out=True,
            )
        except OSError as exc:
            return CommandResult(False, message=f"執行失敗：{exc}")
        output = (proc.stdout or "") + (proc.stderr or "")
        if len(output) > OUTPUT_LIMIT:
            output = output[:OUTPUT_LIMIT] + "\n…（後面截掉了）"
        return CommandResult(
            proc.returncode == 0,
            exit_code=proc.returncode,
            output=output,
            message="完成" if proc.returncode == 0 else f"結束碼 {proc.returncode}",
        )

    # detach / console：丟出去就不管
    try:
        subprocess.Popen(
            args,
            cwd=cwd,
            shell=False,
            stdin=subprocess.DEVNULL,
            stdout=None if mode == "console" else subprocess.DEVNULL,
            stderr=None if mode == "console" else subprocess.DEVNULL,
            creationflags=flags,
            close_fds=True,
        )
    except OSError as exc:
        return CommandResult(False, message=f"執行失敗：{exc}")
    return CommandResult(True, message="已啟動")


def _as_text(data: bytes | str | None, encoding: str) -> str:
    if data is None:
        return ""
    if isinstance(data, bytes):
        return data.decode(encoding, errors="replace")
    return data
