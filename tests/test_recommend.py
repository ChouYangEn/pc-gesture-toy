"""新增工具的精靈（P8）：``registry.recommend``（純函式）、``wizard.py`` 的比對與取名、``/api/wizard/*``、存檔是一批、復原。

v040-experience.md 2.4：已綁的不出現；捏／張開手掌／食指（／握拳）永遠不出現；有後果的只出現要準備的；有成功紀錄的排前面；
內建工具的建議手勢排第一。衝突一律問 controls.binding_conflicts（P10 的表），不在這裡另寫一份。
全部用 dry-run 的平台與 TestClient：不碰真的鏡頭、真的鍵盤。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from gesture_toy import config as configmod
from gesture_toy import controls, paths, wizard
from gesture_toy import kits as kitmod
from gesture_toy.gestures import registry
from gesture_toy.gestures.library.catalog import BY_ID, SPECS
from gesture_toy.platform.base import Foreground
from gesture_toy.platform.dryrun import DryRunPlatform
from gesture_toy.runtime import Runtime
from gesture_toy.server import create_app

from conftest import BASE, PORT, TOKEN, auth

SYSTEM = ("pose.pinch", "pose.open_palm", "pose.point", "pose.fist")

# 一組虛構的內建工具組：建議「搖滾」給 a；close 是有後果的（P5 的 danger）；copy 送 Ctrl+C（範本「複製」會用它）
DEMO_KIT = """
[pack]
id = "demo"
name = "示範"
summary = "測試用的一組"
menu = "kit.demo"

[pack.suggested_bindings]
"pose.rock" = "kit.demo.a"

[kit]
order = 5
version = "0.4.0"
danger = ["kit.demo.close"]

[launcher]
items = ["kit.demo"]

[[actions]]
id = "kit.demo"
type = "menu"
label = "示範"
icon = "star"
color = "#22d3ee"
items = ["kit.demo.a", "kit.demo.close", "kit.demo.copy"]

[[actions]]
id = "kit.demo.a"
type = "hotkey"
label = "甲"
icon = "star"
hint = "測試"
keys = ["ctrl", "f1"]

[[actions]]
id = "kit.demo.close"
type = "hotkey"
label = "關掉"
icon = "x"
hint = "測試"
keys = ["ctrl", "f9"]

[[actions]]
id = "kit.demo.copy"
type = "hotkey"
label = "複製"
icon = "stack"
hint = "測試"
keys = ["ctrl", "c"]
"""

BASE_TEXT = """
[[actions]]
id = "mine"
type = "menu"
label = "我的"
items = ["site"]

[[actions]]
id = "site"
type = "url"
label = "示範網站"
url = "https://example.com/notes/"

[[actions]]
id = "doc"
type = "open"
label = "報告"
path = "C:\\\\work\\\\Report.docx"

[[actions]]
id = "paste"
type = "hotkey"
label = "貼上"
keys = ["ctrl", "v"]

[[actions]]
id = "quit"
type = "hotkey"
label = "關視窗"
keys = ["alt", "f4"]

[[actions]]
id = "status"
type = "command"
label = "狀態"
argv = ["git", "status"]

[launcher]
items = ["mine"]

