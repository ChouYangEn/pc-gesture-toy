"""畫面的效能（效能優先是預設）：收著不動時瀏覽器一格都不用重畫。

2026-12 擁有者在 Windows 上試 v0.4.0：「用起來超級卡超級當，我沒有要你作精美的畫面，然後犧牲整體的速度」。
量出來（``tools/page_perf.cjs``：headless Chromium、沒有 GPU）：收著不動、鏡頭關著，Chromium 也吃掉一顆核心——
一片 7000×2000 的格子地板、三團光一直在飄、18 個 ``backdrop-filter``、一秒 60 格地重畫骨架與狀態。
這裡守的是「那些東西不會再回來」：規則是字面上的（掃 CSS／JS），真的數字用 ``node tools/page_perf.cjs`` 量
（docs/research.md「畫面的效能」）。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from gesture_toy import config as configmod

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "gesture_toy" / "web"
FULL = 'body[data-effects="full"]'

# 一直重複的動畫只准兩種：效能優先關掉的裝飾（選擇器以 body[data-effects="full"] 開頭），
# 或是「事情正在發生」才有、做完就停的（下面這張表：@keyframes 的名字 → 為什麼留著）
TRANSIENT = {
    "pulse": "動作正在執行的那一顆（做完就停）",
    "breathe": "對話框在忙、安裝的那一步、正在錄手勢（做完就停）",
    "bar-run": "不知道多久的進度條（做完就停）",
    "strip-refused": "手快出畫面了、那條光閃琥珀色（手回來就停）",
    "hint-up": "練習場：這一步手要怎麼動（只在練習場開著時）",
    "hint-left": "同上", "hint-right": "同上", "hint-pinch": "同上", "hint-both": "同上",
    "demo-hand": "練習場：滑動的示範（只在練習場開著時）",
    "demo-ring": "同上", "demo-trail-v": "同上", "demo-trail-h": "同上", "demo-ok": "同上",
}


def css_files() -> list[Path]:
    return sorted(WEB.glob("*.css"))


def rules(text: str):
    """(選擇器, 宣告) 一條一條給（@keyframes、@media 的殼不算；夠掃這幾支檔）。"""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"@keyframes[^{]+\{(?:[^{}]*\{[^{}]*\})*[^{}]*\}", "", text)
    for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", text):
        yield " ".join(m.group(1).split()), m.group(2)


@pytest.mark.parametrize("path", css_files(), ids=lambda p: p.name)
def test_no_blur_and_no_forced_layers_in_shipped_css(path):
    """模糊（backdrop-filter、filter: blur）每一格都要重算、蓋到的範圍越大越貴；will-change 讓每一個都自己佔一層。"""
    text = re.sub(r"/\*.*?\*/", "", path.read_text(encoding="utf-8"), flags=re.S)
    assert "backdrop-filter" not in text
    assert not re.search(r"filter:[^;]*blur\(", text)
    assert "will-change" not in text


@pytest.mark.parametrize("path", css_files(), ids=lambda p: p.name)
def test_endless_animations_are_opt_in_or_transient(path):
    for selector, body in rules(path.read_text(encoding="utf-8")):
        for decl in re.findall(r"animation(?:-name)?:\s*([^;]+)", body):
            if "infinite" not in decl:
                continue
            if all(part.strip().startswith(FULL) for part in selector.split(",")):
                continue
            names = {w for w in re.split(r"[\s,]+", decl) if w in TRANSIENT}
            endless = [seg for seg in decl.split(",") if "infinite" in seg]
            assert names and all(any(n in seg.split() for n in TRANSIENT) for seg in endless), (
                f"{path.name}: {selector} 一直在動（{decl.strip()}）：放進 {FULL} …，或確定它做完就停、登記在 TRANSIENT")


def test_the_moving_background_only_exists_with_full_effects():
    css = (WEB / "app.css").read_text(encoding="utf-8")
    assert ".floor { display: none; }" in css  # 7000×2000 的格子地板：預設根本不畫
    for name in ("drift-a", "drift-b", "drift-c", "floor", "twinkle"):
        uses = [sel for sel, body in rules(css) if re.search(rf"animation:\s*{name}\b", body)]
        assert uses and all(sel.startswith(FULL) for sel in uses), (name, uses)


def test_live_values_do_not_transition_layout():
    """一秒更新 20 次的東西（手指的長條、量表、偵測範圍上的點）不准掛 transition：兩次更新之間瀏覽器會每一格重排版面。"""
    pr = (WEB / "practice.css").read_text(encoding="utf-8")
    orbs = (WEB / "orbs.css").read_text(encoding="utf-8")
    for css, selectors in ((pr, (".pr-meter-bar i", ".pr-finger i", ".pr-hold i")), (orbs, (".o-cover-dot", ".o-arc"))):
        for want in selectors:
            body = next(b for s, b in rules(css) if s == want)
            for prop in re.findall(r"transition:\s*([^;]+)", body):
                assert not re.search(r"\b(width|height|left|top|all|stroke-dashoffset)\b", prop), (want, prop)


def test_effects_setting_defaults_to_light_and_reaches_the_page():
    cfg = configmod.load(ROOT / "config" / "actions.example.toml")
    assert cfg.app.effects == "light" and cfg.public()["effects"] == "light"
    assert configmod.EFFECTS == ("light", "full")
    src = (ROOT / "config" / "actions.example.toml").read_text(encoding="utf-8")
    assert configmod.parse(src.replace('effects = "light"', 'effects = "full"')).app.effects == "full"
    js = (WEB / "app.js").read_text(encoding="utf-8")
    assert "document.body.dataset.effects = cfg.effects === 'full' ? 'full' : 'light'" in js


def test_effects_setting_rejects_other_words(tmp_path):
    src = (ROOT / "config" / "actions.example.toml").read_text(encoding="utf-8")
    bad = tmp_path / "actions.toml"
    bad.write_text(src.replace('effects = "light"', 'effects = "fancy"'), encoding="utf-8")
    with pytest.raises(configmod.ConfigError) as err:
        configmod.load(bad)
    assert "effects" in str(err.value)


def test_the_page_draws_at_most_20_fps_and_sleeps_when_idle():
    js = (WEB / "app.js").read_text(encoding="utf-8")
    assert "const FRAME_MS = 50;" in js and "const IDLE_MS = 500;" in js
    frame = js[js.index("function frame(now)"):js.index("function frame(now)") + 700]
    assert "render(now)" in frame and "busy(now)" in frame and "setTimeout" in frame
    assert frame.count("requestAnimationFrame(frame)") == 2  # 兩條路都是「睡一下再排下一格」，沒有每個螢幕更新都醒來的那一條
    handle = js[js.index("function handle(ev)"):js.index("function setConn(")]
    assert "wake()" in handle[:300]  # server 的每一個事件都叫醒畫面（縮成一條時的骨架除外）


def test_the_skeleton_is_redrawn_only_when_it_changed_and_without_canvas_blur():
    js = (WEB / "app.js").read_text(encoding="utf-8")
    assert "ctx.shadowBlur" not in js  # canvas 的陰影＝每一筆一次高斯模糊
    draw = js[js.index("function drawHand("):js.index("function drawHand(") + 900]
    assert "S.rev" in draw and "if (v.key === key) return;" in draw
    assert "S.rev += 1" in js[js.index("case 'landmarks':"):js.index("case 'landmarks':") + 200]
    stage = js[js.index("function drawStage("):js.index("function toggleCamera(")]
    assert "getComputedStyle" not in stage.replace("if (!bodyFont) bodyFont = getComputedStyle(document.body).fontFamily;", "")
    fit = js[js.index("function fitCanvas("):js.index("function strokeBones(")]
    assert "canvasSize.get(cv)" in fit  # 大小是 ResizeObserver 記的，不是每一格問版面
