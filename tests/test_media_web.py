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


def test_the_card_and_the_events_are_wired_in():
    orbs = (WEB / "orbs.js").read_text(encoding="utf-8")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    assert "window.GTMedia.mount(core, menu, head)" in orbs
    assert "case 'media': if (window.GTMedia) window.GTMedia.onEvent(ev, core)" in app
    assert "window.GTMedia.start(core)" in app
    js = MEDIA_JS.read_text(encoding="utf-8")
    # 只走這兩個 POST（固定的 op／數字、清單上的播放器）與兩個 GET
    calls = set(re.findall(r"'(/api/media[\w/]*)'", js))
    assert calls == {"/api/media", "/api/media/command", "/api/media/target", "/api/media/thumbnail"}


def test_nothing_skips_or_blocks_ads():
    """不做跳過或擋廣告（YouTube 的條款；docs/media.md）：不點「略過廣告」、不碰播放器的廣告元素。"""
    root = WEB.parent
    files = [MEDIA_JS, WEB / "media.css", root / "platform" / "media_smtc.py", root / "platform" / "appwindows.py",
             *sorted((root / "media").glob("*.py"))]
    pattern = re.compile(r"ytp-ad|skip[ _-]?ad|ad[ _-]?skip|adblock|ad[ _-]?block|略過廣告", re.IGNORECASE)
    hits = [f.name for f in files if pattern.search(f.read_text(encoding="utf-8"))]
    assert not hits, hits


def test_the_edge_strip_shows_a_playing_dot():
    css = (WEB / "media.css").read_text(encoding="utf-8")
    assert 'body[data-media="playing"] .edge-strip::before' in css
    assert "document.body.dataset.media" in MEDIA_JS.read_text(encoding="utf-8")
