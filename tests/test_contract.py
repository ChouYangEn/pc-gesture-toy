"""v0.4.0 的契約（P0，docs/plans/v040-contract.md）：事件名、平台層的方法、設定的空殼、掛載點。

這些是十幾包同時開工的共同約定：**改這裡＝改契約**，契約文件要一起改、跟每一包說。
全部用 DryRunPlatform、TestClient、假的擴充：不碰真的鏡頭、真的視窗。
"""

from __future__ import annotations

import inspect
import re
from dataclasses import fields
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from gesture_toy import config as configmod
from gesture_toy import events, hooks, paths, settings
from gesture_toy.actions import ActionResult
from gesture_toy.gestures.synthetic import frames2
from gesture_toy.platform import mouse as mousemod
from gesture_toy.platform import audio as audiomod
from gesture_toy.platform import overlay as overlaymod
from gesture_toy.platform.base import FULLSCREEN_STATES, SESSION_EVENTS, Foreground, Platform
from gesture_toy.platform.dryrun import DryRunPlatform
from gesture_toy.runtime import Runtime
from gesture_toy.server import create_app

from conftest import PORT, TOKEN, auth, wait_for

ROOT = Path(__file__).resolve().parent.parent
PKG = ROOT / "gesture_toy"
WEB = PKG / "web"
CONTRACT = ROOT / "docs" / "plans" / "v040-contract.md"

MINI = """
[[actions]]
id = "play"
type = "hotkey"
label = "播放"
keys = ["playpause"]

[[actions]]
id = "site"
type = "url"
label = "網站"
url = "https://example.com"

[gestures.bindings]
"pose.thumbs_up" = "play"
"""


def make(tmp_path, platform, text: str = MINI) -> Runtime:
    return Runtime(configmod.parse(text), platform, token=TOKEN, port=PORT, home=tmp_path)


def capture(r: Runtime) -> list[dict]:
    got: list[dict] = []
    real = r.hub.publish
    r.hub.publish = lambda ev: (got.append(ev), real(ev))[1]
    return got


# ---------------------------------------------------------------- 事件

V040_EVENTS = {"presence", "system", "history", "myfiles", "quick"}


def test_v040_event_names_are_registered():
    assert V040_EVENTS <= set(events.EVENTS)
    assert all(isinstance(v, str) and v for v in events.EVENTS.values())


def test_every_published_and_handled_event_name_is_registered():
    """程式裡每一個 ``"type": "<名字>"`` 的事件、app.js 的 handle() 每一個 case 都要在 events.EVENTS 裡（打錯字就抓到）。"""
    published = set()
    for f in PKG.rglob("*.py"):
        published |= set(re.findall(r'"type":\s*"([a-z_]+)"', f.read_text(encoding="utf-8")))
    published -= {"http", "lifespan", "websocket", "http.request", "http.disconnect"}  # ASGI 的 scope／message，不是事件
    assert published <= set(events.EVENTS), sorted(published - set(events.EVENTS))
    app_js = (WEB / "app.js").read_text(encoding="utf-8")
    handle = app_js[app_js.index("function handle(ev)"):app_js.index("function setConn(")]
    handled = set(re.findall(r"case '([a-z_]+)'", handle))
    assert handled <= set(events.EVENTS), sorted(handled - set(events.EVENTS))
    assert {"presence", "system"} <= handled  # P4 畫手的狀態、P3 的工作階段：核心先接好，轉給 nav.js 與 layout


def test_presence_event_shape_is_pinned():
    from gesture_toy.gestures import presence

    assert presence.STATES == ("off", "engaged", "paused")
    assert presence.MODES == ("", "nav", "mouse", "scroll")
    assert presence.EDGES == ("", "left", "right", "top", "bottom")
    snap = presence.idle()
    assert set(snap) == {"state", "mode", "hand", "occupied", "edge", "reason"} and snap["state"] == "off"


# ---------------------------------------------------------------- 擴充（runtime、server 的掛載點）

