"""網頁的靜態檢查：兩種版面都在、檔案都送得出去、JS 只把自己的 SVG 放進 innerHTML、用到的 id 都存在。

畫面長怎樣要看截圖（node tools/screenshots.cjs）；這裡守的是「改了一個字串就整個壞掉」的那種錯。
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from conftest import auth

WEB = Path(__file__).resolve().parent.parent / "gesture_toy" / "web"
JS = sorted(WEB.glob("*.js"))
HTML = (WEB / "index.html").read_text(encoding="utf-8")


def test_index_has_both_layouts_and_loads_layouts_before_the_core():
    assert 'id="orbs-root"' in HTML and 'id="grid-root"' in HTML
    scripts = re.findall(r'<script src="/static/([\w.]+)"', HTML)
    # defer 照順序：layout 先登記；fingers.js（手指組合的選擇器）給 settings.js、practice.js 用，要在它們前面
    assert scripts == ["icons.js", "grid.js", "orbs.js", "fingers.js", "settings.js", "practice.js", "nav.js", "lab.js",
                       "app.js"]
    assert all(re.search(r"<script [^>]*\bdefer\b", tag) for tag in re.findall(r"<script [^>]*>", HTML))
    assert re.findall(r'href="/static/([\w.]+\.css)"', HTML) == ["app.css", "orbs.css", "settings.css", "practice.css",
                                                                "nav.css"]


def test_every_static_file_is_served(client):
    for name in re.findall(r'(?:src|href)="/static/([\w.]+)"', HTML):
        r = client.get(f"/static/{name}")
        assert r.status_code == 200, name


def test_state_tells_the_page_which_layout(client):
    cfg = client.get("/api/state", headers=auth()).json()["config"]
    assert cfg["layout"] == "orbs" and cfg["window"] == "sidebar"
    assert cfg["launcher"][:2] == ["desktop", "media"]


@pytest.mark.parametrize("js", JS, ids=lambda p: p.name)
def test_innerhtml_only_gets_our_own_svg(js):
    """設定檔來的字一律 textContent；innerHTML 只能放 icons.js 的圖示（ICON(...)）或清空。"""
    text = js.read_text(encoding="utf-8")
    for m in re.finditer(r"\.innerHTML\s*=\s*([^;]+);", text):
        rhs = m.group(1).strip()
        assert rhs.startswith("ICON(") or rhs in ("''", '""'), f"{js.name}: innerHTML = {rhs}"


def test_every_id_the_scripts_use_exists():
    html_ids = set(re.findall(r'\bid="([\w-]+)"', HTML))
    made_in_js = set()
    used = set()
    for js in JS:
        text = js.read_text(encoding="utf-8")
        made_in_js |= set(re.findall(r"\.id\s*=\s*'([\w-]+)'", text))
        used |= set(re.findall(r"\$\('#([\w-]+)", text))
    missing = used - html_ids - made_in_js
    assert not missing, f"JS 用到但頁面上沒有的 id：{sorted(missing)}"


def test_no_external_assets_or_libraries_in_scripts_and_styles():
    for f in [*JS, *sorted(WEB.glob("*.css"))]:
        text = f.read_text(encoding="utf-8")
        # 有主機名稱的網址才算連線（'https://' 這種輸入框的提示字不算）；SVG 的 namespace 也不是連線
        assert not re.search(r"https?://(?!www\.w3\.org/2000/svg)[\w-]+\.[\w.-]+", text), f.name
        assert "@import" not in text and "import(" not in text, f.name


def test_reduced_motion_is_respected():
    css = (WEB / "app.css").read_text(encoding="utf-8")
    assert "prefers-reduced-motion: reduce" in css
    orbs = (WEB / "orbs.js").read_text(encoding="utf-8")
    assert "reduceMotion" in orbs and "reduce()" in orbs  # JS 的彈簧動畫也會看這個設定


@pytest.mark.skipif(shutil.which("node") is None, reason="沒有 node")
@pytest.mark.parametrize("js", JS, ids=lambda p: p.name)
def test_scripts_parse(js):
    r = subprocess.run(["node", "--check", str(js)], capture_output=True, text=True, encoding="utf-8",
                       shell=False, check=False)
    assert r.returncode == 0, r.stderr


def test_scripts_use_the_canonical_gesture_names():
    """手勢的正式名稱是手勢庫目錄的 id（motion.swipe_up）；舊名字只准出現在 app.js 的對照表裡。"""
    for js in JS:
        text = js.read_text(encoding="utf-8")
        if js.name == "app.js":
            text = re.sub(r"const OLD_NAMES = \{.*?\};", "", text, flags=re.S)
        assert not re.search(r"'(swipe_(up|down|left|right)|both_palms)'", text), js.name


def test_every_gesture_endpoint_the_pages_call_exists(client):
    routes = {r.path for r in client.app.app.routes}
    text = "".join(js.read_text(encoding="utf-8") for js in JS)
    called = set(re.findall(r"'(/api/gestures/(?:record/[a-z]+))'", text))
    assert called == {"/api/gestures/record/start", "/api/gestures/record/discard", "/api/gestures/record/cancel",
                      "/api/gestures/record/finish"}
    assert called <= routes
    for verb in ("rename", "delete"):
        assert f"'/{verb}'" in text and f"/api/gestures/custom/{{gid}}/{verb}" in routes
