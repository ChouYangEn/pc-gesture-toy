"""操作與按鍵（P10，gesture_toy/controls.py）：[hotkeys]（舊的兩個鍵照讀、兩邊都寫且不同＝錯誤）、全域快捷鍵真的註冊
（設定一改就重新註冊、別的程式佔走了說中文）、一張表、衝突（手勢含舊名字、分手、手指組合；全域快捷鍵含擴充組與工具組送的鍵）、
存檔前的檢查不寫檔、小抄只列開著的、三段敏感度。全部用 dry-run 的平台與 TestClient：不碰真的鍵盤。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from gesture_toy import config as configmod
from gesture_toy import controls, paths, settings
from gesture_toy.platform.base import PlatformError
from gesture_toy.platform.dryrun import DryRunPlatform
from gesture_toy.runtime import Runtime
from gesture_toy.server import create_app

from conftest import BASE, PORT, TOKEN, auth, wait_for

ACTIONS = """
[[actions]]
id = "play"
type = "hotkey"
label = "播放"
keys = ["playpause"]

[[actions]]
id = "copy"
type = "hotkey"
label = "複製"
keys = ["ctrl", "c"]

[[actions]]
id = "site"
type = "url"
label = "麥克風測試網站"
url = "https://example.com"

[[actions]]
id = "close-tab"
type = "hotkey"
label = "關分頁"
keys = ["ctrl", "w"]
"""
BINDINGS = """
[gestures.bindings]
"pose.thumbs_up" = "play"
"motion.swipe_up" = "ui.show"
"two.both_open" = "ui.lock"
"""
MINI = ACTIONS + BINDINGS


class Keys(DryRunPlatform):
    """全域快捷鍵像 Windows 一樣：一組鍵只給一個人（``taken``＝別的程式拿著的）；``press`` 模擬按下。"""

    def __init__(self) -> None:
        super().__init__()
        self.held: dict[frozenset, object] = {}
        self.taken: set[frozenset] = set()
        self.attempts: list[tuple] = []

    def start_hotkey_listener(self, keys, callback):
        k = frozenset(keys)
        self.attempts.append(tuple(keys))
        if k in self.taken or k in self.held:
            raise PlatformError(f"全域快捷鍵 {'+'.join(keys)} 註冊失敗（錯誤碼 1409），可能被別的程式佔用了")
        self.held[k] = callback
        return lambda: self.held.pop(k, None)

    def press(self, *keys) -> None:
        self.held[frozenset(keys)]()


def load(text: str) -> configmod.Config:
    return configmod.parse(MINI + "\n" + text + "\n")


def make_rt(tmp_path: Path, platform, text: str = "") -> Runtime:
    path = tmp_path / "actions.toml"
    path.write_text(MINI + "\n" + text + "\n", encoding="utf-8")
    return Runtime(configmod.load(path), platform, token=TOKEN, port=PORT, home=tmp_path)


def apply(c: TestClient, *ops) -> dict:
    rev = c.get("/api/settings", headers=auth()).json()["rev"]
    r = c.post("/api/settings/apply", headers=auth(), json={"rev": rev, "ops": list(ops)})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture
def keys_platform():
    return Keys()


@pytest.fixture
def app(tmp_path, keys_platform):
    rt = make_rt(tmp_path, keys_platform)
    rt.start()
    with TestClient(create_app(rt, reload_interval=0), base_url=BASE) as c:
        yield rt, c
    rt.shutdown()


# ---------------------------------------------------------------- [hotkeys]：舊的兩個鍵照讀

def test_the_old_two_hotkeys_still_read_and_are_cells_of_the_table():
    cfg = load('[app]\nsummon_hotkey = ["ctrl", "alt", "j"]\n[air_mouse]\nhotkey = ["ctrl", "shift", "m"]')
    assert cfg.hotkeys.keys == {}  # 契約：[hotkeys] 沒寫就是空的
    assert cfg.hotkeys.table["ui.toggle"] == ("ctrl", "alt", "j") and cfg.app.summon_hotkey == ("ctrl", "alt", "j")
    assert cfg.hotkeys.table["lab.air_mouse"] == ("ctrl", "shift", "m")
    assert cfg.hotkeys.source == {"ui.toggle": "[app] summon_hotkey", "lab.air_mouse": "[air_mouse] hotkey"}
    seed = configmod.parse(paths.seed_config().read_text(encoding="utf-8-sig"))
    assert seed.app.summon_hotkey == ("ctrl", "alt", "space") and seed.air_mouse.hotkey == ("ctrl", "alt", "m")
    empty = configmod.parse("")
    assert empty.hotkeys.source == {"ui.toggle": "預設", "lab.air_mouse": "預設"}


def test_hotkeys_wins_and_becomes_what_the_runtime_registers():
    cfg = load('[hotkeys]\n"ui.toggle" = ["ctrl", "alt", "k"]\n"lab.air_mouse" = []')
    assert cfg.app.summon_hotkey == ("ctrl", "alt", "k") and cfg.air_mouse.hotkey == ()
    assert cfg.hotkeys.source["ui.toggle"] == "[hotkeys]"
    same = load('[app]\nsummon_hotkey = ["alt", "ctrl", "k"]\n[hotkeys]\n"ui.toggle" = ["ctrl", "alt", "k"]')
    assert same.app.summon_hotkey == ("ctrl", "alt", "k")  # 兩邊都寫、一樣：沒問題


@pytest.mark.parametrize("text,where,words", [
    ('[app]\nsummon_hotkey = ["ctrl", "alt", "j"]\n[hotkeys]\n"ui.toggle" = ["ctrl", "alt", "k"]',
     "[app].summon_hotkey", ("都寫了", "不一樣", "Ctrl+Alt+J", "Ctrl+Alt+K", "拿掉")),
    ('[air_mouse]\nhotkey = ["ctrl", "alt", "j"]\n[hotkeys]\n"lab.air_mouse" = ["ctrl", "alt", "m"]',
     "[air_mouse].hotkey", ("都寫了",)),
    ('[air_mouse]\nhotkey = ["ctrl", "alt", "space"]', "[air_mouse].hotkey", ("同一組", "叫出／收起啟動器")),
    ('[hotkeys]\n"ui.lock" = ["ctrl", "alt", "space"]', "[hotkeys].'ui.lock'", ("同一組", "預設")),
    ('[hotkeys]\n"ui.lock" = ["ctrl", "alt", "p"]\n"play" = ["alt", "ctrl", "p"]', "[hotkeys].'play'", ("同一組", "暫停全部手勢")),
    ('[hotkeys]\n"ui.lock" = ["a"]', "[hotkeys].'ui.lock'", ("打字",)),
    ('[hotkeys]\n"ui.lock" = ["shift", "space"]', "[hotkeys].'ui.lock'", ("打字",)),
    ('[hotkeys]\n"ui.lock" = ["ctrl", "a", "b"]', "[hotkeys].'ui.lock'", ("剛好一個主鍵",)),
    ('[hotkeys]\n"ui.lock" = ["ctrl", "alt", "delete"]', "[hotkeys].'ui.lock'", ("安全畫面",)),
    ('[hotkeys]\n"copy" = ["ctrl", "c"]', "[hotkeys].'copy'", ("一直觸發自己",)),
])
def test_bad_hotkey_tables_are_config_errors(text, where, words):
    with pytest.raises(configmod.ConfigError) as exc:
        load(text)
    problem = next(p for p in exc.value.problems if p.startswith(where))
    for w in words:
        assert w in problem, problem


def test_function_keys_and_media_keys_alone_are_allowed_and_the_old_cells_are_not_rechecked():
    cfg = load('[hotkeys]\n"ui.lock" = ["f9"]\n"play" = ["ctrl", "alt", "p"]')
    assert cfg.hotkeys.table["ui.lock"] == ("f9",)
    # 0.3.0 的設定檔：舊的兩格就算是怪的組合也照讀（以前就這樣；註冊不了時說中文）
    assert load('[app]\nsummon_hotkey = ["pause"]').app.summon_hotkey == ("pause",)


# ---------------------------------------------------------------- 設定畫面的寫入

def test_setting_a_hotkey_writes_hotkeys_and_removes_the_old_line(tmp_path):
    path = tmp_path / "actions.toml"
    path.write_text(paths.seed_config().read_text(encoding="utf-8-sig"), encoding="utf-8")
    store = settings.Store(path)
    cfg = store.apply([{"op": "controls_set_hotkey", "target": "ui.toggle", "keys": ["ctrl", "alt", "k"]},
                       {"op": "controls_set_hotkey", "target": "ui.lock", "keys": ["ctrl", "alt", "p"]}], store.rev())
    text = path.read_text(encoding="utf-8")
    assert "summon_hotkey" not in text and '"ui.toggle" = ["ctrl", "alt", "k"]' in text
    assert cfg.app.summon_hotkey == ("ctrl", "alt", "k") and cfg.hotkeys.table["ui.lock"] == ("ctrl", "alt", "p")
    assert "edge_reveal = true" in text  # 其他的行一個字都沒動
    # []＝舊的兩格不要快捷鍵（寫明，不然會回到預設）；別的格＝拿掉；None＝回到預設
    cfg = store.apply([{"op": "controls_set_hotkey", "target": "ui.toggle", "keys": []},
                       {"op": "controls_set_hotkey", "target": "ui.lock", "keys": []}], store.rev())
    assert cfg.app.summon_hotkey == () and "ui.lock" not in cfg.hotkeys.keys
    cfg = store.apply([{"op": "controls_set_hotkey", "target": "ui.toggle", "keys": None},
                       {"op": "controls_set_hotkey", "target": "lab.air_mouse", "keys": None}], store.rev())
    assert cfg.app.summon_hotkey == ("ctrl", "alt", "space") and cfg.hotkeys.source["ui.toggle"] == "預設"
    assert "[hotkeys]" not in path.read_text(encoding="utf-8") and "hotkey = [" not in path.read_text(encoding="utf-8")
    with pytest.raises(settings.SettingsError):  # 不合格的整批不寫（同一個驗證器）
        store.apply([{"op": "controls_set_hotkey", "target": "ui.lock", "keys": ["ctrl", "alt", "space"]}], store.rev())
    with pytest.raises(settings.SettingsError):
        store.apply([{"op": "controls_set_hotkey", "target": "ui.lock", "keys": "ctrl+p"}], store.rev())


def test_renaming_or_deleting_an_action_takes_its_hotkey_along(tmp_path):
    path = tmp_path / "actions.toml"
    path.write_text(MINI + '\n[hotkeys]\n"play" = ["ctrl", "alt", "p"]\n', encoding="utf-8")
    store = settings.Store(path)
    a = dict(id="music", type="hotkey", label="播放", keys=["playpause"])
    cfg = store.apply([{"op": "put_action", "action": a, "rename_from": "play"}], store.rev())
    assert cfg.hotkeys.keys == {"music": ("ctrl", "alt", "p")}
    cfg = store.apply([{"op": "delete_action", "id": "music"}], store.rev())
    assert cfg.hotkeys.keys == {}


# ---------------------------------------------------------------- 真的註冊：啟動、改設定、別的程式佔走了

def test_hotkeys_register_at_start_fire_by_id_and_follow_every_save(app, keys_platform):
    rt, c = app
    p = keys_platform
    assert frozenset(("ctrl", "alt", "space")) in p.held  # runtime 那一格照舊
    apply(c, {"op": "controls_set_hotkey", "target": "ui.lock", "keys": ["ctrl", "alt", "p"]},
          {"op": "controls_set_hotkey", "target": "play", "keys": ["ctrl", "alt", "o"]})
    assert {frozenset(("ctrl", "alt", "p")), frozenset(("ctrl", "alt", "o"))} <= set(p.held)
    p.press("ctrl", "alt", "p")
    assert wait_for(lambda: rt.locked)  # 用 id 執行 ui.lock（跟按一顆球一樣）
    p.press("ctrl", "alt", "o")
    assert wait_for(lambda: ("hotkey", ("playpause",)) in p.calls)
    # 改鍵：舊的放掉、新的註冊；拿掉：放掉
    apply(c, {"op": "controls_set_hotkey", "target": "ui.lock", "keys": ["ctrl", "alt", "u"]},
          {"op": "controls_set_hotkey", "target": "play", "keys": []})
    assert frozenset(("ctrl", "alt", "p")) not in p.held and frozenset(("ctrl", "alt", "o")) not in p.held
    assert frozenset(("ctrl", "alt", "u")) in p.held
    # 叫出的那一格也是馬上換（runtime 照舊用 [app] 的那個欄位，現在是生效的那一組）
    apply(c, {"op": "controls_set_hotkey", "target": "ui.toggle", "keys": ["ctrl", "alt", "k"]})
    assert frozenset(("ctrl", "alt", "k")) in p.held and frozenset(("ctrl", "alt", "space")) not in p.held
    rt.shutdown()
    assert not p.held


def test_swapping_keys_between_the_runtime_cell_and_ours_registers_both(app, keys_platform):
    rt, c = app
    apply(c, {"op": "controls_set_hotkey", "target": "ui.lock", "keys": ["ctrl", "alt", "p"]})
    # 互換：runtime 先註冊叫出（Ctrl+Alt+P 還在 ui.lock 手上），這裡放掉之後替它再試
    apply(c, {"op": "controls_set_hotkey", "target": "ui.toggle", "keys": ["ctrl", "alt", "p"]},
          {"op": "controls_set_hotkey", "target": "ui.lock", "keys": ["ctrl", "alt", "space"]})
    held = keys_platform.held
    assert {frozenset(("ctrl", "alt", "p")), frozenset(("ctrl", "alt", "space"))} <= set(held)
    assert rt.hotkey_error == "" and c.get("/api/controls/state", headers=auth()).json()["errors"] == []


def test_a_hotkey_another_program_holds_is_reported_in_plain_chinese_and_can_be_retried(tmp_path, keys_platform):
    keys_platform.taken.add(frozenset(("ctrl", "alt", "p")))
    rt = make_rt(tmp_path, keys_platform, '[hotkeys]\n"ui.lock" = ["ctrl", "alt", "p"]')
    rt.start()
    try:
        with TestClient(create_app(rt, reload_interval=0), base_url=BASE) as c:
            errs = c.get("/api/state", headers=auth()).json()["controls"]["errors"]
            assert [e["target"] for e in errs] == ["ui.lock"]
            msg = errs[0]["message"]
            assert "Ctrl+Alt+P" in msg and "別的程式" in msg and "重試" in msg
            assert "1409" not in msg and "錯誤碼" not in msg  # 原文（錯誤碼）只進 log
            st = c.get("/api/controls/state", headers=auth()).json()
            pause = next(o for o in st["ops"] if o["id"] == "pause")
            assert next(t for t in pause["triggers"] if t["kind"] == "hotkey")["error"] == msg
            keys_platform.taken.clear()  # 那個程式關掉了
            assert c.post("/api/controls/retry", headers=auth()).json()["errors"] == []
            assert frozenset(("ctrl", "alt", "p")) in keys_platform.held
            # runtime 那一格也一樣：原文換成人話
            keys_platform.taken.add(frozenset(("ctrl", "alt", "k")))
            apply(c, {"op": "controls_set_hotkey", "target": "ui.toggle", "keys": ["ctrl", "alt", "k"]})
            errs = c.get("/api/controls/state", headers=auth()).json()["errors"]
            assert [e["target"] for e in errs] == ["ui.toggle"] and "別的程式" in errs[0]["message"]
    finally:
        rt.shutdown()


def test_routes_need_the_token_and_only_take_ops(app):
    _rt, c = app
    assert c.get("/api/controls/state").status_code == 403
    assert c.post("/api/controls/check", json={"ops": []}).status_code == 403
    assert c.post("/api/controls/retry", json={}).status_code == 403
    assert c.post("/api/controls/check", headers=auth(), json={"ops": [], "argv": ["calc"]}).status_code == 422


# ---------------------------------------------------------------- 存檔前的檢查：只算不寫

def test_check_writes_nothing_and_lists_problems_and_conflicts(app):
    rt, c = app
    path = rt.config.source
    before, rev = path.read_bytes(), c.get("/api/settings", headers=auth()).json()["rev"]
    r = c.post("/api/controls/check", headers=auth(), json={"ops": [
        {"op": "controls_set_hotkey", "target": "ui.lock", "keys": ["ctrl", "alt", "space"]}]}).json()
    assert not r["ok"] and r["problems"]  # 驗證器擋：同一組鍵
    dup = next(x for x in r["conflicts"] if x["code"] == "dup")
    assert dup["level"] == "block" and dup["other"] == "ui.toggle"
    assert dup["swap"] == [{"op": "controls_set_hotkey", "target": "ui.toggle", "keys": []}]
    # 換過去＝先把那一格清掉：這一串就合格了
    r = c.post("/api/controls/check", headers=auth(), json={"ops": dup["swap"] + [
        {"op": "controls_set_hotkey", "target": "ui.lock", "keys": ["ctrl", "alt", "space"]}]}).json()
    assert r["ok"] and not [x for x in r["conflicts"] if x["code"] == "dup"]
    # 手勢：同一個手勢換過去要人按；舊名字、手指組合的別名算同一個
    r = c.post("/api/controls/check", headers=auth(), json={"ops": [
        {"op": "set_bindings", "bindings": {"fingers.1111.swipe_up": "play"}}]}).json()
    rep = next(x for x in r["conflicts"] if x["code"] == "replace")
    assert rep["level"] == "block" and "叫出啟動器" in rep["text"] and rep["other"] == "motion.swipe_up"
    r = c.post("/api/controls/check", headers=auth(), json={"ops": [{"op": "nope"}]}).json()
    assert not r["ok"] and r["problems"]
    assert path.read_bytes() == before and c.get("/api/settings", headers=auth()).json()["rev"] == rev
    assert c.post("/api/controls/check", headers=auth(), json={"ops": "x"}).json()["ok"] is False


# ---------------------------------------------------------------- 衝突的規則

def codes(conflicts) -> set[str]:
    return {c.code for c in conflicts}


def test_gesture_conflicts_cover_hands_aliases_finger_combos_and_system_shapes():
    cfg = configmod.parse(ACTIONS + BINDINGS + '"pose.v_sign" = "site"\n"left.pose.ok" = "copy"\n"pose.pinch" = "site"\n')
    # 分手：右手綁別的（左手的 OK 是「複製」）、不分手的 OK 遇到只綁左手的
    c = controls.binding_conflicts(cfg, "right.pose.ok", "play")
    assert "hand" not in codes(c)  # 不同隻手：不撞（OK 跟捏容易看錯照樣說）
    c = controls.binding_conflicts(cfg, "pose.ok", "play")
    assert "hand" in codes(c) and any("左手" in x.text and "複製" in x.text for x in c)
    assert "lookalike" in codes(c)  # OK ↔ 捏
    # 手指組合：比 V 往上滑要先比 V，V 停太久會先觸發「比 V」（網站）
    c = controls.binding_conflicts(cfg, "fingers.1100.swipe_up", "play")
    assert any(x.code == "prefix" and "比 V" in x.text for x in c)
    # 系統在用的手型：捏（用手選、捏住展開）；預設綁定的雙手張開不是 ui.lock 時、空中滑鼠開著
    c = controls.binding_conflicts(cfg, "pose.pinch", "site")
    assert sum(x.code == "system" for x in c) == 2
    air = load('[air_mouse]\nenabled = true')
    assert "system" in codes(controls.binding_conflicts(air, "two.both_open", "play"))
    assert not codes(controls.binding_conflicts(air, "two.both_open", "ui.lock"))
    # 誤觸風險高；送出去收不回來的鍵配上不用準備的手勢
    assert "risk" in codes(controls.binding_conflicts(cfg, "motion.wave", "play"))
    assert "danger" in codes(controls.binding_conflicts(cfg, "pose.rock", "close-tab"))
    assert "danger" not in codes(controls.binding_conflicts(cfg, "motion.swipe_down", "close-tab"))  # 要先準備


def test_hotkey_conflicts_cover_the_table_common_keys_and_keys_that_actions_packs_and_kits_send(tmp_path, monkeypatch):
    cfg = load('[hotkeys]\n"ui.lock" = ["ctrl", "alt", "p"]')
    c = controls.hotkey_conflicts(cfg, "play", ("alt", "ctrl", "p"))
    assert codes(c) == {"dup"} and c[0].other == "ui.lock"
    assert "combo" in codes(controls.hotkey_conflicts(cfg, "play", ("ctrl", "c")))      # 複製（常用）
    assert "sends" in codes(controls.hotkey_conflicts(cfg, "play", ("ctrl", "c")))      # 「複製」送的就是它
    assert "combo" in codes(controls.hotkey_conflicts(cfg, "play", ("win", "j")))
    assert "nomod" in codes(controls.hotkey_conflicts(cfg, "play", ("f9",)))
    assert not controls.hotkey_conflicts(cfg, "play", ("ctrl", "alt", "o"))
    # 擴充組：還沒加進設定的那一組，它送的鍵（那個程式自己的全域快捷鍵）
    from gesture_toy import packs as packmod

    pack = packmod.parse((paths.packs_dir() / "slides.toml").read_text(encoding="utf-8"), builtin=True)
    c = controls.hotkey_conflicts(cfg, "ui.lock", ("f5",), packs={"slides": pack})
    assert any(x.code == "sends" and "簡報" in x.text for x in c)
    # 開著的內建工具組（config/kits/<組>.toml，P5）：讀它的 [[actions]]
    kits = tmp_path / "kits"
    kits.mkdir()
    (kits / "edit.toml").write_text('[pack]\nid = "edit"\nname = "常用編輯"\n[[actions]]\nid = "kit.edit.undo"\n'
                                    'type = "hotkey"\nlabel = "復原"\nkeys = ["ctrl", "z"]\n', encoding="utf-8")
    monkeypatch.setattr(paths, "kits_dir", lambda: kits)
    kcfg = load('[kits]\nenabled = ["edit", "gone"]')
    found = controls.kit_hotkeys(kcfg)
    assert found == [{"id": "kit.edit.undo", "label": "復原", "keys": ("ctrl", "z"), "kit": "常用編輯"}]
    c = controls.hotkey_conflicts(kcfg, "ui.lock", ("ctrl", "z"), kits=found)
    assert any(x.code == "sends" and "常用編輯" in x.text for x in c)


# ---------------------------------------------------------------- 一張表、小抄

def test_the_table_lists_every_basic_operation_with_fixed_keys_and_my_shortcuts():
    cfg = load('[hotkeys]\n"copy" = ["ctrl", "alt", "c"]')
    from gesture_toy.gestures import registry
    from gesture_toy.gestures.library.catalog import catalog

    cat = {e["id"]: e for e in registry.describe(catalog())}
    t = controls.table(cfg, cat)
    ids = [o["id"] for o in t["ops"]]
    assert ids[:3] == ["summon", "select", "number"] and {"pause", "air", "stop", "camera", "search", "help"} <= set(ids)
    summon = t["ops"][0]
    kinds = [x["kind"] for x in summon["triggers"]]
    assert kinds.count("key") == 2 and all(x["fixed"] for x in summon["triggers"] if x["kind"] == "key")
    assert next(x for x in summon["triggers"] if x["kind"] == "hotkey")["shown"] == "Ctrl+Alt+Space"
    g = next(x for x in summon["triggers"] if x["kind"] == "gesture")
    assert g["gesture"] == "motion.swipe_up" and g["sense"]["global"] and g["clutch"]
    stop = next(o for o in t["ops"] if o["id"] == "stop")
    assert stop["locked"] and "switch" not in stop
    sel = next(o for o in t["ops"] if o["id"] == "select")
    assert sel["switch"] == {"section": "navigation", "key": "enabled", "on": True}
    mine = {e["id"]: e for e in t["mine"]}
    assert set(mine) == {"play", "copy"}  # 有手勢或全域快捷鍵的
    assert [x["kind"] for x in mine["copy"]["triggers"]] == ["hotkey"]
    assert [e["id"] for e in t["unused"]] == ["site", "close-tab"]


def test_the_cheat_sheet_lists_only_what_is_on():
    from gesture_toy.gestures import registry
    from gesture_toy.gestures.library.catalog import catalog

    cat = {e["id"]: e for e in registry.describe(catalog())}

    def text(sheet) -> str:
        return " ".join(f"{s['title']} " + " ".join(r["how"] + r["what"] + "".join("".join(k) for k in r.get("keys", []))
                                                     for r in s["rows"])
                        for s in sheet["sections"])

    on = controls.cheatsheet(load('[hotkeys]\n"ui.lock" = ["ctrl", "alt", "p"]\n[air_mouse]\nenabled = true'), cat, True)
    t = text(on)
    assert "CtrlAltSpace" in t and "CtrlAltP" in t and "空中滑鼠" in t and "捏住 → 上下拖" in t
    assert "準備後向上滑" in t and "播放" in t  # 叫出的手勢、你的最愛（讚 → 播放）
    assert "食指＋中指上下" not in t and "拇指碰中指捏住" in t  # [air_mouse] scroll 預設是中指捏住拖（P2）：舊的兩指捲動不列
    assert "三擊" in t and "右鍵" in t
    off = controls.cheatsheet(load('[navigation]\nenabled = false\n[hotkeys]\n"ui.toggle" = []\n"lab.air_mouse" = []\n'
                                   '[gestures]\nsensitivity = "easy"'), cat, True, edge=False)
    t = text(off)
    assert "捏住 → 上下拖" not in t and "Space" not in t and "空中滑鼠" not in t and "推到螢幕最右邊" not in t
    cam_off = controls.cheatsheet(load(""), cat, False)
    hands = next(s for s in cam_off["sections"] if s["id"] == "hands")
    assert hands["rows"] == [] and hands["camera_off"] and "favorites" not in [s["id"] for s in cam_off["sections"]]


def test_three_step_sensitivity_writes_the_same_numbers_the_validator_reads(tmp_path):
    from gesture_toy.gestures.library.catalog import BY_ID

    pose = BY_ID["pose.thumbs_up"].params
    info = controls.sensitivity("pose.thumbs_up", pose, None, "easy")
    assert info["param"] == "hold" and info["values"] == {"sharp": 0.4, "normal": 0.6, "dull": 1.0} and info["level"] == "normal"
    assert controls.sensitivity("pose.thumbs_up", pose, {"hold": 1.0}, "easy")["level"] == "dull"
    assert controls.sensitivity("pose.thumbs_up", pose, {"hold": 0.77}, "easy")["level"] == "custom"
    swipe = controls.sensitivity("motion.swipe_up", BY_ID["motion.swipe_up"].params, None, "easy")
    assert swipe["global"] and swipe["level"] == "sharp"
    wave = controls.sensitivity("motion.wave", BY_ID["motion.wave"].params, None, "easy")
    assert wave["values"] == {"sharp": 2, "normal": 3, "dull": 4}
    assert controls.sensitivity("motion.pinch_drag", BY_ID["motion.pinch_drag"].params, None, "easy") is None
    path = tmp_path / "actions.toml"
    path.write_text(MINI, encoding="utf-8")
    store = settings.Store(path)
    for gid in ("pose.thumbs_up", "motion.wave", "motion.circle_cw", "motion.push", "two.together",
                "fingers.1001.swipe_up", "motion.v_swipe_left", "two.both_open"):
        for level in ("sharp", "dull", "normal"):
            cfg = store.apply([controls.sensitivity_op(gid, level, BY_ID[gid].params)], store.rev())
            got = controls.sensitivity(gid, BY_ID[gid].params, cfg.gesture_params.get(gid), cfg.detector.sensitivity)
            assert got["level"] == level, (gid, level, cfg.gesture_params.get(gid))
    cfg = store.apply([controls.sensitivity_op("motion.swipe_left", "dull", {})], store.rev())
    assert cfg.detector.sensitivity == "strict"


def test_state_route_has_the_table_the_cheat_sheet_and_the_picker(app):
    _rt, c = app
    st = c.get("/api/controls/state", headers=auth()).json()
    assert {"ops", "mine", "unused", "cheatsheet", "gestures", "recommended", "errors", "actions"} <= set(st)
    used = {g["id"]: g["used"] for g in st["gestures"]}
    assert used["pose.thumbs_up"] == "播放" and used["pose.ok"] == ""
    assert "motion.pinch_drag" not in used  # 連續的手勢不能綁
    assert st["recommended"][0] == "pose.thumbs_up"


class SlowKeys(Keys):
    """像真的 Windows：放掉的鍵是另一條執行緒收到 WM_QUIT 才 UnregisterHotKey，剛放掉的那一下再註冊會撞到（之後就好了）。"""

    def __init__(self) -> None:
        super().__init__()
        self.releasing: set[frozenset] = set()
        self.late: list[tuple] = []  # 撞到「還沒放掉」的那幾次

    def start_hotkey_listener(self, keys, callback):
        k = frozenset(keys)
        if k in self.releasing:
            self.releasing.discard(k)  # 這一次撞到，下一次就放掉了
            self.late.append(tuple(keys))
            raise PlatformError(f"全域快捷鍵 {'+'.join(keys)} 註冊失敗（錯誤碼 1409），可能被別的程式佔用了")
        return super().start_hotkey_listener(keys, callback)


@pytest.fixture
def slow_app(tmp_path):
    p = SlowKeys()
    real = p.start_hotkey_listener

    def listen(keys, callback):
        stop = real(keys, callback)
        k = frozenset(keys)

        def slow_stop():
            stop()
            p.releasing.add(k)
        return slow_stop
    p.start_hotkey_listener = listen
    rt = make_rt(tmp_path, p)
    rt.start()
    with TestClient(create_app(rt, reload_interval=0), base_url=BASE) as c:
        yield rt, c, p
    rt.shutdown()


def test_moving_keys_between_cells_survives_windows_releasing_them_late(slow_app):
    rt, c, p = slow_app
    # 叫出（runtime 那一格）的鍵搬給暫停（這裡註冊）：runtime 剛放掉，這裡第一次撞到、再試就好
    apply(c, {"op": "controls_set_hotkey", "target": "ui.toggle", "keys": ["ctrl", "alt", "j"]},
          {"op": "controls_set_hotkey", "target": "ui.lock", "keys": ["ctrl", "alt", "space"]})
    assert {frozenset(("ctrl", "alt", "j")), frozenset(("ctrl", "alt", "space"))} <= set(p.held)
    assert c.get("/api/controls/state", headers=auth()).json()["errors"] == []
    assert p.late == [("ctrl", "alt", "space")]  # 真的撞到過一次「還沒放掉」
    # 反過來：暫停的鍵搬回叫出——runtime 先註冊（還被這裡拿著），這裡放掉之後替它再試
    apply(c, {"op": "controls_set_hotkey", "target": "ui.lock", "keys": ["ctrl", "alt", "p"]},
          {"op": "controls_set_hotkey", "target": "ui.toggle", "keys": ["ctrl", "alt", "space"]})
    assert {frozenset(("ctrl", "alt", "p")), frozenset(("ctrl", "alt", "space"))} <= set(p.held)
    assert rt.hotkey_error == "" and c.get("/api/controls/state", headers=auth()).json()["errors"] == []
    assert len(p.late) == 2
    p.press("ctrl", "alt", "p")
    assert wait_for(lambda: rt.locked)