[gestures.bindings]
"motion.swipe_up" = "ui.show"
"two.both_open" = "ui.lock"
"pose.thumbs_up" = "site"
"""


@pytest.fixture
def demo_kit():
    """換一份只有「示範」那一組的工具組目錄，測完換回出貨的那一份（跟 tests/test_kits.py 的 use_kits 同一招）。"""
    cat = kitmod.load_catalog(texts={"demo": DEMO_KIT})
    assert cat.problems == (), cat.problems
    old = kitmod.set_catalog(cat)
    yield cat
    kitmod.set_catalog(old)


def cfg_of(extra: str = "", bindings: str = "", kits: str = '[kits]\nenabled = ["demo"]\n') -> configmod.Config:
    text = BASE_TEXT + bindings + "\n" + kits + extra
    return configmod.parse(text)


def ids(lst) -> list[str]:
    return [g["gesture"] for g in lst]


def spec(gid: str) -> dict:
    return BY_ID[gid].to_dict()


# ================================================================ recommend()：誰不出現

def test_bound_gestures_are_never_recommended_but_listed_as_used(demo_kit):
    cfg = cfg_of()
    r = registry.recommend({"type": "url", "url": "https://example.org"}, cfg)
    rec = ids(r["recommended"])
    assert rec and len(rec) == registry.RECOMMEND_LIMIT and len(set(rec)) == len(rec)
    for bound in ("motion.swipe_up", "two.both_open", "pose.thumbs_up"):
        assert bound not in rec and bound not in ids(r["others"])
        assert bound in ids(r["used"])
    used = {u["gesture"]: u for u in r["used"]}
    assert used["pose.thumbs_up"]["label"] == "示範網站" and used["pose.thumbs_up"]["bound_key"] == "pose.thumbs_up"
    assert used["motion.swipe_up"]["basic"] and not used["pose.thumbs_up"]["basic"]  # GestureToy 自己的：換之前要再問


@pytest.mark.parametrize("nav", [True, False])
def test_system_shapes_are_never_recommended(demo_kit, nav):
    cfg = cfg_of(extra=f"\n[navigation]\nenabled = {str(nav).lower()}\n")
    for action in ({"type": "url", "url": "https://example.org"}, "kit.demo.close", "paste", "kit.demo.a"):
        r = registry.recommend(action, cfg)
        assert not set(ids(r["recommended"])) & set(SYSTEM), action
        others = {o["gesture"]: o for o in r["others"]}
        for g in SYSTEM:  # 看全部手勢裡還在（人可以自己挑），但標了為什麼不推薦
            assert g in others and others[g]["why"], (action, g)
    assert set(SYSTEM) == set(controls.SYSTEM_SHAPES)  # 系統的手型只有 P10 那一張表


def test_high_risk_gestures_are_never_recommended(demo_kit):
    cfg = cfg_of()
    high = {s.id for s in SPECS if s.risk == "high" and s.fires}
    assert "motion.wave" in high
    for action in ({"type": "url", "url": "https://example.org"}, "paste", "kit.demo.close"):
        r = registry.recommend(action, cfg)
        assert not set(ids(r["recommended"])) & high


def test_non_firing_gestures_and_two_hand_gestures_for_one_hand_are_left_out(demo_kit):
    cfg = cfg_of()
    every = ids(registry.recommend("kit.demo.a", cfg)["recommended"]) + ids(registry.recommend("kit.demo.a", cfg)["others"])
    assert "two.zoom" not in every and "motion.pinch_drag" not in every  # 連續的手勢不能綁
    r = registry.recommend("kit.demo.a", cfg, "left")
    listed = r["recommended"] + r["others"] + r["used"]
    assert all(not g["two_hands"] for g in listed)
    assert all(g["key"] == "left." + g["gesture"] for g in r["recommended"])


def test_conflicts_come_from_the_controls_table_not_a_copy(demo_kit, monkeypatch):
    # 比 V 是「食指＋中指 上滑」的開頭（P10 的 FINGER_POSES）：綁了那個，比 V 就不推薦
    cfg = cfg_of(bindings='"fingers.1100.swipe_up" = "ui.show"\n')
    r = registry.recommend("kit.demo.a", cfg)
    assert "pose.v_sign" not in ids(r["recommended"])
    why = {o["gesture"]: o["why"] for o in r["others"]}["pose.v_sign"]
    assert "停太久會先觸發" in why
    # 推薦問的就是 controls.binding_conflicts：它說 OK 撞到了，OK 就不推薦
    real = controls.binding_conflicts

    def fake(cfg, key, action, catalog=None):
        out = real(cfg, key, action, catalog)
        if registry.split(key)[1] == "pose.ok":
            out.append(controls.Conflict("info", "lookalike", "測試：跟某個很像"))
        return out

    monkeypatch.setattr(controls, "binding_conflicts", fake)
    r2 = registry.recommend("kit.demo.a", cfg_of())
    assert "pose.ok" not in ids(r2["recommended"])
    assert {o["gesture"]: o["why"] for o in r2["others"]}["pose.ok"] == "測試：跟某個很像"


def test_a_gesture_bound_for_one_hand_is_free_for_the_other(demo_kit):
    cfg = cfg_of(bindings='"left.pose.ok" = "status"\n')
    assert "pose.ok" in ids(registry.recommend("kit.demo.a", cfg)["used"])            # 兩手都可以：左手的已經在用
    assert "pose.ok" in ids(registry.recommend("kit.demo.a", cfg, "left")["used"])
    right = registry.recommend("kit.demo.a", cfg, "right")
    assert "pose.ok" not in ids(right["used"]) and "pose.ok" in ids(right["recommended"] + right["others"])


def test_the_action_s_own_gesture_is_neither_recommended_nor_used(demo_kit):
    cfg = cfg_of()
    r = registry.recommend("site", cfg)  # 讚本來就綁著「示範網站」
    assert "pose.thumbs_up" not in ids(r["recommended"] + r["used"] + r["others"])


# ================================================================ 有後果的動作：只配要準備的

@pytest.mark.parametrize("action", ["kit.demo.close", "paste", "quit", {"type": "hotkey", "keys": ["ctrl", "v"]},
                                    {"type": "hotkey", "keys": ["shift", "delete"]}])
def test_careful_actions_only_get_gestures_that_need_preparation(demo_kit, action):
    cfg = cfg_of()
    r = registry.recommend(action, cfg)
    assert r["careful"]
    assert r["recommended"]
    for g in r["recommended"]:
        s = spec(g["gesture"])
        hold = registry.effective_hold(g["gesture"], s, cfg)
        prepared = s["clutch"] or (hold or 0) >= registry.PREP_HOLD or (g.get("params") or {}).get("hold", 0) >= registry.PREP_HOLD
        assert prepared and s["risk"] != "high", g
    # 看全部手勢：不用準備的（手指組合停 0.2 秒、畫圈）不能選，說為什麼
    others = {o["gesture"]: o for o in r["others"]}
    for g in ("fingers.1001.swipe_up", "motion.circle_cw", "motion.v_swipe_left", "motion.wave"):
        assert not others[g]["allowed"] and others[g]["why"], g
    # 已經在用的、不用準備的：不能「換過來」
    used = {u["gesture"]: u for u in r["used"]}
    assert used["pose.thumbs_up"]["allowed"] is True and used["pose.thumbs_up"].get("params") == {"hold": 1.0}


def test_static_poses_are_slowed_to_a_one_second_hold_for_careful_actions(demo_kit):
    cfg = cfg_of()
    r = registry.recommend("kit.demo.close", cfg)
    poses = [g for g in r["recommended"] + r["others"] if g["gesture"] == "pose.ok"]
    assert poses and poses[0]["params"] == {"hold": 1.0} and poses[0]["allowed"] is not False and not poses[0].get("why")
    big = registry.recommend("kit.demo.close", cfg, limit=50)["recommended"]
    assert "pose.ok" in ids(big)  # 調鈍就能推薦（P10 的「danger」那一條就是它在解的）
    # 調鈍的排在本來就要準備的後面
    first = r["recommended"][0]
    assert spec(first["gesture"])["clutch"] or first["gesture"].startswith("two.")
    # 別的手綁著它：參數是整個手勢共用的，不能幫你調 → 不能選
    cfg2 = cfg_of(bindings='"right.pose.ok" = "status"\n')
    left = {o["gesture"]: o for o in registry.recommend("kit.demo.close", cfg2, "left")["others"]}
    assert left["pose.ok"]["allowed"] is False


def test_careful_reasons():
    cfg = cfg_of(kits="")
    kitless = configmod.parse(BASE_TEXT)
    assert "Ctrl+V" in registry.careful_reason("paste", cfg)
    assert "Alt+F4" in registry.careful_reason("quit", cfg)
    assert registry.careful_reason({"type": "hotkey", "keys": ["ctrl", "c"]}, cfg) == ""
    assert registry.careful_reason({"type": "url", "url": "https://example.org"}, cfg) == ""
    assert registry.careful_reason("site", kitless) == ""


def test_kit_danger_items_are_careful(demo_kit):
    cfg = cfg_of()
    assert "有後果" in registry.careful_reason("kit.demo.close", cfg)
    assert registry.careful_reason("kit.demo.a", cfg) == ""
    off = cfg_of(kits="")  # 那一組沒開：項目照樣能綁，照樣有後果
    assert "有後果" in registry.careful_reason("kit.demo.close", off)


def test_dangerous_items_with_preparation_free_gestures_are_flagged_everywhere(demo_kit):
    """同一條規則也在「操作與按鍵」、設定的手勢頁存檔前的檢查（controls.binding_conflicts 的 danger）：說出來、人確定才存。"""
    codes = lambda cs: {c.code for c in cs}  # noqa: E731
    cfg = cfg_of()
    assert "danger" in codes(controls.binding_conflicts(cfg, "pose.rock", "kit.demo.close"))
    assert "danger" in codes(controls.binding_conflicts(cfg, "pose.rock", "paste"))
    assert "danger" not in codes(controls.binding_conflicts(cfg, "motion.swipe_left", "kit.demo.close"))  # 要先武裝
    assert "danger" not in codes(controls.binding_conflicts(cfg, "two.both_fists", "kit.demo.close"))     # 停 0.8 秒
    assert "danger" not in codes(controls.binding_conflicts(cfg, "pose.rock", "kit.demo.a"))
    slow = cfg_of(extra='\n[gestures.params]\n"pose.rock" = { hold = 1.0 }\n')
    assert "danger" not in codes(controls.binding_conflicts(slow, "pose.rock", "kit.demo.close"))         # 調鈍過了


@pytest.mark.parametrize("gid,hold,ok", [
    ("motion.swipe_left", None, True),       # 要先武裝
    ("two.both_fists", 0.8, True),           # 停 0.8 秒
    ("pose.ok", 0.6, False),                 # 停 0.6 秒就觸發
    ("pose.ok", 1.0, True),                  # 調鈍成 1 秒
    ("fingers.1001.swipe_up", 0.2, False),   # 手指組合停 0.2 秒
    ("motion.wave", None, False),            # 誤觸風險高
    ("fingers.0010.swipe_up", 0.2, False),   # 誤觸風險高（也不用準備）
])
def test_prep_rule(gid, hold, ok):
    assert (registry.prep_problem(gid, spec(gid), hold) == "") is ok


def test_prep_fix_only_for_static_holds():
    cfg = cfg_of(kits="")
    assert registry.prep_fix("pose.ok", spec("pose.ok"), cfg) == {"hold": 1.0}
    assert registry.prep_fix("fingers.1001.swipe_up", spec("fingers.1001.swipe_up"), cfg) is None
    assert registry.prep_fix("motion.wave", spec("motion.wave"), cfg) is None
    assert registry.prep_fix("motion.swipe_left", spec("motion.swipe_left"), cfg) is None


# ================================================================ 順序：建議的、做得成的、固定順序

def test_the_kit_s_own_suggestion_comes_first_and_is_tagged(demo_kit):
    cfg = cfg_of()
    r = registry.recommend("kit.demo.a", cfg)
    assert r["recommended"][0]["gesture"] == "pose.rock" and r["recommended"][0]["tag"] == "建議"
    assert "示範" in r["recommended"][0]["reason"]
    # 建議的已經被用掉了：不排第一（在「已經在用的」）
    taken = cfg_of(bindings='"pose.rock" = "status"\n')
    r2 = registry.recommend("kit.demo.a", taken)
    assert r2["recommended"][0]["gesture"] != "pose.rock" and "pose.rock" in ids(r2["used"])


def test_gestures_you_succeeded_with_come_first(demo_kit):
    cfg = cfg_of()
    plain = ids(registry.recommend({"type": "url", "url": "https://example.org"}, cfg)["recommended"])
    assert plain[:4] == ["pose.ok", "pose.rock", "pose.call_me", "pose.l_shape"]  # 沒有紀錄：OK、搖滾、打電話、L 形
    stats = {"pose.l_shape": {"seen": 3, "ok": 3}, "pose.call_me": {"seen": 5, "ok": 1}, "pose.thumbs_down": {"seen": 4, "ok": 0}}
    r = registry.recommend({"type": "url", "url": "https://example.org"}, cfg, stats=stats)
    rec = ids(r["recommended"])
    assert rec[:2] == ["pose.l_shape", "pose.call_me"] and r["recommended"][0]["tag"] == "做得成"
    assert "3 次" in r["recommended"][0]["reason"]
    # 建議的還是在做得成的前面
    r2 = registry.recommend("kit.demo.a", cfg, stats=stats)
    assert ids(r2["recommended"])[:2] == ["pose.rock", "pose.l_shape"]


def test_custom_gestures_come_after_the_built_in_ones():
    cfg = cfg_of(kits="")
    catalog = {e["id"]: e for e in registry.describe([s.to_dict() for s in SPECS])}
    catalog["custom.claw"] = {"id": "custom.claw", "name": "爪子", "category": "custom", "hands": 1, "params": {"hold": 0.6},
                              "clutch": False, "risk": "", "fires": True}
    r = registry.recommend({"type": "url", "url": "https://example.org"}, cfg, catalog=catalog, limit=100)
    rec = ids(r["recommended"])
    assert "custom.claw" in rec and rec.index("custom.claw") > rec.index("pose.ok")


def test_when_everything_good_is_taken_it_says_so_and_offers_recording(demo_kit):
    low = [s.id for s in SPECS if s.fires and s.risk == "low"]
    lines = "".join(f'"{g}" = "status"\n' for g in low if g not in ("motion.swipe_up", "two.both_open", "pose.thumbs_up"))
    cfg = cfg_of(bindings=lines)
    r = registry.recommend({"type": "url", "url": "https://example.org"}, cfg)
    assert r["recommended"] == [] and r["exhausted"]
    assert r["record"]["label"] == "錄一個我自己的"
    assert any(o["allowed"] for o in r["others"])  # 看全部手勢裡還挑得到（中等風險的、手指組合）


def test_recommend_is_pure(demo_kit):
    cfg = cfg_of()
    before = (dict(cfg.bindings), {k: dict(v) for k, v in cfg.gesture_params.items()})
    a = registry.recommend("paste", cfg, stats={"pose.ok": {"seen": 1, "ok": 1}})
    b = registry.recommend("paste", cfg, stats={"pose.ok": {"seen": 1, "ok": 1}})
    assert a == b
    assert (dict(cfg.bindings), {k: dict(v) for k, v in cfg.gesture_params.items()}) == before


# ================================================================ wizard.py：一樣的、取名、id、範本、內建的工具

def test_find_same(demo_kit):
    cfg = cfg_of()
    assert wizard.find_same({"type": "url", "url": "HTTPS://Example.com/notes"}, cfg).id == "site"
    assert wizard.find_same({"type": "url", "url": "https://example.com/notes", "private": True}, cfg) is None
    assert wizard.find_same({"type": "open", "path": "c:/work/report.docx"}, cfg).id == "doc"
    assert wizard.find_same({"type": "hotkey", "keys": ["v", "control"]}, cfg).id == "paste"  # 順序、別名都不算
    assert wizard.find_same({"type": "hotkey", "keys": ["ctrl", "c"]}, cfg).id == "kit.demo.copy"  # 內建的（那一組沒開也算）
    assert wizard.find_same({"type": "command", "argv": ["git", "status"]}, cfg).id == "status"
    assert wizard.find_same({"type": "hotkey", "keys": ["ctrl", "q"]}, cfg) is None
    # 你自己的先於內建的
    mine = cfg_of(extra='\n[[actions]]\nid = "my-copy"\ntype = "hotkey"\nlabel = "我的複製"\nkeys = ["ctrl", "c"]\n')
    assert wizard.find_same({"type": "hotkey", "keys": ["ctrl", "c"]}, mine).id == "my-copy"


def test_labels_and_ids():
    assert wizard.suggest_label({"type": "url", "url": "https://www.example.com/notes"}) == "example.com"
    assert wizard.suggest_label({"type": "open", "path": "C:\\Tools\\Demo\\demo.exe"}) == "demo"
    assert wizard.suggest_label({"type": "open", "path": "C:/work/報告.docx"}) == "報告.docx"
    assert wizard.suggest_label({"type": "hotkey", "keys": ["ctrl", "c"]}, {"label": "複製"}) == "複製（Ctrl+C）"
    assert wizard.suggest_label({"type": "command", "argv": ["C:/bin/git.exe", "status", "-s"]}) == "git.exe status"
    taken = {"web-example-com", "key-copy"}
    assert wizard.new_id({"type": "url", "url": "https://example.com"}, taken) == "web-example-com-2"
    assert wizard.new_id({"type": "hotkey", "keys": ["ctrl", "c"]}, taken, {"id": "copy"}) == "key-copy-2"
    assert wizard.new_id({"type": "hotkey", "keys": ["ctrl", "shift", "m"]}, taken) == "key-ctrl-shift-m"
    assert wizard.new_id({"type": "open", "path": "C:/work/報告.docx"}, set()) == "open-docx"
    assert wizard.new_id({"type": "open", "path": "C:/work/報告"}, set()) == "open-tool"
    for d in ({"type": "url", "url": "https://" + "a" * 90 + ".com"}, {"type": "command", "argv": ["ui.show"]},
              {"type": "open", "path": ""}, {"type": "hotkey", "keys": []}):
        new = wizard.new_id(d, set())
        assert configmod.ID_RE.match(new) and not new.startswith(configmod.RESERVED_PREFIXES), (d, new)


def test_templates_reuse_an_action_with_the_same_keys(demo_kit):
    cfg = cfg_of()
    t = {x["id"]: x for x in wizard.templates(cfg)}
    assert t["copy"]["use"] == "kit.demo.copy" and t["copy"]["use_label"] == "複製"   # 內建的就是這個鍵：不建第二個
    assert t["paste"]["use"] == "paste"                                                # 你自己的也算
    assert t["paste"]["careful"]                                                       # 貼上是有後果的
    assert t["play_pause"]["use"] == "media.play_pause"
    assert t["alt_tab"]["use"] == "" and t["alt_tab"]["shown"] == "Alt+Tab"
    assert {"Teams", "Zoom"} <= {v["label"] for v in t["mic_mute"]["variants"]}
    assert sum(1 for x in t.values() if x["quick"]) >= 6
    for x in t.values():
        assert all(keymod_ok(k) for k in x["keys"]), x


def keymod_ok(k: str) -> bool:
    from gesture_toy.platform import keys as keymod

    return keymod.lookup(k) is not None


def test_builtins_list_every_kit_item_even_when_the_kit_is_off(demo_kit):
    off = cfg_of(kits="")
    groups = {g["kit"]: g for g in wizard.builtins(off)}
    demo = groups["demo"]
    assert not demo["enabled"]
    assert {i["id"] for i in demo["items"]} == {"kit.demo.a", "kit.demo.close", "kit.demo.copy"}  # 收起的（有後果的）也在
    assert next(i for i in demo["items"] if i["id"] == "kit.demo.close")["danger"]
    assert all(i["type"] not in ("menu", "ui") for g in groups.values() for i in g["items"])
    assert any(i["id"] == "media.play_pause" for g in groups.values() for i in g["items"])


def test_plan(demo_kit):
    cfg = cfg_of()
    p = wizard.plan({"type": "url", "url": "https://www.example.org/a"}, cfg)
    assert p["id"] == "web-example-org" and p["label"] == "example.org" and p["same"] is None and not p["existing"]
    assert p["after_run"] == "collapse" and len(p["recommended"]) == registry.RECOMMEND_LIMIT
    same = wizard.plan({"type": "url", "url": "https://example.com/notes"}, cfg)
    assert same["same"] == {"id": "site", "label": "示範網站", "builtin": False}
    exe = wizard.plan({"type": "open", "path": "C:/Tools/run.bat"}, cfg)
    assert "執行一個程式" in exe["note"]
    hk = wizard.plan({"type": "hotkey", "keys": ["ctrl", "v"], "template": "paste", "label": "貼上（Ctrl+V）"}, cfg)
    assert hk["careful"] and hk["label"] == "貼上（Ctrl+V）"
    old = wizard.plan("kit.demo.a", cfg, "right")
    assert old["existing"] and old["hand"] == "right" and old["recommended"][0]["key"] == "right.pose.rock"
    with pytest.raises(LookupError):
        wizard.plan("nope", cfg)
    with pytest.raises(ValueError):
        wizard.plan({"type": "menu"}, cfg)


# ================================================================ /api/wizard/*

def make_rt(tmp_path: Path, platform=None, text: str = "") -> Runtime:
    path = tmp_path / "actions.toml"
    path.write_text(BASE_TEXT + '\n[kits]\nenabled = ["demo"]\n' + text, encoding="utf-8")
    return Runtime(configmod.load(path), platform or DryRunPlatform(), token=TOKEN, port=PORT, home=tmp_path)


@pytest.fixture
def app(tmp_path, demo_kit):
    plat = DryRunPlatform()
    rt = make_rt(tmp_path, plat)
    with TestClient(create_app(rt, reload_interval=0), base_url=BASE) as c:
        yield rt, c, plat
    rt.shutdown()


def apply(c: TestClient, ops: list) -> tuple[int, dict]:
    rev = c.get("/api/settings", headers=auth()).json()["rev"]
    r = c.post("/api/settings/apply", headers=auth(), json={"rev": rev, "ops": ops})
    return r.status_code, r.json()


def test_wizard_routes_need_the_token(app):
    _rt, c, _p = app
    assert c.get("/api/wizard/start").status_code == 403
    assert c.post("/api/wizard/plan", json={"action": "site"}).status_code == 403
    assert c.get("/api/wizard/foreground").status_code == 403
    assert c.post("/api/wizard/tried", json={"gesture": "pose.ok", "ok": True}).status_code == 403


def test_start(app):
    _rt, c, _p = app
    st = c.get("/api/wizard/start", headers=auth()).json()
    assert st["writable"] is True and st["prep_hold"] == registry.PREP_HOLD
    assert any(t["id"] == "copy" and t["use"] == "kit.demo.copy" for t in st["templates"])
    assert any(g["kit"] == "demo" for g in st["builtins"])


def test_plan_route(app):
    _rt, c, _p = app
    r = c.post("/api/wizard/plan", headers=auth(), json={"action": {"type": "url", "url": "https://example.org"}, "hand": "any"})
    assert r.status_code == 200 and len(r.json()["recommended"]) == registry.RECOMMEND_LIMIT
    assert c.post("/api/wizard/plan", headers=auth(), json={"action": "nope"}).status_code == 404
    assert c.post("/api/wizard/plan", headers=auth(), json={"action": {"type": "menu"}}).status_code == 422
    assert c.post("/api/wizard/plan", headers=auth(), json={"action": "site", "run": True}).status_code == 422
    assert c.post("/api/wizard/plan", headers=auth(), json=["site"]).status_code in (400, 422)


def test_foreground_gives_the_program_path_and_name_but_never_the_title(app):
    rt, c, plat = app
    plat.foreground = Foreground("notepad.exe", "機密的文件 - 記事本", "C:/Windows/notepad.exe")
    r = c.get("/api/wizard/foreground", headers=auth()).json()
    assert r == {"ok": True, "path": "C:/Windows/notepad.exe", "name": "notepad", "note": "這會執行一個程式（跟雙擊一樣），確定是你信任的"}
    assert "機密" not in json.dumps(r, ensure_ascii=False)
    plat.foreground = Foreground("app.exe", "商店的 app", "")  # 讀不到路徑（商店的 app、系統管理員的視窗）
    r = c.get("/api/wizard/foreground", headers=auth()).json()
    assert r["ok"] is False and "選一個程式" in r["message"]
    from gesture_toy.runtime import WINDOW_TITLE

    plat.foreground = Foreground("gesturetoy.exe", WINDOW_TITLE, "C:/Program Files/GestureToy/GestureToy.exe")
    assert c.get("/api/wizard/foreground", headers=auth()).json()["ok"] is False  # 我們自己不算


def test_tried_counts_into_usage_and_feeds_the_ranking(app):
    rt, c, _p = app
    usage = paths.usage_file()
    usage.parent.mkdir(parents=True, exist_ok=True)
    usage.write_text(json.dumps({"actions": {"site": [1, 2]}}), encoding="utf-8")  # 別包（P5、P11）的 key：原樣留著
    for ok in (True, True, False):
        assert c.post("/api/wizard/tried", headers=auth(), json={"gesture": "pose.l_shape", "ok": ok}).json()["recorded"]
    data = json.loads(usage.read_text(encoding="utf-8"))
    assert data["actions"] == {"site": [1, 2]} and data["gestures"]["pose.l_shape"] == {"seen": 3, "ok": 2}
    assert not usage.with_name(usage.name + ".tmp").exists()
    r = c.post("/api/wizard/plan", headers=auth(), json={"action": {"type": "url", "url": "https://example.org"}}).json()
    assert r["recommended"][0]["gesture"] == "pose.l_shape" and r["recommended"][0]["tag"] == "做得成"
    for bad in ({"gesture": "left.pose.ok", "ok": True}, {"gesture": "pose.nope", "ok": True}, {"gesture": "pose.ok", "ok": 1},
                {"gesture": "pose.ok", "ok": True, "path": "C:/x"}):
        assert c.post("/api/wizard/tried", headers=auth(), json=bad).status_code == 422, bad


def test_tried_respects_privacy_usage_off(tmp_path, demo_kit):
    rt = make_rt(tmp_path, text="\n[privacy]\nusage = false\n")
    try:
        with TestClient(create_app(rt, reload_interval=0), base_url=BASE) as c:
            r = c.post("/api/wizard/tried", headers=auth(), json={"gesture": "pose.ok", "ok": True}).json()
            assert r["recorded"] is False
        assert not paths.usage_file().exists()
    finally:
        rt.shutdown()


# ================================================================ 存檔：一批、復原（網頁送的就是這幾種 op）

def wizard_ops(new_id: str = "web-example-org") -> tuple[list, list]:
    """精靈「＋ 新增到這裡」（我的）→ 網址 → OK（有後果的話調鈍）的那一批，跟它的復原。"""
    ops = [{"op": "put_action", "action": {"id": new_id, "type": "url", "label": "example.org", "icon": "globe",
                                           "url": "https://example.org"}},
           {"op": "set_items", "id": "mine", "items": ["site", new_id]},
           {"op": "set_bindings", "bindings": {"pose.ok": new_id}}]
    undo = [{"op": "delete_action", "id": new_id}, {"op": "set_bindings", "bindings": {"pose.ok": None}}]
    return ops, undo


def test_the_wizard_batch_is_all_or_nothing(app):
    _rt, c, _p = app
    ops, _undo = wizard_ops()
    bad = [dict(ops[0], action=dict(ops[0]["action"], url="javascript:alert(1)"))] + ops[1:]
    code, body = apply(c, bad)
    assert code == 422 and body["problems"]
    s = c.get("/api/settings", headers=auth()).json()
    assert "pose.ok" not in s["bindings"] and not any(a["id"] == "web-example-org" for a in s["actions"])  # 綁定也沒寫


def test_the_wizard_batch_saves_and_its_undo_restores(app):
    rt, c, _p = app
    before = c.get("/api/settings", headers=auth()).json()
    ops, undo = wizard_ops()
    chk = c.post("/api/controls/check", headers=auth(), json={"ops": ops}).json()
    assert chk["ok"] and not [x for x in chk["conflicts"] if x["level"] != "info"]  # 推薦的手勢存的時候沒有衝突
    assert apply(c, ops)[0] == 200
    assert rt.config.bindings["pose.ok"] == "web-example-org" and "web-example-org" in rt.config.actions["mine"].items
    assert apply(c, undo)[0] == 200
    after = c.get("/api/settings", headers=auth()).json()
    assert after["bindings"] == before["bindings"] and after["actions"] == before["actions"]


def test_a_careful_pick_writes_the_slower_hold_and_undo_puts_it_back(app):
    rt, c, _p = app
    r = c.post("/api/wizard/plan", headers=auth(), json={"action": "kit.demo.close"}).json()
    pick = next(g for g in r["recommended"] + r["others"] if g["gesture"] == "pose.ok")
    ops = [{"op": "set_bindings", "bindings": {"pose.ok": "kit.demo.close"}},
           {"op": "set_gesture_params", "gesture": "pose.ok", "values": pick["params"]}]
    chk = c.post("/api/controls/check", headers=auth(), json={"ops": ops}).json()
    assert chk["ok"]
    assert apply(c, ops)[0] == 200
    assert rt.config.gesture_params["pose.ok"]["hold"] == 1.0
    assert registry.prep_problem("pose.ok", spec("pose.ok"), registry.effective_hold("pose.ok", spec("pose.ok"), rt.config)) == ""
    assert apply(c, [{"op": "set_bindings", "bindings": {"pose.ok": None}},
                     {"op": "set_gesture_params", "gesture": "pose.ok", "values": {"hold": None}}])[0] == 200
    assert "pose.ok" not in rt.config.gesture_params


def test_adding_to_a_kit_ball_goes_into_its_extra_and_undo_takes_it_out(app):
    rt, c, _p = app
    ops = [{"op": "put_action", "action": {"id": "key-ctrl-shift-m", "type": "hotkey", "label": "麥克風靜音（Teams）",
                                           "icon": "keyboard", "keys": ["ctrl", "shift", "m"]}},
           {"op": "kits_extra", "kit": "demo", "add": "key-ctrl-shift-m"},
           {"op": "set_bindings", "bindings": {"pose.call_me": "key-ctrl-shift-m"}}]
    assert apply(c, ops)[0] == 200
    assert "key-ctrl-shift-m" in rt.config.actions["kit.demo"].items
    assert apply(c, [{"op": "kits_extra", "kit": "demo", "remove": "key-ctrl-shift-m"},
                     {"op": "delete_action", "id": "key-ctrl-shift-m"},
                     {"op": "set_bindings", "bindings": {"pose.call_me": None}}])[0] == 200
    assert "key-ctrl-shift-m" not in rt.config.actions and "pose.call_me" not in rt.config.bindings


def test_trying_a_gesture_never_runs_the_action(app):
    """試一次：網頁說開著的是練習場（wizard.js 的 panel()），連「模擬一次」也只回報、不執行——換過來的那個手勢還綁著舊的也一樣。
    精靈其他幾步說自己是「設定」：真的鏡頭比的手勢只顯示、不執行。"""
    from gesture_toy.runtime import SKIP_WHY

    rt, c, plat = app
    rt.ui_visible = True
    opened = lambda: [x for x in plat.calls if x[0] in ("url", "browser")]  # noqa: E731
    assert c.post("/api/ui/panel", headers=auth(), json={"panel": "practice"}).status_code == 200
    assert c.post("/api/gestures/pose.thumbs_up/simulate", headers=auth()).json()["action"] == "site"
    assert rt._skip_reason("site", "gesture") == "practice" and rt._skip_reason("site", "simulate") == "practice"
    assert c.post("/api/ui/panel", headers=auth(), json={"panel": "settings"}).status_code == 200
    assert rt._skip_reason("site", "gesture") == "settings" and SKIP_WHY["settings"]
    rt.executor.shutdown(wait=True)
    assert not opened(), plat.calls
    rt.executor = __import__("concurrent.futures").futures.ThreadPoolExecutor(max_workers=1)
    assert c.post("/api/ui/panel", headers=auth(), json={"panel": "none"}).status_code == 200  # 精靈關了：照常執行
    c.post("/api/gestures/pose.thumbs_up/simulate", headers=auth())
    rt.executor.shutdown(wait=True)
    assert opened()


# ================================================================ 網頁那一半的掛載點（真的點過的在 tests/e2e/e2e.cjs 的 p8 那一段）

WEB = Path(__file__).resolve().parent.parent / "gesture_toy" / "web"


def test_the_web_hooks_the_wizard_plugs_into_are_there():
    app = (WEB / "app.js").read_text(encoding="utf-8")
    current = app[app.index("function currentPanel()"):app.index("function syncPanel(")]
    assert current.index("partPanel()") < current.index("settings.isOpen()")  # 疊在最上面的精靈先說
    assert "typeof p.panel !== 'function'" in app[app.index("function partPanel()"):]
    ctl = (WEB / "controls.js").read_text(encoding="utf-8")
    for hook in ("core.parts.call('controlsTools', tools)", "core.parts.call('sheetFoot', foot, closeSheet)",
                 "core.parts.call('searchEmpty', s.input.value.trim(), hits)", "typeof it.run === 'function'", "'has-wizard'"):
        assert hook in ctl, hook
    wiz = (WEB / "wizard.js").read_text(encoding="utf-8")
    for name in ("panel() {", "openWizard: open", "stackFoot", "controlsTools", "sheetFoot", "searchEmpty", "homeTop(", "menuTop(",
                 "core.parts.claim('wizardPick'", "core.parts.call('wizardFile'", "p.wizardSave", "'/api/controls/check'",
                 "'/api/settings/apply'", "'/api/wizard/plan'", "'/api/wizard/tried'", "'/api/wizard/start'", "'/api/wizard/foreground'"):
        assert name in wiz, name
    assert "return !W ? '' : W.step === 4 ? 'practice' : 'settings';" in wiz  # 開著＝只顯示；試一次＝只回報
