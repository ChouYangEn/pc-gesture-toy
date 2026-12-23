"""媒體控制的畫面（web/media.js、media.css）：狀態 → 球上的 class、少一點動畫的那條路、掛在哪裡。

純函式用 node 在一個假的 window 裡跑（沒有 node 就 skip）；畫面長怎樣看 docs/screenshots/media-*.png，
真的點一遍是 tests/e2e/e2e.cjs。
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parent.parent / "gesture_toy" / "web"
MEDIA_JS = WEB / "media.js"

HARNESS = r"""
const vm = require('vm');
const fs = require('fs');
const ctx = { window: {}, console };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), ctx);
const M = ctx.window.GTMedia;
const snap = (state) => ({ indicator: { state, orbs: ['media', 'tunes'], app: 'chrome', name: 'Chrome' } });
const out = {
  classes: {}, plans: {},
  clock: [M.clock(0), M.clock(83), M.clock(3725), M.clock(null)],
  isMedia: [
    M.isMediaMenu({ id: 'media', type: 'menu', items: [] }, snap('none')),
    M.isMediaMenu({ id: 'x', type: 'menu', items: ['media.next'] }, null),
    M.isMediaMenu({ id: 'web', type: 'menu', items: ['wiki'] }, snap('playing')),
    M.isMediaMenu({ id: 'media', type: 'url' }, snap('playing')),
  ],
};
for (const s of ['playing', 'paused', 'none', 'bogus']) {
  for (const reduce of [false, true]) {
    out.classes[s + (reduce ? '/reduce' : '')] = M.orbClasses(s, reduce);
    out.plans[s + (reduce ? '/reduce' : '')] = M.paintPlan(snap(s), reduce);
  }
}
out.plans.empty = M.paintPlan(null, false);
const acts = { 'kit.sound': { id: 'kit.sound', type: 'menu', items: ['sound.volume_up'] },
  sub: { id: 'sub', type: 'menu', items: ['sound.mic_mute'] }, web: { id: 'web', type: 'menu', items: ['wiki'] } };
out.sound = [
  M.hasSound({ id: 'kit.media', type: 'menu', items: ['media.next', 'kit.sound'] }, acts),
  M.hasSound({ id: 'x', type: 'menu', items: ['sub'] }, acts),
  M.hasSound({ id: 'kit.sound', type: 'menu', items: [] }, acts),
  M.hasSound({ id: 'y', type: 'menu', items: ['web', 'media.next'] }, acts),
  M.hasSound({ id: 'z', type: 'url' }, acts),
];
out.soundPlan = [
  M.soundPlan({ available: true, volume: 0.42, muted: false, mic: true }),
  M.soundPlan({ available: false, volume: null, muted: null, mic: false, reason: '讀不到' }),
  M.soundPlan({ available: false, volume: null, muted: null, mic: null, reason: '讀不到' }),
  M.soundPlan(null),
];
const all = ['play_pause', 'next', 'prev', 'seek_back', 'seek_forward', 'faster', 'slower', 'speed_reset'];
out.fallback = [M.fallbackMode(false, all), M.fallbackMode([], all), M.fallbackMode(['slower', 'faster', 'speed_reset'], all),
  M.fallbackMode(true, all), M.fallbackMode(all, all), M.fallbackMode(['next'], all)];