def test_extension_table_is_pinned():
    names = [row[0] for row in hooks.EXTENSIONS]
    prefixes = [row[2] for row in hooks.EXTENSIONS]
    assert names == ["presence", "system", "kits", "controls", "myfiles", "history", "calibrate", "wizard"]
    assert [row[3] for row in hooks.EXTENSIONS] == ["P1", "P3", "P5", "P10", "P9", "P11", "P12", "P8"]
    assert len(set(names)) == len(names) and len(set(prefixes)) == len(prefixes)
    assert not set(names) & hooks.CORE_KEYS and not set(prefixes) & hooks.CORE_PREFIXES
    for name, module, prefix, _owner in hooks.EXTENSIONS:
        mod = __import__(module, fromlist=["make"])
        assert callable(mod.make), module
        assert re.fullmatch(r"[a-z][a-z0-9-]*", prefix)


def test_core_keys_match_the_state_the_runtime_sends(tmp_path, platform):
    """hooks.CORE_KEYS 擋擴充撞名：它一定要等於核心真的放在 /api/state 的 key（多了一個核心的 key 就要補進去）。"""
    r = make(tmp_path, platform)
    try:
        st = r.public_state()
        ext_keys = {e.name for e in r.ext.values() if e.public() is not None}
        assert set(st) - ext_keys == hooks.CORE_KEYS
        assert st["presence"]["state"] == "off" and st["system"] == {"session": "active", "fullscreen": "none"}
    finally:
        r.shutdown()


def test_extension_hooks_have_the_contract_signatures():
    want = {
        "start": [], "shutdown": [], "on_config": ["new", "old"], "poll": ["now"], "public": [],
        "routes": ["router", "kit"], "on_frame": ["t", "hands", "visible"], "filter_samples": ["t", "samples"],
        "skip_reason": ["action_id", "source", "hand"], "before_action": ["action", "source"],
        "after_action": ["result", "source"], "on_ui": ["op", "source"],
    }
    for name, params in want.items():
        got = list(inspect.signature(getattr(hooks.Extension, name)).parameters)[1:]
        assert got == params, name


class Probe(hooks.Extension):
    """記下每一個掛載點被叫到的時候；也可以擋一個動作、一個手勢。"""

    SKIP_WHY = {"probe": "探針說不要"}
    ROUTES = ((("GET",), "/hello", "只讀：回一個固定的字"),)

    def __init__(self, rt):
        super().__init__(rt)
        self.calls: list[tuple] = []
        self.block_action = ""
        self.block_gesture = False
        self.drop_hand = ""

    def start(self):
        self.calls.append(("start",))

    def shutdown(self):
        self.calls.append(("shutdown",))

    def on_config(self, new, old):
        self.calls.append(("on_config", len(new.actions), len(old.actions)))

    def poll(self, now):
        self.calls.append(("poll",))

    def public(self):
        return {"ok": True}

    def routes(self, router, kit):
        @router.get("/hello")
        async def hello() -> dict:
            return {"hello": "probe"}

    def on_frame(self, t, hands, visible):
        self.calls.append(("on_frame", tuple(sorted(hands))))

    def filter_samples(self, t, samples):
        self.calls.append(("filter_samples", tuple(sorted(samples))))
        return {h: s for h, s in samples.items() if h != self.drop_hand}

    def skip_reason(self, action_id, source, hand):
        self.calls.append(("skip_reason", action_id, source, hand))
        return "probe" if self.block_gesture else None

    def before_action(self, action, source):
        return "探針：這次不送" if action.id == self.block_action else None

    def after_action(self, result, source):
        self.calls.append(("after_action", result.action_id, result.ok, result.skipped))

    def on_ui(self, op, source):
        self.calls.append(("on_ui", op, source))


class Broken(hooks.Extension):
    def on_frame(self, t, hands, visible):
        raise RuntimeError("壞掉了")

    def after_action(self, result, source):
        raise RuntimeError("也壞掉了")

    def public(self):
        raise RuntimeError("還是壞掉了")


