"""Windows 的「這是從網路下載的」標記（Mark-of-the-Web：NTFS 的 ``Zone.Identifier`` 資料流）。

「我的東西」（P9，``gesture_toy/myfiles.py``）複製檔案時要**把這個標記一起帶過去**：不然複製一份＝幫下載來的程式洗掉
SmartScreen／Office 的「受保護的檢視」警告（docs/plans/v040-experience.md 7.3）。從 .zip 匯入時也一樣：
.zip 本身有標記，解出來的每一個檔都蓋上同一個標記（跟檔案總管「解壓縮全部」的做法一樣）。

- 只讀、只寫 ``<檔案>:Zone.Identifier`` 這一個資料流；內容是幾行文字（``[ZoneTransfer] ZoneId=3`` 之類），最多 :data:`MAX_BYTES`。
- 路徑一律是 Python 的 ``str``：Windows 上的 ``open`` 走 ``CreateFileW``（Unicode），中文路徑照樣讀得到（契約 1.2）。
- 不是 Windows、不是 NTFS（FAT32、exFAT 的隨身碟沒有資料流）、沒有標記：讀回 None、寫回 False，複製照常。
- 先寫到暫存檔、再改名：資料流跟著檔案一起改名，所以複製好的檔一出現就已經帶著標記。

``system`` 參數只給測試用（在 Linux 上假裝是 Windows：``檔名:Zone.Identifier`` 會是旁邊的一個普通檔，剛好拿來驗）。
"""

from __future__ import annotations

import logging
import os

log = logging.getLogger(__name__)

STREAM = ":Zone.Identifier"
MAX_BYTES = 64 * 1024   # 正常的標記不到 1 KB；再大就不是我們認得的東西，不搬


def read(path: str | os.PathLike, system: str = os.name) -> bytes | None:
    """``path`` 的下載標記（原樣的位元組）；沒有、讀不到、不是 Windows＝None。"""
    if system != "nt":
        return None
    try:
        with open(os.fspath(path) + STREAM, "rb") as f:
            data = f.read(MAX_BYTES + 1)
    except OSError:
        return None
    if not data or len(data) > MAX_BYTES:
        return None
    return data


def write(path: str | os.PathLike, data: bytes, system: str = os.name) -> bool:
    """把標記寫到 ``path`` 上。做不到（不是 NTFS、權限）＝False，不丟例外。"""
    if system != "nt" or not data or len(data) > MAX_BYTES:
        return False
    try:
        with open(os.fspath(path) + STREAM, "wb") as f:
            f.write(data)
    except OSError:
        log.debug("寫不了下載標記", exc_info=True)
        return False
    return True


def copy(src: str | os.PathLike, dst: str | os.PathLike, system: str = os.name) -> bool:
    """``src`` 有標記就原樣蓋到 ``dst``；回傳有沒有帶過去。"""
    data = read(src, system)
    return bool(data) and write(dst, data, system)