out.parts = (ctx.window.GTParts || []).map((p) => p.name);
process.stdout.write(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def logic():
    node = shutil.which("node")
    if node is None:
        pytest.skip("沒有 node")
    r = subprocess.run([node, "-e", HARNESS, str(MEDIA_JS)], capture_output=True, text=True, encoding="utf-8",
                       shell=False, check=False, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_state_to_orb_classes(logic):
    c = logic["classes"]
    assert c["playing"] == ["m-playing"]
    assert c["paused"] == ["m-paused"] and c["paused/reduce"] == ["m-paused"]
    assert c["none"] == [] and c["bogus"] == [] and c["none/reduce"] == []


def test_reduced_motion_keeps_the_sign_but_stops_it(logic):
    assert logic["classes"]["playing/reduce"] == ["m-playing", "m-static"]
    css = (WEB / "media.css").read_text(encoding="utf-8")
    # m-static（media.js 看 prefers-reduced-motion 加的）與 CSS 自己的 media query 兩邊都停動畫
    assert re.search(r"\.m-static \.m-eq i, \.m-static \.m-ring \{ animation: none !important; \}", css)
    block = css[css.index("@media (prefers-reduced-motion: reduce)"):]
    assert ".m-eq i, .m-ring, .edge-strip::before { animation: none !important; }" in block


def test_paint_plan_marks_every_media_orb_and_the_body(logic):
    p = logic["plans"]
    assert p["playing"]["state"] == "playing" and p["playing"]["orbs"] == {"media": ["m-playing"], "tunes": ["m-playing"]}
    assert p["paused"]["orbs"]["tunes"] == ["m-paused"]
    assert p["none"]["orbs"] == {"media": [], "tunes": []}
    assert p["bogus"]["state"] == "none" and p["empty"] == {"state": "none", "orbs": {}, "app": "", "name": ""}


def test_helpers(logic):
    assert logic["clock"] == ["0:00", "1:23", "1:02:05", ""]
    assert logic["isMedia"] == [True, True, False, False]


def test_sound_rows_follow_what_the_menu_holds(logic):
    """卡片最下面的音量、麥克風：選單裡（含下一層）有聲音（sound.*、kit.sound）才畫；讀不到的那一列不畫。"""
    assert logic["sound"] == [True, True, True, False, False]
    vol, mic_only, nothing, empty = logic["soundPlan"]
    assert vol == {"volume": 42, "muted": False, "mic": True, "show": True, "reason": ""}
    assert mic_only == {"volume": None, "muted": None, "mic": False, "show": True, "reason": "讀不到"}
    assert nothing["show"] is False and nothing["reason"] == "讀不到" and empty["show"] is False


def test_fallback_keys_modes_for_the_settings_page(logic):
    assert logic["fallback"] == ["off", "off", "speed", "all", "all", "custom"]


def test_the_settings_page_is_a_part(logic):
    """「媒體與聲音」一頁從 window.GTParts 的 settings(h) 接進設定畫面（不改 settings.js）。"""
    assert logic["parts"] == ["media"]
    js = MEDIA_JS.read_text(encoding="utf-8")
    assert "views: { media: () => settingsView(h) }" in js and "op: 'set_section', section: 'media'" in js
    # 自動按「略過」：打開之前一定先給人看那一句說明（media.skip.AUTO_NOTICE，從 GET /api/media 的 skip.notice 來）
    assert "snap.skip && snap.skip.notice" in js and "auto_press_skip: true" in js


def test_the_card_and_the_events_are_wired_in():
    orbs = (WEB / "orbs.js").read_text(encoding="utf-8")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    assert "window.GTMedia.mount(core, menu, head)" in orbs
    assert "case 'media': if (window.GTMedia) window.GTMedia.onEvent(ev, core)" in app
    assert "window.GTMedia.start(core)" in app
    js = MEDIA_JS.read_text(encoding="utf-8")
    # 只走這兩個 POST（固定的 op／數字、清單上的播放器）與兩個 GET
    calls = set(re.findall(r"'(/api/media[\w/]*)'", js))
    assert calls == {"/api/media", "/api/media/command", "/api/media/target", "/api/media/thumbnail", "/api/media/skip"}
    # 其他的 API：只有設定頁讀建議的手勢（只讀）；寫設定一律走設定畫面的 h.save
    assert set(re.findall(r"'(/api/(?!media)[\w/]*)'", js)) == {"/api/kits/list"}


def test_nothing_skips_or_blocks_ads():
    """廣告的唯一一件事：YouTube 自己出現「略過」按鈕之後，用無障礙 API 按它（docs/media.md「按 YouTube 自己的『略過』」）。

    不擋、不提早跳過：媒體控制的程式裡沒有注入腳本、遠端除錯、碰播放器廣告元素、擋廣告、用旗標重開瀏覽器的東西；
    按「略過」那條路只呼叫 UI Automation 的 find／press（不下 Windows 媒體控制的指令、不跳位置、不改速度、不靜音、不送鍵——
    tests/test_media_skip.py::test_pressing_skip_touches_nothing_else 用假的跑一遍）；Invoke() 只在名字重新確認過之後。"""
    root = WEB.parent
    files = [MEDIA_JS, WEB / "media.css", root / "platform" / "media_smtc.py", root / "platform" / "appwindows.py",
             root / "platform" / "uia.py", *sorted((root / "media").glob("*.py"))]
    forbidden = re.compile(r"ytp-ad|adblock|ad[ _-]?block|executeScript|execute_script|remote-debugging|devtools|"
                           r"chrome-extension|<script|eval\(|\bmute\b|--force-renderer-accessibility\"", re.IGNORECASE)
    hits = [f"{f.name}: {m.group(0)}" for f in files for m in forbidden.finditer(f.read_text(encoding="utf-8"))]
    assert not hits, hits
    skip = (root / "media" / "skip.py").read_text(encoding="utf-8")
    press = skip[skip.index("    def press("):skip.index("    def configure(")]
    # 按「略過」那條路：不下媒體控制的指令（跳位置、改速度）、不送鍵、不送媒體鍵
    for word in ("backend.command", "send_keys", "send_media_key", "seek", "rate"):
        assert word not in press, word
    uia = (root / "platform" / "uia.py").read_text(encoding="utf-8")
    assert uia.count(").Invoke()") == 1  # 只有一個地方按，就在重新確認名字、按得下去、看得到之後
    start = uia.index("    def _press(")
    body = uia[start:uia.index("    def find(", start)]
    assert body.index("name_ok(") < body.index(".Invoke()") and "CurrentIsEnabled" in body and "CurrentIsOffscreen" in body


def test_the_edge_strip_shows_a_playing_dot():
    css = (WEB / "media.css").read_text(encoding="utf-8")
    assert 'body[data-media="playing"] .edge-strip::before' in css
    assert "document.body.dataset.media" in MEDIA_JS.read_text(encoding="utf-8")
