"""原生的「選檔案／資料夾」視窗（設定畫面的「瀏覽…」）。

只有一個入口 :func:`pick`，``kind`` 是固定的幾種；回傳人選的路徑（取消＝None）。
它不讀、不開、不執行那個路徑，只是把人選的字串交給網頁放進表單——存檔時一樣要過設定檔的驗證。

- webview 外殼（pywebview）有自己的檔案視窗，外殼會把它接到 ``Runtime.pick_path``。
- 瀏覽器外殼在 Windows 上用 tkinter（Python 內建）開一個最上層的視窗。
- 其他情況（Linux、dry-run、沒有 tkinter）回 None 並說明：網頁就只留文字欄位。
"""

from __future__ import annotations

import logging
import os
import threading

log = logging.getLogger(__name__)

KINDS = ("file", "folder", "program", "audio")
_lock = threading.Lock()  # Tk 一次只能有一個


def tk_available() -> bool:
    if os.name != "nt":
        return False
    try:
        import tkinter  # noqa: F401
    except ImportError:
        return False
    return True


def pick_with_tk(kind: str) -> str | None:
    """在呼叫的這條執行緒建一個隱形的 Tk、開對話框、關掉。"""
    import tkinter
    from tkinter import filedialog

    if kind not in KINDS:
        raise ValueError(kind)
    with _lock:
        root = tkinter.Tk()
        try:
            root.withdraw()
            root.attributes("-topmost", True)
            if kind == "folder":
                got = filedialog.askdirectory(parent=root, title="選一個資料夾")
            elif kind == "program":
                got = filedialog.askopenfilename(parent=root, title="選一個程式",
                                                 filetypes=[("程式", "*.exe *.cmd *.bat *.ps1 *.lnk"), ("全部", "*.*")])
            elif kind == "audio":
                got = filedialog.askopenfilename(parent=root, title="選一個音樂檔或播放清單",
                                                 filetypes=[("音樂", "*.mp3 *.m4a *.flac *.wav *.ogg *.m3u *.m3u8 *.wpl"),
                                                            ("全部", "*.*")])
            else:
                got = filedialog.askopenfilename(parent=root, title="選一個檔案")
        finally:
            root.destroy()
    return got or None