def with_probe(r: Runtime) -> Probe:
    probe = Probe(r)
    probe.name, probe.prefix = "probe", "probe"
    broken = Broken(r)
    broken.name = "broken"
    r.ext = hooks.Registry({**r.ext.exts, "probe": probe, "broken": broken})
    return probe


def test_runtime_calls_every_mount_point(tmp_path, platform):
    r = make(tmp_path, platform)
    probe = with_probe(r)
    got = capture(r)
    try:
        r.start()
        assert ("start",) in probe.calls
        assert r.public_state()["probe"] == {"ok": True} and "broken" not in r.public_state()
        r.ui_show(source="ui")
        r.ui_hide("ui")
        assert ("on_ui", "show", "ui") in probe.calls and ("on_ui", "hide", "ui") in probe.calls
        # 動作：做完一定 after_action；before_action 回一句話＝沒送出（skipped），不是錯誤
        assert r.run_action("play", "ui").ok
        probe.block_action = "site"
        res = r.run_action("site", "ui")
        assert not res.ok and res.skipped and res.message == "探針：這次不送"
        assert not [c for c in platform.calls if c[0] == "url"]  # 真的沒送
        ev = [e for e in got if e["type"] == "action"][-1]
        assert ev["skipped"] is True and ev["ok"] is False
        assert ("after_action", "play", True, False) in probe.calls and ("after_action", "site", False, True) in probe.calls
        # 手勢：每一包的 skip_reason 在核心的原因之後問；人話從那一包的 SKIP_WHY 來
        probe.block_gesture = True
        r.handle_gesture("pose.thumbs_up", "gesture", hand="right")
        gev = [e for e in got if e["type"] == "gesture"][-1]
        assert gev["suppressed"] == "probe" and gev["why"] == "探針說不要"
        assert ("skip_reason", "play", "gesture", "right") in probe.calls
        # 設定換了、server 的監看迴圈
        r.apply_config(configmod.parse(MINI.replace('label = "播放"', 'label = "播"')))
        assert ("on_config", len(r.config.actions), len(r.config.actions)) in probe.calls
        r.poll_extensions()
        assert ("poll",) in probe.calls
    finally:
        r.shutdown()
    assert ("shutdown",) in probe.calls


def test_camera_frames_reach_extensions_and_they_can_hide_a_hand_from_navigation(tmp_path, platform):
    """on_frame 每一格都看得到哪幾隻手；filter_samples 拿掉的手，用手選就看不到（手在忙、暫停：P1）。"""
    r = make(tmp_path, platform)
    probe = with_probe(r)
    got = capture(r)
    seq = frames2([(0.6, {"right": ((0.6, 0.4), None, "open")}), (0.2, {"right": ((0.6, 0.4), None, "pinch")}),
                   (0.8, {"right": ((0.6, 0.4), (0.6, 0.62), "pinch")}), (0.4, {"right": ((0.6, 0.62), None, "pinch")}),
                   (0.3, {"right": ((0.6, 0.62), None, "open")})])
    try:
        probe.drop_hand = "right"
        for t, hs in seq:
            r._on_frame(t, hs)
        assert ("on_frame", ("right",)) in probe.calls
        assert ("filter_samples", ("right",)) in probe.calls
        assert not [e for e in got if e["type"] == "nav" and e.get("op") == "move"]  # 那隻手被拿掉了：沒有導覽
        probe.drop_hand = ""
        for t, hs in seq:
            r._on_frame(t + 10, hs)
        assert [e for e in got if e["type"] == "nav" and e.get("op") == "move"]  # 不拿掉就照常
    finally:
        r.shutdown()


