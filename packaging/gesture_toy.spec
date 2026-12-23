# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller：把 GestureToy 打包成 one-folder 的 GestureToy.exe（說明：docs/build.md）。

    pyinstaller --noconfirm --clean --workpath build/pyinstaller --distpath dist packaging/gesture_toy.spec
    tools\\build-exe.bat                 # Windows 上一鍵做同一件事
    dist/GestureToy/GestureToy.exe --selftest out.txt   # 建完一定跑：exit 0 才算建好

帶進去的東西（exe 旁邊的 _internal\\ 裡）：
- gesture_toy 套件的每一個模組與資料檔（網頁 web/ 等）——用 collect_submodules／collect_data_files，
  以後新增的模組、用字串載入的模組也不會漏。手勢庫 gesture_toy.gestures.library 也在裡面：純 Python、
  沒有資料檔（內建手勢的標準樣子是執行時用 library/synth.py 算的，所以 synth 一定要帶，下面另外寫明）；
  使用者自己錄的手勢在 %APPDATA%\\GestureToy\\gestures\\（paths.gestures_dir），不在 exe 裡。
- config/actions.example.toml：第一次啟動時複製成 %APPDATA%\\GestureToy\\actions.toml（paths.ensure_user_config）。
- config/packs/*.toml：擴充組（設定 → 擴充組 →「加入這組」才合進你的設定；paths.packs_dir）。
- config/kits/*.toml：內建工具組（v0.4.0；開著就每次啟動從這裡讀、不複製進你的設定；paths.kits_dir）。
- 手部模型 models/hand_landmarker.task（paths.bundle_root()/models，程式驗過 SHA-256 才用）：建置時用跟程式一樣的
  固定網址＋SHA-256 下載（gestures/model.py），exe 開鏡頭完全不連網。快取在 build/model/（或 GESTURE_TOY_MODEL_CACHE）。
- MediaPipe 的資料檔與原生程式庫（libmediapipe.dll 是用 ctypes 載入的，PyInstaller 自己看不到）、OpenCV、numpy、
  matplotlib（mediapipe 一 import 就會載它，只帶 Agg backend）。
- pywebview、pystray：**有裝才帶**（懸浮視窗與系統匣是選配；沒裝照樣建得起來）。
- PyWinRT（媒體控制，winrt-Windows.Media.Control）：**有裝才帶**；winrt-runtime 自己的 hook 收表格，這裡再明寫一次。
- comtypes（UI Automation：按 YouTube 自己的「略過」）：**有裝才帶**，純 Python。

- THIRD-PARTY-LICENSES.txt（被打包進去的每個套件與 Python 本身的授權全文、手部模型的來源與授權、pywebview 帶的
  WebView2 SDK 的授權，packaging/notices.py）與本專案的 LICENSE.txt。pystray（LGPL）收成一般的 .py 檔，換得掉。
  安裝程式（packaging/gesture_toy.iss）另外把這兩個檔放在安裝資料夾的最上層，打開資料夾就看得到。

不帶：測試、tkinter、sounddevice（MediaPipe 的錄音，import 失敗它自己會接住）、UPX 壓縮（UPX 壓過的 exe 比較容易被防毒誤判）。
瘦身：PyInstaller 收進來、但 GestureToy 永遠不會載入的檔（OpenCV 的 FFmpeg 外掛、MediaPipe 的 GPU 著色器編譯器、
Windows 10 內建的 UCRT、時區資料庫、matplotlib 的範例與多餘字型……）在 COLLECT 之前拿掉，每一條規則與理由在
packaging/prune.py；拿掉了什麼寫在 build/pruned.txt。v0.2.0 的 356 MB／1018 個檔，照這些規則是 277 MB／185 個檔。
"""

import importlib.util
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules

ROOT = Path(SPECPATH).resolve().parent  # noqa: F821 — SPECPATH 是 PyInstaller 給的
sys.path.insert(0, str(ROOT))

from gesture_toy import __version__  # noqa: E402
from gesture_toy.gestures.model import MODEL_NAME, MODEL_SHA256, MODEL_URL, ensure_model  # noqa: E402

APP = "GestureToy"


def _have(module: str) -> bool:
    return importlib.util.find_spec(module) is not None


def _not_test(name: str) -> bool:
    parts = name.split(".")
    return not any(p in ("test", "tests", "testing", "testdata") or p.endswith("_test") for p in parts)


# ---------------------------------------------------------------- 手部模型：同一個網址＋SHA-256（不對就整個建置失敗）
model_cache = Path(os.environ.get("GESTURE_TOY_MODEL_CACHE") or ROOT / "build" / "model")
model = ensure_model(model_cache)
print(f"[gesture_toy.spec] hand model: {model}")

datas = [
    (str(model), "models"),
    (str(ROOT / "config" / "actions.example.toml"), "config"),
    (str(ROOT / "config" / "packs"), "config/packs"),  # 擴充組（設定畫面「加入這組」；paths.packs_dir）
    (str(ROOT / "config" / "kits"), "config/kits"),    # 內建工具組（v0.4.0，P5；paths.kits_dir）：種子的首頁就是它們
]
datas += collect_data_files("gesture_toy")  # web/ 以及以後加進套件的任何資料檔
binaries = []
hiddenimports = collect_submodules("gesture_toy")
# 手勢庫：衝突檢查與 --selftest 在函式裡才 import synth（collect_submodules 也會抓到，明寫一次以免被過濾掉）
hiddenimports += ["gesture_toy.gestures.library", "gesture_toy.gestures.library.synth",
                  "gesture_toy.gestures.library.__main__"]

# ---------------------------------------------------------------- 鏡頭：MediaPipe（＋OpenCV、numpy 由各自的 hook 處理）
if _have("mediapipe"):
    datas += collect_data_files("mediapipe", excludes=["**/test/**", "**/testdata/**"])
    binaries += collect_dynamic_libs("mediapipe")  # tasks/c/libmediapipe.dll：importlib.resources＋ctypes 載入
    hiddenimports += collect_submodules("mediapipe", filter=_not_test)  # 含 mediapipe.tasks.c（只用字串指到）
    hiddenimports += ["cv2", "numpy"]
else:
    print("[gesture_toy.spec] WARNING: mediapipe is not installed; the exe will have no camera support")

# ---------------------------------------------------------------- 選配的視窗套件：有裝才帶
OPTIONAL = {
    "webview": ["webview", "webview.platforms.winforms", "webview.platforms.edgechromium"],
    "pystray": ["pystray"],
    "clr": ["clr"],  # pythonnet：pywebview 在 Windows 上用它開 WebView2
}
for module, names in OPTIONAL.items():
    if _have(module):
        hiddenimports += [n for n in names if n == module or sys.platform == "win32"]
        print(f"[gesture_toy.spec] optional: bundling {module}")
    else:
        print(f"[gesture_toy.spec] optional: {module} not installed, skipped")
if _have("webview"):
    # pywebview 自己的 hook 也會做；明寫一次，換版本時 hook 沒跟上也不會少：js/ 是注入網頁的腳本、lib/ 是 WebView2 組件
    datas += collect_data_files("webview", subdir="js")
    if sys.platform == "win32":
        datas += collect_data_files("webview", subdir="lib")
        binaries += collect_dynamic_libs("webview")

# ---------------------------------------------------------------- 媒體控制（Windows 的 SMTC，PyWinRT 4.x）：有裝才帶
# winrt-runtime 4.x 自己帶 PyInstaller hook（pyinstaller40 entry point）：收每個裝了的 projection 的 _table.pywinrt
# 並當成 hidden import——不用另外設定。這裡明寫一次我們用到的四個，hook 換版本沒跟上也不會少；
# --selftest 會真的 import winrt.windows.media.control，表格沒帶到就失敗（docs/media.md「打包」）。
WINRT = ["winrt.windows.media.control", "winrt.windows.foundation", "winrt.windows.foundation.collections",
         "winrt.windows.storage.streams"]
try:
    _winrt = _have("winrt") and _have(WINRT[0])
except ImportError:
    _winrt = False
if _winrt:
    hiddenimports += ["winrt.runtime", "winrt.system"] + WINRT
    for _pkg in WINRT:
        datas += collect_data_files(_pkg, includes=["_table.pywinrt"])
    print("[gesture_toy.spec] optional: bundling winrt (media control)")
else:
    print("[gesture_toy.spec] optional: winrt not installed, skipped (media control falls back to media keys)")
# UI Automation（按 YouTube 自己的「略過」，platform/uia.py）：comtypes 純 Python；只用它的核心（不用 comtypes.client，
# 不會在執行時產生、寫入任何程式碼），platform/uia.py 是在函式裡 import 的，這裡明寫一次
if _have("comtypes"):
    hiddenimports += ["comtypes", "comtypes.automation"]
    print("[gesture_toy.spec] optional: bundling comtypes (UI Automation)")

a = Analysis(  # noqa: F821
    [str(ROOT / "packaging" / "launcher.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=sorted(set(hiddenimports)),
    hookspath=[],
    hooksconfig={"matplotlib": {"backends": ["Agg"]}},
    runtime_hooks=[],
    excludes=["tkinter", "_tkinter", "pytest", "_pytest", "IPython", "PyQt5", "PyQt6", "PySide2", "PySide6",
              "sounddevice"],
    noarchive=False,
    optimize=0,
    # pystray 是 LGPL-3.0：收成一般的 .py 檔（_internal\pystray\），不壓進 PYZ，使用者才換得掉（packaging/notices.py）
    module_collection_mode={"pystray": "py"},
)
pyz = PYZ(a.pure)  # noqa: F821

# ---------------------------------------------------------------- 瘦身：拿掉永遠不會載入的檔（packaging/prune.py：規則＋理由）
sys.path.insert(0, str(ROOT / "packaging"))
import notices  # noqa: E402
import prune  # noqa: E402

a.binaries, _pruned_bin = prune.split(a.binaries)
a.datas, _pruned_dat = prune.split(a.datas)
print("[gesture_toy.spec] " + prune.report(_pruned_bin + _pruned_dat, ROOT / "build" / "pruned.txt")
      + " - see build/pruned.txt")

# ---------------------------------------------------------------- 授權：打包＝散布別人的套件，授權全文要一起帶（packaging/notices.py）

notice_file = ROOT / "build" / "THIRD-PARTY-LICENSES.txt"
listed = notices.write(notice_file, [t[0] for t in a.pure + a.binaries + a.datas],
                       skip=("gesture-toy", "pyinstaller", "pyinstaller-hooks-contrib"),
                       model=(MODEL_NAME, MODEL_URL, MODEL_SHA256))
print(f"[gesture_toy.spec] THIRD-PARTY-LICENSES.txt: Python + {', '.join(listed)}")
extra_files = [
    ("THIRD-PARTY-LICENSES.txt", str(notice_file), "DATA"),
    ("LICENSE.txt", str(ROOT / "LICENSE"), "DATA"),
]


def _version_info():
    """Windows 檔案內容裡的「詳細資料」（產品名稱、版本）。不是簽章，SmartScreen 仍會說「不明的發行者」。"""
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo,
    )

    nums = tuple(int(x) for x in (__version__.split(".") + ["0", "0", "0"])[:4] if x.isdigit())
    nums = (nums + (0, 0, 0, 0))[:4]
    return VSVersionInfo(
        ffi=FixedFileInfo(filevers=nums, prodvers=nums),
        kids=[
            StringFileInfo([StringTable("040904B0", [
                StringStruct("ProductName", APP),
                StringStruct("FileDescription", "GestureToy launcher"),
                StringStruct("FileVersion", __version__),
                StringStruct("ProductVersion", __version__),
                StringStruct("InternalName", APP),
                StringStruct("OriginalFilename", f"{APP}.exe"),
                StringStruct("LegalCopyright", "Apache-2.0"),
            ])]),
            VarFileInfo([VarStruct("Translation", [0x0409, 1200])]),
        ],
    )


exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,  # one-folder：DLL 與資料放在 _internal\，不是每次啟動都解壓到暫存資料夾
    name=APP,
    icon=str(ROOT / "packaging" / "gesture_toy.ico"),
    version=_version_info() if sys.platform == "win32" else None,
    console=False,  # 視窗程式：不開黑色主控台（訊息見 packaging/launcher.py）
    disable_windowed_traceback=False,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
)
coll = COLLECT(  # noqa: F821
    exe,
    a.binaries,
    a.datas + extra_files,
    strip=False,
    upx=False,
    name=APP,
)
