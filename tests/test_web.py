"""網頁的靜態檢查：兩種版面都在、檔案都送得出去、JS 只把自己的 SVG 放進 innerHTML、用到的 id 都存在。

畫面長怎樣要看截圖（node tools/screenshots.cjs）；這裡守的是「改了一個字串就整個壞掉」的那種錯。
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from conftest import auth

WEB = Path(__file__).resolve().parent.parent / "gesture_toy" / "web"
JS = sorted(WEB.glob("*.js"))
HTML = (WEB / "index.html").read_text(encoding="utf-8")


# v0.4.0 的每一包的網頁檔（P0 的空殼；誰負責見 docs/plans/v040-contract.md）。tests/test_contract.py 也看這兩張表
V040_PARTS_JS = ["kits.js", "controls.js", "wizard.js", "myfiles.js", "onboarding.js", "log.js", "help.js", "calibrate.js"]
V040_PARTS_CSS = ["kits.css", "controls.css", "wizard.css", "myfiles.css", "guide.css", "calibrate.css"]

def test_index_has_both_layouts_and_loads_layouts_before_the_core():
    assert 'id="orbs-root"' in HTML and 'id="grid-root"' in HTML
    scripts = re.findall(r'<script src="/static/([\w.]+)"', HTML)
    # defer 照順序：layout 先登記；fingers.js（手指組合的選擇器）給 settings.js、practice.js 用，要在它們前面
    # lab.js 用 window.GTSettingsExtra 掛設定頁；perf.js（「效能」）與 packs.js（「擴充組」）各自把前一份包起來：要在 lab.js 後面
    # v0.4.0 的每一包（window.GTParts，app.js 開機時叫）：P0 先放好每一包的一行，各包只改自己的檔（docs/plans/v040-contract.md）
    assert scripts == ["icons.js", "grid.js", "orbs.js", "fingers.js", "settings.js", "practice.js", "nav.js", "lab.js",
                       "perf.js", "packs.js", "media.js", *V040_PARTS_JS, "app.js"]
    assert all(re.search(r"<script [^>]*\bdefer\b", tag) for tag in re.findall(r"<script [^>]*>", HTML))
    assert re.findall(r'href="/static/([\w.]+\.css)"', HTML) == ["app.css", "orbs.css", "settings.css", "practice.css",
                                                                "nav.css", "media.css", *V040_PARTS_CSS]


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


def _z(css: str, selector: str) -> int:
    m = re.search(re.escape(selector) + r"\s*\{[^}]*?\bz-index:\s*(\d+)", css)
    assert m, selector
    return int(m.group(1))


def test_toasts_and_the_output_drawer_stay_above_the_settings_and_practice_sheets():
    """側邊欄 440 px 寬：設定那一片蓋住整個視窗。提示（存好了、存不了、設定檔被改過了…）與「存檔並試跑」的輸出抽屜
    以前都在它底下，等於沒有（tests/e2e 找到的）。對話框還是最上面。"""
    css = {p.name: p.read_text(encoding="utf-8") for p in WEB.glob("*.css")}
    settings_z = _z(css["settings.css"], ".set ")
    practice_z = _z(css["practice.css"], ".pr ")
    toasts_z = _z(css["app.css"], ".toasts ")
    modal_z = _z(css["app.css"], ".modal-layer ")
    assert max(settings_z, practice_z) < toasts_z < modal_z
    drawer_over = _z(css["settings.css"], "body.has-settings .drawer, body.has-practice .drawer ")
    assert drawer_over > max(settings_z, practice_z)
    # 同樣的權重，後載入的贏：這條規則要在 orbs.css（版面自己的抽屜 z-index）之後
    order = re.findall(r'href="/static/([\w.]+\.css)"', HTML)
    assert order.index("settings.css") > order.index("orbs.css")
    app_js = (WEB / "app.js").read_text(encoding="utf-8")
    on_key = app_js[app_js.index("function onKey(e)"):]
    assert on_key.index("closeDrawer()") < on_key.index("settings.onKey(e)")  # Esc 先關疊在上面的抽屜


def test_pinch_navigation_is_ignored_while_a_sheet_covers_the_toolbar():
    nav_js = (WEB / "nav.js").read_text(encoding="utf-8")
    block = re.search(r"const BLOCKING = \[([^\]]*)\]", nav_js)
    assert block and {"'has-modal'", "'has-settings'", "'has-practice'"} <= {x.strip() for x in block.group(1).split(",")}
    assert "BLOCKING.some(" in nav_js[nav_js.index("const canNav"):nav_js.index("const canNav") + 400]


def test_practice_states_the_configured_unlock_times():
    """練習場「解鎖」那一步的秒數照設定檔（靈敏度「容易」是 2.5 秒），不是寫死的 2 秒（截圖檢查時找到的）。"""
    js = (WEB / "practice.js").read_text(encoding="utf-8")
    timing = js[js.index("function timing()"):js.index("function camOff")]
    assert "g.arm_window" in timing and "g.arm_hold" in timing and "g.both_hold" in timing
    arm = js[js.index("key: 'arm'"):js.index("key: 'motion.swipe_up'")]
    assert "g.arm_hold" in arm and "g.arm_window" in arm


def test_only_real_mouse_movement_moves_the_orb_selection():
    """捏著選好一格、放開之前：畫面在不動的游標底下變（一疊展開、球升起來），Chromium 補送沒有位移的 mouseenter，
    以前會把選取搶到游標底下那一格，放開就執行了它（tests/e2e 偶爾抓到「下一首」變成「靜音」）。"""
    js = (WEB / "orbs.js").read_text(encoding="utf-8")
    assert "'mouseenter'" not in js.replace("（mouseenter／mousemove）", "")
    hover = js[js.index("function onHover"):js.index("function setKbd")]
    assert "e.movementX || e.movementY" in hover and "'mousemove'" in hover
    assert js.count("onHover(") >= 5  # 定義＋球、選項、狀態那一疊的列、狀態球


@pytest.mark.skipif(not shutil.which("node"), reason="沒有 node")
def test_numbers_on_screen_are_rounded_and_trimmed():
    src = (WEB / "app.js").read_text(encoding="utf-8")
    fn = re.search(r"window\.GTNum = function.*?\n};\n", src, re.S).group(0)
    script = "const window = {};\n" + fn + (
        "console.log(JSON.stringify([0.9774999999999999, 1.0, 2.5, 0.1, 100, 1.005e0, undefined, ''].map(window.GTNum)))")
    out = subprocess.run(["node", "-e", script], capture_output=True, encoding="utf-8", check=True).stdout
    assert json.loads(out) == ["0.98", "1", "2.5", "0.1", "100", "1", "", ""]


def test_every_gesture_parameter_has_a_chinese_name():
    from gesture_toy.gestures.detector import PRESETS
    from gesture_toy.gestures.library.catalog import PARAM_LIMITS

    src = (WEB / "settings.js").read_text(encoding="utf-8")
    table = re.search(r"const PARAMS = \{(.*?)\n    \};", src, re.S).group(1)
    named = set(re.findall(r"^\s+(\w+): \['[^']*[一-鿿]", table, re.M))
    keys = set(PARAM_LIMITS) | {k for p in PRESETS.values() for k in p}
    assert keys - named == set()


def test_help_texts_do_not_hard_code_the_arm_window():
    for name in ("practice.js", "app.js", "settings.js"):
        src = (WEB / name).read_text(encoding="utf-8")
        assert not re.search(r"(?<![\d.])2 秒內|arm_window: 2 ", src), name


def test_the_focused_row_is_scrolled_into_view():
    """擁有者：「用 snap＋上下的時候，選單有很多選項，旁邊的 slider 也要可以動」。以前 reveal() 拿 offsetTop 減 box.offsetTop：
    選項的 <li> 是 position: relative，算出來永遠是負的，選單一長就一直捲回最上面。現在沿著 offsetParent 一路加到捲動的那一層。"""
    js = (WEB / "orbs.js").read_text(encoding="utf-8")
    reveal = js[js.index("function reveal(box, node)"):js.index("function edges(box)")]
    assert "n = n.offsetParent" in reveal and "n !== box" in reveal and "node.offsetTop - box.offsetTop" not in reveal
    assert "behavior: 'smooth'" in reveal and "reduce()" in reveal  # 平滑，但 prefers-reduced-motion 時直接跳
    css = (WEB / "orbs.css").read_text(encoding="utf-8")
    rows = re.search(r"\.o-rows \{[^}]*\}", css).group(0)
    orbs = re.search(r"\.o-orbs \{[^}]*\}", css).group(0)
    assert "position: relative" in rows and "position: relative" in orbs  # offsetParent 的那一層就是捲動的那一層
    assert '.o-rows[data-more="down"]' in css and '.o-orbs[data-more="down"]' in css  # 還有東西的那一邊淡出
    # 換一頁從最上面開始；選到的那一列（鍵盤、捏、食指模式）一定叫 reveal
    assert "list.scrollTop = 0" in js
    set_sel = js[js.index("function setSel(i, domFocus)"):js.index("function back()")]
    assert "reveal($('#o-rows'), rows[sel].el)" in set_sel
    # 手勢盒：指標只對到看得到的那一段，指到上下緣就捲
    pr = (WEB / "practice.js").read_text(encoding="utf-8")
    assert "edgeScroll(ny)" in pr and "function edgeScroll" in pr


def test_the_hide_orb_is_the_last_stop_of_the_orb_column():
    """擁有者：「收起可以直接放在外面這一列的最下面，使用者可以直接往下拉就關掉」：內建、最後一顆、不能刪、不佔 1～9。"""
    js = (WEB / "orbs.js").read_text(encoding="utf-8")
    build = js[js.index("function buildRail()"):js.index("function fitRail()")]
    assert build.index("box.append(slot)") < build.index("box.append(hideOrb.slot)")  # 一般的球之後
    hide = js[js.index("function buildHideOrb()"):js.index("const isHide")]
    assert "o-num" not in hide and "'收起（Esc）'" in js and "contextmenu" not in hide  # 沒有數字、不能編輯
    assert "Math.min(orbs.length, focusOrb + 1)" in js  # ↓（捏著往下）最後一站是它
    assert "if (isHide(i)) { if (open) close(); showTip(null); core.hide(); return; }" in js
    info = js[js.index("navInfo() {"):js.index("navTarget() {")]
    assert "count: orbs.length + 2" in info and "'hide'" in info
    nav_js = (WEB / "nav.js").read_text(encoding="utf-8")
    assert "info.kind === 'hide'" in nav_js
    assert 'id="o-hide"' not in HTML  # 底下那顆小的收起鍵換成了這顆球（不要兩個）


@pytest.mark.skipif(not shutil.which("node"), reason="沒有 node")
def test_rejected_gesture_settings_are_explained_with_the_chinese_names():
    """參數頁存檔被 server 擋下來時，錯誤寫的是設定檔的鍵：換成畫面上的中文名字（PARAMS）與手勢的名字。"""
    from dataclasses import fields

    from gesture_toy import config as configmod
    from gesture_toy.gestures.detector import DetectorConfig

    src = (WEB / "settings.js").read_text(encoding="utf-8")
    table = re.search(r"const PARAMS = \{(.*?)\n    \};", src, re.S).group(1)
    named = set(re.findall(r"^\s+(\w+): \['[^']*[一-鿿]", table, re.M))
    assert {f.name for f in fields(DetectorConfig)} - named == set()  # [gestures] 的每一個數字都有名字
    show = src[src.index("function showProblems"):src.index("function showProblems") + 400]
    assert "plainProblem(p)" in show and "problems.map(plainProblem)" in src
    # 真的拿 server 的訊息跑一次
    mini = ('[[actions]]\nid = "a"\ntype = "url"\nlabel = "A"\nurl = "https://example.com"\n[launcher]\nitems = ["a"]\n'
            '[gestures]\narm_window = 99\n[gestures.params]\n"motion.swipe_left" = { distance = 99 }\n')
    with pytest.raises(configmod.ConfigError) as exc:
        configmod.parse(mini)
    fn = re.search(r"    function plainProblem\(p\) \{.*?\n    \}\n", src, re.S).group(0)
    script = ("const PARAMS = {" + table + "\n};\nconst paramName = (k) => (PARAMS[k] ? PARAMS[k][0] : k);\n"
              "const core = { gestureMeta: (id) => ({ text: id === 'motion.swipe_left' ? '左揮' : id }) };\n" + fn
              + "console.log(JSON.stringify(" + json.dumps(exc.value.problems) + ".map(plainProblem)))")
    out = json.loads(subprocess.run(["node", "-e", script], capture_output=True, encoding="utf-8", check=True).stdout)
    assert any(o.startswith("手勢的「準備好後幾秒內要滑」：") for o in out), out
    assert any(o.startswith("「左揮」的「快的一下至少滑多遠（手掌）」＝99：") for o in out), out
    assert not any("arm_window" in o or ".distance" in o for o in out), out


def test_the_air_mouse_click_limits_come_from_the_server():
    """實驗室那一頁的「每一組點擊至少隔幾秒」照 lab/air_mouse.py 寫死的數字講（server 在狀態裡帶 limits），不自己抄一份。"""
    from gesture_toy.lab import air_mouse

    js = (WEB / "lab.js").read_text(encoding="utf-8")
    assert "lim.click_gap" in js and "lim.burst_window" in js and "lim.burst_downs" in js
    assert not re.search(r"至少隔 0\.\d+ 秒|3 秒內點太多", js)
    rt = (Path(__file__).resolve().parent.parent / "gesture_toy" / "runtime.py").read_text(encoding="utf-8")
    assert '"click_gap": airmod.CLICK_GAP' in rt and air_mouse.CLICK_GAP > 0


@pytest.mark.parametrize("js", JS, ids=lambda p: p.name)
def test_no_function_is_declared_twice_in_the_same_scope(js):
    """同一層宣告兩次同名的 function，後面那個默默蓋掉前面那個（app.js 的 flashStrip：「認到了」的亮光變成「沒執行」的黃光，
    P4 只好在 nav.js 繞過去）。只看同一個縮排的（同一個 IIFE 裡的那一層）；不同的閉包各自的 draw() 不算。"""
    seen: dict[tuple[str, str], int] = {}
    for n, line in enumerate(js.read_text(encoding="utf-8").splitlines(), 1):
        m = re.match(r"^(\s*)(?:async\s+)?function\s+([\w$]+)\s*\(", line)
        if m and len(m.group(1)) <= 2:  # 檔案最上層、或包著整個檔案的那個 IIFE 的那一層
            key = (m.group(1), m.group(2))
            assert key not in seen, f"{js.name}:{n} 又宣告了一次 {m.group(2)}()（第一次在第 {seen[key]} 行）"
            seen[key] = n


def test_not_sent_is_its_own_amber_toast_and_the_confirm_is_on_the_row():
    """``ActionResult.skipped``（沒送出，契約 4.3）不是錯誤：黃色的「沒送出：原因」，不是紅色的錯；有後果的項目按了第一下
    （``confirm``＝幾秒內再按，計畫 1.9）寫在那一列上（``layout.confirm``），不跳會蓋住最下面那一列的提示。真的畫面在 e2e。"""
    app = (WEB / "app.js").read_text(encoding="utf-8")
    on_action = app[app.index("function onAction(ev)"):app.index("function applyConfig(")]
    assert "ev.skipped" in on_action and "toast('skip'" in on_action and "'沒送出：'" in on_action
    assert on_action.index("layout.confirm(") < on_action.index("claimParts('quietAction'")  # 先給那一列，P11 的鉤子照舊
    css = (WEB / "app.css").read_text(encoding="utf-8")
    assert re.search(r"\.toast\.skip\s*\{[^}]*border-color", css) and re.search(r"\.toast\.skip \.ico\s*\{[^}]*--amber", css)
    assert "toast(ev.skipped ? 'skip' : 'err'" in (WEB / "log.js").read_text(encoding="utf-8")  # P11 不記名的那一種也一樣
    orbs = (WEB / "orbs.js").read_text(encoding="utf-8")
    assert "confirm(id, secs)" in orbs and "再按一次確認（" in orbs