def test_a_broken_extension_is_logged_once_and_does_not_break_the_app(tmp_path, platform, caplog):
    r = make(tmp_path, platform)
    with_probe(r)
    try:
        for i in range(3):
            assert r.run_action("play", "ui").ok
        for t, hs in frames2([(0.5, {"right": ((0.5, 0.5), None, "open")})]):
            r._on_frame(t, hs)
        r.public_state()
    finally:
        r.shutdown()
    assert caplog.text.count("擴充 broken 的 after_action 出錯") == 1
    assert caplog.text.count("擴充 broken 的 on_frame 出錯") == 1


def test_extension_routes_live_under_their_prefix_and_need_the_token(tmp_path, platform):
    r = make(tmp_path, platform)
    with_probe(r)
    app = create_app(r, reload_interval=0)
    with TestClient(app, base_url=f"http://127.0.0.1:{PORT}") as c:
        assert c.get("/api/probe/hello", headers=auth()).json() == {"hello": "probe"}
        assert c.get("/api/probe/hello").status_code == 403
        assert c.get("/hello", headers=auth()).status_code == 404


def test_declared_extension_routes_are_exactly_the_mounted_ones_and_documented(runtime, client):
    """每一包的 ROUTES 跟真的掛上去的一樣（不多不少）、每一條都有「為什麼安全」、都在 docs/security.md 寫了。
    tests/test_server.py 的白名單＝核心的那張＋這裡收集的（加路由不用改那張表，改自己的 ROUTES）。"""
    app = client.app.app
    mounted = {(tuple(sorted(r.methods or [])), r.path) for r in app.routes if getattr(r, "path", "").startswith("/api/")}
    security = (ROOT / "docs" / "security.md").read_text(encoding="utf-8")
    for ext in runtime.ext.values():
        declared = {(tuple(sorted(m)), f"/api/{ext.prefix}{p}") for m, p, _why in ext.ROUTES}
        actual = {r for r in mounted if r[1].startswith(f"/api/{ext.prefix}/")}
        assert actual == declared, ext.name
        assert all(why.strip() for _m, _p, why in ext.ROUTES), ext.name
        for _m, path in declared:
            assert path in security, f"docs/security.md 要寫 {path}"


# ---------------------------------------------------------------- 平台層

V040_PLATFORM = {
    "last_foreground": ([], None), "restore_foreground": ([Foreground("x.exe")], False),
    "show_without_focus": (["t"], False), "elevated_at": ([1, 2], None), "fullscreen_state": ([], None),
    "secure_desktop": ([], None), "listen_session": ([lambda kind: None], None), "desktop_count": ([], None),
}


class Bare(Platform):
    """只有必要的方法：看 base 的預設。"""

    def send_hotkey(self, keys):
        pass

    def open_url(self, url, *, browser="default", profile="", private=False):
        pass

    def open_path(self, path):
        pass


def test_base_platform_says_unsupported_for_every_new_method():
    p = Bare()
    for name, (args, default) in V040_PLATFORM.items():
        assert getattr(p, name)(*args) == default, name


def test_dry_run_platform_fakes_every_new_method():
    p = DryRunPlatform()
    fg = p.last_foreground()
    assert isinstance(fg, Foreground) and fg.exe == "notepad.exe"
    p.foreground = Foreground("chrome.exe", "YouTube", elevated=False)
    assert p.last_foreground().exe == "chrome.exe"
    assert p.restore_foreground(fg) and ("restore_foreground", "notepad.exe") in p.calls
    assert p.show_without_focus("GestureToy ✦ Launcher")
    p.elevated = True
    assert p.elevated_at(10, 10) is True
    assert p.fullscreen_state() in FULLSCREEN_STATES
    p.fullscreen = "game"
    assert p.fullscreen_state() == "game"
    assert p.secure_desktop() is False
    seen = []
    stop = p.listen_session(seen.append)
    for kind in SESSION_EVENTS:
        p.emit_session(kind)
    assert seen == list(SESSION_EVENTS)
    stop()
    p.emit_session("lock")
    assert seen == list(SESSION_EVENTS)
    with pytest.raises(ValueError):
        p.emit_session("reboot")
    assert p.desktop_count() is None


def test_overlay_and_audio_follow_the_mouse_pattern():
    dry = DryRunPlatform()
    ov = overlaymod.for_platform(dry)
    assert isinstance(ov, overlaymod.RecordingOverlay)
    ov.show(10, 20, "engaged")
    ov.ring({"up": "中鍵", "right": "右鍵"}, "up")
    ov.show(10, 20, "paused", "暫停")
    ov.hide()
    assert ov.states() == ["engaged", "paused"] and ov.calls[-1] == ("hide",)
    with pytest.raises(ValueError):
        ov.show(0, 0, "dancing")
    real = type("Win", (), {"dry_run": False, "name": "windows"})()
    assert isinstance(overlaymod.for_platform(real), overlaymod.NullOverlay)
    au = audiomod.for_platform(dry)
    assert au.volume() == 0.5 and au.set_volume(2.0) and au.volume() == 1.0
    assert au.mic_muted() is False and au.set_mic_muted(True) and au.mic_muted() is True
    # Windows 的 Core Audio 是 P7 的（tests/test_media_sound.py 用假的 COM 測）；這裡不能叫真的（Windows CI 會改到那台的音量）
    nul = audiomod.for_platform(type("Other", (), {"dry_run": False, "name": "other"})())
    assert nul.volume() is None and not nul.set_volume(0.3) and nul.mic_muted() is None


def test_mouse_vocabulary_has_middle_side_buttons_and_horizontal_scroll():
    assert mousemod.BUTTONS == ("left", "right", "middle", "x1", "x2")
    m = mousemod.DryRunMouse()
    for b in mousemod.BUTTONS:
        m.click(b)
    m.hscroll(-1)
    assert m.calls[-1] == ("hscroll", -1) and not m.down
    assert inspect.signature(mousemod.Mouse.hscroll).parameters.keys() == {"self", "notches"}


def test_action_results_can_say_not_sent():
    r = ActionResult(ok=False, action_id="x", label="x", action_type="hotkey", source="ui", message="不是瀏覽器", skipped=True)
    assert r.public()["skipped"] is True
    assert ActionResult(ok=True, action_id="x", label="x", action_type="hotkey", source="ui").skipped is False


# ---------------------------------------------------------------- 設定的空殼

def test_v040_sections_are_known_and_default_to_the_contract():
    assert {"presence", "kits", "hotkeys", "privacy", "lock", "quick"} <= set(configmod.TOP_LEVEL)
    cfg = configmod.parse("")
    assert cfg.launcher_opts == configmod.LauncherOptions(open_at="smart", idle_collapse=5.0, after_run="auto",
                                                         frequent=True)
    p = cfg.presence
    assert (p.main_hand, p.disengage, p.keep_open, p.edge_warning, p.face_guard, p.face_zone, p.keyboard_line,
            p.ignore_far_hands, p.pause_in_games) == ("right", "fist", 20.0, True, True, None, None, True, True)
    assert cfg.kits.enabled == () and cfg.kits.kits == {} and cfg.kits.items == {}  # 0.3.0 的設定檔：沒開任何內建組
    assert cfg.hotkeys.keys == {}
    assert (cfg.privacy.history, cfg.privacy.history_size, cfg.privacy.show_recent, cfg.privacy.log_actions,
            cfg.privacy.usage) == ("session", 200, True, True, True)
    assert (cfg.lock.auto_lock, cfg.lock.scope) == (10.0, ("settings",))
    assert cfg.quick.enabled is False and cfg.quick.slots == {}
    assert (cfg.camera.num_hands, cfg.camera.retry) == (2, True)
    pub = cfg.public()
    assert {"launcher_opts", "presence", "kits", "hotkeys", "privacy", "quick"} <= set(pub)


def test_action_fields_for_v040():
    assert {"after_run", "no_history", "locked"} <= set(configmod.COMMON_FIELDS)
    assert "source" in configmod.TYPE_FIELDS["open"]
    a = configmod.Action("x", "url", "x")
    assert (a.after_run, a.no_history, a.locked, a.source) == ("auto", False, False, "")
    cfg = configmod.parse('[[actions]]\nid = "doc"\ntype = "open"\nlabel = "報告"\npath = "@files/doc/報告.docx"\n'
                          'source = "C:/Users/me/Documents/報告.docx"\nafter_run = "stay"\nno_history = true\n')
    doc = cfg.actions["doc"]
    assert (doc.after_run, doc.no_history, doc.source) == ("stay", True, "C:/Users/me/Documents/報告.docx")
    assert doc.public()["after_run"] == "stay" and doc.public()["no_history"] is True
    with pytest.raises(configmod.ConfigError) as exc:
        configmod.parse('[[actions]]\nid = "x"\ntype = "url"\nlabel = "x"\nurl = "https://example.com"\nafter_run = "later"\n')
    assert "after_run" in str(exc.value)


@pytest.mark.parametrize("prefix", ["kit.", "sound.", "mouse."])
def test_v040_builtin_prefixes_are_reserved(prefix):
    with pytest.raises(configmod.ConfigError) as exc:
        configmod.parse(f'[[actions]]\nid = "{prefix}mine"\ntype = "url"\nlabel = "x"\nurl = "https://example.com"\n')
    assert "保留給內建動作" in str(exc.value)


BAD_SECTIONS = [
    ('[launcher]\nopen_at = "random"', "[launcher].open_at"),
    ('[presence]\nmain_hand = "both"', "[presence].main_hand"),
    ('[presence]\nface_zone = [0.7, 0, 0.3, 0.4]', "[presence].face_zone"),
    ('[presence]\nface_zone = [0.3, 0.1]', "[presence].face_zone"),
    ('[kits]\nenabled = ["Media"]', "[kits].enabled"),
    ('[kits.browser]\nany_ap = true', "any_app"),
    ('[kits.item."kit.media.next"]\nkeys = ["a"]', "keys"),  # [kits.item.*] 不能改它送什麼
    ('[hotkeys]\n"nope" = ["ctrl", "k"]', "nope"),
    ('[hotkeys]\n"ui.toggle" = ["ctrl", "nokey"]', "nokey"),
    ('[privacy]\nhistory = "forever"', "[privacy].history"),
    ('[privacy]\nhistory_size = 77', "[privacy].history_size"),
    ('[lock]\nscope = ["everything"]', "[lock].scope"),
    ('[quick]\ndown = "play"', "[quick].down"),
    ('[quick]\nup = "nope"', "[quick].up"),
    ('[camera]\nnum_hands = 3', "[camera].num_hands"),
]


@pytest.mark.parametrize("text,where", BAD_SECTIONS)
def test_v040_sections_are_validated(text, where):
    with pytest.raises(configmod.ConfigError) as exc:
        configmod.parse(MINI + "\n" + text + "\n")
    assert where in str(exc.value)


def test_kits_pointing_at_kits_or_items_that_do_not_exist_still_load():
    """升級時內建的檔少一項、改名：設定檔照樣讀得進來（1.2；提示「這個內建工具已經沒有了」是 P5 的）。"""
    cfg = configmod.parse('[kits]\nenabled = ["media", "gone"]\n[kits.gone]\nhide = ["kit.gone.x"]\n'
                          '[kits.item."kit.gone.y"]\nlabel = "舊的"\n')
    assert cfg.kits.enabled == ("media", "gone") and cfg.kits.items["kit.gone.y"] == {"label": "舊的"}


def test_the_seed_config_still_loads_unchanged():
    """P0：種子照樣讀得進來。P5 換了種子（內建工具組、只綁三個手勢；tests/test_kits.py 守它的內容）：
    它開的每一組都真的有、沒有指到不存在的東西；0.3.0 的種子（tests/fixtures/actions-v030.toml）沒有 [kits]。"""
    cfg = configmod.parse(paths.seed_config().read_text(encoding="utf-8-sig"))
    assert cfg.kits.enabled and cfg.kits.active == cfg.kits.enabled and cfg.kits.notes == ()
    assert cfg.hotkeys.keys == {}
    old = configmod.load(Path(__file__).resolve().parent / "fixtures" / "actions-v030.toml")
    assert old.kits.enabled == () and not old.kits.declared and old.hotkeys.keys == {}


# ---------------------------------------------------------------- 設定畫面的寫入

def test_settings_ops_from_other_modules_go_through_the_same_validator(tmp_path):
    path = tmp_path / "actions.toml"
    path.write_text(MINI, encoding="utf-8")
    store = settings.Store(path)

    @hooks.settings_op("contract_probe")
    def probe(doc, op):
        doc["privacy"] = {"history": op["value"]}

    try:
        cfg = store.apply([{"op": "contract_probe", "value": "off"}], store.rev())
        assert cfg.privacy.history == "off"
        with pytest.raises(settings.SettingsError):  # 不合格的整批不寫
            store.apply([{"op": "contract_probe", "value": "forever"}], store.rev())
        assert configmod.load(path).privacy.history == "off"
        with pytest.raises(ValueError):
            hooks.settings_op("contract_probe")(lambda doc, op: None)
        with pytest.raises(settings.SettingsError):  # 核心的名字不會被換掉
            hooks.SETTINGS_OPS["set_section"] = probe
            store.apply([{"op": "set_section", "section": "nope", "values": {}}], store.rev())
    finally:
        hooks.SETTINGS_OPS.pop("contract_probe", None)
        hooks.SETTINGS_OPS.pop("set_section", None)


def test_set_section_writes_the_new_sections_but_not_the_launcher_items(tmp_path):
    path = tmp_path / "actions.toml"
    path.write_text(MINI, encoding="utf-8")
    store = settings.Store(path)
    cfg = store.apply([{"op": "set_section", "section": "presence", "values": {"main_hand": "left"}},
                       {"op": "set_section", "section": "launcher", "values": {"open_at": "top"}},
                       {"op": "set_section", "section": "hotkeys", "values": {"ui.lock": ["ctrl", "alt", "p"]}}],
                      store.rev())
    assert cfg.presence.main_hand == "left" and cfg.launcher_opts.open_at == "top"
    assert cfg.hotkeys.keys["ui.lock"] == ("ctrl", "alt", "p")
    with pytest.raises(settings.SettingsError):
        store.apply([{"op": "set_section", "section": "launcher", "values": {"items": ["play"]}}], store.rev())


def test_editing_an_action_keeps_the_v040_fields(tmp_path):
    """設定畫面改一個動作的名字，不能把手寫的 after_run、no_history 弄丟（put_action 會整張換掉）。"""
    js = (WEB / "settings.js").read_text(encoding="utf-8")
    assert re.search(r"const ACTION_EXTRA = \['after_run', 'no_history', 'locked'\];", js)
    as_action = js[js.index("function asAction(v)"):js.index("function commitEdit(")]
    assert "ACTION_EXTRA.forEach" in as_action and "source: d.source" in as_action
    assert settings.DROP_DEFAULTS["after_run"] == "auto" and settings.DROP_DEFAULTS["no_history"] is False
    assert settings.clean_action({"id": "a", "type": "url", "label": "a", "url": "https://example.com",
                                  "after_run": "auto", "no_history": False}) == {
        "id": "a", "type": "url", "label": "a", "url": "https://example.com"}


# ---------------------------------------------------------------- 檔案的位置

def test_v040_paths(monkeypatch, tmp_path):
    monkeypatch.setenv("GESTURE_TOY_HOME", str(tmp_path))
    assert paths.files_dir() == tmp_path / "files"
    assert paths.usage_file() == tmp_path / "usage.json"
    assert paths.history_file() == tmp_path / "history.jsonl"
    assert paths.onboarding_file() == tmp_path / "onboarding.json"
    assert paths.kits_dir() == paths.bundle_root() / "config" / "kits"
    assert paths.files_dir().parent == paths.config_dir() and paths.usage_file().parent == paths.state_dir()


# ---------------------------------------------------------------- 網頁的掛載點

def test_app_js_core_dispatches_to_parts():
    js = (WEB / "app.js").read_text(encoding="utf-8")
    assert "window.GTParts || []" in js and "startParts();" in js
    handle = js[js.index("function handle(ev)"):js.index("function setConn(")]
    assert "callParts('onEvent', ev)" in handle
    apply = js[js.index("function applyState(st)"):js.index("function handle(ev)")]
    assert "callParts('applyState', st)" in apply
    on_key = js[js.index("function onKey(e)"):]
    assert on_key.index("onModalKey(e)") < on_key.index("claimParts('onKey', e)") < on_key.index("settings.onKey(e)")
    # 每一格：frame() 決定這一格畫不畫（最多 20 fps、沒事時睡覺），真的畫的是 render()——各包的 frame 在那裡叫
    render = js[js.index("function render(now)"):js.index("function frame(now)")]
    assert "callParts('frame', now)" in render
    frame = js[js.index("function frame(now)"):]
    assert "render(now)" in frame[:frame.index("requestAnimationFrame(frame)")]
    assert "parts: { call: callParts, claim: claimParts" in js and "layer: () => $('#parts-layer')" in js


def test_settings_and_orbs_have_the_part_hooks():
    s = (WEB / "settings.js").read_text(encoding="utf-8")
    assert "core.parts.list()" in s and "p.settings(h)" in s
    for hook in ("homeTop', body", "menuTop', m, body", "editExtra', v, body"):
        assert "extras().hook('" + hook in s, hook
    o = (WEB / "orbs.js").read_text(encoding="utf-8")
    assert "core.parts.call('stackHead', menu, head)" in o and "core.parts.call('stackFoot', menu, foot)" in o
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert 'id="o-stack-foot"' in html and 'id="parts-layer"' in html


def test_each_part_file_registers_itself():
    from test_web import V040_PARTS_CSS, V040_PARTS_JS

    names = []
    for f in V040_PARTS_JS:
        text = (WEB / f).read_text(encoding="utf-8")
        m = re.search(r"\(window\.GTParts = window\.GTParts \|\| \[\]\)\.push\(\{\s*name: '([a-z]+)'", text)
        assert m, f
        names.append(m.group(1))
    assert names == [f[:-3] for f in V040_PARTS_JS]
    for f in V040_PARTS_CSS:
        assert (WEB / f).is_file()


def test_the_parts_layer_sits_between_the_sheets_and_the_toasts():
    from test_web import _z

    css = {p.name: p.read_text(encoding="utf-8") for p in WEB.glob("*.css")}
    layer = _z(css["app.css"], ".parts-layer ")
    assert _z(css["settings.css"], "body.has-settings .drawer, body.has-practice .drawer ") < layer
    assert layer < _z(css["nav.css"], ".air-banner ")  # 空中滑鼠開著的橫幅永遠看得到
    assert layer < _z(css["app.css"], ".toasts ") < _z(css["app.css"], ".modal-layer ")


# ---------------------------------------------------------------- 契約文件

def test_contract_document_names_every_mount_point():
    text = CONTRACT.read_text(encoding="utf-8")
    for word in ("hooks.EXTENSIONS", "events.EVENTS", "SETTINGS_OPS", "GTParts", "#parts-layer", "stackHead",
                 "stackFoot", "homeTop", "menuTop", "editExtra", "filter_samples", "before_action", "skipped",
                 "last_foreground", "listen_session", "files_dir", "model_asset_buffer"):
        assert word in text, word
    for name, _module, _prefix, owner in hooks.EXTENSIONS:
        assert f"`{name}`" in text and owner in text
    for ev in V040_EVENTS:
        assert f"`{ev}`" in text
